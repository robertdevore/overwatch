"""Check bounded receiver capture using a simulated rtl_power subprocess."""
import argparse
import hashlib
import json
import os
import shlex
from pathlib import Path
import socket
import stat
import subprocess
import tempfile

from check import APP, ROOT, UnexpectedHTTPStatus, expect, run
from recovery import wait_until

DRIVER = ROOT / "tests/fixtures/rtl_power"
SELECTION = ("0", "100000000", "100100000", "25000")


def verify(root, launcher):
    state = root / "state"
    settings = dict(os.environ, OVERWATCH_STATE=str(state))
    settings.pop("OVERWATCH_RTL_POWER", None)
    run(settings, launcher, "auth-init")
    key = (state / "dashboard-key").read_text().strip()
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = dict(settings, OVERWATCH_PORT=str(port))
    base = f"http://127.0.0.1:{port}"
    route = "/api/v1/radio/capture"
    target = state / "radio-capture.json"
    with subprocess.Popen([launcher, "dashboard"], cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            wait_until(lambda: expect(base, route, 404, key))
            expect(base, route, 401)
            assert expect(base, "/api/v1/radio/preview", 200, key) == {"enabled": False}
            expect(base, "/api/v1/radio/preview", 409, key, b'{}')
            ephemeral = json.loads(run(env, launcher, "radio-capture", "--no-store", DRIVER, *SELECTION, "12.5"))
            assert ephemeral["sha256"] == hashlib.sha256(ephemeral["capture_json"].encode()).hexdigest()
            ephemeral_sample = json.loads(ephemeral["capture_json"])
            assert ephemeral_sample["requested_gain"] == "12.5"
            assert ephemeral_sample["frame"]["bins"] == [-90, -80, -92, -88]
            assert not target.exists() and not list(state.glob(".radio-capture.*"))
            expect(base, route, 404, key)
            evidence_route = "/api/v1/radio/evidence?source=local"
            expect(base, evidence_route, 404, key)
            stamp = ephemeral_sample["captured_at"]
            report_route = f"/api/v1/reports?kind=radio&source=local&since={stamp}&until={stamp+1}"
            assert expect(base, report_route, 200, key)["operational_records"] == []
            output = json.loads(run(env, launcher, "radio-capture", DRIVER, *SELECTION, "12.5"))
            payload = json.loads(output["capture_json"])
            assert output["sha256"] == hashlib.sha256(output["capture_json"].encode()).hexdigest()
            assert payload["source"] == "local" and payload["receiver"] == "rtl-sdr"
            assert payload["unit"] == "relative-dB" and payload["calibrated"] is False
            assert payload["requested_gain"] == "12.5"
            assert payload["frame"] == {
                "start_hz": 100000000, "end_hz": 100100000, "step_hz": 25000,
                "samples": 8, "bins": [-90, -80, -92, -88],
            }
            assert expect(base, route, 200, key) == output
            stamp = payload["captured_at"]
            bundle = expect(base, evidence_route + f"&since={stamp}&until={stamp}", 200, key)
            evidence = json.loads(bundle["evidence_json"])
            assert evidence["snapshot"] == output and evidence["history"] == []
            sample = root / "snapshot-evidence.json"
            sample.write_text(json.dumps(bundle))
            receipt = json.loads(run(env, launcher, "radio-evidence-verify", sample))
            assert receipt["verified"] and receipt["snapshot"] and receipt["history_frames"] == 0
            report_route = f"/api/v1/reports?kind=radio&source=local&since={stamp}&until={stamp+1}"
            single, = expect(base, report_route, 200, key)["operational_records"]
            assert single["id"] == "receiver-snapshot" and single["frame_count"] == 1
            assert single["peak_power"] == -80 and single["peak_evidence_digest"] == output["sha256"]
            assert stat.S_IMODE(target.stat().st_mode) == 0o600
            expect(base, route + "?source=synthetic", 400, key)
            expect(base, route + "?until=1", 400, key)
            expect(base, route + "?since=1", 400, key)
            assert expect(base, "/api/v1/radio/replay", 200, key)["source"] == "synthetic"

            automatic = json.loads(run(env, launcher, "radio-capture", DRIVER, *SELECTION))
            assert json.loads(automatic["capture_json"])["requested_gain"] == "auto"
            assert expect(base, route, 200, key) == automatic
            saved = target.read_bytes()
            json.loads(run(env, launcher, "radio-capture", "--no-store", DRIVER, *SELECTION, "12.5"))
            run(env, launcher, "radio-capture", "--no-store", DRIVER, "16", *SELECTION[1:], ok=False)
            assert target.read_bytes() == saved and not list(state.glob(".radio-capture.*"))
            assert expect(base, route, 200, key) == automatic
            for override in (
                {"requested_gain": 12.5}, {"requested_gain": "50"},
                {"requested_low_hz": 100025000, "requested_high_hz": 100125000},
                {"requested_max_bin_hz": 20000},
            ):
                encoded = json.dumps(dict(payload, **override))
                target.write_text(json.dumps(dict(output, capture_json=encoded,
                                                   sha256=hashlib.sha256(encoded.encode()).hexdigest())))
                expect(base, route, 503, key)
            target.write_text(json.dumps(output))
            assert expect(base, route, 200, key) == output

            invalid_driver = root / "rtl_power"
            for line in (
                "2026-12-01, 07:00:00, 99975000, 100100000, 25000.00, 8, -90, -80, -92, -88, -88",
                "2026-12-01, 07:00:00, 100000000, 100100000, 25000.00, 8, -90, nan, -92, -88",
                "2026-12-01, 07:00:00, 100000000, 100100000, 25000.00, 8, -90, -80, -92, -88, -60",
                "x" * 17000,
            ):
                invalid_driver.write_text(f"#!/bin/sh\nprintf '%s\\n' '{line}'\n")
                invalid_driver.chmod(0o700)
                run(env, launcher, "radio-capture", invalid_driver, *SELECTION, ok=False)
                assert expect(base, route, 200, key) == output
            run(env, launcher, "radio-capture", DRIVER, "16", *SELECTION[1:], ok=False)
            run(env, launcher, "radio-capture", DRIVER, *SELECTION, "52", ok=False)
            assert not list(state.glob(".radio-capture.*"))
            payload["frame"]["bins"] = ["invalid"]
            encoded = json.dumps(payload)
            target.write_text(json.dumps(dict(output, capture_json=encoded,
                                               sha256=hashlib.sha256(encoded.encode()).hexdigest())))
            expect(base, route, 503, key)
            expect(base, evidence_route, 503, key)
            assert expect(base, report_route, 200, key)["operational_records"] == [
                {"id": "receiver-snapshot", "status": "invalid-receiver-capture"},
            ]
            assert json.loads(run(env, launcher, "radio-capture-clear")) == {"status": "cleared"}
            expect(base, route, 404, key)
        finally:
            server.terminate()
            server.wait(timeout=10)


def verify_preview(root, launcher):
    root.mkdir()
    state = root / "state"
    driver = root / "rtl_power"
    started = root / "driver-started"
    release = root / "release-driver"
    driver.write_text(DRIVER.read_text().replace("set -eu\n", (
        f"set -eu\n: > {shlex.quote(str(started))}\n"
        f"while [ ! -f {shlex.quote(str(release))} ]; do /bin/sleep 0.1; done\n"
    )))
    driver.chmod(0o700)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port),
               OVERWATCH_RTL_POWER=str(driver))
    run(env, launcher, "auth-init")
    key_file = state / "dashboard-key"
    key = key_file.read_text().strip()
    base = f"http://127.0.0.1:{port}"
    route = "/api/v1/radio/preview"
    selection = {"device": 0, "low_hz": 100000000, "high_hz": 100100000, "max_bin_hz": 25000, "gain": "12.5"}
    encoded = json.dumps(selection).encode()
    with subprocess.Popen([launcher, "dashboard"], cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            assert wait_until(lambda: expect(base, route, 200, key)) == {"enabled": True}
            expect(base, route, 401)
            expect(base, route, 401, data=encoded)
            expect(base, route, 401, key, encoded, headers={"Origin": "http://fixture.invalid"})
            for scope in ("?source=synthetic", "?source=router", "?since=1", "?until=1"):
                expect(base, route + scope, 400, key, encoded)
            for invalid in (dict(selection, device=16), dict(selection, gain="50"),
                            dict(selection, low_hz=True), dict(selection, path=str(driver)), {"device": 0}):
                try:
                    expect(base, route, 400, key, json.dumps(invalid).encode())
                except AssertionError as error:
                    raise AssertionError(f"Preview accepted malformed input {invalid!r}: {error}") from error
            assert not started.exists()
            def result_for(ticket, status=200):
                def poll():
                    try:
                        return expect(base, route + "?ticket=" + ticket, status, key)
                    except UnexpectedHTTPStatus as error:
                        if error.status != 202:
                            raise
                        return None
                return wait_until(poll, timeout=15)

            ticket = expect(base, route, 202, key, encoded)["ticket"]
            try:
                wait_until(started.exists)
                assert expect(base, route, 200, key) == {"enabled": True}
                expect(base, route + "?ticket=" + ticket, 401)
                assert expect(base, route + "?ticket=" + ticket, 202, key) == {"ticket": ticket}
                expect(base, route, 409, key, encoded)
                cli = json.loads(run(env, launcher, "radio-capture", "--no-store", DRIVER, *SELECTION, ok=False))
                assert cli["error"] == "receiver-busy"
                monitor = json.loads(run(env, launcher, "radio-monitor", DRIVER, *SELECTION, "12.5", "10", "2", ok=False))
                assert monitor["status"] == "receiver-busy"
            finally:
                release.touch()
            result = result_for(ticket)
            expect(base, route + "?ticket=" + ticket, 404, key)
            assert result["sha256"] == hashlib.sha256(result["capture_json"].encode()).hexdigest()
            assert json.loads(result["capture_json"])["frame"]["bins"] == [-90, -80, -92, -88]
            expect(base, "/api/v1/radio/capture", 404, key)
            expect(base, "/api/v1/radio/evidence?source=local", 404, key)
            assert expect(base, "/api/v1/radio/history", 200, key)["captures"] == []
            assert expect(base, "/api/v1/radio/status", 200, key)["status"] == "idle"
            if env.get("OVERWATCH_BROWSER"):
                print(run(env, "node", "tests/browser.mjs", base, key_file, "radio-preview", timeout=30).strip())
            with subprocess.Popen([launcher, "radio-monitor", str(DRIVER), *SELECTION, "12.5", "10", "2"],
                                  cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as monitor:
                try:
                    wait_until(lambda: expect(base, "/api/v1/radio/status", 200, key)["status"] == "recording")
                    ticket = expect(base, route, 202, key, encoded)["ticket"]
                    assert result_for(ticket, 409) == {"error": "receiver-busy"}
                finally:
                    expect(base, "/api/v1/radio/monitor", 200, key, b'{"action":"stop"}')
                    monitor.wait(timeout=12)
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher", nargs="?", type=Path, default=APP)
    launcher = parser.parse_args().launcher.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="overwatch-receiver-") as directory:
        verify(Path(directory), launcher)
        verify_preview(Path(directory) / "preview", launcher)
    print("RTL-SDR command, bounded CSV, private capture and authenticated local API passed with a simulated driver")
