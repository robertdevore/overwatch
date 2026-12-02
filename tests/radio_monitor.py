"""Qualify paced receiver history with a simulated device."""
from contextlib import closing, contextmanager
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


def verify(root):
    state = root / "state"
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port))
    run(env, APP, "auth-init")
    key = (state / "dashboard-key").read_text().strip()
    base = f"http://127.0.0.1:{port}"
    path = "/api/v1/radio/history"
    monitor_path = "/api/v1/radio/status"
    with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            wait_until(lambda: expect(base, path, 200, key))
            expect(base, path, 401)
            expect(base, path + "?source=synthetic", 400, key)
            expect(base, path + "?since=10&until=9", 400, key)
            assert expect(base, path, 200, key)["captures"] == []
            empty = {"schema": "overwatch.radio-monitor-status/v1", "status": "idle",
                     "retained_frames": 0, "latest_frame_at": None, "last_exit": None}
            expect(base, monitor_path, 401)
            expect(base, monitor_path + "?source=synthetic", 400, key)
            expect(base, monitor_path + "?until=100", 400, key)
            assert expect(base, monitor_path, 200, key) == empty
            assert json.loads(run(env, APP, "radio-monitor-status")) == empty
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
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="overwatch-radio-monitor-") as directory:
        verify(Path(directory))
    print("Radio monitor collected paced local frames, limited retention, filtered playback and stopped cooperatively")
