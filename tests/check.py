"""Exercise the normal CLI and loopback HTTP entry points with private temporary state."""
import concurrent.futures
import csv
import hashlib
import io
import json
import os
import secrets
import shutil
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "overwatch"


def run(env, *args, ok=True, timeout=30):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
    return result.stdout


class UnexpectedHTTPStatus(AssertionError):
    def __init__(self, path, response, expected):
        super().__init__((path, response.status, expected))
        self.status = response.status
        length = response.headers.get("Content-Length", "")
        self.content_length = int(length) if length.isascii() and length.isdecimal() and len(length) <= 8 else None


def expect(base, path, status, key=None, data=None, headers=None):
    values = dict(headers or {})
    if key:
        values["X-Overwatch-Key"] = key
    if data is not None:
        values["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, headers=values)
    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        if response.status != status:
            raise UnexpectedHTTPStatus(path, response, status)
        content = response.read()
        if response.headers.get_content_type() == "application/json":
            return json.loads(content)
        return content


def drop_icmp_availability_schema(database):
    database.executescript(
        "DROP TRIGGER icmp_availability_target_replaced; DROP TRIGGER icmp_availability_target_removed; "
        "DROP TRIGGER icmp_availability_pause;"
    )


def drop_network_configuration_history_schema(database):
    drop_icmp_availability_schema(database)
    database.executescript(
        "DROP TABLE icmp_health; DROP TABLE dns_health; "
        "DROP TRIGGER network_configuration_history_audit; DROP TRIGGER network_configuration_epoch; "
        "ALTER TABLE modules DROP COLUMN configuration_history; ALTER TABLE modules DROP COLUMN configuration_epoch;"
    )


def drop_network_traffic_cursor_schema(database):
    drop_network_configuration_history_schema(database)
    database.executescript("DROP TRIGGER network_traffic_cursor_reset; DROP TABLE network_traffic_cursor;")


def drop_router_neighbor_policy_schema(database):
    drop_network_traffic_cursor_schema(database)
    database.executescript("DROP TRIGGER router_neighbor_policy_audit; ALTER TABLE router_profiles DROP COLUMN neighbor_policy;")


def drop_module_identity_policy_schema(database):
    drop_router_neighbor_policy_schema(database)
    database.executescript("DROP TRIGGER module_identity_policy_changed; ALTER TABLE modules DROP COLUMN identity_policy;")


def drop_module_interface_schema(database):
    drop_module_identity_policy_schema(database)
    database.executescript("DROP TRIGGER module_interface_audit; ALTER TABLE modules DROP COLUMN adapter_interface;")


def drop_module_poll_budget_schema(database):
    drop_module_interface_schema(database)
    database.executescript("DROP TRIGGER module_poll_budget_audit; ALTER TABLE modules DROP COLUMN poll_timeout_ms; ALTER TABLE modules DROP COLUMN poll_output_bytes;")


def drop_module_observation_schema(database):
    drop_module_poll_budget_schema(database)
    database.executescript("DROP TRIGGER module_observation_types_audit; DROP TRIGGER module_observation_types_availability; ALTER TABLE modules DROP COLUMN observation_metrics;")


def drop_module_log_schema(database):
    drop_module_observation_schema(database)
    database.executescript("DROP TRIGGER module_log_level_audit; ALTER TABLE modules DROP COLUMN log_level;")


def drop_module_intelligence_schema(database):
    drop_module_log_schema(database)
    database.executescript("DROP TRIGGER module_intelligence_audit; ALTER TABLE modules DROP COLUMN intelligence;")


def drop_module_retention_schema(database):
    drop_module_intelligence_schema(database)
    database.executescript("DROP TABLE module_retention; DROP INDEX observation_module_sequence;")


def drop_wifi_identity_schema(database):
    drop_module_retention_schema(database)
    database.execute("DROP TABLE operational_log")
    database.execute("DROP TABLE resource_samples")
    database.execute("DROP TABLE dashboard_preferences")
    database.executescript(
        "DROP TRIGGER wifi_ap_asset_revoked; DROP TABLE wifi_ap_polls; DROP TABLE wifi_ap_bindings; DROP TABLE wifi_ap_status;"
    )


def drop_registry_schema(database):
    drop_wifi_identity_schema(database)
    database.executescript(
        "DROP TRIGGER registry_initial_revision; DROP TABLE asset_evidence; DROP TABLE asset_revisions; "
        "ALTER TABLE assets DROP COLUMN authorization;"
    )


def drop_availability_schema(database):
    drop_registry_schema(database)
    database.executescript(
        "DROP TRIGGER availability_sensor_revoked; DROP TRIGGER availability_bluetooth_revoked; "
        "DROP TRIGGER availability_bluetooth_collection_changed; DROP TRIGGER availability_router_break; "
        "DROP TABLE availability_rules;"
    )


def drop_alert_schema(database):
    drop_availability_schema(database)
    database.executescript(
        "DROP TRIGGER alert_history_insert; DROP TRIGGER alert_history_update; "
        "DROP TABLE alert_history; DROP TABLE alert_windows; DROP TABLE threshold_rules; "
        "ALTER TABLE alerts DROP COLUMN priority; ALTER TABLE alert_policy DROP COLUMN min_priority; "
        "ALTER TABLE alert_policy DROP COLUMN escalate_after;"
    )


def drop_event_schema(database):
    drop_alert_schema(database)
    for (name,) in database.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name GLOB 'stream_*'").fetchall():
        database.execute(f'DROP TRIGGER "{name}"')
    database.execute("DROP TABLE event_log")


def record_progress(destination, phase, started_at):
    if destination:
        with open(destination, "a", encoding="utf-8") as progress:
            print(json.dumps({"phase": phase, "elapsed_seconds": round(time.monotonic() - started_at, 3)}),
                  file=progress)


def main():
    progress = os.environ.get("OVERWATCH_CHECK_PROGRESS_FILE")
    started_at = time.monotonic()
    record_progress(progress, "schema-and-policy-fixtures", started_at)
    with tempfile.TemporaryDirectory(prefix="overwatch-check-") as temp:
        root = Path(temp)
        state = root / "state"
        env = dict(os.environ, OVERWATCH_STATE=str(state), KUJO_MODULE_PATH=str(ROOT))
        run(dict(env, OVERWATCH_STATE=str(root / "core")), APP, "init")
        output = run(dict(env, OVERWATCH_STATE=str(root / "core")), "kujo", "run", "tests/core.kujo")
        assert "Overwatch core checks passed" in output, output

        timeline_state = root / "timeline-filter"
        timeline_env = dict(env, OVERWATCH_STATE=str(timeline_state))
        run(timeline_env, APP, "init")
        with sqlite3.connect(timeline_state / "overwatch.sqlite") as database:
            database.execute("INSERT INTO audit(ts,action,subject) VALUES(1,'asset-registered','target')")
            database.executemany("INSERT INTO audit(ts,action,subject) VALUES(?,'asset-revised','other')",
                                 ((stamp,) for stamp in range(2, 253)))
        unfiltered = json.loads(run(timeline_env, APP, "timeline", "local", "0", "252"))
        assert len(unfiltered) == 250 and all(item["subject"] == "other" for item in unfiltered)
        matched, = json.loads(run(timeline_env, APP, "timeline", "local", "0", "252", "--kind", "operational", "--subject", "target"))
        assert matched["ts"] == 1 and matched["detail"] == "asset-registered"
        for flags in (("--kind", "unknown"), ("--kind",), ("--module", "unknown"),
                      ("--kind", "review", "--kind", "finding"), ("--digest", "Not-A-Hash")):
            run(timeline_env, APP, "timeline", "local", *flags, ok=False)

        alert_env = dict(env, OVERWATCH_STATE=str(root / "alerts"))
        run(alert_env, APP, "init")
        assert "Overwatch alert controls passed" in run(alert_env, "kujo", "run", "tests/alert_controls.kujo")

        mode_env = dict(env, OVERWATCH_STATE=str(root / "intelligence"))
        run(mode_env, APP, "init")
        assert "Module intelligence checks passed" in run(mode_env, "kujo", "run", "tests/module_intelligence.kujo")

        observations_env = dict(env, OVERWATCH_STATE=str(root / "observation-policy"))
        run(observations_env, APP, "init")
        assert "Module observation policy checks passed" in run(observations_env, "kujo", "run", "tests/module_observations.kujo")

        equipment_env = dict(env, OVERWATCH_STATE=str(root / "availability"))
        run(equipment_env, APP, "init")
        assert "Overwatch Bluetooth availability checks passed" in run(equipment_env, "kujo", "run", "tests/availability.kujo")
        icmp_availability_env = dict(env, OVERWATCH_STATE=str(root / "icmp-availability"))
        run(icmp_availability_env, APP, "init")
        assert "Overwatch ICMP availability and network history checks passed" in run(icmp_availability_env, "kujo", "run", "tests/icmp_availability.kujo")

        registry_env = dict(env, OVERWATCH_STATE=str(root / "registry"))
        run(registry_env, APP, "init")
        assert "Overwatch registry checks passed" in run(registry_env, "kujo", "run", "tests/registry.kujo")

        legacy_alert_env = dict(env, OVERWATCH_STATE=str(root / "legacy-alerts"))
        run(legacy_alert_env, APP, "demo")
        legacy_alert_db = Path(legacy_alert_env["OVERWATCH_STATE"]) / "overwatch.sqlite"
        with sqlite3.connect(legacy_alert_db) as db:
            drop_alert_schema(db)
            db.execute("PRAGMA user_version=12")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        migrated_alerts = json.loads(run(legacy_alert_env, APP, "alert-history", "synthetic"))
        assert len(migrated_alerts) == 3 and all(row["event"] == "checkpoint" for row in migrated_alerts)
        with sqlite3.connect(legacy_alert_db) as db:
            drop_availability_schema(db)
            db.execute("PRAGMA user_version=13")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert json.loads(run(legacy_alert_env, APP, "alert-history", "synthetic")) == migrated_alerts
        run(legacy_alert_env, APP, "register", "legacy-device", "Original label", "peripheral", "lab")
        with sqlite3.connect(legacy_alert_db) as db:
            drop_registry_schema(db)
            db.execute("PRAGMA user_version=14")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        legacy_asset = json.loads(run(legacy_alert_env, APP, "asset", "legacy-device"))
        assert legacy_asset["history"][0]["reason"] == "legacy registration"
        assert legacy_asset["created"] == legacy_asset["recorded_at"] and legacy_asset["label"] == "Original label"
        with sqlite3.connect(legacy_alert_db) as db:
            drop_wifi_identity_schema(db)
            db.execute("PRAGMA user_version=15")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert json.loads(run(legacy_alert_env, APP, "asset", "legacy-device")) == legacy_asset

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_retention_schema(db)
            db.execute("DROP TABLE operational_log")
            db.execute("DROP TABLE resource_samples")
            db.execute("DROP TABLE dashboard_preferences")
            db.execute("PRAGMA user_version=16")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert json.loads(run(legacy_alert_env, APP, "asset", "legacy-device")) == legacy_asset

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_retention_schema(db)
            db.execute("DROP TABLE operational_log")
            db.execute("DROP TABLE resource_samples")
            db.execute("PRAGMA user_version=17")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert json.loads(run(legacy_alert_env, APP, "diagnostics"))["resources"]["status"] == "unavailable"

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_retention_schema(db)
            db.execute("DROP TABLE operational_log")
            db.execute("PRAGMA user_version=18")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert json.loads(run(legacy_alert_env, APP, "diagnostic-events"))["events"] == []

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_retention_schema(db)
            db.execute("PRAGMA user_version=19")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        policies = json.loads(run(legacy_alert_env, APP, "module-retention"))
        assert len(policies) == 4 and all(row["raw_days"] is None and row["daily_days"] is None for row in policies)
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36
        run(legacy_alert_env, APP, "module-retention", "wifi", "3", "25", "0", "90")
        assert next(row for row in json.loads(run(legacy_alert_env, APP, "module-retention")) if row["id"] == "wifi") == {
            "id": "wifi", "raw_days": 3, "raw_rows": 25, "hourly_days": 0, "daily_days": 90,
        }
        tighter_env = dict(legacy_alert_env, OVERWATCH_RETENTION_DAYS="2", OVERWATCH_RAW_MAX_ROWS="2000",
                           OVERWATCH_HOURLY_DAYS="12", OVERWATCH_DAILY_DAYS="21")
        effective = json.loads(run(tighter_env, APP, "module-retention", "--effective"))
        assert effective["workstation"] == {"raw_days": 2, "raw_sequence_span": 2000, "hourly_days": 12, "daily_days": 21}
        effective_modules = {row["id"]: row["effective"] for row in effective["modules"]}
        assert effective_modules["wifi"] == {"raw_days": 2, "module_raw_rows": 25, "hourly_days": 0, "daily_days": 21}
        assert effective_modules["radio"] == {"raw_days": 2, "module_raw_rows": None, "hourly_days": 12, "daily_days": 21}
        unavailable = json.loads(run(dict(tighter_env, OVERWATCH_HOURLY_DAYS="invalid"),
                                     APP, "module-retention", "--effective"))
        assert unavailable == {"schema": "overwatch.effective-retention/v1", "workstation": None,
                               "modules": json.loads(run(legacy_alert_env, APP, "module-retention"))}
        run(legacy_alert_env, APP, "module-retention", "wifi", "1e1", "inherit", "inherit", "inherit", ok=False)
        run(legacy_alert_env, APP, "module-retention", "wifi", "inherit", "inherit", "inherit", "inherit")
        assert all(row["raw_days"] is None for row in json.loads(run(legacy_alert_env, APP, "module-retention")))

        run(legacy_alert_env, APP, "module-retention", "wifi", "3", "25", "0", "90")
        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_intelligence_schema(db)
            db.execute("PRAGMA user_version=20")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert all(row["intelligence"] == "full" for row in json.loads(run(legacy_alert_env, APP, "status"))["modules"])
        assert next(row for row in json.loads(run(legacy_alert_env, APP, "module-retention")) if row["id"] == "wifi")["raw_rows"] == 25
        run(legacy_alert_env, APP, "module-intelligence", "wifi", "rules")
        assert next(row for row in json.loads(run(legacy_alert_env, APP, "status"))["modules"] if row["id"] == "wifi")["intelligence"] == "rules"
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36
        run(legacy_alert_env, APP, "module-intelligence", "wifi", "invalid", ok=False)

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_log_schema(db)
            db.execute("PRAGMA user_version=21")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        modules = json.loads(run(legacy_alert_env, APP, "status"))["modules"]
        assert all(row["log_level"] is None for row in modules)
        assert next(row for row in modules if row["id"] == "wifi")["intelligence"] == "rules"
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36
        run(legacy_alert_env, APP, "module-log", "wifi", "debug")
        modules = json.loads(run(legacy_alert_env, APP, "status"))["modules"]
        assert next(row for row in modules if row["id"] == "wifi")["log_level"] == "debug"
        run(legacy_alert_env, APP, "module-log", "wifi", "trace", ok=False)
        run(legacy_alert_env, APP, "module-log", "wifi", "inherit")
        assert all(row["log_level"] is None for row in json.loads(run(legacy_alert_env, APP, "status"))["modules"])

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_observation_schema(db)
            db.execute("PRAGMA user_version=22")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        policies = json.loads(run(legacy_alert_env, APP, "module-observations"))
        assert len(policies) == 4 and all(row["metrics"] is None for row in policies)
        run(legacy_alert_env, APP, "module-observations", "wifi", "none")
        assert next(row for row in json.loads(run(legacy_alert_env, APP, "module-observations")) if row["id"] == "wifi")["metrics"] == []
        run(legacy_alert_env, APP, "module-observations", "wifi", "interfaces_up", ok=False)
        run(legacy_alert_env, APP, "module-observations", "wifi", "signal", "signal", ok=False)
        run(legacy_alert_env, APP, "module-observations", "wifi", "all")
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_poll_budget_schema(db)
            db.execute("PRAGMA user_version=23")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        modules = json.loads(run(legacy_alert_env, APP, "status"))["modules"]
        assert all(row["poll_timeout_ms"] is None and row["poll_output_bytes"] is None for row in modules)
        assert next(row for row in modules if row["id"] == "bluetooth")["adapter_poll_limits"]["max_output_bytes"] == 8192
        run(legacy_alert_env, APP, "module-poll-limits", "wifi", "250", "256")
        run(legacy_alert_env, APP, "module-poll-limits", "wifi", "8000", "inherit", ok=False)
        run(legacy_alert_env, APP, "module-poll-limits", "wifi", "inherit", "8192", ok=False)
        run(legacy_alert_env, APP, "module-poll-limits", "radio", "inherit", "inherit", ok=False)
        run(legacy_alert_env, APP, "module-poll-limits", "wifi", "inherit", "inherit")
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_interface_schema(db)
            db.execute("PRAGMA user_version=24")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert all(row["adapter_interface"] is None for row in json.loads(run(legacy_alert_env, APP, "status"))["modules"])
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        with sqlite3.connect(legacy_alert_db) as db:
            drop_module_identity_policy_schema(db)
            db.execute("PRAGMA user_version=25")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        modules = {row["id"]: row["identity_policy"] for row in json.loads(run(legacy_alert_env, APP, "status"))["modules"]}
        assert modules == {"wifi": "authorized", "bluetooth": "authorized", "network": None, "radio": None}
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        run(legacy_alert_env, APP, "router-add", "legacy-router", "opnsense", "127.0.0.1", "443", "192.168.43.0/24")
        with sqlite3.connect(legacy_alert_db) as db:
            drop_router_neighbor_policy_schema(db)
            db.execute("PRAGMA user_version=26")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        legacy_router, = json.loads(run(legacy_alert_env, APP, "routers"))
        assert legacy_router["neighbor_policy"] == "scoped-neighbors"
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        with sqlite3.connect(legacy_alert_db) as db:
            drop_network_traffic_cursor_schema(db)
            db.execute("PRAGMA user_version=27")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        with sqlite3.connect(legacy_alert_db) as db:
            assert db.execute("SELECT COUNT(*) FROM network_traffic_cursor").fetchone() == (0,)
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        with sqlite3.connect(legacy_alert_db) as db:
            drop_network_configuration_history_schema(db)
            db.execute("PRAGMA user_version=28")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        network = next(row for row in json.loads(run(legacy_alert_env, APP, "status"))["modules"] if row["id"] == "network")
        assert network["configuration_history"] == "off"
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        with sqlite3.connect(legacy_alert_db) as db:
            drop_icmp_availability_schema(db)
            db.executescript("DROP TABLE icmp_health; DROP TABLE dns_health;")
            db.execute("PRAGMA user_version=29")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert json.loads(run(legacy_alert_env, APP, "dns-health"))["probe"] is None
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36

        run(legacy_alert_env, APP, "dns-health", "authorize", "127.0.0.1", "5300", "migration.example.", "A")
        dns = json.loads(run(legacy_alert_env, APP, "dns-health"))
        with sqlite3.connect(legacy_alert_db) as db:
            drop_icmp_availability_schema(db)
            db.executescript("DROP TABLE icmp_health; PRAGMA user_version=30;")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        assert json.loads(run(legacy_alert_env, APP, "icmp-health"))["probe"] is None
        assert json.loads(run(legacy_alert_env, APP, "dns-health")) == dns
        assert json.loads(run(legacy_alert_env, APP, "verify"))["verified"] == 36
        run(legacy_alert_env, APP, "dns-health", "disable")

        with sqlite3.connect(legacy_alert_db) as db:
            db.execute("INSERT INTO availability_rules(id,kind,sensor,subject,required,priority,starts_after) VALUES(81,'sensor','upgrade','upgrade',60,2,0)")
            db.execute("UPDATE sqlite_sequence SET seq=100 WHERE name='availability_rules'")
            drop_icmp_availability_schema(db)
            db.execute("PRAGMA user_version=31")
        assert json.loads(run(legacy_alert_env, APP, "init"))["schema"] == 41
        with sqlite3.connect(legacy_alert_db) as db:
            assert db.execute("SELECT id,kind FROM availability_rules WHERE subject='upgrade'").fetchone() == (81, "sensor")
            assert db.execute("SELECT seq FROM sqlite_sequence WHERE name='availability_rules'").fetchone() == (100,)

        throughput_env = dict(env, OVERWATCH_STATE=str(root / "throughput"))
        run(throughput_env, APP, "init")
        assert "Overwatch passive network throughput checks passed" in run(throughput_env, "kujo", "run", "tests/network_throughput.kujo")

        log_env = dict(env, OVERWATCH_STATE=str(root / "logs"), OVERWATCH_LOG_LEVEL="warn")
        run(log_env, APP, "init")
        assert "Overwatch structured operational log checks passed" in run(log_env, "kujo", "run", "tests/operational_log.kujo")

        diagnostics_env = dict(env, OVERWATCH_STATE=str(root / "diagnostics"))
        run(diagnostics_env, APP, "init")
        assert "Overwatch operational diagnostics checks passed" in run(diagnostics_env, "kujo", "run", "tests/diagnostics.kujo")

        layout_env = dict(env, OVERWATCH_STATE=str(root / "layout"))
        run(layout_env, APP, "init")
        assert "Overwatch dashboard layout checks passed" in run(layout_env, "kujo", "run", "tests/dashboard_layouts.kujo")

        history_env = dict(env, OVERWATCH_STATE=str(root / "topology"))
        run(history_env, APP, "register", "head", "Head", "router", "lab")
        run(history_env, APP, "register", "leaf", "Leaf", "access-point", "lab")
        run(history_env, APP, "dependency", "leaf", "head", "add")
        history_database = str(Path(history_env["OVERWATCH_STATE"]) / "overwatch.sqlite")
        clock = int(time.time())
        with sqlite3.connect(history_database) as db:
            db.execute("UPDATE assets SET created=?", (clock - 120,))
            db.execute("UPDATE asset_revisions SET recorded_at=?", (clock - 120,))
            db.execute("UPDATE topology_history SET started=?", (clock - 120,))
            db.execute("UPDATE asset_dependency_events SET recorded_at=?", (clock - 60,))
        run(history_env, APP, "dependency", "leaf", "head", "remove")
        historical = json.loads(run(history_env, APP, "topology", "registry", "lab", str(clock - 30)))
        assert len(historical["edges"]) == 1
        assert json.loads(run(history_env, APP, "topology", "registry", "lab"))["edges"] == []
        before_coverage = json.loads(run(history_env, APP, "topology", "registry", "lab", str(clock - 240)))
        assert before_coverage["nodes"] == [] and before_coverage["dependency_history_from"] == clock - 120

        wifi_env = dict(env, OVERWATCH_STATE=str(root / "wifi"))
        run(wifi_env, APP, "init")
        checked_wifi = run(wifi_env, "kujo", "run", "tests/wifi.kujo")
        assert "Overwatch associated Wi-Fi diagnostics checks passed" in checked_wifi

        quality_env = dict(env, OVERWATCH_STATE=str(root / "wifi-quality"))
        run(quality_env, APP, "init")
        assert "Overwatch Wi-Fi quality checks passed" in run(quality_env, "kujo", "run", "tests/wifi_quality.kujo")

        wifi_ap_env = dict(env, OVERWATCH_STATE=str(root / "wifi-identity"))
        run(wifi_ap_env, APP, "init")
        assert "Overwatch access point history checks passed" in run(wifi_ap_env, "kujo", "run", "tests/wifi_ap.kujo")

        bluetooth_env = dict(env, OVERWATCH_STATE=str(root / "bluetooth"))
        run(bluetooth_env, APP, "init")
        checked_bluetooth = run(bluetooth_env, "kujo", "run", "tests/bluetooth.kujo")
        assert "Overwatch Bluetooth equipment lifecycle checks passed" in checked_bluetooth

        replay_check = run(dict(env, OVERWATCH_STATE=str(root / "core")), "kujo", "run", "tests/radio_replay.kujo")
        assert "Overwatch radio replay validation passed" in replay_check

        baseline_env = dict(env, OVERWATCH_STATE=str(root / "baseline"))
        run(baseline_env, APP, "init")
        baseline_check = run(baseline_env, "kujo", "run", "tests/baselines.kujo")
        assert "Overwatch approved baseline lifecycle checks passed" in baseline_check

        correlation_env = dict(env, OVERWATCH_STATE=str(root / "correlation"))
        run(correlation_env, APP, "init")
        checked = run(correlation_env, "kujo", "run", "tests/correlation.kujo")
        assert "Overwatch dependency correlation and hypothesis checks passed" in checked
        active_dependencies = json.loads(run(correlation_env, APP, "dependencies"))
        assert {edge["dependent"] for edge in active_dependencies} == {"branch-b", "branch-c", "verified-peer"}
        with sqlite3.connect(Path(correlation_env["OVERWATCH_STATE"]) / "overwatch.sqlite") as db:
            anchor, cutoff = db.execute(
                "SELECT o.seq,e.linked_at+15 FROM observations o JOIN asset_evidence e ON e.digest=o.digest "
                "WHERE o.subject='left-wan'"
            ).fetchone()
        result = json.loads(run(correlation_env, APP, "hypotheses", "router", str(anchor), str(cutoff)))
        assert [row["relationship"] for row in result["registry_relationships"]["matches"]] == [
            "direct-dependency", "shared-upstream", "same-asset"
        ]
        run(correlation_env, APP, "auth-init")
        correlation_key = Path(correlation_env["OVERWATCH_STATE"]) / "dashboard-key"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        correlation_base = f"http://127.0.0.1:{port}"
        correlation_env["OVERWATCH_PORT"] = str(port)
        with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=correlation_env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
            try:
                for _ in range(60):
                    try:
                        expect(correlation_base, "/", 200)
                        break
                    except urllib.error.URLError:
                        time.sleep(0.05)
                else:
                    raise RuntimeError("correlation dashboard did not start")
                key = correlation_key.read_text().strip()
                query = f"/api/v1/hypotheses?source=router&id={anchor}"
                expect(correlation_base, f"{query}&until={cutoff}", 401)
                assert expect(correlation_base, f"{query}&until={cutoff}", 200, key) == result
                assert expect(correlation_base, query, 200, key)["registry_relationships"] is None
                expect(correlation_base, query.replace("source=router", "source=synthetic"), 404, key)
                if correlation_env.get("OVERWATCH_BROWSER"):
                    print(run(dict(correlation_env, OVERWATCH_REGISTRY_CUTOFF=str(cutoff)), "node",
                              "tests/browser.mjs", correlation_base, str(correlation_key),
                              "registry-relationships", timeout=30).strip())
            finally:
                server.terminate()


        run(env, APP, "init")
        record_progress(progress, "cli-and-workflow-fixtures", started_at)
        key_tools = root / "dashboard-key-tools"
        key_tools.mkdir()
        for utility in ("kujo", "dirname", "mkdir", "uname", "stat", "mktemp", "ln", "rm"):
            (key_tools / utility).symlink_to(shutil.which(utility))
        auth_env = dict(env, PATH=str(key_tools))
        key_path = state / "dashboard-key"
        assert run(auth_env, APP, "auth-init").strip() == str(key_path)
        generated_key = key_path.read_text().strip()
        assert len(generated_key) == 64 and all(char in "0123456789abcdef" for char in generated_key)
        assert key_path.stat().st_mode & 0o777 == 0o600
        run(auth_env, APP, "auth-init", ok=False)
        assert key_path.read_text().strip() == generated_key
        remote_key = root / "fixture-sensor-key"
        remote_key.write_text(secrets.token_hex(32))
        remote_key.chmod(0o600)
        run(env, APP, "sensor-enroll", "fixture-sensor", "Fixture sensor", "authorized-lab", "network", remote_key)
        run(env, APP, "register", "fixture-uplink", "Fixture gateway", "router", "authorized-lab")
        run(env, APP, "register", "fixture-ap", "Fixture access point", "access-point", "authorized-lab")
        run(env, APP, "dependency", "fixture-ap", "fixture-uplink", "add")
        registry = json.loads(run(env, APP, "topology", "registry", "authorized-lab"))
        assert len(registry["nodes"]) == 3 and registry["edges"][0]["certainty"] == "confirmed"
        edge_from = registry["edges"][0]["recorded_at"]
        # Model two retained router snapshots. The separate HTTPS suite qualifies intake.
        run(env, APP, "router-add", "floor-test", "opnsense", "127.0.0.1", "443", "192.168.43.0/24")
        newest = int(time.time()) - 60
        old = newest - 60
        with sqlite3.connect(state / "overwatch.sqlite") as database:
            for stamp, delay in [(old, 11), (newest, 23)]:
                payload = json.dumps({"router":"floor-test", "ts":stamp, "scope":"192.168.43.0/24",
                                      "gateways":[{"name":"fixture_wan","state":"online","latency_ms":delay,"loss_percent":0}],
                                      "neighbors":[{"address":"192.168.43.2","interface":"igb1"}]})
                database.execute("INSERT INTO router_snapshots(router,ts,payload,digest) VALUES(?,?,?,?)",
                                 ("floor-test", stamp, payload, hashlib.sha256(payload.encode()).hexdigest()))
        registered_uuid = "00000000-0000-4000-8000-000000000035"
        run(env, APP, "bluetooth-register", "desk", "Fixture desk keyboard", "keyboard", registered_uuid)
        assert registered_uuid not in run(env, APP, "bluetooth-equipment")
        key_file = state / "dashboard-key"
        assert state.stat().st_mode & 0o777 == 0o700
        assert key_file.stat().st_mode & 0o777 == 0o600
        key = key_file.read_text().strip()
        assert len(key) == 64
        run(env, APP, "demo")
        run(env, APP, "demo")
        assert json.loads(run(env, APP, "verify")) == {"verified": 36}
        types = json.loads(run(env, APP, "brief-types"))
        assert len(types) == 12
        for kind in types:
            report = json.loads(run(env, APP, "brief", kind["id"], "synthetic", "1780000000", "1780000700"))
            assert report["kind"] == kind["id"] and report["source"] == "synthetic"
            assert report["generator"] == "deterministic"
        report = json.loads(run(env, APP, "brief", "daily", "synthetic", "1780000300", "1780000700"))
        assert report["comparisons"]
        assert any(row["correlated_observation_digests"] for row in report["findings"])
        assert all(row["reproduction"] == "reproduced" and row["baseline_digests"] for row in report["findings"])
        baseline_report = json.loads(run(env, APP, "brief", "baseline", "synthetic", "1780000000", "1780000700"))
        assert len(baseline_report["baseline_policies"]) == 4
        assert all(row["slot"] == "current" and row["version"] == 0 for row in baseline_report["baseline_policies"])
        baseline_export = run(env, APP, "brief", "baseline", "synthetic", "1780000000", "1780000700", "markdown")
        assert "## Baseline policy comparisons" in baseline_export
        wireless = json.loads(run(env, APP, "brief", "wireless", "synthetic", "1780000000", "1780000700"))
        assert {row["module"] for row in wireless["measurements"]} == {"wifi", "bluetooth"}
        run(env, APP, "register", "export-check", "=1+1, <img src=x>", "router", "lab")
        end = str(int(time.time()) + 1)
        earlier = json.loads(run(env, APP, "brief", "equipment", "local", "0", "31449600"))
        assert earlier["operational_records"] == []
        recent = str(int(end) - 86400)
        csv_report = run(env, APP, "brief", "equipment", "local", recent, end, "csv")
        cells = list(csv.reader(io.StringIO(csv_report)))
        assert any(cell[2:] == ["label", "'=1+1, <img src=x>"] for cell in cells)
        diagnostic = json.loads(run(env, APP, "brief", "diagnostics", "local", recent, end))
        assert any(row["id"] == "storage" and row["pages"] > 0 and row["write_headroom_pages"] > 0 for row in diagnostic["operational_records"])
        html = run(env, APP, "brief", "equipment", "local", recent, end, "html")
        assert "&lt;img src=x&gt;" in html and "<img" not in html
        assert "@page{margin:" in html and "default-src 'none'" in html
        assert "# Radio Activity Assessment" in run(env, APP, "brief", "radio", "synthetic", "1780000000", "1780000700", "markdown")
        radio = json.loads(run(env, APP, "brief", "radio", "synthetic", "1780000000", "1780000001"))
        spectrum, = radio["operational_records"]
        replay_file = (ROOT / "fixtures/spectrum.json").read_bytes()
        assert spectrum["id"] == "synthetic-spectrum" and spectrum["unit"] == "dBFS"
        assert spectrum["frame_count"] == 1 and spectrum["peak_power"] == max(json.loads(replay_file)["frames"][0]["bins"])
        assert spectrum["peak_evidence_digest"] == hashlib.sha256(replay_file).hexdigest()
        assert spectrum["noise_floor_change"] is None and spectrum["bins_became_active"] is None
        assert spectrum["bins_became_inactive"] is None and spectrum["sustained_active_bins"] is None
        series, = json.loads(run(env, APP, "brief", "radio", "synthetic", "1780000000", "1780000700"))["operational_records"]
        assert series["frame_count"] == 18 and series["activity_threshold"] == -80.5
        assert (series["first_noise_floor"], series["last_noise_floor"]) == (-86.5, -85.9)
        assert abs(series["noise_floor_change"] - 0.6) < 1e-9
        assert (series["first_active_bins"], series["last_active_bins"], series["sustained_active_bins"]) == (6, 16, 12)
        assert (series["bins_became_active"], series["bins_became_inactive"]) == (11, 1)
        assert series["first_evidence_digest"] == series["last_evidence_digest"] == spectrum["peak_evidence_digest"]
        assert "network_context" not in spectrum
        radio_window = (APP, "brief", "radio", "synthetic", "1780000000", "1780000391")
        context = json.loads(run(env, *radio_window))["operational_records"][0]["network_context"]
        link, = context["findings"]
        assert context["anchor_ts"] == 1780000390 and context["source"] == "synthetic"
        assert (link["metric"], link["observed_at"], link["seconds_before_frame"]) == ("latency", 1780000360, 30)
        assert "authorized_asset_id" not in link
        policies = json.loads(run(env, APP, "correlation-policy"))
        previous_window = next(row["window_seconds"] for row in policies if row["source"] == "synthetic")
        run(env, APP, "correlation-policy", "synthetic", "15")
        narrowed = json.loads(run(env, *radio_window))["operational_records"][0]["network_context"]
        assert narrowed["window_seconds"] == 15 and narrowed["findings"] == []
        run(env, APP, "correlation-policy", "synthetic", str(previous_window))
        bundle_file = root / "report.json"
        bundle_file.write_text(run(env, APP, "brief", "evidence", "synthetic", "1780000000", "1780000700", "bundle"))
        assert json.loads(run(env, APP, "brief-verify", bundle_file))["verified"]
        envelope = json.loads(bundle_file.read_text())
        envelope["payload_json"] += " "
        bundle_file.write_text(json.dumps(envelope))
        run(env, APP, "brief-verify", bundle_file, ok=False)
        bundle_file.write_text(run(env, APP, "brief", "evidence", "synthetic", "1780000000", "1780000700", "bundle", "--observations"))
        verified = json.loads(run(env, APP, "brief-verify", bundle_file))
        assert verified["verification"] == "payload-and-observation-integrity" and verified["observation_count"] > 0
        envelope = json.loads(bundle_file.read_text())
        payload = json.loads(envelope["payload_json"])
        raw = payload["observation_evidence"]["records"]
        assert len(raw) == verified["observation_count"] <= 48
        assert all(json.loads(row["payload_json"])["source"] == "synthetic" for row in raw)
        assert all(hashlib.sha256(row["payload_json"].encode()).hexdigest() == row["digest"] for row in raw)
        raw[0]["payload_json"] += " "
        envelope["payload_json"] = json.dumps(payload)
        envelope["digest"] = hashlib.sha256(envelope["payload_json"].encode()).hexdigest()
        bundle_file.write_text(json.dumps(envelope))
        assert "invalid-report-observations" in run(env, APP, "brief-verify", bundle_file, ok=False)
        bundle_file.write_text(run(env, APP, "brief", "evidence", "synthetic", "1780000000", "1780000700", "bundle", "--observations"))
        verification_state = root / "portable-report-verification"
        offline_env = dict(env, OVERWATCH_STATE=str(verification_state))
        portable = json.loads(run(offline_env, APP, "brief-verify", bundle_file))
        assert not verification_state.exists()
        assert portable["baseline_replay"]["scope"] == "arithmetic-only"
        replays = {row["finding_id"]: row["status"] for row in portable["baseline_replay"]["findings"]}
        assert replays and set(replays.values()) == {"reproduced"}
        envelope = json.loads(bundle_file.read_text())
        payload = json.loads(envelope["payload_json"])
        baseline = next(row for row in payload["findings"] if row["id"] in replays)
        attached = payload["observation_evidence"]
        attached["records"] = [row for row in attached["records"] if row["digest"] != baseline["evidence_digest"]]
        attached["omitted"] += 1
        envelope["payload_json"] = json.dumps(payload)
        envelope["digest"] = hashlib.sha256(envelope["payload_json"].encode()).hexdigest()
        incomplete = root / "incomplete-report.json"
        incomplete.write_text(json.dumps(envelope))
        checked = json.loads(run(offline_env, APP, "brief-verify", incomplete))
        assert {"finding_id": baseline["id"], "status": "inputs-unavailable"} in checked["baseline_replay"]["findings"]
        envelope = json.loads(bundle_file.read_text())
        payload = json.loads(envelope["payload_json"])
        baseline = next(row for row in payload["findings"] if row["id"] in replays)
        baseline["deviation"] += 1
        envelope["payload_json"] = json.dumps(payload)
        envelope["digest"] = hashlib.sha256(envelope["payload_json"].encode()).hexdigest()
        inconsistent = root / "inconsistent-report.json"
        inconsistent.write_text(json.dumps(envelope))
        assert "report-baseline-replay-mismatch" in run(offline_env, APP, "brief-verify", inconsistent, ok=False)
        run(env, APP, "brief", "daily", "synthetic", "1780000000", "1780000700", "bundle", "--observations", ok=False)

        run(env, APP, "schedule", "fixture-brief", "report", "daily", "synthetic", "5")
        run(env, APP, "schedule", "fixture-brief", "report", "daily", "synthetic", "5", ok=False)
        run(env, APP, "schedule", "invalid-job", "report", "daily", "external", "5", ok=False)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: json.loads(run(env, APP, "jobs-tick")), range(2)))
        assert sorted(r["status"] for r in results) == ["completed","idle"]
        snapshot = next(r["id"] for r in results if r["status"] == "completed")
        assert json.loads(run(env, APP, "job-result", str(snapshot)))["findings"]
        saved_bundle = json.loads(run(env, APP, "job-result", str(snapshot), "bundle"))
        review_manifest = json.loads(run(env, APP, "job-result", str(snapshot), "packwrite"))
        review_files = {item["path"]: item["content"] for item in review_manifest["files"]}
        assert set(review_files) == {
            "agent/MASTER.md", "agent/TODO.md", "agent/HANDOFF.md", "agent/DECISIONS.md", "agent/REVIEW_CHECKLIST.md",
            "agent/DEEPSEEK_START.md", "agent/CODEX_REVIEW_PROMPT.md", "agent/phases/01-review.md",
        }
        assert f"- Report SHA-256 {saved_bundle['digest']}\n" in review_files["agent/MASTER.md"]
        assert "lab-gateway" not in json.dumps(review_manifest)
        run(env, APP, "job-enable", "fixture-brief", "off")
        run(env, APP, "schedule", "verify-workstation", "verify", "5")
        with sqlite3.connect(state / "overwatch.sqlite") as database:
            database.execute("INSERT INTO job_runs(name,kind,report_kind,source,started,deadline,status) VALUES('verify-workstation','verify','','local',1,2,'running')")
        with subprocess.Popen([APP, "collect"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as worker:
            try:
                for _ in range(50):
                    history = json.loads(run(env, APP, "job-runs", "verify-workstation"))
                    if history and history[0]["status"] == "completed":
                        break
                    time.sleep(0.1)
                else:
                    raise AssertionError("Collector did not execute workflow")
            finally:
                worker.terminate()
                worker.wait(timeout=13)
        assert [item["status"] for item in history] == ["completed", "interrupted"]
        result = json.loads(run(env, APP, "job-result", str(history[0]["id"])))
        assert result["scope"] == "latest-at-most-1024-retained-local-observations"
        run(env, APP, "schedule", "fixture-sensor-health", "sensor-diagnostics", "5")
        sensor_run = json.loads(run(env, APP, "jobs-tick"))
        assert sensor_run["name"] == "fixture-sensor-health" and sensor_run["status"] == "completed"
        run(env, APP, "job-enable", "fixture-sensor-health", "off")
        run(env, APP, "schedule", "fixture-baseline", "baseline-evaluation", "synthetic", "5")
        baseline_run = json.loads(run(env, APP, "jobs-tick"))
        assert baseline_run["name"] == "fixture-baseline" and baseline_run["status"] == "completed"
        run(env, APP, "job-enable", "fixture-baseline", "off")
        run(env, APP, "availability", "sensor", "fixture-sensor", "60", "3")
        run(env, APP, "schedule", "fixture-availability", "asset-availability", "sensor", "5")
        availability_run = json.loads(run(env, APP, "jobs-tick"))
        assert availability_run["name"] == "fixture-availability" and availability_run["status"] == "completed"
        run(env, APP, "job-enable", "fixture-availability", "off")
        run(env, APP, "alert-webhook", "enable", "18725", "/fixture", "synthetic", "4")
        run(env, APP, "schedule", "fixture-digest", "notification-digest", "synthetic", "5")
        notification_run = json.loads(run(env, APP, "jobs-tick"))
        assert notification_run["name"] == "fixture-digest" and notification_run["status"] == "completed"
        run(env, APP, "alert-webhook", "disable")
        backup = root / "snapshot.sqlite"
        run(env, APP, "backup", str(backup))
        restored = dict(env, OVERWATCH_STATE=str(root / "restored"))
        assert json.loads(run(restored, APP, "restore", str(backup))) == {"verified": 36}
        from_future = root / "future.sqlite"
        shutil.copyfile(backup, from_future)
        with sqlite3.connect(from_future) as database:
            current_version = database.execute("PRAGMA user_version").fetchone()[0]
            database.execute(f"PRAGMA user_version={current_version + 1}")
        unsupported = dict(env, OVERWATCH_STATE=str(root / "unsupported"))
        run(unsupported, APP, "restore", from_future, ok=False)
        assert not Path(unsupported["OVERWATCH_STATE"]).exists()
        run(restored, APP, "restore", str(backup), ok=False)
        bad_workflow = root / "bad-workflow.sqlite"
        shutil.copyfile(backup, bad_workflow)
        with sqlite3.connect(bad_workflow) as database:
            database.execute("UPDATE job_runs SET result='{}' WHERE id=?", (snapshot,))
        bad_state = dict(env, OVERWATCH_STATE=str(root / "bad-workflow-state"))
        run(bad_state, APP, "restore", str(bad_workflow), ok=False)
        assert not Path(bad_state["OVERWATCH_STATE"]).exists()
        schema_ten = root / "schema-ten.sqlite"
        shutil.copyfile(backup, schema_ten)
        with sqlite3.connect(schema_ten) as database:
            drop_event_schema(database)
            database.executescript("DROP TABLE bluetooth_equipment; PRAGMA user_version=10;")
        v10_upgrade = dict(env, OVERWATCH_STATE=str(root / "v10-upgrade"))
        assert json.loads(run(v10_upgrade, APP, "restore", str(schema_ten))) == {"verified": 36}
        assert json.loads(run(v10_upgrade, APP, "bluetooth-equipment")) == []
        schema_nine = root / "schema-nine.sqlite"
        shutil.copyfile(backup, schema_nine)
        with sqlite3.connect(schema_nine) as database:
            drop_event_schema(database)
            database.executescript("DROP TABLE bluetooth_equipment; DROP TRIGGER topology_dependency_added; DROP TRIGGER topology_dependency_removed; DROP TABLE asset_dependency_events; DROP TABLE topology_history; PRAGMA user_version=9;")
        v9_upgrade = dict(env, OVERWATCH_STATE=str(root / "v9-upgrade"))
        assert json.loads(run(v9_upgrade, APP, "restore", str(schema_nine))) == {"verified": 36}
        upgraded_graph = json.loads(run(v9_upgrade, APP, "topology", "registry", "authorized-lab"))
        assert upgraded_graph["edges"][0]["recorded_at"] == upgraded_graph["dependency_history_from"]
        schema_eight = root / "schema-eight.sqlite"
        shutil.copyfile(backup, schema_eight)
        with sqlite3.connect(schema_eight) as database:
            drop_event_schema(database)
            database.executescript("DROP TABLE bluetooth_equipment; DROP TRIGGER topology_dependency_added; DROP TRIGGER topology_dependency_removed; DROP TABLE asset_dependency_events; DROP TABLE topology_history; DROP TABLE hypothesis_revisions; DROP TABLE correlation_policy; DROP TABLE asset_dependencies; DROP INDEX observation_correlation; PRAGMA user_version=8;")
            row = database.execute("SELECT evidence FROM findings WHERE id=29").fetchone()
            evidence = json.loads(row[0])
            evidence.pop("correlation")
            database.execute("UPDATE findings SET evidence=? WHERE id=29", (json.dumps(evidence),))
        v8_upgrade = dict(env, OVERWATCH_STATE=str(root / "v8-upgrade"))
        assert json.loads(run(v8_upgrade, APP, "restore", str(schema_eight))) == {"verified": 36}
        legacy = json.loads(run(v8_upgrade, APP, "hypotheses", "synthetic", "29"))
        assert legacy["correlation"] is None and legacy["hypotheses"] == []
        schema_seven = root / "schema-seven.sqlite"
        shutil.copyfile(backup, schema_seven)
        with sqlite3.connect(schema_seven) as database:
            drop_event_schema(database)
            database.executescript("DROP TABLE bluetooth_equipment; DROP TRIGGER topology_dependency_added; DROP TRIGGER topology_dependency_removed; DROP TABLE asset_dependency_events; DROP TABLE topology_history; DROP TABLE hypothesis_revisions; DROP TABLE correlation_policy; DROP TABLE asset_dependencies; DROP INDEX observation_correlation; DROP TABLE baseline_members; DROP TABLE baseline_versions; PRAGMA user_version=7;")
        v7_upgrade = dict(env, OVERWATCH_STATE=str(root / "v7-upgrade"))
        assert json.loads(run(v7_upgrade, APP, "restore", str(schema_seven))) == {"verified": 36}
        assert json.loads(run(v7_upgrade, APP, "init"))["schema"] == 41
        series = ["synthetic", "wifi", "local", "lab-gateway", "signal"]
        run(v7_upgrade, APP, "baseline-approve", *series, "0", "168", "6", "all")
        baseline = json.loads(run(v7_upgrade, APP, "baseline", *series, "1780000481"))
        assert baseline["current"]["minimum"] == 6 and baseline["previous"]["id"] == 0
        assert json.loads(run(v7_upgrade, APP, "finding-replay", "25"))["status"] == "reproduced"
        schema_three = root / "schema-three.sqlite"
        shutil.copyfile(backup, schema_three)
        with sqlite3.connect(schema_three) as database:
            drop_event_schema(database)
            database.executescript("DROP TABLE bluetooth_equipment; DROP TRIGGER topology_dependency_added; DROP TRIGGER topology_dependency_removed; DROP TABLE asset_dependency_events; DROP TABLE topology_history; DROP TABLE hypothesis_revisions; DROP TABLE correlation_policy; DROP TABLE asset_dependencies; DROP INDEX observation_correlation; DROP TABLE baseline_members; DROP TABLE baseline_versions; DROP TABLE router_snapshots; DROP TABLE router_profiles; DROP TABLE observation_rollups; DROP TABLE sensors; DROP TRIGGER IF EXISTS digest_authorization_created; DROP TRIGGER IF EXISTS digest_authorization_changed; DROP TRIGGER IF EXISTS digest_authorization_removed; DROP TABLE job_runs; DROP TABLE jobs; PRAGMA user_version=3;")
            finding_id = database.execute("SELECT min(id) FROM findings").fetchone()[0]
            database.execute("INSERT INTO finding_reviews(finding_id,recorded_at,action,value) VALUES(?,?,?,?)",
                             (finding_id, int(time.time()), "state", "dismissed"))
        v3_upgrade = dict(env, OVERWATCH_STATE=str(root / "v3-upgrade"))
        assert json.loads(run(v3_upgrade, APP, "restore", str(schema_three))) == {"verified": 36}
        assert json.loads(run(v3_upgrade, APP, "synthetic-report"))["findings"][0]["state"] == "dismissed"
        assert len(json.loads(run(v3_upgrade, APP, "finding-reviews", str(finding_id)))) == 1
        previous = root / "previous.sqlite"
        shutil.copyfile(backup, previous)
        with sqlite3.connect(previous) as database:
            drop_event_schema(database)
            database.executescript("DROP TABLE bluetooth_equipment; DROP TRIGGER topology_dependency_added; DROP TRIGGER topology_dependency_removed; DROP TABLE asset_dependency_events; DROP TABLE topology_history; DROP TABLE hypothesis_revisions; DROP TABLE correlation_policy; DROP TABLE asset_dependencies; DROP INDEX observation_correlation; DROP TABLE baseline_members; DROP TABLE baseline_versions; DROP TABLE router_snapshots; DROP TABLE router_profiles; DROP TABLE observation_rollups; DROP TABLE sensors; DROP TRIGGER IF EXISTS digest_authorization_created; DROP TRIGGER IF EXISTS digest_authorization_changed; DROP TRIGGER IF EXISTS digest_authorization_removed; DROP TABLE job_runs; DROP TABLE jobs; DROP TABLE finding_reviews; DROP TABLE alerts; DROP TABLE alert_policy; PRAGMA user_version=1;")
            database.create_function("unixepoch", 0, lambda: int(time.time()))
            database.execute("UPDATE findings SET state='acknowledged' WHERE id=(SELECT min(id) FROM findings)")
        upgraded = dict(env, OVERWATCH_STATE=str(root / "upgraded"))
        assert json.loads(run(upgraded, APP, "restore", str(previous))) == {"verified": 36}
        assert len(json.loads(run(upgraded, APP, "alert-policy"))) == 4
        legacy_findings = json.loads(run(upgraded, APP, "synthetic-report"))["findings"]
        assert legacy_findings[0]["state"] == "acknowledged"
        assert len(json.loads(run(upgraded, APP, "finding-reviews", str(legacy_findings[0]["id"])))) == 1
        with sqlite3.connect(backup) as database:
            database.execute("UPDATE observations SET value=value+1 WHERE seq=1")
        rejected = dict(env, OVERWATCH_STATE=str(root / "rejected"))
        run(rejected, APP, "restore", str(backup), ok=False)
        assert not Path(rejected["OVERWATCH_STATE"]).exists()

        for scope in ("8.8.8.8/32", "10.12.0.0/15", "169.254.1.1/32"):
            denied = json.loads(run(env, APP, "schedule", "fixture-denied", "inventory-scan", scope, "5", ok=False))
            assert denied == {"error": "inventory-scope-invalid"}
        run(env, APP, "schedule", "fixture-inventory", "inventory-scan", "192.168.222.99/32", "5")
        duplicate = json.loads(run(env, APP, "schedule", "fixture-duplicate", "inventory-scan", "192.168.222.099/32", "5", ok=False))
        assert duplicate == {"error": "duplicate-or-capacity"}
        job_list = json.loads(run(env, APP, "jobs"))
        inventory_job = next(job for job in job_list if job["name"] == "fixture-inventory")
        assert (inventory_job["scan_scope"], inventory_job["permission"]) == (
            "192.168.222.99/32", "authorized-local-neighbor-cache")
        inventory_run = json.loads(run(env, APP, "jobs-tick"))
        assert inventory_run["name"] == "fixture-inventory" and inventory_run["status"] == "completed"
        run(env, APP, "job-enable", "fixture-inventory", "off")

        record_progress(progress, "authenticated-dashboard-api", started_at)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env["OVERWATCH_PORT"] = str(port)
        base = f"http://127.0.0.1:{port}"
        with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
            try:
                for _ in range(60):
                    try:
                        dashboard = expect(base, "/", 200)
                        assert b"Command Center" in dashboard
                        break
                    except urllib.error.URLError:
                        time.sleep(0.05)
                else:
                    raise RuntimeError("dashboard did not start")
                assert dashboard.count(b"<script ") == 1 and b'<script defer src="/dashboard.js"></script>' in dashboard
                assert b'id="demo-workspace-notice" class="note" hidden' in dashboard
                assert b'value="synthetic" selected' not in dashboard
                scripts = expect(base, "/dashboard.js", 200)
                assert all(path.read_bytes() in scripts for path in (ROOT / "ui").glob("*.js"))
                expect(base, "/api/v1/modules", 401)
                interface_path = "/api/v1/module-interface"
                interface_options = "/api/v1/module-interfaces?id=wifi"
                interface_change = b'{"id":"wifi","interface":"en0"}'
                expect(base, interface_options, 401)
                expect(base, "/api/v1/module-interfaces?id=bluetooth", 404, key)
                expect(base, interface_options + "&until=1", 400, key)
                expect(base, interface_path, 401, data=interface_change)
                expect(base, interface_path + "?source=sensor", 400, key, interface_change)
                expect(base, interface_path + "?until=1", 400, key, interface_change)
                expect(base, interface_path, 400, key, b'{"id":"wifi","interface":"device/name"}')
                expect(base, interface_path, 404, key, b'{"id":"bluetooth","interface":"en0"}')
                expect(base, interface_path, 200, key, interface_change)
                assert next(row for row in expect(base, "/api/v1/modules", 200, key) if row["id"] == "wifi")["adapter_interface"] == "en0"
                assert any(row["detail"] == "module-interface" for row in expect(base, "/api/v1/timeline?source=local&module=wifi", 200, key))
                expect(base, interface_path, 200, key, b'{"id":"wifi","interface":null}')
                identity_path = "/api/v1/module-identity-policy"
                identity_change = b'{"id":"wifi","policy":"aggregate-only"}'
                expect(base, identity_path, 401, data=identity_change)
                expect(base, identity_path + "?source=sensor", 400, key, identity_change)
                expect(base, identity_path + "?until=1", 400, key, identity_change)
                expect(base, identity_path, 400, key, b'{"id":"network","policy":"aggregate-only"}')
                expect(base, identity_path, 200, key, identity_change)
                expect(base, identity_path, 200, key, identity_change)
                wifi = next(row for row in expect(base, "/api/v1/modules", 200, key) if row["id"] == "wifi")
                assert wifi["identity_policy"] == "aggregate-only"
                events = expect(base, "/api/v1/timeline?source=local&module=wifi", 200, key)
                assert sum(row["detail"] == "module-identity-policy" for row in events) == 1
                expect(base, identity_path, 200, key, b'{"id":"wifi","policy":"authorized"}')
                poll_limits_path = "/api/v1/module-poll-limits"
                limits = b'{"id":"wifi","timeout_ms":3000,"output_bytes":null}'
                expect(base, poll_limits_path, 401, data=limits)
                expect(base, poll_limits_path + "?source=sensor", 400, key, limits)
                expect(base, poll_limits_path + "?until=1", 400, key, limits)
                expect(base, poll_limits_path, 400, key, b'{"id":"wifi","timeout_ms":3000,"output_bytes":8192}')
                expect(base, poll_limits_path, 200, key, limits)
                wifi = next(row for row in expect(base, "/api/v1/modules", 200, key) if row["id"] == "wifi")
                assert wifi["poll_timeout_ms"] == 3000 and wifi["poll_output_bytes"] is None
                assert any(row["detail"] == "module-poll-limits" for row in expect(base, "/api/v1/timeline?source=local&module=wifi", 200, key))
                expect(base, poll_limits_path, 200, key, b'{"id":"wifi","timeout_ms":null,"output_bytes":null}')
                observation_policy = "/api/v1/module-observations"
                update = b'{"id":"wifi","metrics":["noise","signal"]}'
                expect(base, observation_policy, 401)
                expect(base, observation_policy + "?source=sensor", 400, key)
                expect(base, observation_policy, 401, data=update)
                expect(base, observation_policy + "?until=1", 400, key, update)
                expect(base, observation_policy, 400, key, b'{"id":"wifi","metrics":["interfaces_up"]}')
                expect(base, observation_policy, 404, key, b'{"id":"absent","metrics":null}')
                expect(base, observation_policy, 200, key, update)
                assert next(row for row in expect(base, observation_policy, 200, key) if row["id"] == "wifi")["metrics"] == ["signal", "noise"]
                assert any(row["detail"] == "module-observation-types" for row in expect(base, "/api/v1/timeline?source=local&module=wifi", 200, key))
                expect(base, observation_policy, 200, key, b'{"id":"wifi","metrics":null}')
                log_policy = "/api/v1/module-log"
                log_change = b'{"id":"radio","level":"error"}'
                expect(base, log_policy, 401, data=log_change)
                expect(base, log_policy + "?until=1", 400, key, log_change)
                expect(base, log_policy + "?source=sensor", 400, key, log_change)
                expect(base, log_policy, 400, key, b'{"id":"radio","level":"trace"}')
                expect(base, log_policy, 404, key, b'{"id":"absent","level":"error"}')
                expect(base, log_policy, 200, key, log_change)
                assert next(row for row in expect(base, "/api/v1/modules", 200, key) if row["id"] == "radio")["log_level"] == "error"
                assert any(row["detail"] == "module-log-level" for row in expect(base, "/api/v1/timeline?source=local&module=radio", 200, key))
                expect(base, log_policy, 200, key, b'{"id":"radio","level":null}')
                intelligence_path = "/api/v1/module-intelligence"
                change_mode = json.dumps({"id": "radio", "mode": "rules"}).encode()
                expect(base, intelligence_path, 401, data=change_mode)
                expect(base, intelligence_path + "?source=sensor", 400, key, change_mode)
                expect(base, intelligence_path + "?until=1", 400, key, change_mode)
                expect(base, intelligence_path, 400, key, b'{"id":"radio","mode":"absent"}')
                expect(base, intelligence_path, 404, key, b'{"id":"absent","mode":"full"}')
                expect(base, intelligence_path, 200, key, change_mode)
                assert next(row for row in expect(base, "/api/v1/modules", 200, key) if row["id"] == "radio")["intelligence"] == "rules"
                assert any(row["detail"] == "module-intelligence" for row in expect(base, "/api/v1/timeline?source=local&module=radio", 200, key))
                expect(base, intelligence_path, 200, key, b'{"id":"radio","mode":"full"}')
                policy_path = "/api/v1/module-retention"
                expect(base, policy_path, 401)
                expect(base, policy_path + "?effective=1", 401)
                expect(base, policy_path + "?until=1", 400, key)
                expect(base, policy_path + "?source=sensor", 400, key)
                expect(base, policy_path + "?effective=invalid", 400, key)
                policy = {"id": "radio", "raw_days": 3, "raw_rows": 500, "hourly_days": 0, "daily_days": None}
                expect(base, policy_path, 401, data=json.dumps(policy).encode())
                expect(base, policy_path + "?until=1", 400, key, json.dumps(policy).encode())
                expect(base, policy_path, 400, key, json.dumps(dict(policy, raw_rows=0)).encode())
                expect(base, policy_path, 400, key, json.dumps(dict(policy, raw_days=True)).encode())
                expect(base, policy_path, 404, key, json.dumps(dict(policy, id="unknown")).encode())
                expect(base, policy_path, 200, key, json.dumps(policy).encode())
                assert policy in expect(base, policy_path, 200, key)
                resolved = expect(base, policy_path + "?effective=1", 200, key)
                assert resolved["schema"] == "overwatch.effective-retention/v1"
                radio_policy = next(row for row in resolved["modules"] if row["id"] == "radio")
                assert radio_policy["effective"] == {
                    "raw_days": min(3, resolved["workstation"]["raw_days"]),
                    "module_raw_rows": 500, "hourly_days": 0, "daily_days": resolved["workstation"]["daily_days"],
                }
                timeline = expect(base, "/api/v1/timeline?source=local&module=radio", 200, key)
                assert any(event["detail"] == "module-retention" and event["module"] == "radio" for event in timeline)
                expect(base, policy_path, 200, key, json.dumps(dict.fromkeys(policy, None) | {"id": "radio"}).encode())
                matrix_route = "/api/v1/availability-history"
                expect(base, matrix_route, 401)
                expect(base, matrix_route + "?source=unknown", 400, key)
                expect(base, matrix_route + "?since=12&until=11", 400, key)
                expect(base, matrix_route + "?until=20000000000", 400, key)
                matrix = expect(base, matrix_route + "?source=local&since=0", 200, key)
                assert matrix["bucket_count"] == 12 and matrix["range_limited"]
                assert len(matrix["rows"]) == 1 and matrix["rows"][0]["label"] == "Fixture desk keyboard"
                assert matrix["rows"][0]["cells"] == [] and registered_uuid not in json.dumps(matrix)
                assert expect(base, matrix_route + "?source=synthetic", 200, key)["rows"] == []
                assert expect(base, matrix_route + "?source=local&module=wifi", 200, key)["rows"] == []
                assert expect(base, matrix_route + "?source=local&until=1", 200, key)["rows"] == []
                expect(base, "/api/v1/reports", 401)
                expect(base, "/api/v1/diagnostic-events", 401)
                expect(base, "/api/v1/diagnostic-events?source=synthetic", 400, key)
                expect(base, "/api/v1/diagnostic-events?level=trace", 400, key)
                expect(base, "/api/v1/diagnostic-events?level=warn", 200, key)
                expect(base, "/api/v1/diagnostics", 401)
                expect(base, "/api/v1/diagnostics?source=synthetic", 400, key)
                expect(base, "/api/v1/diagnostics?until=1", 400, key)
                diagnostics = expect(base, "/api/v1/diagnostics?source=sensor&module=wifi", 200, key)
                assert diagnostics["source"] == "sensor" and diagnostics["module"] == "wifi"
                assert diagnostics["observations"]["accepted_last_minute"] == 0
                assert diagnostics["storage"]["pages"] > 0 and "proof" not in str(diagnostics)
                expect(base, "/api/v1/dashboard-layouts", 401)
                expect(base, "/api/v1/dashboard-layouts", 401, data=b'{}')
                expect(base, "/api/v1/dashboard-layouts", 400, key, data=b'{}')
                assert expect(base, "/api/v1/dashboard-layouts", 200, key) == {"revision": 0, "preferences": None}
                asset_path = "/api/v1/asset?id=fixture-ap"
                expect(base, asset_path, 401)
                expect(base, asset_path + "&source=synthetic", 400, key)
                expect(base, asset_path + "&until=1", 404, key)
                original = expect(base, asset_path, 200, key)
                correction = json.dumps({"revision": original["revision"], "reason": "Correct equipment profile",
                                         "profile": {"manufacturer": "Fixture Works", "sensors": ["fixture-sensor"],
                                                     "network_identifiers": ["local-only-asset-id"], "tags": ["test-ap"]}}).encode()
                expect(base, asset_path, 401, data=correction)
                expect(base, asset_path + "&until=1", 400, key, correction)
                expect(base, asset_path + "&until=", 400, key, correction)
                expect(base, asset_path, 200, key, correction)
                expect(base, asset_path, 409, key, correction)
                current_asset = expect(base, asset_path, 200, key)
                assert current_asset["profile"]["manufacturer"] == "Fixture Works" and len(current_asset["history"]) == 2
                route = "/api/v1/timeline?kind=operational&asset=fixture-ap&scope=authorized-lab&tag=test-ap"
                expect(base, route, 401)
                scoped_events = expect(base, route, 200, key)
                assert {event["subject"] for event in scoped_events} == {"fixture-ap"}
                assert any(event["detail"] == "asset-revised" for event in scoped_events)
                assert expect(base, route + "&source=synthetic", 200, key) == []
                assert expect(base, route + "&until=1", 200, key) == []
                for invalid in ("asset=%2f", "scope=%2f", "tag=%2f"):
                    expect(base, "/api/v1/timeline?" + invalid, 400, key)
                assert expect(base, route.replace("scope=authorized-lab", "scope=other"), 200, key) == []
                assert "local-only-asset-id" not in json.dumps(expect(base, "/api/v1/assets?scope=authorized-lab", 200, key))
                new_asset = b'{"id":"api-test-asset","label":"API test asset","category":"camera","scope":"api-fixture"}'
                expect(base, "/api/v1/assets", 401, data=new_asset)
                expect(base, "/api/v1/assets", 201, key, new_asset)
                expect(base, "/api/v1/assets", 409, key, new_asset)
                evidence_change = json.dumps({"action": "link", "digest": "0" * 64, "reason": "Missing sample"}).encode()
                expect(base, "/api/v1/asset-evidence?id=fixture-ap", 401, data=evidence_change)
                expect(base, "/api/v1/asset-evidence?id=fixture-ap", 404, key, evidence_change)
                baseline_path = "/api/v1/baseline?source=synthetic&module=wifi&sensor=local&subject=lab-gateway&metric=signal"
                fixture_point = "&at=1780000481"
                expect(base, baseline_path, 401)
                approve = b'{"action":"approve","version":0,"hours":168,"minimum":5,"calendar":"all"}'
                expect(base, baseline_path, 401, data=approve)
                expect(base, baseline_path + "&until=1780000700", 400, key, approve)
                expect(base, baseline_path, 400, key, b'{"action":"approve","version":0,"hours":0,"minimum":5,"calendar":"all"}')
                assert expect(base, baseline_path + fixture_point, 200, key)["current"]["id"] == 0
                expect(base, baseline_path, 200, key, approve)
                expect(base, baseline_path, 409, key, approve)
                current_baseline = expect(base, baseline_path + fixture_point, 200, key)
                assert current_baseline["current"]["action"] == "approve" and current_baseline["current"]["maturity"] == "ready"
                assert current_baseline["previous"]["id"] == 0 and len(current_baseline["versions"]) == 1
                profile = current_baseline["current"]["statistics"]
                assert profile["status"] == "ready" and profile["method"] == "baseline-profile-v1" and profile["unit"] == "dBm"
                assert len(profile["sample_digests"]) == current_baseline["current"]["sample_count"]
                assert profile["p10"] <= profile["median"] <= profile["p90"] and profile["last_ts"] < 1780000481
                baseline_cli = json.loads(run(env, APP, "baseline", "synthetic", "wifi", "local", "lab-gateway", "signal", "1780000481"))
                assert baseline_cli["current"]["statistics"] == profile
                assert expect(base, f"/api/v1/evidence?source=synthetic&digest={profile['sample_digests'][0]}", 200, key)["verified"]
                historical_baseline = expect(base, baseline_path + fixture_point + "&until=1780000700", 200, key)
                assert historical_baseline["current"]["id"] == 0
                assert any(row["detail"] == "baseline-approve:signal"
                           for row in expect(base, "/api/v1/timeline?source=synthetic&module=wifi", 200, key))
                expect(base, "/api/v1/routers", 401)
                router, = expect(base, "/api/v1/routers", 200, key)
                assert router["id"] == "floor-test" and router["neighbor_policy"] == "gateway-only"
                neighbor_path = "/api/v1/router-neighbor-policy"
                neighbor_change = b'{"id":"floor-test","policy":"scoped-neighbors"}'
                expect(base, neighbor_path, 401, data=neighbor_change)
                expect(base, neighbor_path + "?source=synthetic", 400, key, neighbor_change)
                expect(base, neighbor_path + "?until=1", 400, key, neighbor_change)
                expect(base, neighbor_path, 404, key, b'{"id":"missing","policy":"gateway-only"}')
                expect(base, neighbor_path + "?source=router", 200, key, neighbor_change)
                expect(base, neighbor_path, 200, key, neighbor_change)
                events = expect(base, "/api/v1/timeline?source=router&module=network", 200, key)
                assert sum(row["detail"] == "router-neighbor-policy" for row in events) == 1
                expect(base, neighbor_path, 200, key, b'{"id":"floor-test","policy":"gateway-only"}')
                assert expect(base, "/api/v1/router-history?id=unregistered", 200, key) == []
                expect(base, "/api/v1/bluetooth-equipment", 401)
                expect(base, "/api/v1/bluetooth-equipment?source=synthetic", 400, key)
                expect(base, "/api/v1/bluetooth-equipment?id=missing", 404, key)
                expect(base, "/api/v1/bluetooth-equipment?id=invalid%2Fid", 400, key)
                devices = expect(base, "/api/v1/bluetooth-equipment", 200, key)
                assert [device["id"] for device in devices] == ["desk"]
                assert registered_uuid not in json.dumps(devices) and "peripheral" not in devices[0]
                assert expect(base, "/api/v1/bluetooth-equipment?until=1780000700", 200, key) == []
                assert expect(base, "/api/v1/bluetooth-equipment?id=desk", 200, key)["observations"] == []
                expect(base, "/api/v1/wifi", 401)
                signal = b'{"id":"no-such-equipment"}'
                signal_path = "/api/v1/bluetooth-signal"
                expect(base, signal_path, 401, data=signal)
                expect(base, signal_path + "?until=0", 400, key, signal)
                expect(base, signal_path + "?source=sensor", 400, key, signal)
                expect(base, signal_path, 400, key, b'{"id":"speaker","peripheral":"hidden"}')
                expect(base, signal_path, 404, key, signal)
                survey_path = "/api/v1/wifi-survey"
                expect(base, survey_path, 401)
                for rejected in ("source=synthetic", "since=0", "until=0", "mode=scan", "interface=en0"):
                    expect(base, f"{survey_path}?{rejected}", 400, key)
                survey = expect(base, survey_path, 200, key)
                assert survey["schema"] == "overwatch.wifi-survey/v1" and survey["mode"] == "cache"
                assert set(survey) == {"schema", "mode", "status", "interface", "source", "read_at", "discarded_records", "channels"}
                assert all(set(row) == {"band", "channel", "primary_mhz", "records"} for row in survey["channels"])
                expect(base, "/api/v1/wifi?band=4", 400, key)
                expect(base, "/api/v1/wifi?source=router", 400, key)
                expect(base, "/api/v1/wifi?since=0", 400, key)
                legacy_wifi = "/api/v1/wifi?source=synthetic&sensor=local&subject=lab-gateway"
                report_wifi = expect(base, legacy_wifi, 200, key)
                assert len(report_wifi["samples"]) == 9 and report_wifi["channels"] == []
                assert expect(base, legacy_wifi + "&band=5", 200, key)["samples"] == []
                assert len(expect(base, legacy_wifi + "&until=1780000120", 200, key)["samples"]) == 3
                receivers_path = "/api/v1/radio/receivers"
                expect(base, receivers_path, 401)
                expect(base, receivers_path + "?source=synthetic", 400, key)
                expect(base, receivers_path + "?since=1780000000", 400, key)
                receivers = expect(base, receivers_path + "?source=local", 200, key)
                assert receivers["live_sampling"] is False
                if receivers["status"] == "adapter-unavailable":
                    assert set(receivers) == {"status", "live_sampling"}
                else:
                    assert set(receivers) == {"status", "rtl_candidates", "airspy_candidates", "live_sampling"}
                    assert receivers["status"] in {"usb-query-unavailable", "no-known-rtl-usb-id",
                                                   "possible-rtl-receiver", "possible-airspy-receiver"}
                    assert all(isinstance(receivers[name], int) and receivers[name] >= 0
                               for name in ("rtl_candidates", "airspy_candidates"))
                expect(base, "/api/v1/radio/replay", 401)
                spectrum = expect(base, "/api/v1/radio/replay", 200, key)
                assert spectrum["source"] == "synthetic" and len(spectrum["frames"]) == 18
                assert spectrum["fixture_sha256"] == hashlib.sha256((ROOT / "fixtures/spectrum.json").read_bytes()).hexdigest()
                assert json.loads(run(env, APP, "radio-replay")) == spectrum
                radio_evidence = "/api/v1/radio/evidence"
                scope = "?source=synthetic&since=1780000030&until=1780000090"
                expect(base, radio_evidence + scope, 401)
                expect(base, radio_evidence + "?source=router", 400, key)
                expect(base, radio_evidence + "?source=synthetic&until=0", 404, key)
                bundle = expect(base, radio_evidence + scope, 200, key)
                isolated = dict(env, OVERWATCH_STATE=str(root / "absent-radio-state"))
                assert json.loads(run(isolated, APP, "radio-evidence", "synthetic", "1780000030", "1780000090")) == bundle
                path = root / "synthetic-radio.json"
                path.write_text(json.dumps(bundle))
                assert json.loads(run(isolated, APP, "radio-evidence-verify", path))["matching_frames"] == 3
                assert not Path(isolated["OVERWATCH_STATE"]).exists()
                raw = json.loads(bundle["evidence_json"])
                assert raw["fixture_json"].encode() == (ROOT / "fixtures/spectrum.json").read_bytes()
                raw["fixture_json"] += " "
                bundle["evidence_json"] = json.dumps(raw)
                bundle["sha256"] = hashlib.sha256(bundle["evidence_json"].encode()).hexdigest()
                path.write_text(json.dumps(bundle))
                assert not json.loads(run(isolated, APP, "radio-evidence-verify", path, ok=False))["verified"]
                expect(base, "/api/v1/topology", 401)
                expect(base, "/api/v1/topology?scope=wrong%2Fscope", 400, key)
                assert expect(base, "/api/v1/topology?scope=unregistered", 200, key)["nodes"] == []
                graph = expect(base, "/api/v1/topology?scope=authorized-lab", 200, key)
                assert len(graph["edges"]) == 1 and graph["edges"][0]["recorded_at"] == edge_from
                assert {row["health"] for row in graph["nodes"]} == {"awaiting-contact", "unverified"}
                router_graph = "/api/v1/topology?view=router&router=floor-test"
                assert expect(base, router_graph, 200, key)["snapshot_at"] == newest
                replay = expect(base, router_graph + f"&until={old}", 200, key)
                assert replay["snapshot_at"] == old
                assert {row["certainty"] for row in replay["edges"]} == {"reported", "inferred"}
                expect(base, router_graph + f"&snapshot=2&until={old}", 404, key)
                expect(base, "/api/v1/topology?view=router&router=unregistered", 404, key)
                expect(base, "/api/v1/desktop-proof?challenge=" + "a" * 64, 401)
                expect(base, "/api/v1/rollups", 401)
                assert expect(base, "/api/v1/rollups?source=synthetic&tier=hourly", 200, key) == []
                expect(base, "/api/v1/rollups?tier=minute", 400, key)
                expect(base, "/api/v1/sensors", 401)
                sensor = expect(base, "/api/v1/sensors", 200, key)[0]
                assert sensor["id"] == "fixture-sensor" and sensor["modules"] == ["network"] and "proof" not in sensor
                assert len(expect(base, "/api/v1/report-types", 200, key)) == 12
                expect(base, "/api/v1/reports?source=external&since=1780000000&until=1780000700", 400, key)
                report_selector = "kind=daily&source=synthetic&since=1780000000&until=1780000700"
                report_route = "/api/v1/reports?" + report_selector
                request = urllib.request.Request(base + report_route, headers={"X-Overwatch-Key": key})
                with urllib.request.urlopen(request, timeout=5) as response:
                    original = response.read()
                    snapshot_token = response.headers["X-Overwatch-Report-Snapshot"]
                report = json.loads(original)
                assert len(report["measurements"]) == 4
                assert snapshot_token == f"{report['generated_at']}.{hashlib.sha256(original).hexdigest()}"
                token_route = report_route + "&snapshot=" + snapshot_token
                expect(base, token_route, 401)
                assert expect(base, token_route, 200, key) == report
                frozen = expect(base, token_route + "&format=bundle", 200, key)
                assert frozen["payload_json"].encode() == original
                expect(base, report_route + "&snapshot=invalid", 400, key)
                expect(base, token_route.replace("kind=daily", "kind=weekly") + "&format=csv", 412, key)
                with sqlite3.connect(state / "overwatch.sqlite") as database:
                    seq, before = database.execute(
                        "SELECT seq,value FROM observations WHERE source='synthetic' AND ts >= 1780000000 "
                        "AND ts < 1780000700 ORDER BY seq LIMIT 1"
                    ).fetchone()
                    database.execute("UPDATE observations SET value=? WHERE seq=?", (before + 100, seq))
                try:
                    changed = expect(base, token_route + "&format=html", 412, key)
                    assert "Generate the report again" in changed["error"]
                finally:
                    with sqlite3.connect(state / "overwatch.sqlite") as database:
                        database.execute("UPDATE observations SET value=? WHERE seq=?", (before, seq))
                assert b"section,record,field,value" in expect(base, "/api/v1/reports?" + report_selector + "&format=csv", 200, key)
                expect(base, "/api/v1/reports?" + report_selector + "&format=bundle&observations=1", 400, key)
                evidence_selector = report_selector.replace("kind=daily", "kind=evidence")
                attached_route = "/api/v1/reports?" + evidence_selector + "&format=bundle&observations=1"
                expect(base, attached_route, 401)
                evidence_bundle = expect(base, attached_route, 200, key)
                assert json.loads(evidence_bundle["payload_json"])["observation_evidence"]["records"]
                api_jobs = expect(base, "/api/v1/jobs", 200, key)
                assert {row["name"] for row in api_jobs} == {row["name"] for row in job_list}
                assert next(row["scan_scope"] for row in api_jobs if row["name"] == "fixture-inventory") == "192.168.222.99/32"
                expect(base, "/api/v1/jobs?name=verify-workstation", 401)
                expect(base, "/api/v1/jobs?name=bad~name", 400, key)
                assert [row["status"] for row in expect(base, "/api/v1/jobs?name=verify-workstation", 200, key)] == ["completed", "interrupted"]
                assert expect(base, "/api/v1/jobs?name=missing-fixture", 200, key) == []
                assert expect(base, f"/api/v1/job-result?id={snapshot}", 200, key)["schema"] == "overwatch.report/v1"
                sensor_result = f"/api/v1/job-result?id={sensor_run['id']}"
                expect(base, sensor_result, 401)
                expect(base, sensor_result + "&format=csv", 400, key)
                diagnostics = expect(base, sensor_result, 200, key)
                assert diagnostics["schema"] == "overwatch.sensor-diagnostics/v1"
                assert diagnostics["sensors"][0]["id"] == "fixture-sensor" and diagnostics["counts"]["enrolled"] == 1
                baseline_result = f"/api/v1/job-result?id={baseline_run['id']}"
                expect(base, baseline_result, 401)
                expect(base, baseline_result + "&format=csv", 400, key)
                assessment = expect(base, baseline_result, 200, key)
                assert assessment["schema"] == "overwatch.baseline-evaluation/v1" and assessment["assessments"]
                availability_result = f"/api/v1/job-result?id={availability_run['id']}"
                expect(base, availability_result, 401)
                availability_receipt = expect(base, availability_result, 200, key)
                assert availability_receipt["schema"] == "overwatch.asset-availability/v1"
                assert availability_receipt["checks"][0]["subject"] == "fixture-sensor"
                digest_result = f"/api/v1/job-result?id={notification_run['id']}"
                expect(base, digest_result, 401)
                expect(base, digest_result + "&format=csv", 400, key)
                digest_receipt = expect(base, digest_result, 200, key)
                assert digest_receipt["schema"] == "overwatch.notification-digest/v1" and digest_receipt["delivery"] == "empty"
                inventory_result = f"/api/v1/job-result?id={inventory_run['id']}"
                expect(base, inventory_result, 401)
                expect(base, inventory_result + "&format=csv", 400, key)
                scan = expect(base, inventory_result, 200, key)
                assert scan["schema"] == "overwatch.inventory-scan/v1"
                assert scan["source"] == "local" and scan["method"] == "passive-ipv4-neighbor-cache"
                assert scan["scope"] == "192.168.222.99/32" and scan["neighbor_limit"] == 250
                assert all(row["address"] == "192.168.222.99" and set(row) == {"address", "interface", "evidence"}
                           for row in scan["neighbors"])
                expect(base, "/api/v1/modules", 401, "0" * 64)
                expect(base, "/api/v1/modules", 401, key, headers={"Origin": "https://example.invalid"})
                expect(base, "/api/v1/modules", 401, key, headers={"Host": "rebind.example.invalid"})
                assert len(expect(base, "/api/v1/modules", 200, key)) == 4
                expect(base, "/api/v1/modules", 400, key, b'{"id": "wifi"}')
                expect(base, "/api/v1/modules", 413, key, b" " * 1025)
                expect(base, "/api/v1/modules", 401, data=b'{}')
                expect(base, "/api/v1/modules", 400, key, b'{"id":"wifi","enabled":1,"interval_s":1}')
                expect(base, "/api/v1/modules", 200, key, b'{"id":"wifi","enabled":1,"interval_s":15}')
                expect(base, "/api/v1/modules", 200, key, b'{"id":"wifi","enabled":0,"interval_s":15}')
                expect(base, "/api/v1/observations?module=bad", 400, key)
                assert expect(base, "/api/v1/observations", 200, key) == []
                rows = expect(base, "/api/v1/observations?source=synthetic", 200, key)
                assert len(rows) == 36
                latest = "/api/v1/observations?source=synthetic&latest=1"
                empty = latest + "&sensor=unobserved-sensor"
                with concurrent.futures.ThreadPoolExecutor(4) as pool:
                    paths = [latest, empty] * 12
                    pages = list(pool.map(lambda path: expect(base, path, 200, key), paths))
                assert pages[::2] == [rows] * 12
                assert pages[1::2] == [[]] * 12
                digest = rows[0]["digest"]
                expect(base, f"/api/v1/evidence?digest={digest}", 404, key)
                expect(base, f"/api/v1/evidence?source=synthetic&digest={digest}", 401)
                evidence = expect(base, f"/api/v1/evidence?source=synthetic&digest={digest}", 200, key)
                assert evidence["verified"] and evidence["record"]["version"] == 2
                provenance = evidence["record"]["provenance"]
                assert (provenance["adapter_id"], provenance["collection_method"], provenance["authorized_scope"],
                        provenance["privacy_classification"]) == ("synthetic-replay", "fixture-replay", "fixture", "synthetic")
                findings = expect(base, "/api/v1/findings?source=synthetic", 200, key)
                assert len(findings) == 6
                summaries = expect(base, "/api/v1/findings?source=synthetic&summary=1", 200, key)
                for full, summary in zip(findings, summaries, strict=True):
                    measurements = json.loads(full["evidence"])
                    assert summary == {
                        **{name: value for name, value in full.items() if name != "evidence"},
                        "sample_count": measurements.get("sample_count"),
                        "related_deviation_count": len(measurements["related_deviations"]),
                    }
                expect(base, "/api/v1/findings", 200, key, json.dumps({"id": findings[0]["id"], "state": "resolved"}).encode())
                selected = findings[0]["id"]
                scoped = f"source=synthetic&id={selected}"
                detail = f"/api/v1/findings?{scoped}"
                expect(base, detail, 401)
                observed = next(row for row in rows if row["seq"] == selected)
                measurement = {name: observed[name] for name in ("value", "unit", "quality")}
                assert expect(base, detail, 200, key) == [{**findings[0], "state": "resolved", "measurement": measurement}]
                assert expect(base, detail + "&summary=1", 200, key) == [{**summaries[0], "state": "resolved"}]
                assert expect(base, f"/api/v1/findings?id={selected}", 200, key) == []
                assert expect(base, detail + "&until=1780000300", 200, key) == []
                expect(base, "/api/v1/findings?id=0", 400, key)
                expect(base, "/api/v1/findings?summary=2", 400, key)
                expect(base, f"/api/v1/finding-replay?id={selected}", 404, key)
                expect(base, f"/api/v1/finding-replay?{scoped}&samples=1", 401)
                expect(base, f"/api/v1/finding-replay?{scoped}&samples=2", 400, key)
                expect(base, f"/api/v1/finding-replay?{scoped}&samples=1&until=1780000300", 404, key)
                replay = expect(base, f"/api/v1/finding-replay?{scoped}", 200, key)
                assert replay["status"] == "reproduced" and "samples" not in replay
                plotted = expect(base, f"/api/v1/finding-replay?{scoped}&samples=1", 200, key)["samples"]
                assert plotted["source"] == "synthetic" and plotted["target"]["digest"] == replay["observation_digest"]
                inputs = plotted["baseline"]
                assert [row["digest"] for row in inputs] == replay["baseline_digests"]
                assert all(row["quality"] == "good" and row["ts"] < plotted["target"]["ts"] for row in inputs)
                assert sum(row["value"] for row in inputs)/len(inputs) == replay["recomputed"]["mean"]
                assert plotted["target"]["value"] - replay["recomputed"]["mean"] == replay["recomputed"]["delta"]
                assert expect(base, f"/api/v1/finding-reviews?{scoped}&until=1780000300", 200, key) == []
                related_id = next(row["id"] for row in findings if json.loads(row["evidence"])["correlation"]["links"])
                hypothesis_path = f"/api/v1/hypotheses?source=synthetic&id={related_id}"
                expect(base, hypothesis_path, 401)
                expect(base, f"/api/v1/hypotheses?source=local&id={related_id}", 404, key)
                hypotheses = expect(base, hypothesis_path, 200, key)
                assert len(hypotheses["hypotheses"]) == 2 and hypotheses["correlation"]["links"]
                correlation = hypotheses["correlation"]
                assert correlation["observation"]["source"] == "synthetic"
                assert all(link["available"] and correlation["observation"]["ts"]-link["ts"] == link["lag_seconds"]
                           for link in correlation["links"])
                proposal = hypotheses["hypotheses"][0]["current"]
                change = {field: proposal[field] for field in ("name", "statement", "missing", "validation", "resolution")}
                change.update(revision=0, supporting=[ref["digest"] for ref in proposal["supporting"]], contradicting=[])
                edit = json.dumps(change).encode()
                expect(base, hypothesis_path, 401, data=edit)
                expect(base, hypothesis_path + "&until=1780000700", 400, key, edit)
                expect(base, hypothesis_path, 200, key, edit)
                expect(base, hypothesis_path, 409, key, edit)
                assert len(expect(base, hypothesis_path, 200, key)["hypotheses"][0]["revisions"]) == 2
                assert len(expect(base, hypothesis_path + "&until=1780000700", 200, key)["hypotheses"][0]["revisions"]) == 1
                review = {"id": selected, "action": "state", "value": "false-positive"}
                expect(base, "/api/v1/finding-reviews", 404, key, json.dumps(review).encode())
                expect(base, f"/api/v1/finding-reviews?{scoped}&until=1780004000", 400, key, json.dumps(review).encode())
                expect(base, f"/api/v1/finding-reviews?{scoped}", 200, key, json.dumps(review).encode())
                states = expect(base, f"/api/v1/finding-reviews?{scoped}", 200, key)
                assert [row["value"] for row in states] == ["resolved", "false-positive"]
                replay = expect(base, "/api/v1/findings?source=synthetic&until=1780000700&module=wifi", 200, key)
                past = next(row for row in replay if row["id"] == selected)
                assert past["state"] == "open" and past["later_review"] == 1
                events = expect(base, "/api/v1/timeline?source=synthetic&until=1780000700", 200, key)
                assert len(events) == 6 and all(row["kind"] == "finding" for row in events)
                assert len(expect(base, "/api/v1/timeline?source=synthetic", 200, key)) > len(events)
                timeline_path = "/api/v1/timeline?source=synthetic"
                expect(base, timeline_path + "&kind=finding", 401)
                for invalid in ("kind=alert", "severity=warning", "confidence=unknown", "digest=invalid", "sensor=%2F"):
                    expect(base, timeline_path + "&" + invalid, 400, key)
                filters = "&module=wifi&kind=finding&severity=advisory&confidence=limited&sensor=local&subject=lab-gateway&metric=signal"
                matched = expect(base, timeline_path + "&until=1780000700" + filters, 200, key)
                assert len(matched) == 2 and all(row in events for row in matched)
                assert matched == json.loads(run(env, APP, "timeline", "synthetic", "0", "1780000700", "--module", "wifi",
                                                "--kind", "finding", "--severity", "advisory", "--confidence", "limited",
                                                "--sensor", "local", "--subject", "lab-gateway", "--metric", "signal"))
                assert expect(base, timeline_path + filters + "&digest=" + matched[0]["digest"], 200, key) == matched[:1]
                assert expect(base, timeline_path + "&kind=review&until=1780000700", 200, key) == []
                assert expect(base, timeline_path + f"&kind=review&severity=advisory&digest={observed['digest']}", 200, key)
                assert expect(base, timeline_path + "&kind=operational&severity=advisory", 200, key) == []
                operational = expect(base, "/api/v1/timeline?module=wifi", 200, key)
                assert any(item["detail"] == "module:0:15" for item in operational)
                visible = expect(base, "/api/v1/observations?source=synthetic&module=wifi&subject=lab-gateway&since=1780000060&until=1780000120", 200, key)
                assert [row["ts"] for row in visible] == [1780000060, 1780000120]
                expect(base, "/api/v1/observations?since=200&until=100", 400, key)
                expect(base, f"/api/v1/evidence?source=synthetic&digest={digest}&until=1700000000", 404, key)
                alerts = expect(base, "/api/v1/alerts?source=synthetic", 200, key)
                assert len(alerts) == 3 and all(item["count"] == 2 for item in alerts)
                alert_path = "/api/v1/alerts?source=synthetic"
                selected_alert = "&module=wifi&min_priority=1&state=open"
                expect(base, alert_path + selected_alert, 401)
                assert expect(base, alert_path + selected_alert, 200, key) == [a for a in alerts if a["module"] == "wifi"]
                assert expect(base, alert_path + "&min_priority=4", 200, key) == []
                for invalid_filter in ("module=bad", "min_priority=1.5", "min_priority=5", "state=grouped"):
                    expect(base, alert_path + "&" + invalid_filter, 400, key)
                alert_history_path = "/api/v1/alert-history?source=synthetic"
                expect(base, alert_history_path, 401)
                assert expect(base, alert_history_path + "&until=1", 200, key) == []
                expect(base, "/api/v1/alert-history?source=unknown", 400, key)
                webhook_path = "/api/v1/alert-webhook"
                expect(base, webhook_path, 401)
                assert expect(base, webhook_path, 200, key) == {"enabled": False}
                expect(base, webhook_path + "?until=1", 400, key)
                expect(base, webhook_path + "?since=1", 400, key)
                expect(base, webhook_path + "?source=synthetic", 400, key)
                settings = {"enabled": True, "port": 18726, "path": "/fixture", "source": "synthetic", "min_rank": 0}
                settings_body = json.dumps(settings).encode()
                expect(base, webhook_path, 401, data=settings_body)
                expect(base, webhook_path, 401, key, settings_body, headers={"Origin": "http://example.invalid"})
                expect(base, webhook_path + "?until=1", 400, key, settings_body)
                for invalid in ({}, dict(settings, path=["/invalid"]), dict(settings, port=[]),
                                dict(settings, min_rank={}), dict(settings, host="example.invalid")):
                    expect(base, webhook_path, 400, key, json.dumps(invalid).encode())
                expect(base, webhook_path, 400, key, b'{"enabled":false,"port":443}')
                expect(base, webhook_path, 200, key, settings_body)
                assert expect(base, webhook_path, 200, key) == settings
                assert json.loads(run(env, APP, "alert-webhook")) == settings
                update = json.dumps({"id": alerts[0]["id"], "state": "resolved"}).encode()
                expect(base, "/api/v1/alerts?source=local", 404, key, update)
                expect(base, "/api/v1/alerts?source=synthetic&until=1", 400, key, update)
                expect(base, "/api/v1/alerts?source=synthetic", 200, key, update)
                history = expect(base, alert_history_path, 200, key)
                assert history[0]["event"] == "resolved" and history[0]["delivery"] == "available-in-app"
                resolved = "&module=" + alerts[0]["module"] + "&min_priority=1&event=resolved"
                assert expect(base, alert_history_path + resolved, 200, key) == [history[0]]
                assert expect(base, alert_history_path + resolved + "&until=1", 200, key) == []
                assert [a["id"] for a in expect(base, alert_path + "&state=resolved", 200, key)] == [alerts[0]["id"]]
                for invalid_filter in ("module=bad", "min_priority=-1", "event=open"):
                    expect(base, alert_history_path + "&" + invalid_filter, 400, key)
                assert history[0]["webhook_status"] == "pending" and history[0]["webhook_attempts"] == 0
                assert all(row["webhook_status"] is None for row in history[1:])
                event_id = history[0]["id"]
                cutoff = int(time.time()) - 5
                with sqlite3.connect(state / "overwatch.sqlite") as database:
                    cursor = database.execute("SELECT MAX(id) FROM event_log").fetchone()[0]
                    database.execute("UPDATE alert_history SET recorded_at=? WHERE id=?", (cutoff, event_id))
                    database.execute("UPDATE alert_delivery_history SET recorded_at=? WHERE delivery_id=?", (cutoff, event_id))
                    database.execute("UPDATE alert_deliveries SET status='delivered',attempts=1 WHERE id=?", (event_id,))
                    assert database.execute("SELECT source,kind,module FROM event_log WHERE id>?", (cursor,)).fetchall() == [
                        ("synthetic", "alert", history[0]["module"])
                    ]
                live = expect(base, alert_history_path, 200, key)[0]
                past = expect(base, alert_history_path + f"&until={cutoff}", 200, key)[0]
                assert live["id"] == past["id"] == event_id
                assert (live["webhook_status"], live["webhook_attempts"]) == ("delivered", 1)
                assert (past["webhook_status"], past["webhook_attempts"]) == ("pending", 0)
                assert all(row["webhook_status"] is None for row in expect(base, "/api/v1/alert-history?source=local", 200, key))
                if os.environ.get("OVERWATCH_BROWSER"):
                    record_progress(progress, "browser-fixtures", started_at)
                    from radio_monitor import recording, retained_frames
                    from recovery import wait_until

                    run(env, APP, "radio-capture", ROOT / "tests/fixtures/rtl_power", "0", "100000000", "100100000", "25000")
                    run(env, APP, "availability", "sensor", "fixture-sensor", "60", "3")
                    run(env, APP, "sensor-enroll", "never-contacted", "Unseen sensor", "inspection-lab", "network", remote_key)
                    with sqlite3.connect(state / "overwatch.sqlite") as database:
                        timestamp = int(time.time())
                        database.execute(
                            "INSERT INTO resource_samples(recorded_at,measurement) VALUES(?,?)",
                            (timestamp - 1, json.dumps({"host_cpu_percent": 3.2})),
                        )
                        database.execute(
                            "INSERT INTO resource_samples(recorded_at,measurement) VALUES(?,?)",
                            (timestamp, json.dumps({
                                "module_poll_timing": {"network": {"count": 3, "mean_ms": 12.5, "max_ms": 23.4}},
                                "adapter_call_timing": {"network": {"count": 2, "mean_ms": 4.5, "max_ms": 8.2}},
                            })),
                        )
                        database.execute(
                            "INSERT INTO job_runs(name,kind,report_kind,source,started,deadline,finished,status,summary) "
                            "VALUES('verify-workstation','verify','','local',?,?,?,'failed','Fixture failure')",
                            (timestamp - 1, timestamp + 59, timestamp),
                        )
                        database.execute(
                            "UPDATE sensors SET last_seen=?,clock_offset=-4,queue_depth=2,adapter='fixture-adapter',"
                            "software='fixture-1',capabilities=?,good_rows=8,limited_rows=2 WHERE id='fixture-sensor'",
                            (int(time.time()) - 120, json.dumps(["network"])),
                        )
                    run(env, APP, "collect", "once")
                    sensor_matrix = expect(base, "/api/v1/availability-history?source=sensor&sensor=fixture-sensor", 200, key)
                    assert any(cell["state"] == "contact-overdue" for row in sensor_matrix["rows"] for cell in row["cells"]), (
                        "Expected the collector fixture to record overdue contact before launching Chromium", sensor_matrix)
                    run(env, "kujo", "run", "tests/wifi_ap.kujo", "--", "browser-fixture")
                    expect(base, "/api/v1/wifi-access-points", 401)
                    expect(base, "/api/v1/wifi-access-points?source=synthetic", 400, key)
                    expect(base, "/api/v1/wifi?source=synthetic&asset=wifi-east", 400, key)
                    points = expect(base, "/api/v1/wifi-access-points", 200, key)["access_points"]
                    assert {point["id"] for point in points} == {"wifi-east", "wifi-west"}
                    assert "02:00:00:" not in json.dumps(points)
                    east = expect(base, "/api/v1/wifi?asset=wifi-east", 200, key)
                    assert len(east["samples"]) == 6 and east["quality"]["paired_samples"] == 6
                    assert east["channel_review"]["status"] == "validation-candidate"
                    assert expect(base, "/api/v1/wifi?asset=wifi-west", 200, key)["channel_review"]["status"] == "owned-binding-required"
                    signals = expect(base, "/api/v1/observations?source=local&module=wifi&metric=signal&latest=1", 200, key)
                    run(env, APP, "register", "activity-host", "Activity fixture workstation", "computer", "activity-lab")
                    run(env, APP, "asset-evidence", "activity-host", "link", signals[-1]["digest"], "Activity view fixture")
                    run(dict(env, OVERWATCH_LOG_LEVEL="info"), APP, "supervisor-event", "OW-COLLECTOR-RETRY")
                    with sqlite3.connect(state / "overwatch.sqlite") as database:
                        database.execute("INSERT INTO audit(ts,action,subject) VALUES(?,'network-configuration-change:addresses,primary-dns','network')", (int(time.time()),))
                        database.execute("INSERT INTO audit(ts,action,subject) VALUES(?,'network-configuration-change:routes','network')", (int(time.time()),))
                    with recording(env):
                        wait_until(lambda: len(retained_frames(state)) == 2, timeout=25)
                    record_progress(progress, "browser-radio-refresh", started_at)
                    print(run(env, "node", "tests/browser.mjs", base, str(key_file), "radio-refresh", timeout=30).strip())
                    record_progress(progress, "browser-radio-overload-retry", started_at)
                    print(run(env, "node", "tests/browser.mjs", base, str(key_file), "radio-overload-retry", timeout=30).strip())
                    record_progress(progress, "browser-report-downloads", started_at)
                    print(run(env, "node", "tests/browser.mjs", base, str(key_file), "packwrite", timeout=30).strip())
                    record_progress(progress, "browser-availability", started_at)
                    for focused_case in ("availability-isolation", "availability-focus"):
                        print(run(env, "node", "tests/browser.mjs", base, str(key_file), focused_case, timeout=30).strip())
                    record_progress(progress, "browser-sensor-empty-state", started_at)
                    print(run(env, "node", "tests/browser.mjs", base, str(key_file), "sensor-empty-state", timeout=30).strip())
                    record_progress(progress, "browser-sensor-overload", started_at)
                    print(run(env, "node", "tests/browser.mjs", base, str(key_file), "sensor-empty-state-overload", timeout=30).strip())
                    record_progress(progress, "browser-full-flow", started_at)
                    print(run(env, "node", "tests/browser.mjs", base, str(key_file), timeout=60).strip())
            finally:
                server.terminate()
                server.wait(timeout=6)
    record_progress(progress, "complete", started_at)
    print("Overwatch integration checks passed")


if __name__ == "__main__":
    main()
