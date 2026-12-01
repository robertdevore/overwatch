"""Qualify native Windows sensor collection and the pinned TLS receiver."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile

from recovery import wait_until


def verify(launcher):
    command = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", launcher]
    openssl = shutil.which("openssl") or Path(os.environ["ProgramFiles"]) / "Git/usr/bin/openssl.exe"
    assert Path(openssl).is_file()
    with tempfile.TemporaryDirectory(prefix="Overwatch Windows sensors ") as directory:
        root = Path(directory)
        central = dict(os.environ, OVERWATCH_STATE=str(root / "receiver state"))
        sender = dict(os.environ, OVERWATCH_STATE=str(root / "agent state"))

        def cli(*args, settings=central, ok=True):
            result = subprocess.run([*command, *args], cwd=root, env=settings,
                                    capture_output=True, text=True, timeout=20)
            assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
            return result.stdout.strip() if ok or result.stdout.strip() else result.stderr

        @contextmanager
        def process(args, settings, name):
            log = root / f"{name}.log"
            with log.open("w+b") as output, subprocess.Popen([*command, *args], cwd=root, env=settings,
                    stdout=output, stderr=output, creationflags=subprocess.CREATE_NO_WINDOW) as child:
                try:
                    yield child, log
                finally:
                    if child.poll() is None:
                        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True, timeout=10)
                        child.wait(timeout=10)
                    assert token not in log.read_text(errors="replace")

        credentials = dict(central, OVERWATCH_STATE=str(root / "credentials"))
        token_file = Path(cli("sensor-token-init", settings=credentials))
        token = token_file.read_text().strip()
        assert token_file.name == "sensor-token" and not token_file.with_name("dashboard-key").exists()
        cli("sensor-token-init", settings=credentials, ok=False)
        assert token_file.read_text().strip() == token
        ca = token_file.parent / "receiver certificate.pem"
        key = token_file.parent / "receiver key.pem"
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key,
                        "-out", ca], cwd=root, check=True, capture_output=True, timeout=15)
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(ca.read_text())).hexdigest()
        public_token = root / "public token"
        public_token.write_text(token)
        enrollment = ("sensor-enroll", "windows-fixture", "Windows fixture", "authorized-lab", "network")
        assert "must be limited to its owner" in cli(*enrollment, public_token, ok=False)
        cli(*enrollment, token_file)
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = str(reserve.getsockname()[1])
        listen = ("sensor-listen", "127.0.0.1", port, ca, key)
        assert "explicit private IPv4 bind" in cli("sensor-listen", "0.0.0.0", port, ca, key, ok=False)

        def agent(pin, module="network"):
            return ("sensor-agent", "windows-fixture", "127.0.0.1", port, ca, pin, token_file, module, "15")

        assert "supports only the network module" in cli(*agent(fingerprint, "wifi"), "once", settings=sender, ok=False)
        assert json.loads(cli(*agent(fingerprint), "once", settings=sender, ok=False))["status"] == "offline"
        outbox = Path(sender["OVERWATCH_STATE"]) / "sensor-outbox.sqlite"
        with closing(sqlite3.connect(outbox)) as db:
            seq, payload = db.execute("SELECT seq,payload FROM outbox").fetchone()
        queued = json.loads(payload)
        assert seq == 1 and queued["adapter"] == "windows-host-v1"
        assert {row["metric"] for row in queued["observations"]} == {"interfaces_up"}

        with process(listen, central, "receiver") as (receiver, log):
            def listener_ready():
                assert receiver.poll() is None, log.read_text(errors="replace")
                try:
                    with socket.create_connection(("127.0.0.1", int(port)), timeout=0.3):
                        return True
                except OSError:
                    return False

            wait_until(listener_ready, timeout=12)
            assert json.loads(cli(*agent("0" * 64), "once", settings=sender, ok=False))["status"] == "untrusted-receiver"
            with closing(sqlite3.connect(outbox)) as db:
                assert db.execute("SELECT seq,payload FROM outbox").fetchall() == [(seq, payload)]
            stop = Path(sender["OVERWATCH_STATE"]) / "sensor-stop"
            with process(agent(fingerprint), dict(sender, OVERWATCH_STOP_FILE=str(stop)), "agent") as (worker, worker_log):
                def delivered():
                    assert worker.poll() is None, worker_log.read_text(errors="replace")
                    with closing(sqlite3.connect(outbox)) as db:
                        return db.execute("SELECT count(*) FROM outbox").fetchone() == (0,)

                wait_until(delivered, timeout=12)
                stop.touch()
                assert worker.wait(timeout=10) == 0, worker_log.read_text(errors="replace")
                stop.unlink()
            sensor, = json.loads(cli("sensors"))
            assert sensor["status"] == "online" and sensor["adapter"] == "windows-host-v1" and sensor["last_sequence"] == 1
            reading, = json.loads(cli("sensor-readings", "network"))
            assert reading["source"] == "sensor" and reading["sensor"] == reading["subject"] == "windows-fixture"
            assert json.loads(cli("verify"))["verified"] == 1
            cli("sensor-revoke", "windows-fixture")
            with closing(sqlite3.connect(outbox)) as db:
                db.execute("UPDATE identity SET next_sample=0")
                db.commit()
            assert json.loads(cli(*agent(fingerprint), "once", settings=sender, ok=False))["status"] == "denied"
            assert json.loads(cli("sensor-readings", "network")) == [reading]
    print("Windows enrolled sensor delivered native observations over pinned TLS and honored revocation")


if __name__ == "__main__":
    assert sys.platform == "win32"
    verify(Path(sys.argv[1]).resolve(strict=True))
