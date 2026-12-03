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
from radio_monitor import recording, retained_frames
from radio_receiver import DRIVER, SELECTION
from recovery import wait_until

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


def receiver_evidence(root):
    state, env = seed(root)
    run(env, APP, "radio-capture", DRIVER, *SELECTION)
    capture = (state / "radio-capture.json").read_bytes()
    capture_snapshot = take_snapshot(env, state)
    capture_restore = root / "snapshot only"
    run(dict(env, OVERWATCH_STATE=str(capture_restore)), APP, "restore", capture_snapshot)
    assert (capture_restore / "radio-capture.json").read_bytes() == capture
    assert not (capture_restore / "radio-history.sqlite").exists()
    with recording(env):
        first, = wait_until(lambda: retained_frames(state))
        snapshot = take_snapshot(env, state)
        assert json.loads(run(env, APP, "radio-monitor-status"))["status"] == "recording"
    assert {path.name for path in snapshot.iterdir()} == {"database.sqlite", "receipt.json"}

    restored = root / "restored evidence"
    restore_env = dict(env, OVERWATCH_STATE=str(restored))
    assert json.loads(run(restore_env, APP, "restore", snapshot)) == {"verified": 36}
    assert (restored / "radio-capture.json").read_bytes() == capture
    assert retained_frames(restored) == [first]
    assert json.loads(run(restore_env, APP, "radio-monitor-status"))["status"] == "idle"
    with sqlite3.connect(restored / "overwatch.sqlite") as db:
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='overwatch_backup_radio'").fetchone()
    with sqlite3.connect(state / "radio-history.sqlite") as live, sqlite3.connect(restored / "radio-history.sqlite") as copy:
        query = "SELECT sha256,capture_json FROM radio_frames WHERE captured_at=?"
        assert live.execute(query, (first,)).fetchone() == copy.execute(query, (first,)).fetchone()
    assert all((restored / name).stat().st_mode & 0o777 == 0o600
               for name in ("overwatch.sqlite", "radio-capture.json", "radio-history.sqlite"))
    run(env, APP, "radio-capture-clear")
    history_snapshot = take_snapshot(env, state)
    history_restore = root / "history only"
    run(dict(env, OVERWATCH_STATE=str(history_restore)), APP, "restore", history_snapshot)
    assert not (history_restore / "radio-capture.json").exists()
    assert retained_frames(history_restore) == [first]

    corrupt = root / "corrupted backup"
    corrupt.mkdir()
    database = corrupt / "database.sqlite"
    database.write_bytes((snapshot / database.name).read_bytes())
    with sqlite3.connect(database) as db:
        db.execute("UPDATE overwatch_backup_radio SET content=? WHERE name='radio-capture.json'", (b"{}",))
    (corrupt / "receipt.json").write_text(run(env, APP, "backup-receipt", database, "9999"))
    rejected = root / "rejected restore"
    run(dict(env, OVERWATCH_STATE=str(rejected)), APP, "restore", corrupt, ok=False)
    assert not rejected.exists() and not list(root.glob(".overwatch-restore.*"))
    print("Managed backup restored exact receiver evidence while leaving the live lease behind")


def hold_journal(database):
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("BEGIN IMMEDIATE")
        db.execute("PRAGMA user_version=1")
        Path(os.environ["OVERWATCH_TEST_READY"]).touch()
        time.sleep(30)


def full_volume(root):
    state, env = seed(root)
    run(env, APP, "radio-capture", DRIVER, *SELECTION)
    capture = (state / "radio-capture.json").read_bytes()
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
        assert (destination / "radio-capture.json").read_bytes() == capture
    finally:
        subprocess.run(["umount", pool], check=True)
    print("Managed backup and restore recovered receiver evidence after real ENOSPC on a private 2 MiB filesystem")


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
            if args.full_volume:
                full_volume(Path(directory))
            else:
                root = Path(directory)
                for case in (interrupted, receiver_evidence):
                    fixture = root / case.__name__
                    fixture.mkdir()
                    case(fixture)
