"""Exercise native ICMP monitoring against the workstation loopback only."""
import errno
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile

from check import APP, ROOT, expect, run
from recovery import wait_until


def main():
    launcher = Path(sys.argv[1]).resolve(strict=True) if len(sys.argv) == 2 else APP
    isolated_drop = os.environ.get("OVERWATCH_TEST_LINUX_ICMP_LOSS") == "1"
    if isolated_drop:
        assert os.readlink("/proc/self/ns/net") != os.readlink("/proc/1/ns/net")
    with tempfile.TemporaryDirectory(prefix="overwatch-icmp-health-") as temp, socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
        reserve.close()
        state = Path(temp)
        env = dict(os.environ, OVERWATCH_STATE=temp, OVERWATCH_PORT=str(port), KUJO_MODULE_PATH=str(ROOT))
        if launcher == APP:
            assert "Overwatch bounded ICMP summary checks passed" in run(env, "kujo", "run", "tests/icmp_health.kujo")
        run(env, launcher, "auth-init")
        run(env, launcher, "module", "network", "enable", "60")
        key = (state / "dashboard-key").read_text().strip()
        database = state / "overwatch.sqlite"
        base, path = f"http://127.0.0.1:{port}", "/api/v1/icmp-health"
        probe = {"address": "127.0.0.1", "requests": 4, "authorized": True}

        def settings():
            return expect(base, path, 200, key)

        def put(value, status=200):
            return expect(base, path, status, key, json.dumps(value).encode())

        def due():
            with sqlite3.connect(database) as db:
                db.execute("UPDATE modules SET last_attempt=NULL WHERE id='network'")

        def check_sample(loss, latency):
            previous = settings()["results"]

            def latest():
                samples = settings()["results"]
                return samples if samples != previous else None

            due()
            results = wait_until(latest)
            by_metric = {row["metric"]: row["value"] for row in results}
            assert len(by_metric) == len(results)
            assert by_metric["icmp_loss"] == loss, results
            if latency:
                assert 0 <= by_metric["icmp_latency"] <= 12000, results
                assert len({row["ts"] for row in results}) == 1
            else:
                assert "icmp_latency" not in by_metric, results
            return settings()["probe"]["series"]

        with subprocess.Popen([launcher, "start"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as supervisor:
            try:
                wait_until(settings)
                assert settings() == {"status": "ready", "probe": None, "results": []}
                expect(base, path, 401)
                expect(base, path, 401, data=json.dumps(probe).encode())
                for query in ("?source=synthetic", "?source=router", "?since=1", "?until=1"):
                    expect(base, path + query, 400, key)
                    expect(base, path + query, 400, key, json.dumps(probe).encode())
                for invalid in ({"authorized": False}, {"authorized": 1}, {"requests": 2}, {"requests": 6},
                                {"address": "localhost"}, {"address": "127.0.0.0/8"}, {"address": "224.0.0.1"},
                                {"address": "ff02::1%lo0"}, {"address": "fe80::1"}, {"address": "::ffff:7f00:1"}):
                    put({**probe, **invalid}, 400)
                put(probe)
                first = check_sample(0, True)
                monitor = "/api/v1/icmp-availability"
                policy = json.dumps({"series": first, "required": 2, "priority": 3}).encode()
                expect(base, monitor, 401, data=policy)
                expect(base, monitor + "?source=synthetic", 400, key, policy)
                expect(base, monitor, 200, key, policy)
                assert settings()["monitor"] == {"required": 2, "priority": 3}
                history = expect(base, "/api/v1/availability-history?source=local&module=network&subject=" + first, 200, key)
                assert history["rows"][0]["cells"][-1]["state"] == "echo-replied"
                assert history["rows"][0]["cells"][-1]["impairments"] == 0
                put(probe)
                assert settings()["probe"]["series"] == first
                run(env, launcher, "icmp-health", "authorize", "::1", "5")
                assert check_sample(0, True) != first
                assert settings()["monitor"] is None
                expect(base, monitor, 404, key, policy)
                # Linux CI drops only this loopback destination inside a private namespace.
                if isolated_drop:
                    put({**probe, "address": "127.0.0.2"})
                    silent_series = settings()["probe"]["series"]
                    rule = json.dumps({"series": silent_series, "required": 2, "priority": 3}).encode()
                    expect(base, monitor, 200, key, rule)
                    check_sample(100, False)
                    alerts_path = "/api/v1/alerts?source=local"
                    assert not [row for row in expect(base, alerts_path, 200, key)
                                if row["subject"] == silent_series]
                    check_sample(100, False)
                    alerts = [row for row in expect(base, alerts_path, 200, key)
                              if row["subject"] == silent_series]
                    assert len(alerts) == 1 and alerts[0]["state"] == "open"
                else:
                    with socket.socket() as local:
                        try:
                            local.bind(("127.0.0.2", 0))
                        except OSError as error:
                            if error.errno != errno.EADDRNOTAVAIL:
                                raise
                            put({**probe, "address": "127.0.0.2"})
                            check_sample(100, False)
                put({"enabled": False})
                assert settings()["probe"] is None
                with sqlite3.connect(database) as db:
                    rows = db.execute("SELECT payload FROM observations WHERE metric IN ('icmp_latency','icmp_loss')").fetchall()
                    audit = db.execute("SELECT action,subject FROM audit WHERE action LIKE 'icmp-health-%'").fetchall()
                assert len(rows) >= 4
                assert sum(action == "icmp-health-enabled" for action, _ in audit) == 1
                assert sum(action == "icmp-health-disabled" for action, _ in audit) == 1
                assert all(address not in json.dumps(rows + audit) for address in ("127.0.0.1", "127.0.0.2", "::1"))
                timeline = expect(base, "/api/v1/timeline?source=local&module=network", 200, key)
                assert {"icmp-health-enabled", "icmp-health-updated", "icmp-health-disabled"} <= {row["detail"] for row in timeline}
                assert json.loads(run(env, launcher, "verify"))["verified"] >= len(rows)
            finally:
                supervisor.terminate()
                supervisor.wait(timeout=17)
    print("Overwatch authorized ICMP health checks passed")


if __name__ == "__main__":
    main()
