"""Kill a retention writer before and after its SQLite WAL commit in private state."""
from collections import defaultdict
from contextlib import closing
import json
import os
from pathlib import Path
import select
import shutil
import signal
import sqlite3
import subprocess
import tempfile

from check import APP, ROOT, run


def seed(root, env):
    run(env, APP, "init")
    run(env, APP, "threshold-add", "synthetic", "network", "local", "crash-gateway", "latency", "ms", "above", "80", "70", "2")
    fixture = root / "retention-recovery-seed.kujo"
    fixture.write_text('''from src.store import connection
from src.observations import ingest
db := connection()
start := to_int(now())-600
for index in range(0,160) {
    row := {"module":"network","subject":"crash-gateway","metric":"latency","unit":"ms",
            "ts":start+index,"quality":"good","value":95}
    assert(ingest(db,row,"synthetic")=="stored","seed a retained measurement")
}
db_execute(db,"UPDATE observations SET ingested=1 WHERE seq<(SELECT MAX(seq) FROM observations)",[])
''')
    run(dict(env, KUJO_MODULE_PATH=str(ROOT)), "kujo", "run", fixture)


def instrumented_launcher(root):
    project = root / "retention crash harness"
    project.mkdir()
    shutil.copytree(ROOT / "src", project / "src")
    launcher = project / "overwatch"
    shutil.copy2(APP, launcher)
    path = project / "src/store.kujo"
    source = path.read_text()
    start = source.index("func retain_once(")
    end = source.index("func run_retention(", start)
    transaction = source[start:end]
    # Reduce this connection's page cache to expose actual uncommitted WAL frames.
    for marker, change in (
        ("    if failed(db_begin_immediate(db)) {", '    assert(!failed(db_query(db,"PRAGMA cache_size=2",[])),"set test cache")\n'),
        ("    if failed(db_commit(db)) {", '    recovery_gate(db,"before-commit")\n'),
        ("    return result\n", '    recovery_gate(db,"after-commit")\n'),
    ):
        assert transaction.count(marker) == 1
        transaction = transaction.replace(marker, change + marker)
    gate = '''func recovery_gate(db,phase) {
    if env("OVERWATCH_TEST_RETENTION_CRASH_PHASE")!=phase { return null }
    rows := db_query(db,"SELECT (SELECT COUNT(*) FROM observations) AS raw,(SELECT SUM(samples) FROM observation_rollups) AS archived",[])
    print(to_json({"phase":phase,"state":rows[0],"synchronous":db_query(db,"PRAGMA synchronous",[])[0]["synchronous"]}))
    sleep(30000)
    throw "test writer reached deadline without interruption"
}

'''
    path.write_text(source[:start] + gate + transaction + source[end:])
    return launcher


def wal_commit_markers(wal):
    # SQLite WAL format, sections 4.1–4.2 of https://www.sqlite.org/fileformat.html.
    assert wal[:4] in (b"\x37\x7f\x06\x82", b"\x37\x7f\x06\x83")
    frame_size = 24 + int.from_bytes(wal[8:12], "big")
    assert len(wal) > 32 and (len(wal) - 32) % frame_size == 0
    return [int.from_bytes(wal[start + 4:start + 8], "big") for start in range(32, len(wal), frame_size)]


def snapshot(db_path):
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        raw = db.execute("SELECT seq,digest,ts,value,ingested FROM observations ORDER BY seq").fetchall()
        findings = db.execute("SELECT id,method,evidence FROM findings ORDER BY id").fetchall()
        tiers = db.execute("SELECT span,bucket,samples,value_sum,low,high,first_ts,last_ts,finding_count "
                           "FROM observation_rollups ORDER BY span,bucket").fetchall()
    return raw, findings, tiers


def kill_at(launcher, phase, env, database, expected_visible, expected_staged):
    marker_env = dict(env, OVERWATCH_TEST_RETENTION_CRASH_PHASE=phase)
    wal = database.with_name(database.name + "-wal")
    with subprocess.Popen([launcher, "retain", "1"], cwd=ROOT, env=marker_env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, start_new_session=True) as worker:
        try:
            assert select.select([worker.stdout], [], [], 12)[0], f"No marker at {phase}"
            line = worker.stdout.readline()
            assert line, f"Writer closed stdout before {phase} (exit {worker.poll()})"
            marker = json.loads(line)
            assert marker["phase"] == phase and marker["state"] == expected_staged, marker
            contents = wal.read_bytes()
            markers = wal_commit_markers(contents)
            assert sum(commit > 0 for commit in markers) == (phase == "after-commit")
            assert snapshot(database) == expected_visible
        finally:
            if worker.poll() is None:
                os.killpg(worker.pid, signal.SIGKILL)
            stdout, stderr = worker.communicate(timeout=5)
        assert worker.returncode == -signal.SIGKILL and not stdout, (stdout, stderr)
    assert wal.read_bytes() == contents
    return {"frames": len(markers), "commits": sum(commit > 0 for commit in markers), "synchronous": marker["synchronous"]}


def check_retention_crash_recovery(root, env):
    env = dict(env, OVERWATCH_STATE=str(root / "retention crash state"),
               OVERWATCH_HOURLY_DAYS="90", OVERWATCH_DAILY_DAYS="365", OVERWATCH_RAW_MAX_ROWS="1000")
    database = Path(env["OVERWATCH_STATE"]) / "overwatch.sqlite"
    seed(root, env)
    before = snapshot(database)
    raw, findings, tiers = before
    assert len(raw) == 160 and all(row[4] == 1 for row in raw[:-1]) and raw[-1][4] > 1
    assert findings and not tiers
    digests = json.loads(run(env, APP, "verify"))
    assert digests == {"verified": len(raw)}
    rolled = defaultdict(list)
    for row in raw[:-1]:
        for span in (3600, 86400):
            rolled[span, row[2] // span * span].append(row)
    finding_ids = {row[0] for row in findings}
    archived = [(span, bucket, len(rows), sum(row[3] for row in rows), min(row[3] for row in rows),
                 max(row[3] for row in rows), rows[0][2], rows[-1][2], sum(row[0] in finding_ids for row in rows))
                for (span, bucket), rows in sorted(rolled.items())]
    after = (raw[-1:], [row for row in findings if row[0] == raw[-1][0]], archived)
    staged = {"raw": 1, "archived": 318}
    launcher = instrumented_launcher(root)
    precommit = kill_at(launcher, "before-commit", env, database, before, staged)
    assert snapshot(database) == before
    assert json.loads(run(env, APP, "verify")) == digests
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    committed = kill_at(launcher, "after-commit", env, database, after, staged)
    assert snapshot(database) == after
    assert json.loads(run(env, APP, "verify")) == {"verified": 1}
    run(env, APP, "retain", "1")
    assert snapshot(database) == after, "Retry must leave both archive tiers unchanged."
    print(json.dumps({"retention_crash_recovery": {"before_commit": precommit, "after_commit": committed,
                                                  "archived_per_tier": len(raw) - 1, "surviving_observations": 1}}))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="overwatch-retention-recovery-") as directory:
        check_retention_crash_recovery(Path(directory), dict(os.environ))
