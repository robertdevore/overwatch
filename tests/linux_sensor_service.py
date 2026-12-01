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
        key = root / "receiver key.pem"
        token_file = root / 'credential \\ %n $USER.token'
        token = secrets.token_hex(32)

        def run(*command, settings=env, ok=True):
            result = subprocess.run(command, env=settings, capture_output=True, text=True, timeout=25)
            assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
            return result.stdout.strip() if ok else result.stderr

        def ctl(*args):
            return run("systemctl", "--user", *args, settings=os.environ)

        def wait_for(predicate):
            for _ in range(50):
                if predicate():
                    return
                time.sleep(0.12)
            details = subprocess.run(["systemctl", "--user", "status", "--no-pager", unit.name],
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

        with subprocess.Popen([launcher, "sensor-listen", "127.0.0.1", port, cert, key], env=central,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as receiver:
            try:
                for _ in range(40):
                    try:
                        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.2):
                            break
                    except OSError:
                        assert receiver.poll() is None, receiver.communicate()
                        time.sleep(0.1)
                else:
                    raise AssertionError("The fixture receiver did not bind")
                ctl("link", "--runtime", unit)
                ctl("start", unit.name)
                wait_for(lambda: json.loads(run(launcher, "sensors", settings=central))[0]["status"] == "online")
                assert json.loads(run(launcher, "sensors", settings=central))[0]["adapter"] == "linux-host-v1"
                assert json.loads(run(launcher, "verify", settings=central))["verified"] >= 1
                ctl("stop", unit.name)
                assert ctl("show", unit.name, "-p", "Result", "--value") == "success"
                assert not list(state.glob(".collector.*"))
                with closing(sqlite3.connect(state / "sensor-outbox.sqlite")) as outbox:
                    outbox.execute("UPDATE identity SET next_sample=0")
                    outbox.commit()
                run(launcher, "sensor-revoke", ident, settings=central)
                ctl("start", unit.name)
                wait_for(lambda: ctl("show", unit.name, "-p", "ActiveState", "--value") == "failed")
                assert ctl("show", unit.name, "-p", "NRestarts", "--value") == "0"
                with closing(sqlite3.connect(state / "sensor-outbox.sqlite")) as outbox:
                    assert outbox.execute("SELECT seq FROM outbox").fetchall() == [(2,)]
            finally:
                subprocess.run(["systemctl", "--user", "stop", unit.name], check=False, capture_output=True, timeout=25)
                subprocess.run(["systemctl", "--user", "disable", "--runtime", unit.name], check=False, capture_output=True, timeout=10)
                subprocess.run(["systemctl", "--user", "reset-failed", unit.name], check=False, capture_output=True, timeout=10)
                if receiver.poll() is None:
                    receiver.terminate()
                stdout, stderr = receiver.communicate(timeout=5)
                assert token not in stdout + stderr
    print("Linux systemd user sensor delivered native data, stopped cleanly and stayed stopped after revocation")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(strict=True))
