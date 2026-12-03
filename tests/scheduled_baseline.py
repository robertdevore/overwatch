"""Exercise the bounded scheduled baseline workflow through both launchers."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time


def prepare(db, stamp):
    fixture_time = stamp - 10 * 86400
    db.create_function("unixepoch", 0, lambda: stamp)

    def observation(subject, offset, value, source="synthetic", module="wifi", metric="signal", unit="dBm", quality="good"):
        ts = (fixture_time if source == "synthetic" else stamp - 60) + offset
        payload = json.dumps({"module": module, "sensor": "fixture", "subject": subject, "metric": metric,
                              "unit": unit, "source": source, "ts": ts, "value": value, "quality": quality})
        return db.execute("INSERT INTO observations(digest,module,sensor,subject,metric,ts,ingested,value,unit,source,quality,payload) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                          (sha256(payload.encode()).hexdigest(), module, "fixture", subject, metric, ts, stamp,
                           value, unit, source, quality, payload)).lastrowid

    frozen = [observation("outside", index, -60) for index in range(5)]
    for index in range(5):
        observation("within", index, -60)
        observation("within", index, -100, source="local")
    observation("outside", 60, -90)
    observation("outside", 61, -61, quality="limited")
    observation("within", 60, -64)
    prior_finding = observation("within", 10, -100)
    db.execute("INSERT INTO findings(id,title,severity,confidence,method,evidence) VALUES(?, 'fixture','advisory','limited','fixture','{}')",
               (prior_finding,))
    observation("early", 65, -80)
    reset_row = observation("reset", 66, -80)
    observation("channel", 66, 36, metric="channel", unit="channel")
    observation("rules", 68, 5, module="bluetooth", metric="advertisements", unit="count")
    observation("router-only", 0, 70, source="router", module="network", metric="gateway_latency", unit="ms")
    db.execute("UPDATE modules SET intelligence='rules' WHERE id='bluetooth'")
    for subject, action, reset in (("outside", "freeze", 0), ("reset", "reset", reset_row)):
        version = db.execute("INSERT INTO baseline_versions(source,module,sensor,subject,metric,action,window_hours,minimum,calendar,"
                             "reset_seq,approved_after,recorded_at) VALUES('synthetic','wifi','fixture',?,'signal',?,168,5,'all',?,?,?)",
                             (subject, action, reset, reset_row, stamp)).lastrowid
        if action == "freeze":
            db.executemany("INSERT INTO baseline_members(version,seq) VALUES(?,?)", [(version, seq) for seq in frozen])
    for index in range(32):
        observation(f"bounded-{index}", 1, -66)


def verify(launcher, state):
    command = ["pwsh", "-NoProfile", "-File", str(launcher)] if launcher.suffix == ".ps1" else [str(launcher)]
    env = dict(os.environ, OVERWATCH_STATE=str(state))

    def call(*args, ok=True):
        result = subprocess.run([*command, *args], env=env, capture_output=True, text=True, timeout=30)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        return json.loads(result.stdout)

    assert call("init")["schema"] == 41
    database = state / "overwatch.sqlite"
    stamp = int(time.time())
    with closing(sqlite3.connect(database)) as db, db:
        prepare(db, stamp)
    call("schedule", "bad-scope", "baseline-evaluation", "external", "5", ok=False)
    call("schedule", "bad-report", "report", "unknown-report", "router", "5", ok=False)
    call("schedule", "fixture-baseline", "baseline-evaluation", "synthetic", "5")
    assert call("jobs-tick") == {"id": 1, "name": "fixture-baseline", "status": "completed"}
    result = call("job-result", "1")
    assert result["schema"] == "overwatch.baseline-evaluation/v1" and result["source"] == "synthetic"
    assert result["observation_limit"] == 1024 and result["more_candidate_series"]
    assessments = {row["subject"]: row for row in result["assessments"]}
    assert len(assessments) == result["series_limit"] == 32
    assert not {"channel", "rules", "router-only"} & assessments.keys()
    outside = assessments["outside"]
    assert (outside["status"], outside["policy_action"], outside["samples"]) == ("outside-baseline", "freeze", 5)
    assert (outside["value"], outside["mean"], outside["delta"], outside["threshold"]) == (-90, -60, -30, 8)
    assert assessments["within"]["status"] == "within-baseline" and assessments["within"]["mean"] == -60
    assert assessments["early"]["status"] == "insufficient-data" and "mean" not in assessments["early"]
    assert assessments["reset"]["status"] == "awaiting-new-reading"
    assert call("job-runs", "fixture-baseline")[0]["source"] == "synthetic"
    call("job-result", "1", "csv", ok=False)
    call("job-enable", "fixture-baseline", "off")
    call("schedule", "router-baseline", "baseline-evaluation", "router", "5")
    assert call("jobs-tick")["status"] == "completed"
    routed = call("job-result", "2")
    assert routed["source"] == "router" and routed["assessments"][0]["subject"] == "router-only"
    assert len(routed["assessments"]) == 1 and routed["assessments"][0]["status"] == "insufficient-data"
    assert call("job-result", "1") == result
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT count(*) FROM findings").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM baseline_versions").fetchone() == (2,)
        assert db.execute("SELECT count(*) FROM alerts").fetchone() == (0,)


if __name__ == "__main__":
    app = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "overwatch"
    with tempfile.TemporaryDirectory(prefix="overwatch-baseline-evaluation-") as temp:
        verify(app, Path(temp) / "state")
    print("Scheduled baseline evaluation passed")
