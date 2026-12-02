"""Qualify the demonstration launcher against an isolated dashboard."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from check import ROOT, expect


def qualify(launcher):
    with tempfile.TemporaryDirectory(prefix="ow-demo-") as temporary:
        root = Path(temporary)
        existing = root / "existing"
        existing.mkdir()
        marker = existing / "marker"
        marker.write_text("Existing workspace")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ, TMPDIR=temporary, OVERWATCH_STATE=str(existing), OVERWATCH_DESKTOP_KEY="0" * 64)
        log = root / "launcher.log"
        with log.open("w") as output:
            app = subprocess.Popen(
                [launcher, "demo-workspace", str(port)],
                cwd=ROOT, env=env, stdout=output, stderr=output,
            )
            try:
                for _ in range(200):
                    assert app.poll() is None, log.read_text()
                    try:
                        html = expect(base, "/", 200)
                        break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise AssertionError(log.read_text())
                state, = [Path(line.removeprefix("Private demo state ")) for line in log.read_text().splitlines()
                          if line.startswith("Private demo state ")]
                assert state.parent == root and state != existing
                assert list(existing.iterdir()) == [marker] and marker.read_text() == "Existing workspace"
                assert b'id="demo-workspace-notice" class="note">Demonstration workspace' in html
                assert b'value="synthetic" selected>Synthetic replay' in html
                key_file = state / "dashboard-key"
                key = key_file.read_text().strip()
                assert key != env["OVERWATCH_DESKTOP_KEY"] and key_file.stat().st_mode & 0o777 == 0o600
                assert not (state / "fixture-sensor-key").exists()
                assert not list(state.glob(".collector.*"))

                expect(base, "/api/v1/observations?source=synthetic", 401)
                observations = expect(base, "/api/v1/observations?source=synthetic", 200, key)
                assert len(observations) == 36 and {row["source"] for row in observations} == {"synthetic"}
                assert expect(base, "/api/v1/observations?source=local", 200, key) == []
                first_sample = min(row["ts"] for row in observations)
                playback = expect(base, f"/api/v1/observations?source=synthetic&until={first_sample}", 200, key)
                assert len(playback) == 4 and all(row["ts"] == first_sample for row in playback)
                digest = observations[0]["digest"]
                assert expect(base, f"/api/v1/evidence?source=synthetic&digest={digest}", 200, key)["verified"]
                assert len(expect(base, "/api/v1/radio/replay", 200, key)["frames"]) == 18
                report_path = "/api/v1/reports?kind=evidence&source=synthetic&since=1780000000&until=1780000700&format=bundle&observations=1"
                bundle = root / "evidence.json"
                evidence = expect(base, report_path, 200, key)
                bundle.write_text(json.dumps(evidence))
                offline_state = root / "offline-state"
                result = subprocess.run([launcher, "brief-verify", bundle], cwd=ROOT,
                                        env=dict(env, OVERWATCH_STATE=str(offline_state)), check=True,
                                        capture_output=True, text=True, timeout=15)
                replays = json.loads(result.stdout)["rule_replay"]["findings"]
                assert any(row["method"] == "threshold-rule-v1" and row["status"] == "reproduced" for row in replays)
                assert not offline_state.exists()
                report = json.loads(evidence["payload_json"])
                threshold = next(row for row in report["findings"] if row["method"] == "threshold-rule-v1")
                threshold["threshold_rule"]["clear"] = threshold["threshold"]
                evidence["payload_json"] = json.dumps(report)
                evidence["digest"] = hashlib.sha256(evidence["payload_json"].encode()).hexdigest()
                bundle.write_text(json.dumps(evidence))
                rejected = subprocess.run([launcher, "brief-verify", bundle], cwd=ROOT, env=env,
                                          capture_output=True, text=True, timeout=15)
                assert rejected.returncode != 0 and json.loads(rejected.stdout)["error"] == "report-rule-replay-mismatch"
                graph = expect(base, "/api/v1/topology?scope=demo-lab", 200, key)
                assert {(edge["from"], edge["to"]) for edge in graph["edges"]} == {
                    ("asset:lab-gateway", "asset:demo-access-point"),
                }
                sensors = expect(base, "/api/v1/sensors", 200, key)
                assert [(row["id"], row["status"]) for row in sensors] == [("demo-sensor", "enrolled")]
                findings = expect(base, "/api/v1/findings?source=synthetic", 200, key)
                related = next(row for row in findings if json.loads(row["evidence"]).get("correlation", {}).get("links"))
                hypotheses = expect(base, f"/api/v1/hypotheses?source=synthetic&id={related['id']}", 200, key)
                assert hypotheses["correlation"]["links"]
                alerts = expect(base, "/api/v1/alerts?source=synthetic", 200, key)
                update = json.dumps({"id": alerts[0]["id"], "state": "resolved"}).encode()
                expect(base, "/api/v1/alerts?source=synthetic", 200, key, update)
                assert expect(base, "/api/v1/alert-history?source=synthetic", 200, key)[0]["event"] == "resolved"
                for enabled in (1, 0):
                    settings = json.dumps({"id": "wifi", "enabled": enabled, "interval_s": 60}).encode()
                    expect(base, "/api/v1/modules", 200, key, settings)
                    wifi = next(row for row in expect(base, "/api/v1/modules", 200, key) if row["id"] == "wifi")
                    assert bool(wifi["enabled"]) == bool(enabled)
                assert not list(state.glob(".collector.*"))
                jobs = expect(base, "/api/v1/jobs", 200, key)
                assert {row["name"] for row in jobs} == {"demo-baseline", "demo-brief"}
                assert all(not row["enabled"] for row in jobs)
                for name, schema in (("demo-baseline", "overwatch.baseline-evaluation/v1"), ("demo-brief", "overwatch.report/v1")):
                    run, = expect(base, "/api/v1/jobs?name=" + name, 200, key)
                    assert run["status"] == "completed"
                    assert expect(base, f"/api/v1/job-result?id={run['id']}", 200, key)["schema"] == schema

                if os.environ.get("OVERWATCH_BROWSER"):
                    subprocess.run(
                        ["node", "tests/browser.mjs", base, str(key_file), "demo-workspace"],
                        cwd=ROOT, env=env, check=True, timeout=60,
                    )
            finally:
                if app.poll() is None:
                    app.terminate()
                    app.wait(timeout=8)
    print("Overwatch demonstration workspace checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher", nargs="?", type=Path, default=ROOT / "overwatch")
    qualify(parser.parse_args().launcher.resolve())
