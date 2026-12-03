"""Measure SQLite growth during concurrent ingests, retention and dashboard reads."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import tempfile
from threading import Event
import time

from check import APP, ROOT, expect, run
from mixed_soak import free_port, ready


BATCHES = 6
SAMPLES = 300
RAW_LIMIT = 1000
PAGE_LIMIT = 1024


def ingest_script(root):
    path = root / "storage-growth.kujo"
    path.write_text('''from src.store import connection, failed
from src.observations import ingest
db := connection()
assert(!failed(db),"open growth fixture database")
argv := args()
start := to_int(argv[0])
count := to_int(argv[1])
release := env("OVERWATCH_STORAGE_TEST_RELEASE")
for index in range(0,count) {
    row := {"module":"network","subject":"workstation","metric":"interfaces_up","unit":"count",
            "ts":start+index,"quality":"good","value":2}
    assert(ingest(db,row,"synthetic")=="stored","ingest fixture sample")
    if index==39 {
        print("committed")
        while !file_exists(release) { sleep(10) }
    }
}
''')
    return path


def ingest_with_retention(root, env, script, stamp):
    release = root / f"release-{stamp}"
    writer_env = dict(env, OVERWATCH_STORAGE_TEST_RELEASE=str(release), KUJO_MODULE_PATH=str(ROOT))
    with subprocess.Popen(["kujo", "run", script, "--", str(stamp), str(SAMPLES)], cwd=ROOT, env=writer_env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as writer:
        try:
            assert select.select([writer.stdout], [], [], 15)[0] and writer.stdout.readline().strip() == "committed"
            with subprocess.Popen([APP, "retain", "1"], cwd=ROOT, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as retention:
                try:
                    release.touch()
                    stdout, stderr = retention.communicate(timeout=20)
                    assert retention.returncode == 0, (stdout, stderr)
                finally:
                    if retention.poll() is None:
                        retention.kill()
                        retention.wait(timeout=5)
            stdout, stderr = writer.communicate(timeout=20)
            assert writer.returncode == 0, (stdout, stderr)
        finally:
            if writer.poll() is None:
                writer.terminate()
                writer.wait(timeout=5)
    run(env, APP, "retain", "1")


def inspect_storage(base, key, database):
    diagnostics = expect(base, "/api/v1/diagnostics", 200, key)
    footprint = diagnostics["storage_footprint"]
    assert diagnostics["storage"]["pages"] <= PAGE_LIMIT
    assert diagnostics["storage"]["page_limit"] == PAGE_LIMIT
    expected = {}
    for field, suffix in (("database_bytes", ""), ("wal_bytes", "-wal"), ("shared_memory_bytes", "-shm")):
        path = database.with_name(database.name + suffix)
        expected[field] = path.stat().st_size if path.exists() else 0
    assert footprint == dict(expected, total_bytes=sum(expected.values())), (footprint, expected)
    return footprint


def read_until_stopped(base, key, stop):
    samples = []
    while not stop.is_set():
        started = time.monotonic()
        page = expect(base, "/api/v1/observations?source=synthetic&latest=1", 200, key)
        assert len(page) <= 250 and all(row["source"] == "synthetic" for row in page)
        samples.append(time.monotonic() - started)
        stop.wait(0.05)
    return samples


def exercise(root):
    state = root / "state"
    db_path = state / "overwatch.sqlite"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port),
               OVERWATCH_RAW_MAX_ROWS=str(RAW_LIMIT), OVERWATCH_DB_MAX_PAGES=str(PAGE_LIMIT),
               OVERWATCH_HOURLY_DAYS="90", OVERWATCH_DAILY_DAYS="365")
    run(env, APP, "auth-init")
    key = (state / "dashboard-key").read_text().strip()
    script = ingest_script(root)
    first = (int(time.time()) // 86400 - BATCHES) * 86400 + 3600
    started = time.monotonic()
    with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            ready(server, lambda: expect(base, "/api/v1/diagnostics", 200, key))
            checkpoints = []
            stop = Event()
            with ThreadPoolExecutor(max_workers=1) as executor:
                reads = executor.submit(read_until_stopped, base, key, stop)
                try:
                    for day in range(BATCHES - 1):
                        ingest_with_retention(root, env, script, first + day * 86400)
                        checkpoints.append(inspect_storage(base, key, db_path))
                    run(env, APP, "compact")
                    prior = inspect_storage(base, key, db_path)
                    assert prior["wal_bytes"] == 0
                    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as pinned:
                        pinned.execute("BEGIN")
                        oldest = pinned.execute("SELECT MIN(seq) FROM observations").fetchone()
                        ingest_with_retention(root, env, script, first + (BATCHES - 1) * 86400)
                        checkpoint = inspect_storage(base, key, db_path)
                        assert checkpoint["wal_bytes"] > 0 and pinned.execute("SELECT MIN(seq) FROM observations").fetchone() == oldest
                        checkpoints.append(checkpoint)
                    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
                        assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
                        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
                        assert db.execute("SELECT COUNT(*) FROM observations").fetchone() == (RAW_LIMIT,)
                        count = BATCHES * SAMPLES - RAW_LIMIT
                        assert db.execute("SELECT span,SUM(samples),SUM(value_sum) FROM observation_rollups GROUP BY span ORDER BY span").fetchall() == [
                            (3600, count, count * 2), (86400, count, count * 2)]
                finally:
                    stop.set()
                latencies = reads.result(timeout=8)
            assert latencies
            assert json.loads(run(env, APP, "verify")) == {"verified": RAW_LIMIT}
            run(env, APP, "compact")
            compacted = inspect_storage(base, key, db_path)
            assert compacted["wal_bytes"] == 0
            print(json.dumps({"samples": BATCHES * SAMPLES, "sample_days": BATCHES, "raw_limit": RAW_LIMIT,
                              "archived_per_tier": count, "dashboard_reads": len(latencies),
                              "slowest_read_ms": round(max(latencies) * 1000, 1),
                              "wall_seconds": round(time.monotonic() - started, 2),
                              "checkpoints": checkpoints, "after_compaction": compacted}))
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="overwatch-storage-growth-") as directory:
        exercise(Path(directory))
