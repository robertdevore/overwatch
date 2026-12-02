"""Short native collector and dashboard smoke soak on the local workstation."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from check import APP, ROOT, expect, run
from mixed_soak import ready

DURATION_SECONDS = 68


def main():
    idle = sys.argv[1:] == ["--idle"]
    with tempfile.TemporaryDirectory(prefix="overwatch-soak-") as temp:
        directory = Path(temp) / "state"
        env = dict(os.environ, OVERWATCH_STATE=str(directory))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            env["OVERWATCH_PORT"] = str(sock.getsockname()[1])
        base = "http://127.0.0.1:" + env["OVERWATCH_PORT"]
        run(env, APP, "init")
        run(env, APP, "auth-init")
        if not idle:
            run(env, APP, "module", "network", "enable", "15")
        key = (directory / "dashboard-key").read_text().strip()
        start = time.monotonic()
        checks = 0
        with subprocess.Popen([APP, "start"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                ready(process, lambda: expect(base, "/api/v1/modules", 200, key))
                while time.monotonic() - start < DURATION_SECONDS:
                    assert process.poll() is None, "supervisor exited"
                    expect(base, "/api/v1/modules", 200, key)
                    checks += 1
                    time.sleep(2)
                rows = expect(base, "/api/v1/observations?module=network", 200, key)
                diagnostics = expect(base, "/api/v1/diagnostics?source=local&module=network", 200, key)
                if idle:
                    assert rows == [] and diagnostics["observations"]["accepted_last_minute"] == 0
                else:
                    assert len(rows) >= 4, "network collector stopped recording"
                    assert diagnostics["observations"]["accepted_last_minute"] > 0
                    run(env, APP, "module", "network", "disable", "15")
                resources = diagnostics["resources"]
                assert resources["status"] == "sampled" and len(resources["history"]) >= 2
                metrics = resources["latest"]["metrics"]
                assert 0 <= metrics["host_cpu_percent"] <= 100 and metrics["collector_cpu_percent_of_core"] >= 0
                assert metrics["collector_resident_bytes"] > 0 and metrics["volume_bytes"] > 0
                timings = metrics["module_poll_timing"]
                calls = metrics["adapter_call_timing"]
                if idle:
                    assert timings == {} and calls == {}
                else:
                    assert set(timings) == {"network"}
                    assert timings["network"]["count"] > 0
                    assert 0 < timings["network"]["mean_ms"] <= timings["network"]["max_ms"]
                    assert set(calls) == {"network"}
                    assert calls["network"]["count"] == timings["network"]["count"]
                    assert 0 < calls["network"]["mean_ms"] <= calls["network"]["max_ms"] <= timings["network"]["max_ms"]
            finally:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    raise
        try:
            expect(base, "/", 200)
        except OSError:
            pass
        else:
            raise AssertionError("dashboard listener survived supervisor shutdown")
        print(json.dumps({"mode": "idle" if idle else "active", "duration_seconds": round(time.monotonic() - start, 1),
                          "resource_samples": len(resources["history"]), "latest_resources": metrics,
                          "accepted_last_minute": diagnostics["observations"]["accepted_last_minute"],
                          "authenticated_health_checks": checks, "native_network_observations": len(rows),
                          "supervisor_shutdown": "verified"}))


if __name__ == "__main__":
    main()
