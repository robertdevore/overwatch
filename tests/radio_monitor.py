"""Qualify paced receiver history with a simulated device."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import time

from check import APP, ROOT, expect, run
from radio_receiver import DRIVER, SELECTION
from recovery import wait_until


def arguments(driver=DRIVER):
    return ["radio-monitor", driver, *SELECTION, "12.5", "10", "2"]


RECORD_SELECTION = {"device": 0, "low_hz": 100000000, "high_hz": 100100000, "max_bin_hz": 25000,
                    "gain": "12.5", "interval_seconds": 10, "frames": 2}


def verify_dashboard_recording(root):
    state = root / "dashboard-recording"
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port),
               OVERWATCH_RTL_POWER=str(DRIVER), OVERWATCH_RADIO_RECORDING="1")
    run(env, APP, "auth-init")
    key_file = state / "dashboard-key"
    key = key_file.read_text().strip()
    base = f"http://127.0.0.1:{port}"
    start = "/api/v1/radio/monitor/start"
    monitor = "/api/v1/radio/monitor"
    status = "/api/v1/radio/status"
    selection = json.dumps(RECORD_SELECTION).encode()
    with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            assert wait_until(lambda: expect(base, monitor, 200, key)) == {"enabled": True}
            expect(base, start, 401, data=selection)
            for query in ("source=synthetic", "since=10", "until=100"):
                expect(base, f"{start}?{query}", 400, key, selection)
            for invalid in (dict(RECORD_SELECTION, driver="/tmp/rtl_power"), dict(RECORD_SELECTION, frames=61),
                            dict(RECORD_SELECTION, interval_seconds=9), dict(RECORD_SELECTION, gain="auto")):
                expect(base, start, 400, key, json.dumps(invalid).encode())
            assert expect(base, status, 200, key)["status"] == "idle"
            assert not (state / "radio-history.sqlite").exists()
            if env.get("OVERWATCH_BROWSER"):
                print(run(env, "node", "tests/browser.mjs", base, key_file, "start-radio-recording", timeout=30).strip())
            else:
                assert expect(base, start, 202, key, selection) == {"status": "recording"}
            assert expect(base, start, 409, key, selection)["error"] == "receiver-recording-active"

            def completed():
                state_now = expect(base, status, 200, key)
                if state_now["last_exit"] and state_now["last_exit"]["code"] == "completed":
                    return state_now
                return None

            final = wait_until(completed, timeout=20)
            assert final["status"] == "idle" and final["retained_frames"] == 2
            history = expect(base, "/api/v1/radio/history", 200, key)["captures"]
            assert len(history) == 2
            samples = [json.loads(frame["capture_json"]) for frame in history]
            assert samples[1]["captured_at"] - samples[0]["captured_at"] >= 10
            assert all(frame["requested_gain"] == "12.5" and frame["unit"] == "relative-dB" for frame in samples)
            assert expect(base, "/api/v1/radio/capture", 404, key)["error"] == "receiver-capture-unavailable"
            assert expect(base, start, 202, key, selection) == {"status": "recording"}
            assert expect(base, monitor, 200, key, b'{"action":"stop"}') == {"status": "stopping"}

            def stopped():
                state_now = expect(base, status, 200, key)
                return state_now["status"] == "idle" and state_now["last_exit"]["code"] == "stopped"

            wait_until(stopped, timeout=10)
        finally:
            server.terminate()
            server.wait(timeout=10)


def retained_frames(state):
    database = state / "radio-history.sqlite"
    if not database.exists():
        return []
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            return [row[0] for row in connection.execute("SELECT captured_at FROM radio_frames ORDER BY captured_at")]
    except sqlite3.OperationalError:
        return []


@contextmanager
def recording(env):
    with subprocess.Popen([APP, *arguments()], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as worker:
        try:
            yield worker
        finally:
            if worker.poll() is None:
                try:
                    assert json.loads(run(env, APP, "radio-monitor-stop"))["status"] == "stopping"
                    stdout, stderr = worker.communicate(timeout=10)
                    assert worker.returncode == 0, (stdout, stderr)
                    assert json.loads(stdout)["status"] == "stopped"
                finally:
                    if worker.poll() is None:
                        worker.terminate()
                        worker.wait(timeout=10)


def verify_network_context(root, state, env, base, key, recent, history):
    anchor = recent[-1]
    run(env, APP, "module", "network", "enable", "15")
    run(env, APP, "threshold-add", "local", "network", "local", "workstation",
        "interfaces_up", "count", "above", "5", "4", "2")
    run(env, APP, "threshold-add", "synthetic", "network", "local", "fixture-gateway",
        "latency", "ms", "above", "80", "70", "2")
    fixture = root / "network-context.kujo"
    fixture.write_text(f"""
