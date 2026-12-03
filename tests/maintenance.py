"""Qualify managed backup rotation, checked restore and scheduled compaction."""
import hashlib
import json
import os
from pathlib import Path
import resource
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time

from check import drop_event_schema, APP, ROOT, run
from mixed_soak import verified_restored_rollups
from retention_recovery import check_retention_crash_recovery


# The scheduler gives its maintenance subprocess 35 seconds. Allow time for the
# outer Kujo startup, claim and result publication as well.
JOB_TICK_TIMEOUT = 50


def make_due(state, name):
    with sqlite3.connect(state / "overwatch.sqlite") as database:
        database.execute("UPDATE jobs SET next_due=0 WHERE name=?", (name,))


def snapshot_paths(env):
    return [Path(line) for line in run(env, APP, "backup-list").splitlines()]


def check_backup_deletion(env, available, old, external_copy):
    newest, selected = available
    pool = selected.parent
    snapshot_id = selected.name.removeprefix("snapshot-")
    command = [APP, "backup-delete", snapshot_id, "--confirm"]
    missing = pool.parent.parent / "delete-must-not-create-state"
    assert json.loads(run(dict(env, OVERWATCH_STATE=str(missing)), *command)) == {
        "status": "absent", "snapshot_id": snapshot_id,
    }
    assert not missing.exists()
    history = json.loads(run(env, APP, "job-result", snapshot_id))
    external_digest = hashlib.sha256((external_copy / "database.sqlite").read_bytes()).hexdigest()
    protected = pool / "snapshot-9999"
    protected.symlink_to(external_copy, target_is_directory=True)
    run(env, APP, "backup-delete", "9999", "--confirm", ok=False)
    run(env, APP, "backup-delete", "../9999", "--confirm", ok=False)
    run(env, APP, "backup-delete", snapshot_id, ok=False)
    extra = selected / ".keep"
    extra.write_text("unmanaged")
    run(env, *command, ok=False)
    assert selected.is_dir() and extra.read_text() == "unmanaged"
    extra.unlink()

    processes = [subprocess.Popen(command, env=env, cwd=ROOT, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    statuses = []
    for process in processes:
        stdout, _ = process.communicate(timeout=10)
        assert process.returncode == 0, stdout
        result = json.loads(stdout)
        assert result["snapshot_id"] == snapshot_id
        statuses.append(result["status"])
    assert sorted(statuses) == ["absent", "deleted"]
    assert snapshot_paths(env) == [newest] and not selected.exists()
    assert json.loads(run(env, *command))["status"] == "absent"
    assert json.loads(run(env, APP, "job-result", snapshot_id)) == history
    assert json.loads(run(env, APP, "verify")) == {"verified": 36}
    run(env, APP, "backup-verify", newest)
    assert hashlib.sha256((external_copy / "database.sqlite").read_bytes()).hexdigest() == external_digest
    assert protected.is_symlink() and not list(pool.glob(".deleted-*"))

    # Model a writer that stopped after hiding the snapshot and unlinking its database.
    holding = pool / ".deleted-9998.Abc123de"
    remainder = holding / "snapshot-9998"
    holding.mkdir(mode=0o700)
    remainder.mkdir(mode=0o700)
    (remainder / "receipt.json").write_text("{}")
    os.utime(holding, (old, old))
    assert snapshot_paths(env) == [newest]
    run(env, ROOT / "scripts/managed-backup", "prune")
    assert not holding.exists() and protected.is_symlink()


def check_retention_preview(root, env):
    state = root / "retention preview #%?"
    settings = dict(env, OVERWATCH_STATE=str(state), OVERWATCH_RAW_MAX_ROWS="1000")
    run(settings, APP, "retain-preview", "1", ok=False)
    assert not state.exists()
    run(settings, APP, "demo")
    run(settings, APP, "module-retention", "wifi", "inherit", "1", "inherit", "inherit")
    database = state / "overwatch.sqlite"
    wal = state / "overwatch.sqlite-wal"
    with sqlite3.connect(database) as writer:
        writer.execute("UPDATE observations SET ingested=1 WHERE seq=(SELECT MIN(seq) FROM observations WHERE module='network')")
        writer.commit()
        assert wal.is_file() and wal.stat().st_size > 0
        before = database.read_bytes(), wal.read_bytes()
        counts_before = writer.execute("SELECT (SELECT count(*) FROM observations), (SELECT count(*) FROM findings)").fetchone()
        plan = json.loads(run(settings, APP, "retain-preview", "1"))
        assert plan["schema"] == "overwatch.retention-preview/v1"
        assert plan["policy"]["retention_days"] == 1 and plan["policy"]["raw_sequence_limit"] == 1000
        assert {row["module"]: row["observations"] for row in plan["groups"]} == {"wifi": 8, "network": 1}
        assert plan["expiring_observations"] == 9 and plan["expiring_primary_findings"] >= 2
        assert all(row["source"] == "synthetic" for row in plan["groups"])
        assert (database.read_bytes(), wal.read_bytes()) == before
        run(settings, APP, "retain", "1")
        counts_after = writer.execute("SELECT (SELECT count(*) FROM observations), (SELECT count(*) FROM findings)").fetchone()
        assert tuple(before - after for before, after in zip(counts_before, counts_after)) == (
            plan["expiring_observations"], plan["expiring_primary_findings"],
        )
        assert json.loads(run(settings, APP, "retain-preview", "1"))["groups"] == []
        writer.execute("PRAGMA user_version=1")
        writer.commit()
        assert json.loads(run(settings, APP, "retain-preview", "1", ok=False)) == {"error": "unsupported-storage-schema"}
        assert writer.execute("PRAGMA user_version").fetchone() == (1,)
    print("Overwatch retention preview matched applied expiry and left committed state untouched")


def check_interrupted_restore(root, env, snapshot):
    destination = root / "recovery under pressure\n"
    settings = dict(env, OVERWATCH_STATE=str(destination) + "/")
    command = [APP, "restore", snapshot]

    def limit_copy_size():
        resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))

    constrained = subprocess.run(command, cwd=ROOT, env=settings, capture_output=True,
                                 preexec_fn=limit_copy_size, timeout=15)
    assert constrained.returncode != 0 and not destination.exists()
    assert not list(root.glob(".overwatch-restore.*"))

    tools = root / "fixture tools"
    tools.mkdir()
    copy = tools / "cp"
    copy.write_text('''#!/bin/sh
set -eu
dd if="$1" of="$2" bs=4096 count=1 2>/dev/null
touch "$RESTORE_COPY_STARTED"
while [ ! -f "$RESTORE_COPY_RELEASE" ]; do sleep 0.05; done
exec "$RESTORE_REAL_COPY" "$@"
''')
    copy.chmod(0o700)
    sqlite = tools / "sqlite3"
    sqlite.write_text("""#!/bin/sh
touch "$RESTORE_SQLITE_STARTED"
exec "$RESTORE_REAL_SQLITE" "$@"
""")
    sqlite.chmod(0o700)
    verification_started = root / "losing restore verification"
    started = root / "copy started"
    release = root / "copy release"
    paused = dict(settings, PATH=str(tools) + os.pathsep + settings["PATH"],
                  RESTORE_REAL_COPY=shutil.which("cp"), RESTORE_COPY_STARTED=str(started),
                  RESTORE_COPY_RELEASE=str(release), RESTORE_REAL_SQLITE=shutil.which("sqlite3"),
                  RESTORE_SQLITE_STARTED=str(verification_started))

    def exercise(kill):
        with subprocess.Popen(command, cwd=ROOT, env=paused, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as attempt:
            try:
                for _ in range(100):
                    if started.is_file():
                        break
                    assert attempt.poll() is None
                    time.sleep(0.05)
                assert started.is_file() and not destination.exists()
                if kill:
                    os.killpg(attempt.pid, signal.SIGKILL)
                else:
                    assert json.loads(run(settings, *command)) == {"verified": 36}
                    database = destination / "overwatch.sqlite"
                    verified = hashlib.sha256(database.read_bytes()).hexdigest()
                    release.touch()
                stdout, stderr = attempt.communicate(timeout=15)
                assert attempt.returncode != 0 and not stdout, (stdout, stderr)
                if not kill:
                    assert b"Restore requires a new state directory" in stderr
                    assert not verification_started.exists()
                    assert hashlib.sha256(database.read_bytes()).hexdigest() == verified
            finally:
                if attempt.poll() is None:
                    os.killpg(attempt.pid, signal.SIGKILL)
                    attempt.communicate(timeout=5)
        started.unlink()

    exercise(kill=True)
    assert not destination.exists()
    abandoned, = root.glob(".overwatch-restore.*")
    assert abandoned.stat().st_mode & 0o777 == 0o700
    assert (abandoned / "overwatch.sqlite").stat().st_size == 4096
    exercise(kill=False)
    assert list(root.glob(".overwatch-restore.*")) == [abandoned]
    assert json.loads(run(settings, APP, "verify")) == {"verified": 36}
    print("Overwatch restore recovered from a bounded write, forced termination and competing restore")


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-maintenance-") as temp:
        root = Path(temp)
        state = root / "state"
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_BACKUP_MAX_BYTES="1048576",
                   OVERWATCH_BACKUP_DAYS="30")
        run(dict(env, OVERWATCH_DB_MAX_PAGES="65537"), APP, "init", ok=False)
        run(env, APP, "demo")
        run(env, APP, "schedule", "snapshots", "backup", "59", ok=False)
        run(env, APP, "schedule", "snapshots", "backup", "60")
        run(env, APP, "schedule", "second-backup", "backup", "120", ok=False)
        ids = []
        for _ in range(4):
            make_due(state, "snapshots")
            result = json.loads(run(env, APP, "jobs-tick", timeout=JOB_TICK_TIMEOUT))
            assert result["status"] == "completed"
            ids.append(result["id"])

        available = snapshot_paths(env)
        assert [p.name for p in available] == [f"snapshot-{i}" for i in reversed(ids[1:])]
        pool = state / "backups"
        assert pool.stat().st_mode & 0o777 == 0o700
        assert not list(pool.glob(".pending-*"))
        newest = available[0]
        for path in (newest / "database.sqlite", newest / "receipt.json"):
            assert path.stat().st_mode & 0o777 == 0o600
        no_state = root / "verify-must-not-create-state"
        receipt = json.loads(run(dict(env, OVERWATCH_STATE=str(no_state)), APP, "backup-verify", newest))
        assert not no_state.exists()
        assert receipt == json.loads(run(env, APP, "job-result", str(ids[-1])))
        assert receipt["sha256"] == hashlib.sha256((newest / "database.sqlite").read_bytes()).hexdigest()
        assert receipt["size_bytes"] == (newest / "database.sqlite").stat().st_size

        restored = root / "recovered"
        recovered = dict(env, OVERWATCH_STATE=str(restored))
        assert json.loads(run(recovered, APP, "restore", newest)) == {"verified": 36}
        before = hashlib.sha256((restored / "overwatch.sqlite").read_bytes()).hexdigest()
        run(recovered, APP, "restore", newest, ok=False)
        assert hashlib.sha256((restored / "overwatch.sqlite").read_bytes()).hexdigest() == before
        damaged = root / "damaged"
        shutil.copytree(newest, damaged)
        with (damaged / "database.sqlite").open("ab") as handle:
            handle.write(b"tampered")
        run(env, APP, "backup-verify", damaged, ok=False)
        rejected = root / "rejected"
        run(dict(env, OVERWATCH_STATE=str(rejected)), APP, "restore", damaged, ok=False)
        assert not rejected.exists()
        check_interrupted_restore(root, env, newest)

        with sqlite3.connect(state / "overwatch.sqlite") as database:
            database.executescript("CREATE TABLE padding(value BLOB); INSERT INTO padding VALUES(zeroblob(2097152));")
        make_due(state, "snapshots")
        failure = json.loads(run(env, APP, "jobs-tick", ok=False, timeout=JOB_TICK_TIMEOUT))
        assert failure["status"] == "failed"
        assert snapshot_paths(env) == available and not list(pool.glob(".pending-*"))
        with sqlite3.connect(state / "overwatch.sqlite") as database:
            database.execute("DROP TABLE padding")

        run(env, APP, "schedule", "compact-db", "compact", "60")
        compacted = json.loads(run(env, APP, "jobs-tick", timeout=JOB_TICK_TIMEOUT))
        compact = json.loads(run(env, APP, "job-result", str(compacted["id"])))
        assert compact["schema"] == "overwatch.compaction/v1"
        assert compact["after_pages"] < compact["before_pages"]
        assert json.loads(run(env, APP, "verify")) == {"verified": 36}

        old = time.time() - 3 * 86400
        os.utime(available[-1], (old, old))
        abandoned = pool / ".pending-9999"
        abandoned.mkdir(mode=0o700)
        (abandoned / "database.sqlite").write_bytes(b"partial")
        os.utime(abandoned, (old, old))
        stray = pool / "unmanaged"
        stray.mkdir()
        (stray / "keep").write_text("untouched")
        run(dict(env, OVERWATCH_BACKUP_DAYS="1"), ROOT / "scripts/managed-backup", "prune")
        assert snapshot_paths(env) == available[:-1]
        assert not abandoned.exists() and (stray / "keep").read_text() == "untouched"
        check_backup_deletion(env, available[:-1], old, damaged)

        run(env, APP, "module-retention", "network", "3", "250", "inherit", "42")
        run(env, APP, "module-intelligence", "wifi", "deviation")
        run(env, APP, "module-log", "wifi", "error")
        run(env, APP, "module-observations", "wifi", "signal")
        run(env, APP, "module-poll-limits", "wifi", "2500", "512")
        run(env, APP, "module-interface", "wifi", "en0")
        run(env, APP, "module-identity-policy", "wifi", "aggregate-only")
        run(env, APP, "router-add", "fixture-router", "opnsense", "127.0.0.1", "443", "192.168.43.0/24")
        run(env, APP, "router-neighbor-policy", "fixture-router", "scoped-neighbors")
        run(env, APP, "network-configuration-history", "on")
        policy_snapshot = root / "policy.sqlite"
        run(env, APP, "backup", policy_snapshot)
        recovered_policy = dict(env, OVERWATCH_STATE=str(root / "restored-policy"))
        assert json.loads(run(recovered_policy, APP, "restore", policy_snapshot))["verified"] == 36
        assert json.loads(run(recovered_policy, APP, "module-retention")) == json.loads(run(env, APP, "module-retention"))
        recovered_router, = json.loads(run(recovered_policy, APP, "routers"))
        assert recovered_router["id"] == "fixture-router" and recovered_router["neighbor_policy"] == "scoped-neighbors"
        recovered_modules = json.loads(run(recovered_policy, APP, "status"))["modules"]
        assert next(row for row in recovered_modules if row["id"] == "network")["configuration_history"] == "on"
        recovered_wifi = next(row for row in recovered_modules if row["id"] == "wifi")
        assert recovered_wifi["intelligence"] == "deviation" and recovered_wifi["log_level"] == "error"
        assert recovered_wifi["poll_timeout_ms"] == 2500 and recovered_wifi["poll_output_bytes"] == 512
        assert recovered_wifi["adapter_interface"] == "en0" and recovered_wifi["identity_policy"] == "aggregate-only"
        assert json.loads(run(recovered_policy, APP, "module-observations")) == json.loads(run(env, APP, "module-observations"))

        previous = root / "previous.sqlite"
        run(env, APP, "backup", previous)
        with sqlite3.connect(previous) as database:
            database.execute("DELETE FROM job_runs")
            database.execute("UPDATE sqlite_sequence SET seq=500 WHERE name='job_runs'")
            drop_event_schema(database)
            database.executescript("DROP TABLE bluetooth_equipment; DROP TRIGGER topology_dependency_added; DROP TRIGGER topology_dependency_removed; DROP TABLE asset_dependency_events; DROP TABLE topology_history; DROP TABLE hypothesis_revisions; DROP TABLE correlation_policy; DROP TABLE asset_dependencies; DROP INDEX observation_correlation; DROP TABLE baseline_members; DROP TABLE baseline_versions; DROP TABLE router_snapshots; DROP TABLE router_profiles; DROP TABLE observation_rollups; PRAGMA user_version=5;")
        upgraded = root / "upgraded"
        upgrade_env = dict(env, OVERWATCH_STATE=str(upgraded))
        assert json.loads(run(upgrade_env, APP, "restore", previous)) == {"verified": 36}
        assert len(json.loads(run(upgrade_env, APP, "jobs"))) == 2
        make_due(upgraded, "snapshots")
        run(upgrade_env, APP, "job-enable", "compact-db", "off")
        result = json.loads(run(upgrade_env, APP, "jobs-tick", timeout=JOB_TICK_TIMEOUT))
        assert result == {"id": 501, "name": "snapshots", "status": "completed"}
        snapshot = upgraded / "backups" / "snapshot-501"
        receipt = json.loads(run(upgrade_env, APP, "backup-verify", snapshot))
        assert receipt["run_id"] == 501
        assert receipt == json.loads(run(upgrade_env, APP, "job-result", "501"))

        tiers = dict(env, OVERWATCH_STATE=str(root / "tiered"), KUJO_MODULE_PATH=str(ROOT))
        run(tiers, APP, "init")
        assert "Tiered retention checks passed" in run(tiers, "kujo", "run", "tests/retention.kujo")
        hourly = json.loads(run(tiers, APP, "rollups", "synthetic", "hourly", "0", str(int(time.time()))))
        assert sum(item["samples"] for item in hourly) == 7
        report = json.loads(run(tiers, APP, "brief", "daily", "synthetic", str(int(time.time()) - 7 * 86400), str(int(time.time()))))
        assert report["measurements"] == []
        assert sum(item["samples"] for item in report["archived_measurements"]) == 7
        tiered_snapshot = root / "tiered.sqlite"
        run(tiers, APP, "backup", tiered_snapshot)
        restored_tiers = dict(tiers, OVERWATCH_STATE=str(root / "restored-tiers"))
        assert json.loads(run(restored_tiers, APP, "restore", tiered_snapshot)) == {"verified": 0}
        source_tiers = Path(tiers["OVERWATCH_STATE"]) / "overwatch.sqlite"
        restored_archive = Path(restored_tiers["OVERWATCH_STATE"]) / "overwatch.sqlite"
        counts = verified_restored_rollups(source_tiers, restored_archive)
        assert counts["hourly"] == len(hourly) and counts["daily"] > 0
        with sqlite3.connect(restored_archive) as database:
            database.execute("UPDATE observation_rollups SET value_sum=value_sum+1 WHERE span=86400")
        try:
            verified_restored_rollups(source_tiers, restored_archive)
        except AssertionError as error:
            assert str(error) == "restored observation rollups differ from the source"
        else:
            raise AssertionError("changed daily rollup passed restore verification")
        run(tiers, APP, "module-retention", "wifi", "inherit", "inherit", "180", "1095")
        run(dict(tiers, OVERWATCH_HOURLY_DAYS="0", OVERWATCH_DAILY_DAYS="0"), APP, "retain", "1")
        assert json.loads(run(tiers, APP, "rollups", "synthetic", "daily", "0", str(int(time.time())))) == []
        assert json.loads(run(tiers, APP, "rollups", "synthetic", "hourly", "0", str(int(time.time())))) == []
        module_tiers = dict(tiers, OVERWATCH_STATE=str(root / "module-tiers"))
        run(module_tiers, APP, "init")
        assert "Tiered retention checks passed" in run(module_tiers, "kujo", "run", "tests/retention.kujo", "--", "module-policies")
        check_retention_preview(root, env)
        check_retention_crash_recovery(root, env)
    print("Overwatch backup and compaction checks passed")


if __name__ == "__main__":
    main()
