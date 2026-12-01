"""Qualify opt-in local alert metadata, scheduled digests and bounded retry."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from threading import Thread
import time

from check import APP, ROOT, run
from recovery import wait_until


def verify(root, port, received):
    state = root / "private state"
    env = dict(os.environ, OVERWATCH_STATE=str(state))
    database = state / "overwatch.sqlite"

    def cli(*args, ok=True):
        return json.loads(run(env, APP, *args, ok=ok))

    def delivery(event_id):
        return next((row for row in cli("alert-deliveries") if row["id"] == event_id), {})

    assert cli("alert-webhook") == {"enabled": False}
    cli("demo")
    assert cli("alert-deliveries") == []
    for bad_path in ("https://example.invalid", "/submit?token=no", "/../outside", "/bad\nheader"):
        assert cli("alert-webhook", "enable", str(port), bad_path, "synthetic", "0", ok=False) == {"error": "invalid"}
    cli("alert-webhook", "enable", str(port), "/alerts", "synthetic", "0")
    assert cli("alert-webhook") == {"enabled": True, "port": port, "path": "/alerts", "source": "synthetic", "min_rank": 0}
    assert cli("alert-deliveries") == []
    alert = cli("alerts", "synthetic")[0]
    cli("alert", str(alert["id"]), "resolved")
    queued, = cli("alert-deliveries")
    assert queued["event"] == "resolved" and queued["status"] == "pending"
    event_id = queued["id"]
    with sqlite3.connect(database) as db:
        db.executemany("INSERT INTO alert_history(source,module,event,priority,alert_id) VALUES(?,?,?,?,?)", [
            ("local", "network", "opened", 4, 101),
            ("synthetic", "network", "suppressed", 4, 101),
            ("synthetic", "network", "grouped", 4, 101),
        ])
    assert cli("alert-deliveries") == [queued]

    with ExitStack() as stack:
        collectors = [
            stack.enter_context(subprocess.Popen([APP, "collect"], cwd=ROOT, env=env,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            for _ in range(2)
        ]
        try:
            wait_until(lambda: len(received) == 1)
            assert all(process.poll() is None for process in collectors)
            wait_until(lambda: delivery(event_id).get("attempts") == 1)
            path, payload = received[0]
            assert path == "/alerts" and payload == {
                "schema": "overwatch.alert-webhook/v1", "event_id": event_id, "alert_id": alert["id"],
                **{key: queued[key] for key in ("recorded_at", "source", "module", "event", "priority")},
            }
            assert delivery(event_id)["status"] == "pending"
            # Keep the fixture fast by moving the scheduled retry into the past.
            with sqlite3.connect(database) as db:
                db.execute("UPDATE alert_deliveries SET due=0 WHERE id=?", (event_id,))
            wait_until(lambda: delivery(event_id).get("status") == "delivered")
            assert delivery(event_id)["attempts"] == 2
            assert received == [("/alerts", payload), ("/alerts", payload)]
            cli("alert-webhook", "enable", str(port), "/alerts", "synthetic", "4")
        finally:
            for process in collectors:
                if process.poll() is None:
                    process.terminate()
            for process in collectors:
                process.wait(timeout=10)

    with sqlite3.connect(database) as db:
        db.executemany("INSERT INTO alert_history(source,module,event,priority,alert_id) VALUES(?,?,?,?,?)", [
            ("synthetic", "network", "opened", 3, 102),
            ("synthetic", "network", "escalated", 4, 102),
        ])
    rows = cli("alert-deliveries")
    assert len(rows) == 2 and rows[0]["event"] == "escalated" and rows[0]["status"] == "pending"
    cli("alert-webhook", "disable")
    assert cli("alert-webhook") == {"enabled": False}
    assert cli("alert-deliveries")[0]["status"] == "cancelled"


def verify_digest(root, port, received):
    state = root / "digest state"
    env = dict(os.environ, OVERWATCH_STATE=str(state))
    database = state / "overwatch.sqlite"

    def cli(*args, ok=True):
        result = run(env, APP, *args, ok=ok)
        assert all(text not in result for text in ("notification_generation", "notification_floor", "private-test-reason"))
        return json.loads(result)

    def add(*events):
        with sqlite3.connect(database) as db:
            stamp = int(time.time()) - 2
            db.executemany("INSERT INTO alert_history(recorded_at,source,module,event,priority,alert_id,reason) "
                           "VALUES(?, ?,'network',?,?,?,'private-test-reason')", [(stamp, *event) for event in events])

    def metadata():
        digest, = cli("jobs")
        assert digest["kind"] == "notification-digest" and digest["permission"] == "authorized-loopback-webhook"
        return digest

    schedule = ("schedule", "fixture-notifications", "notification-digest", "synthetic", "5")
    assert cli(*schedule, ok=False) == {"error": "notification-not-authorized"}
    cli("alert-webhook", "enable", str(port), "/digest", "synthetic", "2")
    assert cli("schedule", "wrong-source", "notification-digest", "local", "5", ok=False) == {
        "error": "notification-not-authorized"}
    add(("synthetic", "opened", 4, 200))
    cli(*schedule)
    cli("schedule", "duplicate-digest", "notification-digest", "synthetic", "5", ok=False)
    assert metadata()["enabled"] == 1
    add(("synthetic", "opened", 2, 201), ("synthetic", "escalated", 3, 201), ("synthetic", "resolved", 4, 201),
        ("synthetic", "opened", 1, 202), ("local", "opened", 4, 203), ("synthetic", "grouped", 4, 201),
        ("synthetic", "opened", 4, None))

    first_index = len(received)
    with ThreadPoolExecutor(2) as pool:
        reports = list(pool.map(lambda _: cli("jobs-tick"), range(2)))
    assert sorted(report["status"] for report in reports) == ["completed", "idle"]
    first_run = next(report["id"] for report in reports if report["status"] == "completed")
    first = cli("job-result", str(first_run))
    assert first["schema"] == "overwatch.notification-digest/v1" and first["delivery"] == "sent"
    assert first["counts"] == {"opened": 1, "escalated": 1, "resolved": 1}
    assert received[first_index:] == [("/digest", {"schema": "overwatch.alert-digest/v1", "run_id": first_run,
                                                    **{key: first[key] for key in ("source", "since", "until_exclusive", "counts")}})]
    cli("job-result", str(first_run), "csv", ok=False)
    cli("alert-webhook", "enable", str(port), "/digest", "synthetic", "2")
    assert metadata()["enabled"] == 1

    cli("alert-webhook", "enable", str(port), "/digest-new", "synthetic", "2")
    assert metadata()["enabled"] == 0
    add(("synthetic", "opened", 4, 204))
    assert cli("jobs-tick") == {"status": "idle"}
    cli("job-enable", "fixture-notifications", "on")
    empty = cli("jobs-tick")
    assert cli("job-result", str(empty["id"]))["delivery"] == "empty" and len(received) == first_index + 1

    cli("alert-webhook", "enable", str(port), "/digest-failure", "synthetic", "2")
    assert metadata()["enabled"] == 0
    cli("job-enable", "fixture-notifications", "on")
    add(("synthetic", "resolved", 4, 205))
    failed = cli("jobs-tick", ok=False)
    assert failed["status"] == "failed" and len(received) == first_index + 2
    assert received[-1][0] == "/digest-failure" and received[-1][1]["counts"]["resolved"] == 1
    assert cli("job-runs", "fixture-notifications")[0]["summary"] == "notification-delivery-failed"
    assert cli("jobs-tick") == {"status": "idle"}
    cli("alert-webhook", "disable")
    assert metadata()["enabled"] == 0
    assert cli("job-enable", "fixture-notifications", "on", ok=False) == {"error": "notification-not-authorized"}
    assert cli("job-result", str(first_run)) == first


def main():
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, body))
            if self.path == "/alerts" and len(received) == 1:
                self.send_response(307)
                self.send_header("Location", "/unexpected-redirect")
            elif self.path == "/digest-failure":
                self.send_response(503)
            else:
                self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with tempfile.TemporaryDirectory(prefix="overwatch-alert-webhook-") as directory:
                verify(Path(directory), server.server_port, received)
                verify_digest(Path(directory), server.server_port, received)
        finally:
            server.shutdown()
            worker.join()
    print("Local alert webhook verified scoped event delivery, retry and separately authorized notification digests")


if __name__ == "__main__":
    main()
