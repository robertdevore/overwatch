"""Qualify the retention preset and preservation of existing workflow history."""
import json
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time


def verify(launcher, state):
    command = ["pwsh", "-NoProfile", "-File", str(launcher)] if launcher.suffix == ".ps1" else [str(launcher)]
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_RETENTION_DAYS="30",
               OVERWATCH_HOURLY_DAYS="90", OVERWATCH_DAILY_DAYS="365", OVERWATCH_RAW_MAX_ROWS="100000")

    def call(*args, ok=True, **settings):
        result = subprocess.run([*command, *args], env=dict(env, **settings), capture_output=True, text=True, timeout=30)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        return json.loads(result.stdout)

    assert call("init")["schema"] == 41
    call("demo")
    call("schedule", "previous", "verify", "60")
    assert call("jobs-tick") == {"id": 1, "name": "previous", "status": "completed"}
    previous_runs = call("job-runs", "previous")
    previous_result = call("job-result", "1")
    path = state / "overwatch.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        count, expired_seq = db.execute("SELECT count(*), min(seq) FROM observations").fetchone()
        assert count > 1
        db.execute("UPDATE observations SET ingested=? WHERE seq=?", (int(time.time()) - 31 * 86400, expired_seq))
        db.execute("UPDATE sqlite_sequence SET seq=72 WHERE name='job_runs'")
        # Restore the v34 job-kind constraint and the maintenance singleton index.
        db.execute("PRAGMA writable_schema=ON")
        for name, kind in (("jobs", "retain"), ("job_singleton_maintenance", "retain"),
                           ("jobs", "sensor-diagnostics"), ("jobs", "baseline-evaluation"), ("jobs", "router"),
                           ("jobs", "asset-availability"), ("jobs", "notification-digest"), ("jobs", "inventory-scan")):
            term = f",'{kind}'"
            changed = db.execute("UPDATE sqlite_schema SET sql=replace(sql, ?, '') WHERE name=? AND instr(sql, ?) > 0",
                                 (term, name, term))
            assert changed.rowcount == 1
        db.execute("PRAGMA writable_schema=OFF")
        db.execute("PRAGMA user_version=34")
        old_events = db.execute("SELECT count(*) FROM event_log WHERE kind='workflow'").fetchone()[0]

    assert call("init")["schema"] == 41
    assert call("job-runs", "previous") == previous_runs
    assert call("job-result", "1") == previous_result
    call("schedule", "too-fast", "retain", "59", ok=False)
    call("schedule", "expiry", "retain", "60")
    call("schedule", "second", "retain", "60", ok=False)
    schedule = next(job for job in call("jobs") if job["name"] == "expiry")
    assert (schedule["kind"], schedule["source"], schedule["enabled"], schedule["every_min"]) == ("retain", "local", 1, 60)
    assert call("jobs-tick") == {"id": 73, "name": "expiry", "status": "completed"}
    receipt = call("job-result", "73")
    assert receipt.pop("generated_at") > 0
    assert receipt == {"schema": "overwatch.retention/v1", "retention_days": 30, "raw_sequence_limit": 100000,
                       "hourly_archive_days": 90, "daily_archive_days": 365, "expired_observations": 1}
    call("job-result", "73", "csv", ok=False)
    call("job-enable", "expiry", "off")
    assert call("jobs-tick") == {"status": "idle"}
    call("job-enable", "expiry", "on")
    assert call("jobs-tick", ok=False, OVERWATCH_HOURLY_DAYS="invalid") == {"id": 74, "name": "expiry", "status": "failed"}
    assert call("job-result", "74", ok=False)["error"] == "missing"
    assert call("job-result", "73")["expired_observations"] == 1
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT count(*) FROM observations").fetchone() == (count - 1,)
        assert db.execute("SELECT seq FROM observations WHERE seq=?", (expired_seq,)).fetchone() is None
        assert db.execute("SELECT action FROM audit WHERE subject='expiry' ORDER BY id").fetchall() == [
            ("workflow-created:retain",), ("workflow-enabled:0",), ("workflow-enabled:1",)]
        assert db.execute("SELECT count(*) FROM event_log WHERE kind='workflow'").fetchone() == (old_events + 2,)


if __name__ == "__main__":
    app = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "overwatch"
    with tempfile.TemporaryDirectory(prefix="overwatch-retention-") as temp:
        verify(app, Path(temp) / "state")
    print("Scheduled retention and schema 34 workflow migration passed")