from src.observations import ingest
from src.store import connection
db := connection()
row := {{"module":"network","subject":"workstation","metric":"interfaces_up","unit":"count",
         "ts":{anchor - 3},"value":9,"quality":"good"}}
local_result := ingest(db,row,"local")
assert(local_result=="stored","seed local Network finding: "+local_result)
synthetic := {{"module":"network","subject":"fixture-gateway","metric":"latency","unit":"ms",
               "ts":{anchor - 1},"value":100,"quality":"good"}}
assert(ingest(db,synthetic,"synthetic")=="stored","seed near synthetic finding")
""")
    run(dict(env, KUJO_MODULE_PATH=str(ROOT)), "kujo", "run", fixture)
    observation, = expect(base, "/api/v1/observations?source=local&module=network", 200, key)
    assert len(expect(base, "/api/v1/findings?source=synthetic&module=network", 200, key)) == 1
    run(env, APP, "register", "rf-fixture-computer", "Private fixture label", "computer", "radio-lab")
    run(env, APP, "asset-evidence", "rf-fixture-computer", "link", observation["digest"], "Receiver report fixture")
    latest = json.loads(history["captures"][-1]["capture_json"])
    latest["frame"]["bins"][0] = -70
    payload = json.dumps(latest, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with sqlite3.connect(state / "radio-history.sqlite") as database:
        database.execute("UPDATE radio_frames SET capture_json=?,sha256=? WHERE captured_at=?", (payload, digest, anchor))
    # Report cutoffs are exclusive and the API rejects future timestamps.
    time.sleep(1.05)
    scope = f"/api/v1/reports?kind=radio&source=local&since={recent[0]}"
    initial_route = scope + f"&until={int(time.time())}"
    report, = expect(base, initial_route, 200, key)["operational_records"]
    expected = {"finding_id": observation["seq"], "observation_digest": observation["digest"],
                "metric": "interfaces_up", "observed_at": anchor - 3, "seconds_before_frame": 3,
                "authorized_asset_id": "rf-fixture-computer"}
    assert report["last_evidence_digest"] == digest
    assert report["network_context"] == {"status": "evaluated", "method": "preceding-network-findings-v1",
                                         "source": "local", "anchor_ts": anchor,
                                         "window_seconds": 120, "findings": [expected]}
    run(env, APP, "finding", str(observation["seq"]), "dismissed")
    time.sleep(1.05)
    dismissed, = expect(base, scope + f"&until={int(time.time())}", 200, key)["operational_records"]
    assert dismissed["network_context"]["findings"] == []
    historical, = expect(base, initial_route, 200, key)["operational_records"]
    assert historical["network_context"]["findings"] == [expected]
    with sqlite3.connect(state / "overwatch.sqlite") as database:
        database.execute("UPDATE observations SET payload=payload||' ' WHERE seq=?", (observation["seq"],))
    report, = expect(base, initial_route, 200, key)["operational_records"]
    assert report["network_context"]["findings"] == []


def verify_noise_comparison(state, env, base, key_file, key, exemplar):
    reference = [-95, -94, -96, -94, -95, -96, -95, -95]
    cases = [
        ([-98, -99, -100], False, "lower"),
        ([-86, -94, -95], False, "no-sustained-shift"),
        ([-92, -91, -90], True, "sampling-gap"),
        ([-92, -91, -90], False, "higher"),
    ]
    start = int(time.time()) - 2000
    path = state / "radio-history.sqlite"
    with sqlite3.connect(path) as database:
        database.execute("DELETE FROM radio_frames")
    for index, (recent, has_gap, expected) in enumerate(cases):
        origin = start + index * 400
        frames = []
        for position, floor in enumerate(reference + recent):
            stamp = origin + position * 10
            if has_gap and position == 10:
                stamp += 90
            radio = json.loads(exemplar["capture_json"])
            radio["captured_at"] = stamp
            radio["frame"]["bins"] = [floor, floor + 1, -76, -60]
            body = json.dumps(radio, separators=(",", ":"))
            frames.append((stamp, hashlib.sha256(body.encode()).hexdigest(), body, floor))
        with sqlite3.connect(path) as database:
            database.executemany("INSERT INTO radio_frames(captured_at,sha256,capture_json) VALUES(?,?,?)",
                                 [row[:3] for row in frames])
        route = f"/api/v1/reports?kind=radio&source=local&since={origin}&until="
        row, = expect(base, route + str(frames[-1][0] + 1), 200, key)["operational_records"]
        comparison = row["noise_floor_comparison"]
        assert comparison["max_pair_gap_seconds"] == 15
        if has_gap:
            assert comparison["status"] == expected
            assert "reference_frames" not in comparison
        else:
            assert comparison["status"] == "evaluated" and comparison["direction"] == expected
            assert comparison["reference_median"] == -95
            assert comparison["recent_median"] == sorted(recent)[1]
            assert comparison["median_change"] == comparison["recent_median"] + 95
            witnesses = comparison["reference_frames"] + comparison["recent_frames"]
            assert witnesses == [{"ts": ts, "digest": digest, "noise_floor": floor}
                                 for ts, digest, _, floor in frames]
        cutoff, = expect(base, route + str(frames[-1][0]), 200, key)["operational_records"]
        assert cutoff["noise_floor_comparison"]["status"] == "insufficient-frames"
    if env.get("OVERWATCH_BROWSER"):
        print(run(env, "node", "tests/browser.mjs", base, key_file, "radio-noise-report", timeout=30).strip())


def verify_repeated_activity(state, env, base, key_file, key, exemplar):
    start = int(time.time()) - 400
    stamps = [start + offset for offset in (0, 10, 20, 30, 200, 210, 220, 230)]
    powers = zip((-96, -75, -96, -75, -96, -75, -96, -96),
                 (-95, -95, -95, -95, -75, -75, -95, -75))
    frames = []
    for stamp, (first, second) in zip(stamps, powers, strict=True):
        radio = json.loads(exemplar["capture_json"])
        radio["captured_at"] = stamp
        radio["frame"]["bins"] = [first, second, -94, -93]
        body = json.dumps(radio, separators=(",", ":"))
        frames.append((stamp, hashlib.sha256(body.encode()).hexdigest(), body))
    database_path = state / "radio-history.sqlite"
    with sqlite3.connect(database_path) as database:
        database.executemany("INSERT INTO radio_frames(captured_at,sha256,capture_json) VALUES(?,?,?)", frames)

    scope = f"/api/v1/reports?kind=radio&source=local&since={start}"
    report, = expect(base, scope + f"&until={stamps[-1] + 1}", 200, key)["operational_records"]
    activity = report["observed_activity"]
    expected = {
        "status": "evaluated", "method": "observed-threshold-transitions-v1", "threshold": -90,
        "observed_pairs": 6, "gap_count": 1, "max_pair_gap_seconds": 15,
        "appearances": 4, "disappearances": 3, "repeating_bin_count": 1,
        "latest_repeated_appearance_ts": stamps[5],
        "repeating_bins": [{
            "bin": 0, "frequency_hz": 100000000, "appearances": 3,
            "examples": [
                {"inactive_ts": stamps[index - 1], "active_ts": stamps[index], "inactive_power": -96,
                 "active_power": -75, "inactive_digest": frames[index - 1][1], "active_digest": frames[index][1]}
                for index in (3, 5)
            ],
        }],
    }
    assert activity == expected, activity
    early, = expect(base, scope + f"&until={stamps[3]}", 200, key)["operational_records"]
    assert early["observed_activity"]["repeating_bins"] == []
    single, = expect(base, scope + f"&until={start + 1}", 200, key)["operational_records"]
    assert single["observed_activity"]["status"] == "insufficient-frames"
    gap_scope = f"/api/v1/reports?kind=radio&source=local&since={stamps[3]}&until={stamps[4] + 1}"
    gap, = expect(base, gap_scope, 200, key)["operational_records"]
    assert gap["observed_activity"]["observed_pairs"] == 0 and gap["observed_activity"]["gap_count"] == 1
    assert gap["observed_activity"]["appearances"] == gap["observed_activity"]["disappearances"] == 0
    with sqlite3.connect(database_path) as database:
        assert database.execute("SELECT captured_at,sha256,capture_json FROM radio_frames ORDER BY captured_at").fetchall() == frames
    if env.get("OVERWATCH_BROWSER"):
        print(run(env, "node", "tests/browser.mjs", base, key_file, "radio-activity-report", timeout=30).strip())
    with sqlite3.connect(database_path) as database:
        database.execute("UPDATE radio_frames SET capture_json=capture_json||' ' WHERE captured_at=?", (stamps[3],))
    corrupted, = expect(base, scope + f"&until={stamps[-1] + 1}", 200, key)["operational_records"]
    assert corrupted == {"id": "receiver-history", "status": "invalid-receiver-history"}
    wide = []
    for index in range(5):
        radio = json.loads(exemplar["capture_json"])
        radio["captured_at"] = start + index * 10
        radio["frame"]["step_hz"] = 5000
        radio["frame"]["bins"] = [-96] * 10 + ([-75] if index % 2 else [-96]) * 10
        body = json.dumps(radio, separators=(",", ":"))
        wide.append((radio["captured_at"], hashlib.sha256(body.encode()).hexdigest(), body))
    with sqlite3.connect(database_path) as database:
        database.execute("DELETE FROM radio_frames")
        database.executemany("INSERT INTO radio_frames(captured_at,sha256,capture_json) VALUES(?,?,?)", wide)
    wide_report, = expect(base, scope + f"&until={start + 41}", 200, key)["operational_records"]
    activity = wide_report["observed_activity"]
    assert activity["repeating_bin_count"] == 10 and [row["bin"] for row in activity["repeating_bins"]] == list(range(10, 18))
    assert wide_report["network_context"]["anchor_ts"] == start + 30


def verify_dashboard_clear(state, env, base, key):
    history_path = "/api/v1/radio/history"
    clear_path = history_path + "/clear"
    history = expect(base, history_path, 200, key)
    captures = history["captures"]
    selection = {"latest_digest": captures[-1]["sha256"], "retained_frames": len(captures)}
    body = json.dumps(selection).encode()
    expect(base, clear_path, 401, data=body)
    for query in ("source=synthetic", "since=10", "until=100"):
        expect(base, f"{clear_path}?{query}", 400, key, body)
    expect(base, clear_path, 400, key, b"{}")
    for invalid in (dict(selection, retained_frames=0), dict(selection, latest_digest="wrong"),
                    {"digest": selection["latest_digest"], "retained_frames": len(captures)}):
        expect(base, clear_path, 400, key, json.dumps(invalid).encode())
    with sqlite3.connect(state / "radio-history.sqlite") as database:
        database.execute("UPDATE radio_recording SET expires=strftime('%s','now')+60")
    assert expect(base, clear_path, 409, key, body)["error"] == "receiver-recording-active"
    with sqlite3.connect(state / "radio-history.sqlite") as database:
        database.execute("UPDATE radio_recording SET expires=1")
    for stale in (dict(selection, latest_digest="0" * 64), dict(selection, retained_frames=3)):
        assert expect(base, clear_path, 409, key, json.dumps(stale).encode())["error"] == "receiver-history-changed"
    assert expect(base, history_path, 200, key) == history

    snapshot = json.loads(run(env, APP, "radio-capture", DRIVER, "0", "100000000", "100100000", "25000"))
    if env.get("OVERWATCH_BROWSER"):
        print(run(env, "node", "tests/browser.mjs", base, state / "dashboard-key", "clear-radio-history", timeout=30).strip())
    else:
        assert expect(base, clear_path, 200, key, body) == {"status": "cleared"}
    assert expect(base, history_path, 200, key)["captures"] == []
    assert expect(base, "/api/v1/radio/capture?source=local", 200, key) == snapshot
    assert expect(base, clear_path, 409, key, body)["error"] == "receiver-history-changed"


def verify(root):
    state = root / "state"
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port))
    env.pop("OVERWATCH_RADIO_RECORDING", None)
    run(env, APP, "auth-init")
    key = (state / "dashboard-key").read_text().strip()
    base = f"http://127.0.0.1:{port}"
    path = "/api/v1/radio/history"
    monitor_path = "/api/v1/radio/status"
    stop_path = "/api/v1/radio/monitor"
    stop_action = b'{"action":"stop"}'
    with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            wait_until(lambda: expect(base, path, 200, key))
            expect(base, path, 401)
            expect(base, path + "?source=synthetic", 400, key)
            expect(base, path + "?since=10&until=9", 400, key)
            assert expect(base, path, 200, key)["captures"] == []
            evidence_path = "/api/v1/radio/evidence?source=local"
            expect(base, evidence_path, 404, key)
            empty = {"schema": "overwatch.radio-monitor-status/v1", "status": "idle",
                     "retained_frames": 0, "latest_frame_at": None, "last_exit": None}
            expect(base, monitor_path, 401)
            expect(base, monitor_path + "?source=synthetic", 400, key)
            expect(base, monitor_path + "?until=100", 400, key)
            assert expect(base, monitor_path, 200, key) == empty
            assert json.loads(run(env, APP, "radio-monitor-status")) == empty
            assert expect(base, stop_path, 200, key, stop_action) == {"status": "stopped"}
            assert expect(base, stop_path, 200, key) == {"enabled": False}
            assert expect(base, stop_path + "/start", 409, key, json.dumps(RECORD_SELECTION).encode()) == {
                "error": "receiver-recording-disabled",
            }
            assert not (state / "radio-history.sqlite").exists()
            with recording(env) as worker:
                first, = wait_until(lambda: retained_frames(state))
                assert worker.poll() is None
                assert expect(base, monitor_path, 200, key) == dict(
                    empty, status="recording", retained_frames=1, latest_frame_at=first)
                assert json.loads(run(env, APP, *arguments(), ok=False))["status"] == "receiver-recording-active"
                assert json.loads(run(env, APP, "radio-monitor-clear", ok=False))["status"] == "receiver-recording-active"
                recent = wait_until(lambda: first not in retained_frames(state) and retained_frames(state), timeout=35)
                assert len(recent) == 2 and recent[1] - recent[0] >= 10
                expect(base, stop_path, 401, data=stop_action)
                for filter_query in ("source=synthetic", "since=10", "until=100"):
                    expect(base, f"{stop_path}?{filter_query}", 400, key, stop_action)
                expect(base, stop_path, 400, key, b'{"action":"clear"}')
                expect(base, stop_path, 400, key, b'{}')
                assert expect(base, monitor_path, 200, key)["status"] == "recording"
                if env.get("OVERWATCH_BROWSER"):
                    subprocess.run(["node", ROOT / "tests/browser.mjs", base, state / "dashboard-key",
                                    "active-radio-monitor"], cwd=ROOT, env=env, check=True, timeout=30)
                else:
                    assert expect(base, stop_path, 200, key, stop_action) == {"status": "stopping"}
                stdout, stderr = worker.communicate(timeout=10)
                assert worker.returncode == 0, (stdout, stderr)
                assert json.loads(stdout)["status"] == "stopped"
            history = expect(base, path, 200, key)
            stopped = expect(base, monitor_path, 200, key)
            last_stop = stopped["last_exit"]
            assert last_stop == {"code": "stopped", "finished_at": last_stop["finished_at"]}
            assert recent[-1] <= last_stop["finished_at"] <= int(time.time())
            assert stopped == dict(empty, retained_frames=2, latest_frame_at=recent[-1], last_exit=last_stop)
            values = [json.loads(row["capture_json"]) for row in history["captures"]]
            assert [row["captured_at"] for row in values] == recent
            assert all(row["source"] == "local" and row["calibrated"] is False for row in values)
            past = expect(base, path + f"?until={recent[0]}", 200, key)
            assert past["captures"] == history["captures"][:1]
            assert expect(base, path + f"?since={recent[1]}", 200, key)["captures"] == history["captures"][1:]
            evidence_file = root / "local-radio.json"
            saved_bytes = (state / "radio-history.sqlite").read_bytes()
            evidence = expect(base, evidence_path + f"&since={recent[0]}&until={recent[1]}", 200, key)
            assert json.loads(run(env, APP, "radio-evidence", "local", str(recent[0]), str(recent[1]))) == evidence
            records = json.loads(evidence["evidence_json"])
            assert records["history"] == history["captures"] and records["snapshot"] is None
            evidence_file.write_text(json.dumps(evidence))
            result = json.loads(run(env, APP, "radio-evidence-verify", evidence_file))
            assert result["verified"] and result["history_frames"] == 2 and not result["snapshot"]
            assert (state / "radio-history.sqlite").read_bytes() == saved_bytes
            for tampered in (dict(records, history=list(reversed(records["history"]))), dict(records, until=recent[0])):
                payload = json.dumps(tampered)
                evidence_file.write_text(json.dumps(dict(evidence, evidence_json=payload,
                                                         sha256=hashlib.sha256(payload.encode()).hexdigest())))
                assert not json.loads(run(env, APP, "radio-evidence-verify", evidence_file, ok=False))["verified"]
            briefing = f"/api/v1/reports?kind=radio&source=local&since={recent[0]}"
            summary, = expect(base, briefing + f"&until={recent[1]+1}", 200, key)["operational_records"]
            assert summary["id"] == "receiver-history" and summary["frame_count"] == 2
            assert (summary["first_ts"], summary["last_ts"]) == tuple(recent)
            assert summary["peak_power"] == -80 and summary["peak_frequency_hz"] == 100025000
            assert summary["unit"] == "relative-dB" and summary["calibrated"] is False
            assert summary["peak_evidence_digest"] == history["captures"][0]["sha256"]
            assert summary["first_evidence_digest"] == history["captures"][0]["sha256"]
            assert summary["last_evidence_digest"] == history["captures"][1]["sha256"]
            assert summary["activity_threshold"] == -86 and summary["noise_floor_change"] == 0
            assert summary["first_active_bins"] == summary["last_active_bins"] == 1
            assert summary["bins_became_active"] == summary["bins_became_inactive"] == 0
            assert summary["sustained_active_bins"] is None
            partial, = expect(base, briefing + f"&until={recent[1]}", 200, key)["operational_records"]
            assert partial["frame_count"] == 1 and partial["last_ts"] == recent[0]
            assert partial["noise_floor_change"] is None and partial["bins_became_active"] is None
            broken = root / "rtl_power"
            broken.write_text("#!/bin/sh\nprintf 'private driver output\\n' >&2\nexit 2\n")
            broken.chmod(0o700)
            assert json.loads(run(env, APP, *arguments(broken), ok=False))["status"] == "receiver-capture-failed"
            assert expect(base, path, 200, key) == history
            failed = expect(base, monitor_path, 200, key)
            last_failure = failed["last_exit"]
            assert last_failure == {"code": "receiver-capture-failed", "finished_at": last_failure["finished_at"]}
            assert last_stop["finished_at"] <= last_failure["finished_at"] <= int(time.time())
            assert failed == dict(empty, retained_frames=2, latest_frame_at=recent[-1], last_exit=last_failure)
            assert json.loads(run(env, APP, "radio-monitor-status")) == failed
            broken.write_text("#!/bin/sh\nsleep 3\nprintf 'malformed output\\n'\n")
            with subprocess.Popen([APP, *arguments(broken)], cwd=ROOT, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as stale:
                wait_until(lambda: expect(base, monitor_path, 200, key)["status"] == "recording")
                with sqlite3.connect(state / "radio-history.sqlite") as database:
                    database.execute("UPDATE radio_recording SET token='replacement' WHERE id=1")
                stdout, stderr = stale.communicate(timeout=10)
                assert stale.returncode == 1 and json.loads(stdout)["status"] == "invalid-receiver-output", stderr
            assert expect(base, monitor_path, 200, key) == dict(failed, status="recording")
            with sqlite3.connect(state / "radio-history.sqlite") as database:
                database.execute("DELETE FROM radio_recording WHERE token='replacement'")
            verify_network_context(root, state, env, base, key, recent, history)
            assert json.loads(run(env, APP, "radio-monitor-clear"))["status"] == "cleared"
            assert expect(base, path, 200, key)["captures"] == []
            assert expect(base, briefing + f"&until={recent[1]+1}", 200, key)["operational_records"] == []
            with sqlite3.connect(state / "radio-history.sqlite") as database:
                database.execute("INSERT INTO radio_recording (id,token,expires,stopping) VALUES (1,'fixture',1,0)")
            assert expect(base, monitor_path, 200, key) == dict(empty, status="expired", last_exit=last_failure)
            with sqlite3.connect(state / "radio-history.sqlite") as database:
                database.execute("UPDATE radio_recording SET expires=strftime('%s','now')+60,stopping=1 WHERE id=1")
            assert expect(base, monitor_path, 200, key) == dict(empty, status="stopping", last_exit=last_failure)
            with sqlite3.connect(state / "radio-history.sqlite") as database:
                database.execute("DROP TABLE radio_recording_exit")
            assert expect(base, monitor_path, 200, key) == dict(empty, status="stopping")
            with sqlite3.connect(state / "radio-history.sqlite") as database:
                assert not database.execute("SELECT 1 FROM sqlite_master WHERE name='radio_recording_exit'").fetchone()
            verify_repeated_activity(state, env, base, state / "dashboard-key", key, history["captures"][0])
            verify_noise_comparison(state, env, base, state / "dashboard-key", key, history["captures"][0])
            verify_dashboard_clear(state, env, base, key)
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="overwatch-radio-monitor-") as directory:
        verify(Path(directory))
        verify_dashboard_recording(Path(directory))
    print("Radio monitor collected paced local frames, limited retention, filtered playback and stopped cooperatively")
