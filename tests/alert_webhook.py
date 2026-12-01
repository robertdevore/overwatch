"""Qualify opt-in local alert metadata delivery and bounded retry."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from threading import Thread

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


def main():
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, body))
            if len(received) == 1:
                self.send_response(307)
                self.send_header("Location", "/unexpected-redirect")
            else:
                self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with tempfile.TemporaryDirectory(prefix="overwatch-alert-webhook-") as directory:
                verify(Path(directory), server.server_port, received)
        finally:
            server.shutdown()
            worker.join()
    print("Local alert webhook verified scoped metadata, ignored redirects, retried, and cancelled pending delivery")


if __name__ == "__main__":
    main()
