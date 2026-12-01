"""Qualify recovery at the managed backup publication boundary."""
import argparse
import errno
import json
import os
from pathlib import Path
import shlex
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

from check import APP, ROOT, run
from maintenance import make_due, snapshot_paths

WORKER = ROOT / "scripts/managed-backup"


def seed(root):
    state = root / "private state"
    env = dict(os.environ, OVERWATCH_STATE=str(state), LC_ALL="C")
    run(env, APP, "demo")
    run(env, APP, "schedule", "snapshots", "backup", "60")
    return state, env


def take_snapshot(env, state):
    make_due(state, "snapshots")
    run_id = json.loads(run(env, APP, "jobs-tick"))["id"]
    snapshot = state / "backups" / f"snapshot-{run_id}"
    run(env, APP, "backup-verify", snapshot)
    return snapshot


def interrupted(root):
    state, env = seed(root)
    original = take_snapshot(env, state)
    pool = original.parent
    run_id = "9999"
    pending = pool / f".pending-{run_id}"
    tools = root / "fixture tools"
    tools.mkdir()
    ready = root / "journal ready"
    verifier = tools / "sqlite3"
    # The production snapshot is already built. Hold an actual rollback journal
    # at the next SQLite subprocess boundary so interruption is reproducible.
    verifier.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(__file__)} --hold-journal \"$2\"\n")
    verifier.chmod(0o700)
    paused = dict(env, PATH=str(tools) + os.pathsep + env["PATH"], OVERWATCH_TEST_READY=str(ready))
    with subprocess.Popen([WORKER, "create", run_id], cwd=ROOT, env=paused,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True) as worker:
        try:
            for _ in range(150):
                if ready.is_file():
                    break
                assert worker.poll() is None, worker.communicate()
                time.sleep(0.05)
            assert ready.is_file()
            journal = pending / "database.sqlite-journal"
            assert journal.stat().st_size > 0
            assert snapshot_paths(env) == [original]
        finally:
            if worker.poll() is None:
                os.killpg(worker.pid, signal.SIGKILL)
            worker.communicate(timeout=10)
        assert worker.returncode == -signal.SIGKILL

    assert journal.is_file()
    assert snapshot_paths(env) == [original]
    # Move fixture time forward beyond the orphan grace period.
    expired = time.time() - 300
    os.utime(pending, (expired, expired))
    recovered = take_snapshot(env, state)
    assert not pending.exists() and snapshot_paths(env) == [recovered, original]
    assert json.loads(run(env, APP, "verify")) == {"verified": 36}
    run(env, APP, "backup-verify", original)
    print("Managed backup recovered after an interrupted writer left a SQLite rollback journal")


def hold_journal(database):
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("BEGIN IMMEDIATE")
        db.execute("PRAGMA user_version=1")
        Path(os.environ["OVERWATCH_TEST_READY"]).touch()
        time.sleep(30)


def full_volume(root):
    state, env = seed(root)
    pool = state / "backups"
    pool.mkdir(mode=0o700)
    # CI runs this in a private mount namespace. Limit capacity without
    # exhausting the runner's actual state or temporary filesystem.
    subprocess.run(["mount", "-t", "tmpfs", "-o", "size=2m,mode=700,nosuid,nodev", "tmpfs", pool], check=True)
    try:
        original = take_snapshot(env, state)
        filler = pool / "fixture filler"
        with filler.open("wb", buffering=0) as output:
            try:
                for _ in range(513):
                    output.write(bytes(4096))
            except OSError as error:
                assert error.errno == errno.ENOSPC
            else:
                raise AssertionError("The bounded filesystem did not reach ENOSPC")
        make_due(state, "snapshots")
        failure = json.loads(run(env, APP, "jobs-tick", ok=False))
        assert failure["status"] == "failed"
        assert not list(pool.glob(".pending-*")) and snapshot_paths(env) == [original]
        run(env, APP, "backup-verify", original)

        destination = pool / "restore under pressure"
        restore_env = dict(env, OVERWATCH_STATE=str(destination))
        failed = subprocess.run([APP, "restore", original], cwd=ROOT, env=restore_env,
                                capture_output=True, text=True, timeout=30)
        assert failed.returncode != 0 and "No space left on device" in failed.stderr, failed
        assert not destination.exists() and not list(pool.glob(".overwatch-restore.*"))

        filler.unlink()
        recovered = take_snapshot(env, state)
        assert snapshot_paths(env) == [recovered, original]
        assert json.loads(run(restore_env, APP, "restore", recovered)) == {"verified": 36}
        assert json.loads(run(restore_env, APP, "verify")) == {"verified": 36}
    finally:
        subprocess.run(["umount", pool], check=True)
    print("Managed backup and restore recovered after real ENOSPC on a private 2 MiB filesystem")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hold-journal", type=Path, help=argparse.SUPPRESS)
    mode.add_argument("--full-volume", action="store_true", help="run inside a private Linux mount namespace")
    args = parser.parse_args()
    if args.hold_journal:
        hold_journal(args.hold_journal)
    else:
        with tempfile.TemporaryDirectory(prefix="overwatch-backup-recovery-") as directory:
            (full_volume if args.full_volume else interrupted)(Path(directory))
