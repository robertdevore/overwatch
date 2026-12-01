"""Run the Linux sender and receiver as an ordinary user in separate netns."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import secrets
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time


ADDRESS = "10.78.41.1"
SENSOR = "linux-sensor"


def verify(runtime_path, launcher):
    namespace = os.readlink("/proc/self/ns/net")
    assert namespace != os.readlink("/proc/1/ns/net")
    user = pwd.getpwnam(os.environ["SUDO_USER"])
    assert user.pw_uid != 0
    env = dict(os.environ, PATH=runtime_path, KUJO_ALLOW_PRIVATE_NETWORK_DESTINATIONS="1")

    def root(*args):
        return subprocess.check_output(args, text=True, timeout=10)

    with tempfile.TemporaryDirectory(prefix="overwatch-linux-sensor-") as directory:
        scratch = Path(directory)
        scratch.chmod(0o700)
        os.chown(scratch, user.pw_uid, user.pw_gid)
        central = dict(env, OVERWATCH_STATE=str(scratch / "receiver"))
        sender = dict(env, OVERWATCH_STATE=str(scratch / "agent"))

        def run(command, settings, expected=True):
            result = subprocess.run(command, env=settings, user=user.pw_uid, group=user.pw_gid,
                                    extra_groups=[], capture_output=True, text=True, timeout=12)
            assert (result.returncode == 0) == expected, (result.stdout, result.stderr)
            return result.stdout.strip()

        cert = scratch / "receiver.pem"
        key = scratch / "receiver-key.pem"
        token_file = scratch / "agent.token"
        token = secrets.token_hex(32)
        token_file.touch(mode=0o600)
        token_file.write_text(token)
        os.chown(token_file, user.pw_uid, user.pw_gid)
        run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
             "-subj", f"/CN={ADDRESS}", "-addext", f"subjectAltName=IP:{ADDRESS}",
             "-keyout", key, "-out", cert], central)
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        run([launcher, "sensor-enroll", SENSOR, "Linux fixture", "authorized-lab", "network", token_file], central)

        with subprocess.Popen(["unshare", "--net", "sleep", "100"]) as peer:
            try:
                for _ in range(40):
                    assert peer.poll() is None
                    if os.readlink(f"/proc/{peer.pid}/ns/net") != namespace:
                        break
                    time.sleep(0.05)
                else:
                    raise AssertionError("The agent network namespace did not start")
                enter = ["nsenter", "--target", str(peer.pid), "--net", "--"]
                root("ip", "link", "set", "lo", "up")
                root("ip", "link", "add", "ow-rx", "type", "veth", "peer", "name", "ow-tx")
                root("ip", "link", "set", "ow-tx", "netns", str(peer.pid))
                root("ip", "address", "add", ADDRESS + "/30", "dev", "ow-rx")
                root("ip", "link", "set", "ow-rx", "up")
                root(*enter, "ip", "link", "set", "lo", "up")
                root(*enter, "ip", "address", "add", "10.78.41.2/30", "dev", "ow-tx")
                root(*enter, "ip", "link", "set", "ow-tx", "up")
                for prefix in ([], enter):
                    assert not root(*prefix, "ip", "route", "show", "default").strip()
                    assert not root(*prefix, "ip", "-6", "route", "show", "default").strip()
                with socket.socket() as listener:
                    listener.bind((ADDRESS, 0))
                    port = listener.getsockname()[1]

                def agent(pin, modules="network", succeeds=True):
                    command = [*enter, "runuser", "-u", user.pw_name, "--", "env",
                               f"PATH={runtime_path}", f"OVERWATCH_STATE={sender['OVERWATCH_STATE']}",
                               "KUJO_ALLOW_PRIVATE_NETWORK_DESTINATIONS=1", launcher, "sensor-agent",
                               SENSOR, ADDRESS, str(port), cert, pin, token_file, modules, "15", "once"]
                    result = subprocess.run(command, capture_output=True, text=True, timeout=12)
                    assert (result.returncode == 0) == succeeds, (result.stdout, result.stderr)
                    return result.stdout.strip()

                assert "supports only the network module" in agent(fingerprint, "wifi", False)
                assert json.loads(agent(fingerprint, succeeds=False))["status"] == "offline"
                outbox = scratch / "agent" / "sensor-outbox.sqlite"
                with sqlite3.connect(outbox) as db:
                    sequence, payload = db.execute("SELECT seq,payload FROM outbox").fetchone()
                original = json.loads(payload)
                assert sequence == 1 and original["adapter"] == "linux-host-v1"
                assert any(row["metric"] == "interfaces_up" for row in original["observations"])

                with subprocess.Popen([launcher, "sensor-listen", ADDRESS, str(port), cert, key], env=central,
                                      user=user.pw_uid, group=user.pw_gid, extra_groups=[],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as receiver:
                    try:
                        for _ in range(50):
                            try:
                                with socket.create_connection((ADDRESS, port), timeout=0.2):
                                    break
                            except OSError:
                                assert receiver.poll() is None, receiver.communicate()
                                time.sleep(0.1)
                        else:
                            raise AssertionError("The private sensor receiver did not bind")
                        assert json.loads(agent("0" * 64, succeeds=False))["status"] == "untrusted-receiver"
                        with sqlite3.connect(outbox) as db:
                            assert db.execute("SELECT seq,payload FROM outbox").fetchall() == [(sequence, payload)]
                        assert json.loads(agent(fingerprint))["status"] == "delivered"
                        with sqlite3.connect(outbox) as db:
                            assert db.execute("SELECT count(*) FROM outbox").fetchone() == (0,)
                            db.execute("UPDATE identity SET next_sample=0")
                        sensor, = json.loads(run([launcher, "sensors"], central))
                        assert sensor["id"] == SENSOR and sensor["adapter"] == "linux-host-v1"
                        assert sensor["last_sequence"] == 1 and sensor["status"] == "online"
                        readings = json.loads(run([launcher, "sensor-readings", "network"], central))
                        assert readings and all(row["source"] == "sensor" and row["sensor"] == row["subject"] == SENSOR for row in readings)
                        assert json.loads(run([launcher, "verify"], central))["verified"] == len(readings)
                        run([launcher, "sensor-revoke", SENSOR], central)
                        assert json.loads(agent(fingerprint, succeeds=False))["status"] == "denied"
                        with sqlite3.connect(outbox) as db:
                            assert db.execute("SELECT seq FROM outbox").fetchall() == [(2,)]
                        assert json.loads(run([launcher, "sensor-readings", "network"], central)) == readings
                    finally:
                        if receiver.poll() is None:
                            receiver.terminate()
                        stdout, stderr = receiver.communicate(timeout=5)
                        assert token not in stdout + stderr
            finally:
                peer.terminate()
                peer.wait(timeout=5)
    print("Linux sensor delivered native observations across isolated TLS namespaces and honored receiver revocation")


if __name__ == "__main__":
    verify(sys.argv[1], Path(sys.argv[2]).resolve(strict=True))
