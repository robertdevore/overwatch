"""Qualify the packaged sensor and receiver in the current user's launchd domain."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import plistlib
import secrets
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time

from sensors import CERTIFICATE_CONF


def verify(bundle):
    resources = bundle / "Contents/Resources/Overwatch"
    cli = resources / "cli"
    install = resources / "sensor-service"
    domain = f"gui/{os.getuid()}"
    ident = "fixture-" + secrets.token_hex(4)
    with tempfile.TemporaryDirectory(prefix="Overwatch launch agents ") as directory:
        root = Path(directory).resolve()
        units = root / "Private units"
        state = root / 'Sender "$state"'
        central = dict(os.environ, OVERWATCH_STATE=str(root / 'Receiver "state"'))
        cert = root / "Receiver certificate.pem"
        key = root / 'Receiver "$key".pem'
        token_file = root / 'Sensor "$token".txt'
        config = root / "openssl.cnf"
        config.write_text(CERTIFICATE_CONF)
        token = secrets.token_hex(32)

        def run(*args, settings=None, ok=True):
            result = subprocess.run(args, env=settings, capture_output=True, text=True, timeout=25)
            assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
            assert token not in result.stdout + result.stderr
            return result.stdout.strip() if ok else result.stderr

        def ctl(*args, ok=True):
            return run("/bin/launchctl", *args, ok=ok)

        def wait_for(predicate):
            for _ in range(60):
                if predicate():
                    return
                time.sleep(0.12)
            raise AssertionError("The launchd fixture did not reach the expected state")

        ctl("print", domain)
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-config", config, "-out", cert, "-keyout", key)
        key.chmod(0o600)
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        token_file.write_text(token)
        token_file.chmod(0o600)
        run(cli, "sensor-enroll", ident, "LaunchAgent fixture", "authorized-lab", "network", token_file, settings=central)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = str(listener.getsockname()[1])
        agent = ("agent", ident, "127.0.0.1", port, cert, pin, token_file, "network", "120")
        receiver = ("receiver", ident, "127.0.0.1", port, cert, key)
        token_file.chmod(0o644)
        assert "owner-only" in run(install, "--directory", units, "--state", state, *agent, ok=False)
        token_file.chmod(0o600)
        assert "separate from the bundle" in run(install, "--directory", units, "--state", bundle / "state", *agent, ok=False)
        for bind in ("0.0.0.0", "192.168.018.2", "10.2.4.1\n127.0.0.1"):
            assert "explicit private IPv4" in run(install, "--directory", units, "receiver", ident, bind, port, cert, key, ok=False)
        agent_file = Path(run(install, "--directory", units, "--state", state, *agent))
        receiver_file = Path(run(install, "--directory", units, "--state", central["OVERWATCH_STATE"], *receiver))
        assert run(install, "--directory", units, "--state", state, *agent) == str(agent_file)
        assert "different LaunchAgent" in run(install, "--directory", units, "--state", root / "changed", *agent, ok=False)
        for plist in (agent_file, receiver_file):
            assert plist.stat().st_mode & 0o777 == 0o600
            assert token.encode() not in plist.read_bytes() and b"BEGIN PRIVATE KEY" not in plist.read_bytes()
        agent_data = plistlib.loads(agent_file.read_bytes())
        receiver_data = plistlib.loads(receiver_file.read_bytes())
        assert agent_data["ProgramArguments"] == [str(cli), "sensor-agent", *map(str, agent[1:])]
        assert receiver_data["ProgramArguments"] == [str(cli), "sensor-listen", *map(str, receiver[2:])]
        assert agent_data["EnvironmentVariables"] == {"OVERWATCH_STATE": str(state)}
        assert receiver_data["EnvironmentVariables"] == {"OVERWATCH_STATE": central["OVERWATCH_STATE"]}
        agent_label = domain + "/" + agent_data["Label"]
        receiver_label = domain + "/" + receiver_data["Label"]
        registered = set()

        def start(label, plist):
            ctl("print", label, ok=False)
            ctl("bootstrap", domain, plist)
            registered.add(label)

        def stop(label):
            ctl("bootout", label)
            registered.remove(label)

        def listening():
            try:
                with socket.create_connection(("127.0.0.1", int(port)), timeout=0.2):
                    return True
            except OSError:
                return False

        def accepted():
            return json.loads(run(cli, "sensors", settings=central))[0]["status"] == "online"

        try:
            start(receiver_label, receiver_file)
            wait_for(listening)
            start(agent_label, agent_file)
            wait_for(accepted)
            assert json.loads(run(cli, "sensors", settings=central))[0]["adapter"] == "macos-host-v1"
            evidence = json.loads(run(cli, "verify", settings=central))["verified"]
            assert evidence >= 1
            stop(agent_label)
            wait_for(lambda: not list(state.glob(".collector.*")))
            stop(receiver_label)
            wait_for(lambda: not listening())
            start(receiver_label, receiver_file)
            wait_for(listening)
            assert json.loads(run(cli, "verify", settings=central))["verified"] == evidence
            with closing(sqlite3.connect(state / "sensor-outbox.sqlite")) as db:
                db.execute("UPDATE identity SET next_sample=0")
                db.commit()
            run(cli, "sensor-revoke", ident, settings=central)
            start(agent_label, agent_file)
            wait_for(lambda: "last exit code = 1" in ctl("print", agent_label))
            details = ctl("print", agent_label)
            assert "state = not running" in details or "state = exited" in details
            with closing(sqlite3.connect(state / "sensor-outbox.sqlite")) as db:
                assert db.execute("SELECT seq FROM outbox").fetchall() == [(2,)]
        finally:
            for label in (agent_label, receiver_label):
                if label in registered:
                    ctl("bootout", label)
    print("macOS LaunchAgents delivered native TLS evidence, stopped and preserved the revoked outbox")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(strict=True))
