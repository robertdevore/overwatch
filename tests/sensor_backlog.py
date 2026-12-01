"""Exercise a full sensor FIFO across a local pinned-TLS outage."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import ssl
import subprocess
import tempfile
import time

from check import APP, run
from mixed_soak import free_port, ready, service, signal_port
from recovery import wait_until
from sensors import CERTIFICATE_CONF



def verify_downgrade(outbox, port, cert, key, payload):
    legacy = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    legacy.minimum_version = ssl.TLSVersion.TLSv1_3
    legacy.load_cert_chain(cert, key)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen()
        listener.settimeout(15)
        message = {**payload, "observations": []}
        with closing(sqlite3.connect(outbox)) as db:
            db.executemany("INSERT INTO outbox VALUES(?,?)", [(33, json.dumps(message)), (34, json.dumps(message))])
            db.execute("UPDATE identity SET next_sequence=35")
            db.commit()
        for sequence, extended, status in [(33, True, "invalid"), (33, False, "accepted"), (34, False, "accepted")]:
            connection, _ = listener.accept()
            connection.settimeout(8)
            with connection, legacy.wrap_socket(connection, server_side=True) as protocol:
                with protocol.makefile("rb") as request_stream:
                    request = json.loads(request_stream.readline(8193))
                assert request["sequence"] == sequence and request["payload"] == message
                assert ("pending_after_head" in request) == extended
                if extended:
                    assert request["pending_after_head"] == 1
                protocol.sendall(json.dumps({"version": 1, "status": status, "sequence": sequence}).encode() + b"\n")


def verify(root):
    central = dict(os.environ, OVERWATCH_STATE=str(root / "receiver"))
    agent = dict(os.environ, OVERWATCH_STATE=str(root / "sender"), OVERWATCH_LOG_LEVEL="info")
    cert, key, config, credential = (root / name for name in ("ca.pem", "key.pem", "openssl.cnf", "token"))
    config.write_text(CERTIFICATE_CONF)
    run(central, "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-days", "2", "-config", config, "-keyout", key, "-out", cert)
    key.chmod(0o600)
    credential.write_text(secrets.token_hex(32))
    credential.chmod(0o600)
    fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    run(central, APP, "sensor-enroll", "backlog-node", "Backlog fixture", "loopback-test", "network", credential)
    port = free_port()
    options = ("sensor-agent", "backlog-node", "localhost", str(port), cert, fingerprint, credential, "network", "15")
    assert json.loads(run(agent, APP, *options, "once", ok=False))["status"] == "offline"

    outbox = Path(agent["OVERWATCH_STATE"]) / "sensor-outbox.sqlite"
    with closing(sqlite3.connect(outbox)) as db:
        seq, encoded = db.execute("SELECT seq,payload FROM outbox").fetchone()
        first = json.loads(encoded)
        assert seq == 1 and first["queue_depth"] == 1 and first["observations"]
        # Fill the rest with legacy-format heartbeat payloads and contiguous sequence IDs.
        db.executemany("INSERT INTO outbox VALUES(?,?)", [
            (index, json.dumps({**first, "observations": [], "queue_depth": index})) for index in range(2, 33)
        ])
        db.execute("UPDATE identity SET next_sequence=33,next_sample=0")
        db.commit()
        original = db.execute("SELECT seq,payload FROM outbox ORDER BY seq").fetchall()
        assert json.loads(run(agent, APP, *options, "once", ok=False))["status"] == "offline"
        assert db.execute("SELECT seq,payload FROM outbox ORDER BY seq").fetchall() == original
        assert db.execute("SELECT next_sequence,next_sample FROM identity").fetchone() == (33, 0)
        db.execute("UPDATE identity SET next_sample=?", (int(time.time()) + 3600,))
        db.commit()

    receiver_db = Path(central["OVERWATCH_STATE"]) / "overwatch.sqlite"

    def contact():
        with closing(sqlite3.connect(receiver_db)) as db:
            sequence, depth = db.execute("SELECT last_sequence,queue_depth FROM sensors WHERE id='backlog-node'").fetchone()
        return sequence, depth

    log = root / "agent.log"
    with log.open("w") as output, subprocess.Popen([APP, *options], env=agent, stdout=output,
                                                  stderr=subprocess.STDOUT) as sender:
        try:
            wait_until(lambda: '"status":"offline"' in log.read_text(), timeout=10)
            assert sender.poll() is None and contact()[0] == 0
            with service(central, "sensor-listen", "127.0.0.1", str(port), cert, key) as receiver:
                ready(receiver, lambda: signal_port(port))
                def observed_depth():
                    sequence, depth = contact()
                    return (sequence, depth) if sequence >= 2 else None

                sequence, depth = wait_until(observed_depth, timeout=20)
                assert sequence < 32 and depth == 32 - sequence
                wait_until(lambda: contact() == (32, 0), timeout=95)
                def drained():
                    with closing(sqlite3.connect(outbox)) as db:
                        return db.execute("SELECT count(*) FROM outbox").fetchone() == (0,)

                wait_until(drained)
                assert sender.poll() is None
                readings = json.loads(run(central, APP, "sensor-readings", "network"))
                assert len(readings) == len(first["observations"])
                assert json.loads(run(central, APP, "verify")) == {"verified": len(readings)}
            verify_downgrade(outbox, port, cert, key, first)
            wait_until(drained)
            assert sender.poll() is None
        finally:
            if sender.poll() is None:
                sender.terminate()
                sender.wait(timeout=15)
        assert sender.returncode == 0
        assert credential.read_text() not in log.read_text()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="overwatch-sensor-backlog-") as directory:
        verify(Path(directory))
    print("The sensor preserved a full FIFO offline, reconnected over pinned TLS, and reported zero pending batches after drain, and retried a legacy receiver without changing payloads")
