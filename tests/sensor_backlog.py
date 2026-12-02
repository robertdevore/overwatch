"""Exercise a full sensor FIFO across a local pinned-TLS outage."""
import argparse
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
from sensors import CERTIFICATE_CONF, message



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
                assert ("pending_after_head" in request) == extended, (sequence, extended, sorted(request))
                if extended:
                    assert request["pending_after_head"] == 1
                protocol.sendall(json.dumps({"version": 1, "status": status, "sequence": sequence}).encode() + b"\n")
                protocol.unwrap().close()


def verify_native_outage(central, agent, options, port, cert, key, seconds):
    receiver_db = Path(central["OVERWATCH_STATE"]) / "overwatch.sqlite"
    outbox = Path(agent["OVERWATCH_STATE"]) / "sensor-outbox.sqlite"

    def sequence():
        with closing(sqlite3.connect(receiver_db)) as db:
            return db.execute("SELECT last_sequence FROM sensors WHERE id='backlog-node'").fetchone()[0]

    def queued():
        with closing(sqlite3.connect(outbox)) as db:
            return db.execute("SELECT seq,payload FROM outbox ORDER BY seq").fetchall()

    receiver = ("sensor-listen", "127.0.0.1", str(port), cert, key)
    run(central, APP, "availability", "sensor", "backlog-node", "60", "3")
    tail = bytearray()
    with service(agent, *options, tail=tail) as sender:
        with service(central, *receiver) as listener:
            ready(listener, lambda: signal_port(port))
            wait_until(sequence, timeout=25)
        start_sequence = sequence()
        started = time.monotonic()
        while time.monotonic() - started < seconds:
            assert sender.poll() is None
            assert sequence() == start_sequence, "receiver accepted a batch during the outage"
            time.sleep(0.5)
        outage_elapsed = time.monotonic() - started
        pending = queued()
        # Allow the two-second agent wake interval and a partial starting interval.
        assert len(pending) >= min(32, seconds // 17 - 1), "native observations did not accumulate during the outage"
        highest = pending[-1][0]
        assert [seq for seq, _ in pending] == list(range(start_sequence + 1, highest + 1))
        pending_observations = [row for _, payload in pending for row in json.loads(payload)["observations"]]
        assert len(pending_observations) >= len(pending), "expected native observations in the queued batches"
        sensor, = json.loads(run(central, APP, "sensors"))
        assert sensor["status"] == "offline"
        run(central, APP, "collect", "once")
        incident, = json.loads(run(central, APP, "alerts", "sensor"))
        assert incident["state"] == "open"

        recovered_at = time.monotonic()
        with service(central, *receiver) as listener:
            ready(listener, lambda: signal_port(port))
            wait_until(lambda: sequence() >= highest and not queued(), timeout=160)
            assert sender.poll() is None
            drain_seconds = time.monotonic() - recovered_at
            sensor, = json.loads(run(central, APP, "sensors"))
            assert sensor["status"] == "online" and sensor["queue_depth"] == 0
            recovered, = json.loads(run(central, APP, "alerts", "sensor"))
            assert recovered["id"] == incident["id"] and recovered["state"] == "resolved"
            with closing(sqlite3.connect(receiver_db)) as db:
                for row in pending_observations:
                    copies = db.execute(
                        "SELECT count(*) FROM observations WHERE source='sensor' AND sensor='backlog-node' "
                        "AND module=? AND metric=? AND ts=? AND value=?",
                        (row["module"], row["metric"], row["ts"], row["value"]),
                    ).fetchone()[0]
                    assert copies == 1, "queued native observation was lost or duplicated"
            verified = json.loads(run(central, APP, "verify"))["verified"]
            assert verified >= len(pending_observations)
    assert b'"status":"offline"' in tail
    print(json.dumps({"outage_seconds": round(outage_elapsed, 2), "drain_seconds": round(drain_seconds, 2),
                      "queued_native_batches": len(pending), "queued_observations": len(pending_observations),
                      "verified_observations": verified, "same_sender": True, "alert_resolved": True}))


def verify_lost_ack(central, agent, options, port, cert, key):
    receiver_port = free_port()
    while receiver_port == port:
        receiver_port = free_port()
    peer = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    peer.minimum_version = ssl.TLSVersion.TLSv1_3
    peer.load_cert_chain(cert, key)
    trusted = ssl.create_default_context(cafile=str(cert))
    trusted.minimum_version = ssl.TLSVersion.TLSv1_3
    outbox = Path(agent["OVERWATCH_STATE"]) / "sensor-outbox.sqlite"

    def outbox_status():
        status = json.loads(run(agent, APP, "sensor-outbox-status"))
        assert status.keys() == {
            "schema", "status", "capacity", "pending_batches", "oldest_sequence",
            "newest_sequence", "next_sequence", "next_sample_at",
        }
        assert status["schema"] == "overwatch.sensor-outbox-status/v1"
        assert status["capacity"] == 32
        assert not (outbox.parent / "overwatch.sqlite").exists()
        return status

    assert outbox_status() == {
        "schema": "overwatch.sensor-outbox-status/v1",
        "status": "uninitialized",
        "capacity": 32,
        "pending_batches": 0,
        "oldest_sequence": None,
        "newest_sequence": None,
        "next_sequence": None,
        "next_sample_at": None,
    }
    assert not outbox.exists()

    invalid = outbox.parent / "corrupt"
    invalid.write_bytes(b"invalid SQLite")
    outbox.symlink_to(invalid)
    assert json.loads(run(agent, APP, "sensor-outbox-status", ok=False))["status"] == "unavailable"
    outbox.unlink()
    invalid.rename(outbox)
    assert json.loads(run(agent, APP, "sensor-outbox-status", ok=False))["status"] == "unavailable"
    assert outbox.read_bytes() == b"invalid SQLite"
    outbox.unlink()

    def queued():
        with closing(sqlite3.connect(outbox)) as db:
            return db.execute("SELECT seq,payload FROM outbox ORDER BY seq").fetchall()

    with socket.socket() as proxy:
        proxy.bind(("127.0.0.1", port))
        proxy.listen()
        proxy.settimeout(20)

        def relay(deliver_reply):
            connection, _ = proxy.accept()
            connection.settimeout(5)
            with connection, peer.wrap_socket(connection, server_side=True) as downstream:
                with downstream.makefile("rb") as request:
                    frame = json.loads(request.readline(8193))
                reply = message(trusted, receiver_port, frame)
                if deliver_reply:
                    downstream.sendall(json.dumps(reply).encode() + b"\n")
                    downstream.unwrap().close()
                return frame, reply

        tail = bytearray()
        with service(central, "sensor-listen", "127.0.0.1", str(receiver_port), cert, key) as receiver:
            ready(receiver, lambda: signal_port(receiver_port))
            with service(agent, *options, tail=tail) as sender:
                first, accepted = relay(deliver_reply=False)
                reply_dropped_at = time.monotonic()
                assert first["sequence"] == 1 and accepted["status"] == "accepted"
                assert accepted["stored"] > 0
                seq, payload = queued()[0]
                assert seq == 1 and json.loads(payload) == first["payload"]
                pending = outbox_status()
                assert pending["status"] == "ready" and pending["pending_batches"] == 1
                assert pending["oldest_sequence"] == pending["newest_sequence"] == 1
                assert pending["next_sequence"] == 2 and pending["next_sample_at"] > 0
                retained = json.loads(run(central, APP, "sensor-readings", "network"))
                retry, duplicate = relay(deliver_reply=True)
                retry_wait_seconds = time.monotonic() - reply_dropped_at
                assert retry["sequence"] == 1 and retry["payload"] == first["payload"]
                assert duplicate["status"] == "duplicate" and duplicate["sequence"] == 1
                wait_until(lambda: all(sequence > 1 for sequence, _ in queued()))
                drained = outbox_status()
                assert drained["status"] == "ready" and drained["pending_batches"] == 0
                assert drained["oldest_sequence"] is None and drained["newest_sequence"] is None
                assert drained["next_sequence"] == pending["next_sequence"]
                assert drained["next_sample_at"] == pending["next_sample_at"]
                assert sender.poll() is None and b'"status":"offline"' in tail
                assert json.loads(run(central, APP, "sensor-readings", "network")) == retained
                verified = json.loads(run(central, APP, "verify"))["verified"]
                assert verified == len(retained) == accepted["stored"]
    print(json.dumps({"sender_continued": True, "outbox_head_cleared": True,
                      "verified_observations": verified, "duplicate_acknowledged": True,
                      "retry_wait_seconds": round(retry_wait_seconds, 3),
                      "outbox_status_verified": ["uninitialized", "unavailable", "pending", "drained"]}))


def verify(root, outage_seconds=None, lost_ack=False):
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
    if outage_seconds:
        verify_native_outage(central, agent, options, port, cert, key, outage_seconds)
        return
    if lost_ack:
        verify_lost_ack(central, agent, options, port, cert, key)
        return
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
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--native-outage-seconds", type=int,
                      help="interrupt a connected receiver long enough for the native sensor to go offline")
    mode.add_argument("--lost-ack", action="store_true", help="drop the first receiver reply after it commits the batch")
    args = parser.parse_args()
    if args.native_outage_seconds is not None and args.native_outage_seconds <= 180:
        parser.error("the native outage must exceed the 180-second contact freshness window")
    with tempfile.TemporaryDirectory(prefix="overwatch-sensor-backlog-") as directory:
        verify(Path(directory), args.native_outage_seconds, args.lost_ack)
    if args.native_outage_seconds is None and not args.lost_ack:
        print("Sensor FIFO recovery, negotiated queue depth, and legacy receiver fallback passed")
