"""Check the packaged unit through an isolated systemd user service."""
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
import sys
import tempfile
import time


def verify(installed):
    launcher = installed / "bin/overwatch"
    register = installed / "bin/overwatch-sensor-service"
    ident = "service-fixture-" + secrets.token_hex(4)
    with tempfile.TemporaryDirectory(prefix="Overwatch service ") as directory:
        root = Path(directory)
        env = dict(os.environ, XDG_CONFIG_HOME=str(root / "user config"), XDG_STATE_HOME=str(root / "user state"))
        central = dict(env, OVERWATCH_STATE=str(root / "receiver state"))
        state = root / 'sensor "state" %n $HOME'
        cert = root / 'receiver "CA" %i.crt'
        key = root / 'receiver "$key" %n.pem'
        token_file = root / 'credential \\ %n $USER.token'
        token = secrets.token_hex(32)

        def run(*command, settings=env, ok=True):
            result = subprocess.run(command, env=settings, capture_output=True, text=True, timeout=25)
            assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
            return result.stdout.strip() if ok else result.stderr

        def ctl(*args):
            return run("systemctl", "--user", *args, settings=os.environ)

        def wait_for(unit_name, predicate):
            for _ in range(50):
                if predicate():
                    return
                time.sleep(0.12)
            details = subprocess.run(["systemctl", "--user", "status", "--no-pager", unit_name],
                                     capture_output=True, text=True, timeout=5)
            raise AssertionError(details.stdout + details.stderr)

        token_file.write_text(token)
        token_file.chmod(0o600)
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert)
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        run(launcher, "sensor-enroll", ident, "User service fixture", "authorized-lab", "network", token_file, settings=central)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = str(listener.getsockname()[1])
        options = (ident, "127.0.0.1", port, cert, pin, token_file, "15")
        token_file.chmod(0o644)
        assert "owner-only regular file" in run(register, *options, "--state", state, ok=False)
        token_file.chmod(0o600)
        assert "separate from the application" in run(register, *options, "--state", installed / "state", ok=False)
        unit = Path(run(register, *options, "--state", state))
        assert unit == Path(env["XDG_CONFIG_HOME"]) / "systemd/user" / f"overwatch-sensor-{ident}.service"
        assert run(register, *options, "--state", state) == str(unit)
        assert "different sensor unit already exists" in run(register, *options, "--state", root / "other state", ok=False)
        assert token not in unit.read_text() and unit.stat().st_mode & 0o777 == 0o600
        run("systemd-analyze", "--user", "verify", unit, settings=os.environ)

        receiver_options = (port, cert, key, "--state", central["OVERWATCH_STATE"])
        for bind in ("0.0.0.0", "192.0.2.5"):
            assert "explicit private IPv4 bind" in run(register, "--receiver", bind, *receiver_options, ok=False)
        key.chmod(0o644)
        assert "owner-only regular file" in run(register, "--receiver", "127.0.0.1", *receiver_options, ok=False)
        key.chmod(0o600)
        receiver = Path(run(register, "--receiver", "127.0.0.1", *receiver_options))
        assert receiver == unit.with_name("overwatch-receiver.service")
        assert run(register, "--receiver", "127.0.0.1", *receiver_options) == str(receiver)
        assert "BEGIN PRIVATE KEY" not in receiver.read_text() and receiver.stat().st_mode & 0o777 == 0o600
        run("systemd-analyze", "--user", "verify", receiver, settings=os.environ)

        def listening():
            try:
                with socket.create_connection(("127.0.0.1", int(port)), timeout=0.2):
                    return True
            except OSError:
                return False

        try:
            ctl("link", "--runtime", receiver, unit)
            ctl("start", receiver.name)
            wait_for(receiver.name, listening)
            ctl("start", unit.name)
            wait_for(unit.name, lambda: json.loads(run(launcher, "sensors", settings=central))[0]["status"] == "online")
            assert json.loads(run(launcher, "sensors", settings=central))[0]["adapter"] == "linux-host-v1"
            evidence = json.loads(run(launcher, "verify", settings=central))["verified"]
            assert evidence >= 1
            ctl("stop", unit.name)
            assert ctl("show", unit.name, "-p", "Result", "--value") == "success"
            assert not list(state.glob(".collector.*"))
            ctl("stop", receiver.name)
            assert ctl("show", receiver.name, "-p", "Result", "--value") == "success"
            assert not listening()
            ctl("start", receiver.name)
            wait_for(receiver.name, listening)
            assert json.loads(run(launcher, "verify", settings=central))["verified"] == evidence
            with closing(sqlite3.connect(state / "sensor-outbox.sqlite")) as outbox:
                outbox.execute("UPDATE identity SET next_sample=0")
                outbox.commit()
            run(launcher, "sensor-revoke", ident, settings=central)
            ctl("start", unit.name)
            wait_for(unit.name, lambda: ctl("show", unit.name, "-p", "ActiveState", "--value") == "failed")
            assert ctl("show", unit.name, "-p", "NRestarts", "--value") == "0"
            with closing(sqlite3.connect(state / "sensor-outbox.sqlite")) as outbox:
                assert outbox.execute("SELECT seq FROM outbox").fetchall() == [(2,)]
        finally:
            subprocess.run(["systemctl", "--user", "stop", unit.name, receiver.name], capture_output=True, timeout=25)
            subprocess.run(["systemctl", "--user", "disable", "--runtime", unit.name, receiver.name], capture_output=True, timeout=10)
            subprocess.run(["systemctl", "--user", "reset-failed", unit.name, receiver.name], capture_output=True, timeout=10)
    print("Linux systemd user receiver and sensor delivered TLS data, stopped and preserved evidence")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(strict=True))
