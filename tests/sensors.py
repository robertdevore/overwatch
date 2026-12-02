"""Exercise the opt-in sensor listener using an isolated trust root and loopback."""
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

from check import APP, ROOT, run

CERTIFICATE_CONF = """[req]
prompt = no
distinguished_name = dn
x509_extensions = v3
[dn]
CN = localhost
[v3]
subjectAltName = DNS:localhost,IP:127.0.0.1
basicConstraints = critical,CA:TRUE
keyUsage = digitalSignature,keyCertSign
"""


def message(context, port, body, fragmented=False):
    with socket.create_connection(("127.0.0.1", port), timeout=4) as client:
        with context.wrap_socket(client, server_hostname="localhost") as stream:
            assert stream.version() == "TLSv1.3"
            encoded = json.dumps(body, separators=(",", ":")).encode() + b"\n"
            if fragmented:
                stream.sendall(encoded[:30])
                stream.sendall(encoded[30:])
            else:
                stream.sendall(encoded)
            with stream.makefile("rb") as response:
                return json.loads(response.readline(8193))


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-sensors-") as temp:
        root = Path(temp)
        central = dict(os.environ, OVERWATCH_STATE=str(root / "central"))
        client = dict(os.environ, OVERWATCH_STATE=str(root / "agent"))
        cert = root / "certificate.pem"
        key = root / "private.pem"
        config = root / "openssl.cnf"
        config.write_text(CERTIFICATE_CONF)
        run(central, "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-days", "2", "-config", config, "-keyout", key, "-out", cert)
        key.chmod(0o600)
        context = ssl.create_default_context(cafile=str(cert))
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        credential = root / "sensor-token"
        token = secrets.token_hex(32)
        credential.write_text(token)
        credential.chmod(0o600)
        credential.chmod(0o644)
        run(central, APP, "sensor-enroll", "permissive", "Permission check", "north-lab", "network", credential, ok=False)
        credential.chmod(0o600)
        run(central, APP, "sensor-enroll", "lab-one", "Lab workbench", "north-lab", "network", credential)
        run(central, APP, "sensor-enroll", "native-node", "Native adapter", "north-lab", "network", credential)
        run(central, APP, "sensor-enroll", "overscope", "Scope check", "north-lab", "radio", credential, ok=False)
        run(central, APP, "sensor-enroll", "lab-one", "Duplicate", "north-lab", "network", credential, ok=False)
        run(central, APP, "sensor-listen", "0.0.0.0", "18725", cert, key, ok=False)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        agent_args = [APP, "sensor-agent", "native-node", "localhost", str(port), cert, fingerprint, credential, "network", "15", "once"]
        if os.environ.get("OVERWATCH_SENSOR_NATIVE") == "1":
            run(client, APP.parent / "scripts/build-native")
            result = json.loads(run(client, *agent_args, ok=False))
            assert result["status"] == "offline"
            outbox = Path(client["OVERWATCH_STATE"]) / "sensor-outbox.sqlite"
            with sqlite3.connect(outbox) as pending:
                assert pending.execute("SELECT seq FROM outbox").fetchall() == [(1,)]
                pending.execute("UPDATE identity SET next_sample=?", (int(time.time()) + 3600,))
        with subprocess.Popen([APP, "sensor-listen", "127.0.0.1", str(port), cert, key],
                              cwd=ROOT, env=central, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as receiver:
            try:
                for _ in range(40):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        assert receiver.poll() is None, receiver.communicate()
                        time.sleep(0.1)
                else:
                    raise AssertionError("Sensor receiver did not start")
                older = ssl.create_default_context(cafile=str(cert))
                older.maximum_version = ssl.TLSVersion.TLSv1_2
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=4) as link:
                        with older.wrap_socket(link, server_hostname="localhost"):
                            raise AssertionError("Listener accepted TLS 1.2")
                except ssl.SSLError:
                    pass
                stamp = int(time.time())
                row = {"module": "network", "subject": "lab-one", "metric": "interfaces_up",
                       "unit": "count", "ts": stamp, "value": 2, "quality": "good"}
                data = {"adapter": "test-fixture", "software": "test-1", "modules": ["network"],
                        "queue_depth": 1, "observations": [row]}
                frame = {"version": 1, "id": "lab-one", "token": token, "sequence": 1,
                         "sent_at": stamp, "payload": data}
                assert message(context, port, {**frame, "token": "0" * 64})["status"] == "denied"
                assert message(context, port, {**frame, "sent_at": stamp - 500})["status"] == "clock-skew"
                assert message(context, port, {**frame, "payload": {**data, "modules": ["wifi"]}})["status"] == "scope-denied"
                bad_row = {**row, "subject": "other-device"}
                bad = {**frame, "payload": {**data, "observations": [row, bad_row]}}
                assert message(context, port, bad)["status"] == "observation-denied"
                assert json.loads(run(central, APP, "sensor-readings", "network")) == []
                spoofed = {**row, "metric": "sensor_contact_age", "unit": "seconds", "value": 1000}
                assert message(context, port, {**frame, "payload": {**data, "observations": [spoofed]}})["status"] == "observation-denied"
                run(central, APP, "availability", "sensor", "lab-one", "60", "3")
                run(central, APP, "collect", "once")
                assert json.loads(run(central, APP, "alerts", "sensor")) == []
                receipt = message(context, port, frame, fragmented=True)
                assert receipt["status"] == "accepted" and receipt["stored"] == 1 and receipt["modules"] == ["network"]
                assert receipt["accepts_pending_after_head"] is True
                assert message(context, port, {**frame, "pending_after_head": 32})["status"] == "invalid"
                assert message(context, port, {**frame, "other": 0})["status"] == "invalid"
                assert message(context, port, {**frame, "pending_after_head": 7})["status"] == "duplicate"
                assert message(context, port, {**frame, "payload": {**data, "observations": []}})["status"] == "sequence-conflict"
                assert message(context, port, {**frame, "sequence": 3})["status"] == "sequence-conflict"
                sensor = next(row for row in json.loads(run(central, APP, "sensors")) if row["id"] == "lab-one")
                assert sensor["status"] == "online" and sensor["good_rows"] == 1 and sensor["queue_depth"] == 1 and "proof" not in sensor
                assert json.loads(run(central, APP, "observations", "network")) == []
                assert len(json.loads(run(central, APP, "sensor-readings", "network"))) == 1
                report = json.loads(run(central, APP, "brief", "sensor-health", "sensor", str(stamp-10), str(int(time.time())+1)))
                sensor_report = next(row for row in report["operational_records"] if row["id"] == "lab-one")
                assert sensor_report["status"] == "online" and sensor_report["queue_depth"] == 1 and "proof" not in sensor_report
                with sqlite3.connect(Path(central["OVERWATCH_STATE"]) / "overwatch.sqlite") as database:
                    database.execute("UPDATE sensors SET last_seen=? WHERE id='lab-one'", (stamp-120,))
                run(central, APP, "collect", "once")
                run(central, APP, "collect", "once")
                incident, = json.loads(run(central, APP, "alerts", "sensor"))
                assert incident["state"] == "open" and incident["priority"] == 3 and incident["count"] == 1
                replay = json.loads(run(central, APP, "finding-replay", str(incident["finding_id"])))
                assert replay["status"] == "reproduced" and replay["recomputed"]["kind"] == "sensor"
                portable_bundle = root / "sensor-evidence.json"
                portable_bundle.write_text(run(central, APP, "brief", "evidence", "sensor",
                                               str(stamp-10), str(int(time.time())+1), "bundle", "--observations"))
                checked = json.loads(run(dict(central, OVERWATCH_STATE=str(root / "offline")),
                                         APP, "brief-verify", portable_bundle))
                assert {"finding_id": incident["finding_id"], "method": "availability-v1", "status": "reproduced"} in checked["rule_replay"]["findings"]
                assert json.loads(run(central, APP, "alerts", "local")) == []
                while int(time.time()) <= sensor["last_seen"]:
                    time.sleep(0.05)
                heartbeat = {**frame, "sequence": 2, "sent_at": int(time.time()),
                             "payload": {**data, "observations": []}}
                rotated = root / "rotated-token"
                rotated_token = secrets.token_hex(32)
                rotated.write_text(rotated_token)
                rotated.chmod(0o600)
                run(central, APP, "sensor-rotate", "lab-one", rotated)
                assert message(context, port, heartbeat)["status"] == "denied"
                heartbeat["token"] = rotated_token
                heartbeat["pending_after_head"] = 0
                assert message(context, port, heartbeat)["status"] == "accepted"
                contact = next(row for row in json.loads(run(central, APP, "sensors")) if row["id"] == "lab-one")
                assert contact["queue_depth"] == 0
                recovered, = json.loads(run(central, APP, "alerts", "sensor"))
                assert recovered["id"] == incident["id"] and recovered["state"] == "resolved"
                assert message(context, port, {**frame, "token": rotated_token})["status"] == "sequence-conflict"
                run(central, APP, "module-observations", "network", "sensor_contact_age")
                sensors = json.loads(run(central, APP, "sensors"))
                last_seen = next(item["last_seen"] for item in sensors if item["id"] == "lab-one")
                while int(time.time()) <= last_seen:
                    time.sleep(0.05)
                filtered_row = {**row, "ts": int(time.time())}
                filtered_batch = {**heartbeat, "sequence": 3, "sent_at": filtered_row["ts"],
                                  "payload": {**data, "observations": [filtered_row]}}
                receipt = message(context, port, filtered_batch)
                assert receipt["status"] == "accepted" and receipt["filtered"] == 1 and receipt["stored"] == 0, receipt
                assert message(context, port, filtered_batch)["status"] == "duplicate"
                retained = json.loads(run(central, APP, "sensor-readings", "network"))
                assert sum(sample["metric"] == "interfaces_up" for sample in retained) == 1
                run(central, APP, "module-observations", "network", "all")
                run(central, APP, "sensor-revoke", "lab-one")
                assert json.loads(run(central, APP, "availability")) == []
                run(central, APP, "sensor-rotate", "lab-one", credential, ok=False)
                assert message(context, port, heartbeat)["status"] == "denied"
                events = json.loads(run(central, APP, "timeline", "sensor"))
                assert {event["detail"] for event in events if event["subject"] == "lab-one"} >= {
                    "sensor-enrolled", "sensor-credential-rotated", "sensor-revoked",
                }
                run(central, APP, "sensor-enroll", "later-node", "Later sensor", "north-lab", "network", credential)
                report_since = min(event["ts"] for event in events if event["detail"] == "sensor-enrolled")
                current = json.loads(run(central, APP, "brief", "sensor-health", "sensor",
                                         str(report_since), str(int(time.time())+1)))
                assert {row["detail"] for row in current["events"] if row["subject"] == "lab-one"} >= {
                    "sensor-enrolled", "sensor-credential-rotated", "sensor-revoked", "contact-overdue", "contact-restored",
                }
                contacts = {row["digest"] for row in current["events"] if row["kind"] == "observation"}
                assert contacts == {row["digest"] for row in retained if row["metric"] == "sensor_contact_age"}
                current_status = {row["id"]: row["status"] for row in current["operational_records"]}
                assert current_status["lab-one"] == "revoked" and current_status["later-node"] == "enrolled"
                historical = json.loads(run(central, APP, "brief", "sensor-health", "sensor",
                                            str(report_since), str(sensor["last_seen"]+1)))
                past_sensor = next(row for row in historical["operational_records"] if row["id"] == "lab-one")
                assert past_sensor["status"] == "unknown" and past_sensor["revoked_at"] is None
                assert all(past_sensor[field] is None for field in ("last_seen", "last_sequence", "queue_depth", "good_rows"))
                assert not any(row["id"] == "later-node" for row in historical["operational_records"])
                assert all(row["ts"] <= sensor["last_seen"] and row["detail"] != "sensor-revoked" for row in historical["events"])
                if os.environ.get("OVERWATCH_SENSOR_NATIVE") == "1":
                    wrong_pin = agent_args.copy()
                    wrong_pin[6] = "0" * 64
                    received = run(dict(client, OVERWATCH_STATE=str(root / "wrong-pin")), *wrong_pin, ok=False)
                    pin_result = json.loads(received)
                    assert pin_result["status"] == "untrusted-receiver", received
                    result = json.loads(run(client, *agent_args))
                    assert result["status"] == "delivered"
                    with sqlite3.connect(outbox) as pending:
                        assert pending.execute("SELECT seq FROM outbox").fetchall() == []
                    retained = json.loads(run(central, APP, "sensor-readings", "network"))
                    native = next(row for row in retained if row["sensor"] == "native-node")
                    evidence = json.loads(run(central, APP, "evidence", native["digest"]))
                    assert evidence["verified"] and evidence["record"]["version"] == 2
                    provenance = evidence["record"]["provenance"]
                    assert (provenance["adapter_id"], provenance["collection_method"], provenance["authorized_scope"],
                            provenance["privacy_classification"]) == ("sensor-receiver", "pinned-sensor-intake",
                                                                       "enrolled-sensor", "private-infrastructure")
                    assert json.loads(run(central, APP, "verify"))["verified"] == len(retained)
            finally:
                receiver.terminate()
                receiver.wait(timeout=5)
                assert token.encode() not in receiver.stdout.read() + receiver.stderr.read()
    print("Overwatch sensor integration checks passed")


if __name__ == "__main__":
    main()
