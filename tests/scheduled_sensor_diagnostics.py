"""Exercise sensor diagnostics receipts and the workflow migration on each launcher."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time


def verify(launcher, state):
    command = ["pwsh", "-NoProfile", "-File", str(launcher)] if launcher.suffix == ".ps1" else [str(launcher)]
    env = dict(os.environ, OVERWATCH_STATE=str(state))
    private = "sensor-private-fixture-marker"

    def call(*args, ok=True):
        result = subprocess.run([*command, *args], env=env, capture_output=True, text=True, timeout=30)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        assert private not in result.stdout + result.stderr
        return json.loads(result.stdout)

    assert call("init")["schema"] == 40
    call("schedule", "existing", "retain", "60")
    assert call("jobs-tick") == {"id": 1, "name": "existing", "status": "completed"}
    prior = call("job-result", "1")
    database = state / "overwatch.sqlite"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE sqlite_sequence SET seq=31 WHERE name='job_runs'")
        db.execute("PRAGMA writable_schema=ON")
        for kind in ("sensor-diagnostics", "baseline-evaluation", "router", "asset-availability", "notification-digest", "inventory-scan"):
            term = f",'{kind}'"
            assert db.execute("UPDATE sqlite_schema SET sql=replace(sql, ?, '') WHERE name='jobs' AND instr(sql, ?) > 0",
                              (term, term)).rowcount == 1
        db.execute("PRAGMA writable_schema=OFF")
        db.execute("PRAGMA user_version=35")

    assert call("init")["schema"] == 40
    assert call("job-result", "1") == prior
    call("schedule", "invalid-interval", "sensor-diagnostics", "4", ok=False)
    call("schedule", "fleet-health", "sensor-diagnostics", "5")
    job = next(row for row in call("jobs") if row["name"] == "fleet-health")
    assert (job["kind"], job["source"], job["every_min"], job["permission"]) == (
        "sensor-diagnostics", "local", 5, "private-state-read-write")
    assert call("jobs-tick") == {"id": 32, "name": "fleet-health", "status": "completed"}
    empty = call("job-result", "32")
    assert empty["sensors"] == [] and all(count == 0 for count in empty["counts"].values())
    call("job-enable", "fleet-health", "off")
    assert call("jobs-tick") == {"status": "idle"}

    stamp = int(time.time())
    with closing(sqlite3.connect(database)) as db, db:
        db.create_function("unixepoch", 0, lambda: stamp)
        for name, last_seen, revoked, queue in (
            ("new", None, None, None), ("recent", stamp, None, 3),
            ("stale", stamp - 360, None, 0), ("withdrawn", stamp, stamp, 2),
        ):
            db.execute("INSERT INTO sensors(id,label,scope,modules,proof,adapter,software,enrolled_at,last_seen,revoked_at,"
                       "clock_offset,queue_depth,good_rows,limited_rows) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (name, private, private, '[\"network\"]', private, private, private, stamp, last_seen, revoked,
                        -2 if last_seen else None, queue, 8 if last_seen else 0, 2 if last_seen else 0))
        original = db.execute("SELECT * FROM sensors ORDER BY id").fetchall()
    call("job-enable", "fleet-health", "on")
    assert call("jobs-tick") == {"id": 33, "name": "fleet-health", "status": "completed"}
    snapshot = call("job-result", "33")
    assert snapshot["schema"] == "overwatch.sensor-diagnostics/v1" and snapshot["generated_at"] >= stamp
    assert snapshot["counts"] == {"enrolled": 1, "online": 1, "offline": 1, "revoked": 1}
    rows = {row["id"]: row for row in snapshot["sensors"]}
    assert {name: row["status"] for name, row in rows.items()} == {
        "new": "enrolled", "recent": "online", "stale": "offline", "withdrawn": "revoked"}
    assert rows["recent"] == {"id": "recent", "status": "online", "last_seen": stamp,
                              "clock_offset_seconds": -2, "reported_queue_depth": 3, "good_rows": 8, "limited_rows": 2}
    assert rows["new"]["last_seen"] is None and rows["new"]["reported_queue_depth"] is None
    assert call("job-result", "32") == empty
    assert [run["id"] for run in call("job-runs", "fleet-health")] == [33, 32]
    call("job-result", "33", "csv", ok=False)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT * FROM sensors ORDER BY id").fetchall() == original
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


if __name__ == "__main__":
    app = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "overwatch"
    with tempfile.TemporaryDirectory(prefix="overwatch-sensor-diagnostics-") as temp:
        verify(app, Path(temp) / "state")
    print("Scheduled sensor diagnostics and schema 35 history migration passed")
