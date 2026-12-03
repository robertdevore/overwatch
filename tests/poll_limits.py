"""Exercise poll deadlines and byte limits in a temporary application copy."""
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import time

from check import APP, ROOT, expect
from mixed_soak import free_port, ready


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-poll-limits-") as folder:
        root = Path(folder)
        project = root / "isolated"
        project.mkdir()
        shutil.copy2(APP, project / "overwatch")
        shutil.copytree(ROOT / "src", project / "src")
        native = project / ".build/workstation"
        native.parent.mkdir()
        env = dict(os.environ, OVERWATCH_STATE=str(root / "state"), OVERWATCH_LOG_LEVEL="info")
        capabilities = {"version": 1, "status": "ready", "rows": [], "platform": "macos", "architecture": "x86_64"}
        rows = [{"band": 2, "channel": 1, "records": 2}, {"band": 6, "channel": 1, "records": 3}]
        survey = {"version": 1, "status": "ready", "interface": "en7", "rows": rows, "read_at": 1234567, "discarded_records": 1}
        for platform, mode, envelope, expected in (
            ("macos", "cache", survey, "ready"),
            ("macos", "scan", survey, "ready"),
            ("macos", "cache", dict(survey, status="empty", rows=[]), "empty"),
            ("linux", "cache", survey, "unsupported-platform"),
            ("macos", "cache", dict(survey, ssid="private-fixture"), "invalid-adapter-reading"),
            ("macos", "cache", dict(survey, rows=[dict(rows[0], bssid="private-fixture")]), "invalid-adapter-reading"),
            ("macos", "cache", dict(survey, rows=[rows[0], rows[0]]), "invalid-adapter-reading"),
            ("macos", "cache", dict(survey, discarded_records=510), "invalid-adapter-reading"),
            ("macos", "cache", dict(survey, interface="en8"), "invalid-adapter-reading"),
            ("macos", "cache", dict(survey, rows=[dict(rows[0], channel=15)]), "invalid-adapter-reading"),
        ):
            platform_json = shlex.quote(json.dumps(dict(capabilities, platform=platform)))
            survey_json = shlex.quote(json.dumps(envelope))
            native.write_text(f"#!/bin/sh\ncase \"$1\" in\n"
                              f"capabilities) printf '%s\\n' {platform_json} ;;\n"
                              f"wifi-survey-{mode}) [ \"$2\" = en7 ] && printf '%s\\n' {survey_json} ;;\n"
                              "*) exit 1 ;;\nesac\n")
            native.chmod(0o700)
            result = subprocess.run([project / "overwatch", "wifi-survey", mode, "en7"], cwd=project, env=env,
                                    capture_output=True, timeout=10, text=True)
            assert "private-fixture" not in result.stdout + result.stderr
            response = json.loads(result.stdout)
            assert response["status"] == expected, response
            assert (result.returncode == 0) == (expected in ("ready", "empty"))
            assert not (root / "state").exists()
            if expected == "ready":
                assert response["channels"] == [dict(rows[0], primary_mhz=2412), dict(rows[1], primary_mhz=5955)]
                assert response["discarded_records"] == 1 and response["mode"] == mode

        native.write_text("""#!/bin/sh
case "$1" in
    wifi|wifi-registered) exec /bin/sleep 2 ;;
    bluetooth|bluetooth-registered) exec /usr/bin/printf '%02000d' 1 ;;
    network-interfaces) printf '{"version":1,"status":"ready","rows":["en7","en8"]}\\n' ;;
    network)
        now=$(/bin/date +%s)
        reading=$(printf '{"module":"network","subject":"workstation","metric":"interfaces_up","unit":"count","value":1,"ts":%s,"quality":"good"}' "$now")
        case "$2" in
            "") printf '{"status":"ready","rows":[%s]}\\n' "$reading" ;;
            en7) printf '{"version":1,"interface":"en7","status":"ready","rows":[%s]}\\n' "$reading" ;;
            en8) printf '{"version":1,"interface":"en7","status":"ready","rows":[%s]}\\n' "$reading" ;;
            *) printf '{"version":1,"interface":"%s","status":"interface-selection-unavailable","rows":[]}\\n' "$2" ;;
        esac
        ;;
    *) exit 1 ;;
esac
""")
        native.chmod(0o700)

        def run(*args):
            return subprocess.run([project / "overwatch", *args], cwd=project, env=env, check=True,
                                  capture_output=True, timeout=10, text=True).stdout

        for module in ("wifi", "bluetooth", "network"):
            run("module", module, "enable", "15")
        run("module-poll-limits", "wifi", "250", "inherit")
        run("module-poll-limits", "bluetooth", "inherit", "256")
        run("collect", "once")
        modules = {row["id"]: row for row in json.loads(run("status"))["modules"]}
        assert modules["wifi"]["health"] == "adapter-timeout"
        assert modules["bluetooth"]["health"] == "adapter-output-limit"
        assert modules["network"]["health"] == "ready"
        assert modules["network"]["poll_timeout_ms"] is None
        assert modules["network"]["adapter_poll_limits"]["default_timeout_ms"] == 7000
        bluetooth_limits = modules["bluetooth"]["adapter_poll_limits"]
        assert (bluetooth_limits["default_timeout_ms"], bluetooth_limits["max_timeout_ms"]) == (10000, 7000)
        run("module-poll-limits", "bluetooth", "7000", "256")
        bluetooth = next(row for row in json.loads(run("status"))["modules"] if row["id"] == "bluetooth")
        assert bluetooth["poll_timeout_ms"] == 7000
        samples = json.loads(run("observations"))
        assert len(samples) == 1 and samples[0]["module"] == "network"
        events = json.loads(run("diagnostic-events", "warn"))["events"]
        assert {(row["module"], row["code"]) for row in events} == {
            ("wifi", "OW-ADAPTER-TIMEOUT"), ("bluetooth", "OW-ADAPTER-OUTPUT-LIMIT"),
        }
        assert json.loads(run("module-interfaces", "network"))["interfaces"] == ["en7", "en8"]
        for name, health in (("en7", "ready"), ("en8", "invalid-adapter-reading"), ("en9", "interface-selection-unavailable")):
            run("module-interface", "network", name)
            run("collect", "once")
            network = next(row for row in json.loads(run("status"))["modules"] if row["id"] == "network")
            assert network["health"] == health
        samples = json.loads(run("observations"))
        assert {row["subject"] for row in samples} == {"workstation", "if-en7", "if-en9"} and len(samples) == 4
        states = {row["subject"]: row["value"] for row in samples if row["metric"] == "interface_state"}
        assert states == {"if-en7": 2, "if-en9": 0}
        assert all(row["metric"] == "interface_state" for row in samples if row["subject"] == "if-en9")
        run("module-interface", "network", "auto")
        run("collect", "once")
        assert {row["subject"] for row in json.loads(run("observations"))} == {"workstation", "if-en7", "if-en9"}

        run("module", "wifi", "disable", "15")
        run("module", "network", "disable", "15")
        for reported, rows, expected in (
            ("bluetooth-controller-resetting", [], "bluetooth-controller-resetting"),
            ("bluetooth-controller-state-unknown", [], "bluetooth-controller-state-unknown"),
            ("bluetooth-permission-required", [], "bluetooth-permission-required"),
            ("bluetooth-powered-off", [], "bluetooth-powered-off"),
            ("bluetooth-unavailable-or-permission-required", [], "bluetooth-unavailable-or-permission-required"),
            ("bluetooth-initialization-timeout", [], "bluetooth-initialization-timeout"),
            ("bluetooth-initialization-timeout", ["partial"], "invalid-adapter-reading"),
        ):
            payload = json.dumps({"status": reported, "rows": rows, "matches": []})
            native.write_text(f"#!/bin/sh\nprintf '%s\\n' '{payload}'\n")
            with sqlite3.connect(root / "state/overwatch.sqlite") as db:
                db.execute("UPDATE modules SET last_attempt=NULL WHERE id='bluetooth'")
            run("collect", "once")
            bluetooth = next(row for row in json.loads(run("status"))["modules"] if row["id"] == "bluetooth")
            assert bluetooth["health"] == expected
        events = json.loads(run("diagnostic-events", "warn"))["events"]
        readiness = [row for row in events if row["code"] == "OW-BLUETOOTH-INITIALIZATION-TIMEOUT"]
        assert len(readiness) == 1 and readiness[0]["module"] == "bluetooth" and readiness[0]["occurrences"] == 1
        assert all(row["module"] != "bluetooth" for row in json.loads(run("observations")))
        ready_row = {"module": "bluetooth", "subject": "workstation", "metric": "advertisements",
                     "unit": "count", "value": 0, "ts": int(time.time()), "quality": "good"}
        for rows, recovered in ((["partial"], False), ([ready_row], True)):
            payload = json.dumps({"status": "ready", "rows": rows, "matches": [], "startup_retried": True})
            native.write_text(f"#!/bin/sh\nprintf '%s\\n' '{payload}'\n")
            with sqlite3.connect(root / "state/overwatch.sqlite") as db:
                db.execute("UPDATE modules SET last_attempt=NULL WHERE id='bluetooth'")
            run("collect", "once")
            info = json.loads(run("diagnostic-events", "info"))["events"]
            assert any(row["code"] == "OW-BLUETOOTH-STARTUP-RECOVERED" for row in info) == recovered
        assert any(row["module"] == "bluetooth" for row in json.loads(run("observations")))

        native.write_text('''#!/bin/sh
test "$1" = capabilities || exit 1
printf '%s\n' probe >> .build/capability-probes
printf '%s\n' '{"version":1,"platform":"macos","architecture":"x86_64","status":"ready","rows":[]}'
''')
        run("auth-init")
        key = (root / "state/dashboard-key").read_text().strip()
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        route = "/api/v1/diagnostics"
        with subprocess.Popen([project / "overwatch", "dashboard"], cwd=project,
                              env=dict(env, OVERWATCH_PORT=str(port)),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as dashboard:
            try:
                ready(dashboard, lambda: expect(base, route, 200, key))
                for _ in range(3):
                    assert expect(base, route, 200, key)["platform"]["native_adapter"] == "ready"
                assert (native.parent / "capability-probes").read_text().splitlines() == ["probe"]
                assert json.loads(run("diagnostics", "local"))["platform"]["native_adapter"] == "ready"
                assert (native.parent / "capability-probes").read_text().splitlines() == ["probe", "probe"]
            finally:
                dashboard.terminate()
                dashboard.wait(timeout=10)

        native.write_text(f'''#!/bin/sh
case "$1" in
    capabilities) printf '%s\\n' {shlex.quote(json.dumps(capabilities))} ;;
    bluetooth-registered)
        /bin/cat > .build/signal-target.json
        : > .build/signal-started
        until test -e .build/signal-release; do /bin/sleep 0.05; done
        ts=$(/bin/date +%s)
        printf '{{"status":"ready","rows":[{{"module":"bluetooth","subject":"workstation","metric":"advertisements","unit":"count","quality":"good","value":8,"ts":%d}}],"matches":[{{"id":"speaker","ts":%d,"rssi":-62}}]}}\\n' "$ts" "$ts"
        ;;
    *) exit 1 ;;
esac
''')
        run("module-poll-limits", "bluetooth", "inherit", "inherit")
        peripheral = "00000000-0000-4000-8000-0000000000aa"
        run("bluetooth-register", "speaker", "Fixture speaker", "speaker", peripheral)
        run("bluetooth-register", "other", "Other fixture", "keyboard", "00000000-0000-4000-8000-0000000000bb")
        baseline = run("observations")
        release = native.parent / "signal-release"
        started = native.parent / "signal-started"
        release.touch()
        assert json.loads(run("bluetooth-signal", "speaker"))["sample"]["rssi_dbm"] == -62
        assert json.loads((native.parent / "signal-target.json").read_text()) == [{"id": "speaker", "peripheral": peripheral}]
        for change, expected in ((["module-observations", "bluetooth", "advertisements"], "signal-disabled"),
                                 (["bluetooth-revoke", "speaker"], "missing")):
            release.unlink()
            started.unlink()
            with subprocess.Popen([project / "overwatch", "bluetooth-signal", "speaker"], cwd=project,
                                  env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as request:
                try:
                    ready(request, started.stat)
                    run(*change)
                finally:
                    release.touch()
                stdout, stderr = request.communicate(timeout=15)
                result = json.loads(stdout)
                assert (result.get("status") or result.get("error")) == expected and "rssi_dbm" not in stdout, (result, stderr)
            run("module-observations", "bluetooth", "all")
        assert run("observations") == baseline
        run("bluetooth-revoke", "other")

        native.write_text("""#!/bin/sh
case "$1" in
    bluetooth)
        : > .build/bluetooth-started
        until test -e .build/bluetooth-release; do /bin/sleep 0.05; done
        printf '%s\\n' '{"status":"ready","rows":[],"matches":[]}'
        ;;
    network) : > .build/network-started ;;
    *) exit 1 ;;
esac
""")
        run("module", "network", "enable", "15")
        run("module-poll-limits", "bluetooth", "inherit", "256")
        with sqlite3.connect(root / "state/overwatch.sqlite") as db:
            db.execute("UPDATE modules SET last_attempt=NULL")
        with subprocess.Popen([project / "overwatch", "collect"], cwd=project, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as collector:
            try:
                ready(collector, lambda: (native.parent / "bluetooth-started").stat())
                collector.terminate()
                control, = (root / "state").glob(".collector.*")
                ready(collector, lambda: (control / "stop").stat())
                (native.parent / "bluetooth-release").touch()
                assert collector.wait(timeout=15) == 0
            finally:
                (native.parent / "bluetooth-release").touch()
                if collector.poll() is None:
                    collector.terminate()
                    collector.wait(timeout=15)
        assert not (native.parent / "network-started").exists()
        assert any(row["code"] == "OW-COLLECTOR-STOPPED"
                   for row in json.loads(run("diagnostic-events", "info"))["events"])

    print("Overwatch isolated adapter poll limits and interface selection passed")


if __name__ == "__main__":
    main()
