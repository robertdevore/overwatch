"""Exercise authorization, evidence freshness, and bounded availability receipts."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time


def prepare(db, stamp):
    db.create_function("unixepoch", 0, lambda: stamp)
    db.execute("UPDATE modules SET enabled=1,interval_s=15,health='ready' WHERE id IN ('bluetooth','network')")

    def rule(kind, sensor, subject, evidence_at, *, required=2, confirmed=1, lost=0, end=None):
        db.execute("INSERT INTO availability_rules(kind,sensor,subject,required,priority,starts_after,ends_after,last_ts,confirmed,lost) "
                   "VALUES(?,?,?,?,3,0,?,?,?,?)", (kind, sensor, subject, required, end, evidence_at, confirmed, lost))

    for subject, age, confirmed, lost in (("fresh", 2, 1, 0), ("outage", 2, 1, 1), ("old", 120, 1, 1), ("new", None, 0, 0)):
        rule("bluetooth", "local", "bt-" + subject, stamp - age if age is not None else None, confirmed=confirmed, lost=lost)
    rule("bluetooth", "local", "bt-retired", stamp, end=7)
    rule("icmp", "local", "icmp-" + "a" * 24, stamp - 2)
    for name, age in (("live", 2), ("overdue", 120), ("enrolled", None)):
        db.execute("INSERT INTO sensors(id,label,scope,modules,proof,enrolled_at,last_seen) VALUES(?,?,?,'[\"network\"]','private-proof',?,?)",
                   (name, "Private fixture label", "private-scope", stamp - 250, stamp - age if age is not None else None))
        rule("sensor", name, name, None, required=60, confirmed=0)
    for name, enabled, status in (("healthy", 1, "ready"), ("failure", 1, "poll-failed"), ("disabled", 0, "disabled")):
        db.execute("INSERT INTO router_profiles(id,adapter,host,port,scope,enabled,status) VALUES(?,'fixture','192.0.2.1',443,'private-router',?,?)",
                   (name, enabled, status))
    rule("gateway", "healthy", "old", stamp - 900)
    rule("gateway", "failure", "latest", stamp - 2)
    rule("gateway", "disabled", "latest", stamp - 2)
    for index in range(100):
        rule("gateway", "healthy", f"gateway-{index}", stamp - 2)


def verify(launcher, state):
    command = ["pwsh", "-NoProfile", "-File", str(launcher)] if launcher.suffix == ".ps1" else [str(launcher)]
    env = dict(os.environ, OVERWATCH_STATE=str(state))

    def call(*args, ok=True):
        result = subprocess.run([*command, *args], env=env, capture_output=True, text=True, timeout=30)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        assert all(value not in result.stdout + result.stderr for value in ("private-proof", "private-scope", "private-router", "192.0.2.1"))
        return json.loads(result.stdout)

    assert call("init")["schema"] == 40
    database = state / "overwatch.sqlite"
    with closing(sqlite3.connect(database)) as db, db:
        prepare(db, int(time.time()))
        prior = db.execute("SELECT * FROM availability_rules ORDER BY id").fetchall()
    call("schedule", "bad-source", "asset-availability", "synthetic", "5", ok=False)
    call("schedule", "bad-interval", "asset-availability", "local", "4", ok=False)

    def run(name, source):
        call("schedule", name, "asset-availability", source, "5")
        tick = call("jobs-tick")
        assert tick["name"] == name and tick["status"] == "completed"
        receipt = call("job-result", str(tick["id"]))
        assert receipt["schema"] == "overwatch.asset-availability/v1" and receipt["source"] == source
        assert call("job-runs", name)[0]["id"] == tick["id"]
        call("job-enable", name, "off")
        return receipt

    local = run("local-availability", "local")
    rows = {row["subject"]: row for row in local["checks"]}
    assert {name: rows["bt-" + name]["status"] for name in ("fresh", "outage", "old", "new")} == {
        "fresh": "confirmed", "outage": "unavailable", "old": "stale", "new": "awaiting-evidence"}
    assert "bt-retired" not in rows and local["total_rules"] == 5 and not local["truncated"]
    assert next(row for row in local["checks"] if row["kind"] == "icmp")["age_limit_seconds"] == 30
    call("job-result", "1", "csv", ok=False)
    sensor = run("sensor-availability", "sensor")
    assert {row["subject"]: row["status"] for row in sensor["checks"]} == {
        "enrolled": "awaiting-evidence", "live": "confirmed", "overdue": "unavailable"}
    router = run("router-availability", "router")
    assert len(router["checks"]) == router["detail_limit"] == 96 and router["truncated"]
    assert router["total_rules"] == 103
    assert router["counts"] == {"confirmed": 100, "collection-unavailable": 1, "paused": 1, "stale": 1}
    assert {row["status"] for row in router["checks"][:3]} == {"collection-unavailable", "paused", "stale"}
    assert all(row["age_limit_seconds"] == 600 for row in router["checks"])
    with closing(sqlite3.connect(database)) as db, db:
        db.create_function("unixepoch", 0, lambda: int(time.time()))
        assert db.execute("SELECT * FROM availability_rules ORDER BY id").fetchall() == prior
        assert db.execute("SELECT count(*) FROM observations").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM alerts").fetchone() == (0,)
        db.execute("UPDATE modules SET identity_policy='aggregate-only' WHERE id='bluetooth'")
    paused = run("policy-availability", "local")
    assert paused["counts"]["paused-by-policy"] == 4 and paused["counts"]["confirmed"] == 1
    assert call("job-result", "1") == local


if __name__ == "__main__":
    app = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "overwatch"
    with tempfile.TemporaryDirectory(prefix="overwatch-scheduled-availability-") as temp:
        verify(app, Path(temp) / "state")
    print("Scheduled asset availability passed")
