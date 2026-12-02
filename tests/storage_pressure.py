"""Qualify the running dashboard and collector on a dedicated small test volume."""
import argparse
from contextlib import closing
import errno
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time

from check import APP, expect, run
from mixed_soak import free_port, ready, service


MIB = 1024 * 1024
POLL_SECONDS = 15
PRESSURE_SECONDS = 65


def await_condition(process, description, check):
    deadline = time.monotonic() + POLL_SECONDS + 8
    while time.monotonic() < deadline:
        assert process.poll() is None, f"workstation exited while waiting for {description}"
        if check():
            return
        time.sleep(0.25)
    raise AssertionError(f"timed out waiting for {description}")


def latest_sample(db):
    return db.execute(
        "SELECT coalesce(max(seq),0) FROM observations WHERE source='local' AND module='network'"
    ).fetchone()[0]


def verification_runs(db):
    return db.execute("SELECT status FROM job_runs WHERE name='pressure-verify'").fetchall()


def fill_volume(path, budget):
    with path.open("xb", buffering=0) as stream:
        block = bytes(4096)
        try:
            for _ in range(budget // len(block) + 1):
                stream.write(block)
            os.fsync(stream.fileno())
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            return
    raise AssertionError("the dedicated test volume did not return ENOSPC")


def exercise(root, tail, pressure_seconds):
    state = root / "state"
    database = state / "overwatch.sqlite"
    port = free_port()
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port), OVERWATCH_LOG_LEVEL="warn")
    base = f"http://127.0.0.1:{port}"
    run(env, APP, "demo")
    run(env, APP, "auth-init")
    run(env, APP, "module", "network", "enable", str(POLL_SECONDS))
    run(env, APP, "schedule", "pressure-verify", "verify", "5")
    with closing(sqlite3.connect(database)) as config, config:
        config.execute("UPDATE jobs SET next_due=? WHERE name='pressure-verify'", (int(time.time()) + 30,))
    key = (state / "dashboard-key").read_text().strip()

    with service(env, "start", tail=tail) as process, closing(sqlite3.connect(database)) as db:
        ready(process, lambda: expect(base, "/api/v1/modules", 200, key))
        await_condition(process, "first passive Network observation", lambda: latest_sample(db) > 0)
        first = latest_sample(db)
        evidence = db.execute("SELECT payload,digest FROM observations WHERE seq=?", (first,)).fetchone()
        assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)
        filler = root / "space-pressure-fixture"
        try:
            fill_volume(filler, shutil.disk_usage(root).total)
            smallest_free_bytes = shutil.disk_usage(root).free
            assert smallest_free_bytes < 4096, "filesystem still has space for SQLite pages"
            started = time.monotonic()
            deadline = started + pressure_seconds
            probes = 0
            while time.monotonic() < deadline:
                assert process.poll() is None, "workstation exited under pressure"
                expect(base, "/api/v1/modules", 200, key)
                record = expect(base, f"/api/v1/evidence?digest={evidence[1]}", 200, key)
                assert record["verified"]
                assert latest_sample(db) == first, "collection unexpectedly advanced under ENOSPC"
                assert verification_runs(db) == []
                probes += 1
                time.sleep(0.5)
            elapsed = time.monotonic() - started
        finally:
            filler.unlink(missing_ok=True)

        await_condition(process, "another passive Network observation", lambda: latest_sample(db) > first)
        next_sample = latest_sample(db)
        await_condition(process, "one completed verification workflow", lambda: verification_runs(db) == [("completed",)])
        assert db.execute("SELECT payload,digest FROM observations WHERE seq=?", (first,)).fetchone() == evidence
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert b'"code":"OW-COLLECTOR-POLL"' in tail
        assert b'"code":"OW-COLLECTOR-EXIT"' not in tail and b'"code":"OW-COLLECTOR-RETRY"' not in tail
        verified = json.loads(run(env, APP, "verify"))["verified"]
        assert verified >= 38
        print(json.dumps({"pressure_seconds": round(elapsed, 2), "authenticated_probe_pairs": probes,
                          "free_bytes_at_enospc": smallest_free_bytes,
                          "resumed_same_workstation": True, "first_local_sequence": first,
                          "recovered_local_sequence": next_sample, "verified_observations": verified,
                          "completed_workflows": len(verification_runs(db))}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("volume", type=Path, help="root of an empty, dedicated 8–32 MiB mount")
    parser.add_argument("--seconds", type=int, default=PRESSURE_SECONDS, help="seconds to hold the volume full (at least 65)")
    args = parser.parse_args()
    if args.seconds < PRESSURE_SECONDS:
        parser.error("pressure duration must be at least 65 seconds")
    volume = args.volume.resolve()
    usage = shutil.disk_usage(volume)
    if not volume.is_mount() or not (8 * MIB <= usage.total <= 32 * MIB) or usage.free < 7 * MIB:
        parser.error("provide a dedicated 8–32 MiB mounted test volume with at least 7 MiB free")
    tail = bytearray()
    with tempfile.TemporaryDirectory(prefix="overwatch-pressure-", dir=volume) as path:
        try:
            exercise(Path(path), tail, args.seconds)
        except Exception as error:
            raise AssertionError(f"{error}\n{tail.decode(errors='replace')}") from error


if __name__ == "__main__":
    main()
