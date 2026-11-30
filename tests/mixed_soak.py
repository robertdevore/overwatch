"""Bounded workload on an isolated workstation, sensor and loopback dashboard."""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import ssl
import statistics
import subprocess
import tempfile
import time

from check import APP, ROOT, expect, run
from sensors import CERTIFICATE_CONF

MODULES = ("wifi", "bluetooth", "network")
WORKFLOWS = ("mixed-report", "mixed-verify", "mixed-backup")


def free_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


@contextmanager
def service(env, *args):
    with subprocess.Popen(
        [APP, *args], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    raise


def ready(process, check):
    limit = time.monotonic() + 12
    while time.monotonic() < limit:
        assert process.poll() is None, "service exited before readiness"
        try:
            check()
            return
        except OSError:
            time.sleep(0.1)
    raise AssertionError("service readiness deadline expired")


def latency(samples):
    ordered = sorted(samples)
    return {
        "requests": len(ordered),
        "median_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[math.ceil(len(ordered) * 0.95) - 1], 3),
        "max_ms": round(ordered[-1], 3),
    }


def signal_port(port):
    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
        pass


def retained(database):
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        return connection.execute(
            "SELECT source,module,count(*),min(ts),max(ts) FROM observations "
            "GROUP BY source,module ORDER BY source,module"
        ).fetchall()


def size(path):
    return path.stat().st_size if path.exists() else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    if not 90 <= args.seconds <= 86400:
        parser.error("seconds must be between 90 and 86400")

    with tempfile.TemporaryDirectory(prefix="overwatch-mixed-soak-") as temp:
        root = Path(temp)
        state = root / "workstation"
        database = state / "overwatch.sqlite"
        port, receiver_port = free_port(), free_port()
        while port == receiver_port:
            receiver_port = free_port()
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port),
                   OVERWATCH_DB_MAX_PAGES="4096", OVERWATCH_LOG_LEVEL="info")
        client = dict(env, OVERWATCH_STATE=str(root / "agent"))
        base = f"http://127.0.0.1:{port}"
        run(env, APP, "init")
        run(env, APP, "auth-init")
        key = (state / "dashboard-key").read_text().strip()
        for module in MODULES:
            run(env, APP, "module", module, "enable", "15")
        run(env, APP, "schedule", WORKFLOWS[0], "report", "daily", "local", "5")
        run(env, APP, "schedule", WORKFLOWS[1], "verify", "5")
        run(env, APP, "schedule", WORKFLOWS[2], "backup", "60")

        config, cert, private, token = (root / filename for filename in ("openssl.cnf", "ca.pem", "key.pem", "token"))
        config.write_text(CERTIFICATE_CONF)
        run(env, "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-days", "2", "-config", config, "-keyout", private, "-out", cert)
        private.chmod(0o600)
        token.write_text(secrets.token_hex(32))
        token.chmod(0o600)
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        run(env, APP, "sensor-enroll", "mixed-node", "Mixed load sensor", "localhost-test", "network", token)
        initial_file_bytes = size(database)
        routes = {
            "modules": "/api/v1/modules",
            "diagnostics": "/api/v1/diagnostics",
            "local_history": "/api/v1/observations?source=local&latest=1",
            "local_findings": "/api/v1/findings?source=local&latest=1",
            "sensor_history": "/api/v1/observations?source=sensor&latest=1",
            "event_page": "/api/v1/events?source=local",
        }
        samples = {name: [] for name in routes}
        cursor = ""
        resources = {}
        highest_file_bytes = initial_file_bytes
        highest_wal_bytes = 0
        start = time.monotonic()
        with ExitStack() as services:
            parent = services.enter_context(service(env, "start"))
            ready(parent, lambda: expect(base, "/api/v1/modules", 200, key))
            startup_ms = round((time.monotonic() - start) * 1000, 3)
            receiver = services.enter_context(service(env, "sensor-listen", "127.0.0.1", str(receiver_port), cert, private))
            ready(receiver, lambda: signal_port(receiver_port))
            agent = services.enter_context(service(client, "sensor-agent", "mixed-node", "localhost",
                                                   str(receiver_port), cert, pin, token, "network", "15"))
            measurement_start = time.monotonic()
            next_tick = measurement_start
            while time.monotonic() - measurement_start < args.seconds:
                assert all(process.poll() is None for process in (parent, receiver, agent))
                for name, path in routes.items():
                    headers = {"Accept": "text/event-stream"} if name == "event_page" else {}
                    if headers and cursor:
                        headers["Last-Event-ID"] = cursor
                    begin = time.perf_counter()
                    response = expect(base, path, 200, key, headers=headers)
                    samples[name].append((time.perf_counter() - begin) * 1000)
                    if name == "event_page":
                        ids = [line[4:] for line in response.decode().splitlines() if line.startswith("id: ")]
                        assert ids and ("event: checkpoint" in response.decode() or "event: reset" in response.decode())
                        cursor = ids[-1]
                    elif name == "diagnostics":
                        for point in response["resources"]["history"]:
                            resources[point["recorded_at"]] = point["metrics"]
                highest_file_bytes = max(highest_file_bytes, size(database))
                highest_wal_bytes = max(highest_wal_bytes, size(Path(str(database) + "-wal")))
                next_tick += 5
                time.sleep(max(0, next_tick - time.monotonic()))
            observed_seconds = round(time.monotonic() - measurement_start, 3)
            latest = expect(base, "/api/v1/modules", 200, key)
            histories = {name: json.loads(run(env, APP, "job-runs", name)) for name in WORKFLOWS}
            logs = expect(base, "/api/v1/diagnostic-events?level=warn", 200, key)
        shutdown_seconds = round(time.monotonic() - measurement_start - observed_seconds, 3)
        for listener in (port, receiver_port):
            try:
                signal_port(listener)
            except OSError:
                pass
            else:
                raise AssertionError("a loopback listener survived shutdown")
        assert not list(state.glob(".collector.*")) and not list(Path(client["OVERWATCH_STATE"]).glob(".collector.*"))
        rows = retained(database)
        total = sum(row[2] for row in rows)
        verified = json.loads(run(env, APP, "verify"))["verified"]
        assert verified == total
        backup = root / "final.sqlite"
        run(env, APP, "backup", backup)
        restored = dict(env, OVERWATCH_STATE=str(root / "restored"))
        assert json.loads(run(restored, APP, "restore", backup))["verified"] == verified
        assert retained(Path(restored["OVERWATCH_STATE"]) / "overwatch.sqlite") == rows
        useful_cpu = [point for point in resources.values() if point["collector_cpu_percent_of_core"] is not None]
        payload = {
            "duration_seconds": observed_seconds,
            "dashboard_startup_ms": startup_ms,
            "interval_seconds": 15,
            "dashboard_request_interval_seconds": 5,
            "request_latency": {name: latency(values) for name, values in samples.items()},
            "observation_counts": [
                {"source": source, "module": module, "count": count, "span_seconds": last - first}
                for source, module, count, first, last in rows
            ],
            "module_health": {row["id"]: row["health"] for row in latest},
            "workflows": {name: [row["status"] for row in history] for name, history in histories.items()},
            "resource_samples": len(resources),
            "collector_cpu_intervals": len(useful_cpu),
            "collector_cpu_mean_percent_of_core": statistics.mean(
                point["collector_cpu_percent_of_core"] for point in useful_cpu
            ) if useful_cpu else None,
            "collector_cpu_peak_percent_of_core": max(
                (point["collector_cpu_percent_of_core"] for point in useful_cpu), default=None
            ),
            "collector_peak_resident_bytes": max(
                (point["collector_resident_bytes"] for point in resources.values()
                 if point["collector_resident_bytes"] is not None), default=None
            ),
            "initial_sqlite_bytes": initial_file_bytes,
            "final_sqlite_bytes": size(database),
            "peak_observed_sqlite_bytes": highest_file_bytes,
            "peak_observed_wal_bytes": highest_wal_bytes,
            "verified_restored_observations": verified,
            "warning_codes": sorted({row["code"] for row in logs["events"]}),
            "shutdown_seconds": shutdown_seconds,
        }
        print(json.dumps(payload), flush=True)
        assert useful_cpu, "resource probes did not produce a CPU interval"
        assert all(payload["module_health"][module] == "ready" for module in MODULES)
        assert all(any(source == "local" and seen == module and count >= 4 and span >= args.seconds - 55
                       for source, seen, count, first, last in rows for span in [last - first])
                   for module in MODULES), "native observation coverage did not span the run"
        assert any(source == "sensor" and count >= 4 and last - first >= args.seconds - 55
                   for source, _, count, first, last in rows), "TLS sensor observations did not span the run"
        assert all(history and all(row["status"] == "completed" for row in history)
                   for history in histories.values()), "scheduled workflow did not complete"
        assert not payload["warning_codes"], "supervised workload reported warnings"


if __name__ == "__main__":
    main()
