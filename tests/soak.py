"""Short native collector and dashboard smoke soak on the local workstation."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from check import APP, ROOT, expect, run

DURATION_SECONDS = 65


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-soak-") as temp:
        directory = Path(temp) / "state"
        env = dict(os.environ, OVERWATCH_STATE=str(directory))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            env["OVERWATCH_PORT"] = str(sock.getsockname()[1])
        base = "http://127.0.0.1:" + env["OVERWATCH_PORT"]
        run(env, APP, "init")
        run(env, APP, "auth-init")
        run(env, APP, "module", "network", "enable", "15")
        key = (directory / "dashboard-key").read_text().strip()
        start = time.monotonic()
        checks = 0
        with subprocess.Popen([APP, "start"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                time.sleep(1)
                while time.monotonic() - start < DURATION_SECONDS:
                    assert process.poll() is None, "supervisor exited"
                    expect(base, "/api/v1/modules", 200, key)
                    checks += 1
                    time.sleep(2)
                rows = expect(base, "/api/v1/observations?module=network", 200, key)
                assert len(rows) >= 4, "network collector stopped recording"
                run(env, APP, "module", "network", "disable", "15")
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
        print(json.dumps({"duration_seconds": round(time.monotonic() - start, 1),
                          "authenticated_health_checks": checks, "native_network_observations": len(rows),
                          "supervisor_shutdown": "verified"}))


if __name__ == "__main__":
    main()
