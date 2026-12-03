"""Qualify the explicitly configured OPNsense reader without a live router."""
import base64
import hashlib
import http.server
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sqlite3
import tempfile
import threading
import time
import urllib.error

from check import APP, expect, run
from sensors import CERTIFICATE_CONF


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-router-") as temp:
        root = Path(temp)
        env = dict(os.environ, OVERWATCH_STATE=str(root / "private"))
        cert, key, config = (root / leaf for leaf in ("ca.pem", "key.pem", "openssl.cnf"))
        config.write_text(CERTIFICATE_CONF)
        run(env, "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
            "-config", config, "-keyout", key, "-out", cert)
        credentials = root / "credentials.json"
        credentials.write_text(json.dumps({"key":"fixture-key","secret":"fixture-secret"}))
        credentials.chmod(0o600)
        calls = []
        mode = ["normal"]
        request_in_flight = threading.Event()
        allow_reply = threading.Event()
        token = "Basic " + base64.b64encode(b"fixture-key:fixture-secret").decode()

        class Router(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append(self.path)
                if self.headers.get("Authorization") != token:
                    self.send_error(401)
                    return
                held_path = {"hold": "/api/routes/gateway/status", "hold-arp": "/api/diagnostics/interface/get_arp"}
                if self.path == held_path.get(mode[0]):
                    request_in_flight.set()
                    if not allow_reply.wait(timeout=5) or mode[0] == "hold":
                        self.send_error(503)
                        return
                if mode[0] == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/unexpected")
                    self.end_headers()
                    return
                if self.path == "/api/routes/gateway/status":
                    data = {"status":"ok","items":[
                        {"name":"WAN","status":"down" if mode[0] == "down" else ("unknown" if mode[0] == "unknown" else "none"),"delay":"12.5 ms","loss":"0.2 %","address":"203.0.113.10"},
                        {"name":"WAN_SECONDARY","status":"none","delay":"~","loss":"~"},
                    ]}
                elif self.path == "/api/diagnostics/interface/get_arp":
                    data = [
                        {"ip":"192.168.43.2","intf":"igb1","mac":"01:23:45:67:89:ab","expired":False,"hostname":"discard-identifying-name"},
                        {"ip":"192.168.44.2","intf":"igb1","mac":"01:23:45:67:89:ac","expired":False},
                        {"ip":"192.168.43.3","intf":"igb1","mac":"01:23:45:67:89:ad","expired":True},
                    ]
                else:
                    self.send_error(404)
                    return
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with http.server.HTTPServer(("127.0.0.1",0),Router) as server:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                port = str(server.server_port)
                run(env, APP, "router-add", "public", "opnsense", "203.0.113.1", port, "192.168.43.0/24", ok=False)
                run(env, APP, "router-add", "floor", "opnsense", "127.0.0.1", port, "192.168.43.0/24")
                assert json.loads(run(env, APP, "router-history", "floor")) == []
                run(env, APP, "router-neighbor-policy", "floor", "scoped-neighbors")
                result = json.loads(run(env, APP, "router-poll", "floor", cert, credentials))
                assert calls == ["/api/routes/gateway/status", "/api/diagnostics/interface/get_arp"]
                assert result["neighbors"] == [{"address":"192.168.43.2","interface":"igb1","evidence":"router-cache"}]
                assert result["gateways"][0]["latency_ms"] == 12.5
                assert result["gateways"][1]["state"] == "unmonitored" and result["gateways"][1]["loss_percent"] is None
                snapshot = json.loads(run(env, APP, "router-history", "floor"))[0]
                assert snapshot["verified"] and snapshot["snapshot"] == result
                graph = json.loads(run(env, APP, "topology", "router", "floor", str(snapshot["id"])))
                assert graph["snapshot_at"] == snapshot["ts"] and graph["sha256"] == snapshot["sha256"]
                assert [node["id"] for node in graph["nodes"] if node["kind"] == "scoped-neighbor"] == ["neighbor:192.168.43.2"]
                assert [edge for edge in graph["edges"] if edge["certainty"] == "inferred"][0]["from"] == "interface:igb1"
                assert json.loads(run(env, APP, "verify")) == {"verified":2}
                assert json.loads(run(env, APP, "observations", "network")) == []
                end = int(time.time()) + 1
                report = json.loads(run(env, APP, "brief", "monthly-network", "router", str(end-20), str(end)))
                assert {item["metric"] for item in report["measurements"]} == {"gateway_latency","gateway_loss"}
                requests_before = list(calls)
                run(env, APP, "schedule", "monthly-router", "report", "monthly-network", "router", "43200")
                time.sleep(max(0, snapshot["ts"] + 1 - time.time()))
                completed = json.loads(run(env, APP, "jobs-tick"))
                assert completed["name"] == "monthly-router" and completed["status"] == "completed"
                run_id = str(completed["id"])
                saved = json.loads(run(env, APP, "job-result", run_id))
                assert saved["source"] == "router" and saved["kind"] == "monthly-network"
                assert saved["measurements"] == report["measurements"]
                bundle = root / "scheduled-router-report.json"
                bundle.write_text(run(env, APP, "job-result", run_id, "bundle"))
                assert json.loads(run(env, APP, "brief-verify", bundle))["verified"]
                assert calls == requests_before, "scheduled reporting uses retained router data"
                run(env, APP, "router-poll", "floor", cert, credentials, ok=False)
                assert len(calls) == 2
                run(env, APP, "router-enable", "floor", "off")
                run(env, APP, "router-poll", "floor", cert, credentials, ok=False)
                assert len(calls) == 2
                run(env, APP, "router-add", "privacy", "opnsense", "127.0.0.1", port, "192.168.43.0/24")
                gateway_only = json.loads(run(env, APP, "router-poll", "privacy", cert, credentials))
                assert gateway_only["neighbor_policy"] == "gateway-only" and gateway_only["neighbors"] == [] and len(gateway_only["gateways"]) == 2
                assert calls[2:] == ["/api/routes/gateway/status"]
                privacy = json.loads(run(env, APP, "topology", "router", "privacy"))
                assert privacy["neighbor_policy"] == "gateway-only" and {node["kind"] for node in privacy["nodes"]} == {"managed-router", "gateway"}
                run(env, APP, "router-neighbor-policy", "privacy", "scoped-neighbors")
                run(env, APP, "router-poll", "privacy", cert, credentials, ok=False)
                assert len(calls) == 3, "policy updates preserve the poll rate limit"
                events = json.loads(run(env, APP, "timeline", "router"))
                assert any(event["subject"] == "floor" and event["detail"] == "router-enabled:0" for event in events)
                assert "fixture-secret" not in json.dumps(json.loads(run(env, APP, "routers")))
                run(env, APP, "router-add", "redirect", "opnsense", "127.0.0.1", port, "192.168.43.0/24")
                mode[0] = "redirect"
                run(env, APP, "router-poll", "redirect", cert, credentials, ok=False)
                assert calls[-1] == "/api/routes/gateway/status" and "/unexpected" not in calls
                assert json.loads(run(env, APP, "router-history", "redirect")) == []
                run(env, APP, "router-add", "invalid-ca", "opnsense", "127.0.0.1", port, "192.168.43.0/24")
                not_a_cert = root / "invalid.pem"
                not_a_cert.write_text("fixture is not a trust anchor")
                requests_before = len(calls)
                run(env, APP, "router-poll", "invalid-ca", not_a_cert, credentials, ok=False)
                assert len(calls) == requests_before

                def interrupt_poll(router, held_mode, action):
                    ready = root / f"{router}.ready"
                    release = root / f"{router}.release"
                    command = ["kujo", "run", "--isolated-imports", "tests/fixtures/router_control.kujo",
                               "--", action, router, ready, release]
                    control_env = dict(env, KUJO_MODULE_PATH=str(APP.parent))
                    with subprocess.Popen(command, cwd=APP.parent, env=control_env, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True) as control:
                        try:
                            deadline = time.monotonic() + 20
                            while not ready.exists() and control.poll() is None and time.monotonic() < deadline:
                                time.sleep(0.025)
                            if not ready.exists():
                                if control.poll() is None:
                                    control.kill()
                                out, err = control.communicate()
                                raise AssertionError(f"{action} controller did not become ready", out, err)

                            mode[0] = held_mode
                            request_in_flight.clear()
                            allow_reply.clear()
                            with subprocess.Popen([APP, "router-poll", router, cert, credentials], env=env,
                                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
                                try:
                                    assert request_in_flight.wait(timeout=20), f"{router} poll did not reach the TLS fixture"
                                    release.touch()
                                    out, err = control.communicate(timeout=4)
                                    assert control.returncode == 0, (out, err)
                                finally:
                                    allow_reply.set()
                                    try:
                                        stdout, stderr = process.communicate(timeout=12)
                                    except subprocess.TimeoutExpired:
                                        process.kill()
                                        process.communicate()
                                        raise
                                assert process.returncode != 0 and "router-poll-interrupted" in stdout, (stdout, stderr)
                        finally:
                            if control.poll() is None:
                                control.kill()
                                control.communicate()

                run(env, APP, "router-add", "interrupt", "opnsense", "127.0.0.1", port, "192.168.43.0/24")
                interrupt_poll("interrupt", "hold", "disable")
                assert len(calls) == requests_before + 1
                assert json.loads(run(env, APP, "router-history", "interrupt")) == []

                run(env, APP, "router-add", "pause", "opnsense", "127.0.0.1", port, "192.168.43.0/24")
                run(env, APP, "router-neighbor-policy", "pause", "scoped-neighbors")
                interrupt_poll("pause", "hold-arp", "policy")
                assert json.loads(run(env, APP, "router-history", "pause")) == []
                with sqlite3.connect(root / "private/overwatch.sqlite") as database:
                    assert database.execute("SELECT COUNT(*) FROM observations WHERE source='router' AND sensor='pause'").fetchone() == (0,)
                run(env, APP, "router-add", "monitored", "opnsense", "127.0.0.1", port, "192.168.43.0/24")
                run(env, APP, "availability", "gateway", "monitored", "WAN", "2", "4")
                run(env, APP, "availability", "gateway", "monitored", "WAN_SECONDARY", "1", "3")
                database_path = root / "private/overwatch.sqlite"

                def poll_gateway(state):
                    mode[0] = state
                    with sqlite3.connect(database_path) as database:
                        last = database.execute("SELECT last_success FROM router_profiles WHERE id='monitored'").fetchone()[0]
                        database.execute("UPDATE router_profiles SET last_attempt=NULL WHERE id='monitored'")
                    while last is not None and int(time.time()) <= last:
                        time.sleep(0.05)
                    return json.loads(run(env, APP, "router-poll", "monitored", cert, credentials))

                matrix_start = int(time.time()) - 1
                poll_gateway("down")
                poll_gateway("unknown")
                poll_gateway("down")
                assert json.loads(run(env, APP, "alerts", "router")) == []
                poll_gateway("down")
                incident, = json.loads(run(env, APP, "alerts", "router"))
                assert incident["priority"] == 4 and incident["state"] == "open" and incident["subject"] == "WAN"
                replay = json.loads(run(env, APP, "finding-replay", str(incident["finding_id"])))
                assert replay["status"] == "reproduced" and len(replay["evidence_digests"]) == 2
                portable_bundle = root / "gateway-evidence.json"
                portable_bundle.write_text(run(env, APP, "brief", "evidence", "router",
                                               str(matrix_start), str(int(time.time())+1), "bundle", "--observations"))
                checked = json.loads(run(dict(env, OVERWATCH_STATE=str(root / "offline")), APP,
                                         "brief-verify", portable_bundle))
                assert {"finding_id": incident["finding_id"], "method": "availability-v1", "status": "reproduced"} in checked["rule_replay"]["findings"]
                poll_gateway("normal")
                alerts = json.loads(run(env, APP, "alerts", "router"))
                assert next(row for row in alerts if row["id"] == incident["id"])["state"] == "resolved"
                latest, before, *_ = json.loads(run(env, APP, "router-history", "monitored"))
                infrastructure = json.loads(run(env, APP, "brief", "infrastructure", "router",
                                                str(matrix_start-120), str(latest["ts"]+1)))
                recovery = infrastructure["operational_records"][0]
                assert recovery["status"] == "changed" and recovery["router"] == "monitored"
                assert recovery["before_digest"] == before["sha256"] and recovery["after_digest"] == latest["sha256"]
                assert recovery["gateways"] == [{"gateway": "WAN", "before": "down", "after": "online"}]
                assert any(row["detail"] == "router-registered" for row in infrastructure["events"])
                assert "203.0.113.10" not in json.dumps(infrastructure) and "192.168.43.2" not in json.dumps(infrastructure)
                earlier = json.loads(run(env, APP, "brief", "infrastructure", "router",
                                         str(matrix_start), str(latest["ts"])))
                assert all(row["after_digest"] != latest["sha256"] for row in earlier["operational_records"])

                run(env, APP, "auth-init")
                dashboard_key = (root / "private/dashboard-key").read_text().strip()
                with socket.socket() as reservation:
                    reservation.bind(("127.0.0.1", 0))
                    dashboard_port = reservation.getsockname()[1]
                base = f"http://127.0.0.1:{dashboard_port}"
                dashboard_env = dict(env, OVERWATCH_PORT=str(dashboard_port))
                with subprocess.Popen([APP, "dashboard"], env=dashboard_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as dashboard:
                    try:
                        path = f"/api/v1/availability-history?source=router&sensor=monitored&subject=WAN&since={matrix_start}"
                        for _ in range(60):
                            try:
                                matrix = expect(base, path, 200, dashboard_key)
                                break
                            except urllib.error.URLError:
                                time.sleep(.05)
                        else:
                            raise AssertionError("availability history dashboard did not start")
                        gateway, = matrix["rows"]
                        assert gateway["subject"] == "WAN"
                        assert {cell["state"] for cell in gateway["cells"]} == {"down", "online"}
                        assert sum(cell["samples"] for cell in gateway["cells"]) == 4
                        assert "203.0.113.10" not in json.dumps(matrix)
                    finally:
                        dashboard.terminate()
                        dashboard.wait(timeout=6)

                run(env, APP, "module-observations", "network", "gateway_health")
                retained_snapshot = poll_gateway("normal")
                assert retained_snapshot["gateways"]
                latest_stamp = retained_snapshot["ts"]
                with sqlite3.connect(database_path) as database:
                    recorded = database.execute("SELECT DISTINCT metric FROM observations WHERE source='router' AND sensor='monitored' AND ts=?", (latest_stamp,)).fetchall()
                assert recorded == [("gateway_health",)]
                run(env, APP, "module-observations", "network", "all")

                wrong_scope = dict(result, neighbors=[{"address":"192.168.44.2", "interface":"igb1"}])
                payload = json.dumps(wrong_scope)
                with sqlite3.connect(root / "private/overwatch.sqlite") as database:
                    database.execute("UPDATE router_snapshots SET payload=?,digest=?", (payload, hashlib.sha256(payload.encode()).hexdigest()))
                assert "snapshot-integrity" in run(env, APP, "topology", "router", "floor", ok=False)
                with sqlite3.connect(root / "private/overwatch.sqlite") as database:
                    database.execute("UPDATE router_snapshots SET payload='{}'")
                assert not json.loads(run(env, APP, "router-history", "floor"))[0]["verified"]
                damaged = json.loads(run(env, APP, "brief", "infrastructure", "router",
                                         str(matrix_start), str(int(time.time())+1)))
                assert damaged["operational_records"] and all(
                    row["status"] == "snapshot-unavailable" and "gateways" not in row for row in damaged["operational_records"])
                assert "snapshot-integrity" in run(env, APP, "topology", "router", "floor", ok=False)
                run(env, APP, "verify", ok=False)
            finally:
                server.shutdown()
                worker.join(timeout=4)
    print("Overwatch scoped read-only router checks passed")


if __name__ == "__main__":
    main()
