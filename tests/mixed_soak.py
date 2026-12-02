"""Bounded workload on an isolated workstation, sensor and loopback dashboard."""
import argparse
from contextlib import ExitStack, closing, contextmanager, suppress
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import sqlite3
import ssl
import statistics
import subprocess
import sys
import tempfile
from threading import Thread
import time

from check import APP, ROOT, expect, run, UnexpectedHTTPStatus
from sensors import CERTIFICATE_CONF

MODULES = ("wifi", "bluetooth", "network")
WORKFLOWS = ("mixed-report", "mixed-verify", "mixed-backup")
SERIES = {("local", module) for module in MODULES} | {("sensor", "network")}
SERVICE_STOP_TIMEOUT = 15


def free_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


@contextmanager
def service(env, *args, tail=None):
    output, writer = socket.socketpair()
    if tail is None:
        tail = bytearray()

    def drain_output():
        while chunk := output.recv(4096):
            tail.extend(chunk)
            del tail[:-4096]

    with output, writer:
        process = subprocess.Popen([APP, *args], cwd=ROOT, env=env, stdout=writer,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        writer.close()
        reader = Thread(target=drain_output)
        reader.start()
        code = None
        try:
            try:
                yield process
            finally:
                unwinding = sys.exc_info()[0] is not None
                code = process.poll()
                cleanup_failure = None
                try:
                    if code is None:
                        process.terminate()
                        try:
                            process.wait(timeout=SERVICE_STOP_TIMEOUT)
                        except subprocess.TimeoutExpired:
                            cleanup_failure = "cooperative-stop-timeout"
                finally:
                    # A supervisor may exit before its subprocesses, or stall during shutdown.
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    if process.poll() is None:
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            cleanup_failure = "forced-stop-timeout"
                    reader.join(timeout=1)
                    if reader.is_alive():
                        with suppress(OSError):
                            output.shutdown(socket.SHUT_RD)
                        reader.join()
                if cleanup_failure:
                    if unwinding:
                        print(json.dumps({"schema":"overwatch.soak-cleanup-failure/v1",
                                          "service":args[0], "reason":cleanup_failure}), file=sys.stderr, flush=True)
                    else:
                        raise AssertionError(f"{args[0]} cleanup failed: {cleanup_failure}")
        except Exception as error:
            if code is not None:
                detail = tail.decode("utf-8", errors="replace").strip()
                raise AssertionError(
                    f"{args[0]} exited with status {code}; last 4 KiB of output:\n{detail}"
                ) from error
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


def probe_dashboard(base, path, key, headers, planned, measurement_start):
    started = time.monotonic()
    try:
        response = expect(base, path, 200, key, headers=headers)
    except (AssertionError, OSError, ValueError) as error:
        failure = {
            "schema": "overwatch.soak-dashboard-failure/v1", "route": path,
            "error_type": type(error).__name__, "elapsed_seconds": round(started - measurement_start, 3),
            "request_ms": round((time.monotonic() - started) * 1000, 3),
            "tick_lag_ms": round(max(0, started - planned) * 1000, 3),
        }
        if isinstance(error, UnexpectedHTTPStatus):
            failure["http_status"] = error.status
            failure["http_content_length"] = error.content_length
        print(json.dumps(failure), file=sys.stderr, flush=True)
        raise
    return response, (time.monotonic() - started) * 1000


def signal_port(port):
    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
        pass


def retained(database):
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        return connection.execute(
            "SELECT source,module,count(*),min(ts),max(ts) FROM observations "
            "GROUP BY source,module ORDER BY source,module"
        ).fetchall()


def verified_restored_rollups(database, restored_database):
    def read_rollups(path):
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
            return connection.execute(
                "SELECT span,source,bucket,module,metric,unit,samples,value_sum,low,high,"
                "first_ts,last_ts,finding_count FROM observation_rollups "
                "ORDER BY span,source,bucket,module,metric,unit"
            ).fetchall()

    rollups = read_rollups(database)
    assert rollups == read_rollups(restored_database), "restored observation rollups differ from the source"
    return {"hourly": sum(row[0] == 3600 for row in rollups),
            "daily": sum(row[0] == 86400 for row in rollups)}


def size(path):
    return path.stat().st_size if path.exists() else 0


def capture_checkpoint(database, timestamp, coverage, workflows):
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        for source, module, first, last in connection.execute(
            "SELECT source,module,min(ts),max(ts) FROM observations GROUP BY source,module"
        ):
            key = (source, module)
            coverage[key] = (min(coverage.get(key, (first, last))[0], first), last)
        for run_id, name, status in connection.execute("SELECT id,name,status FROM job_runs"):
            workflows[name][run_id] = status
        archived = connection.execute("SELECT COALESCE(SUM(samples),0) FROM observation_rollups WHERE span=3600").fetchone()[0]
        bluetooth_recoveries = connection.execute(
            "SELECT COALESCE(SUM(occurrences),0) FROM operational_log "
            "WHERE code='OW-BLUETOOTH-STARTUP-RECOVERED' AND module='bluetooth'"
        ).fetchone()[0]
    return {
        "latest_observation_age_seconds": {f"{source}/{module}": round(timestamp - last, 2)
                                           for (source, module), (_, last) in sorted(coverage.items())},
        "hourly_archived_observations": archived,
        "retained_bluetooth_startup_recoveries": bluetooth_recoveries,
        "workflow_completions": {name: sum(status == "completed" for status in runs.values())
                                 for name, runs in workflows.items()},
    }


def cancel(_signal, _frame):
    raise SystemExit("Mixed workload cancelled")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--progress-file", type=Path)
    args = parser.parse_args()
    if not 90 <= args.seconds <= 172800:
        parser.error("seconds must be between 90 and 172800")
    extended = args.seconds > 86400
    signal.signal(signal.SIGTERM, cancel)
    if args.progress_file:
        descriptor = os.open(args.progress_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)

    with tempfile.TemporaryDirectory(prefix="overwatch-mixed-soak-") as temp:
        root = Path(temp)
        state = root / "workstation"
        database = state / "overwatch.sqlite"
        port, receiver_port = free_port(), free_port()
        while port == receiver_port:
            receiver_port = free_port()
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port),
                   OVERWATCH_DB_MAX_PAGES="4096", OVERWATCH_LOG_LEVEL="info")
        if extended:
            env.update(OVERWATCH_DB_MAX_PAGES="8192", OVERWATCH_RAW_MAX_ROWS="8000", OVERWATCH_RETENTION_DAYS="1")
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
            "-days", "3", "-config", config, "-keyout", private, "-out", cert)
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
        coverage = {}
        workflow_runs = {name: {} for name in WORKFLOWS}
        warnings = set()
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
            next_checkpoint = measurement_start
            while time.monotonic() - measurement_start < args.seconds:
                for role, process in (("workstation", parent), ("TLS receiver", receiver), ("sensor agent", agent)):
                    assert process.poll() is None, f"{role} exited during the workload"
                for name, path in routes.items():
                    headers = {"Accept": "text/event-stream"} if name == "event_page" else {}
                    if headers and cursor:
                        headers["Last-Event-ID"] = cursor
                    response, request_ms = probe_dashboard(base, path, key, headers, next_tick, measurement_start)
                    samples[name].append(request_ms)
                    if name == "event_page":
                        ids = [line[4:] for line in response.decode().splitlines() if line.startswith("id: ")]
                        assert ids and ("event: checkpoint" in response.decode() or "event: reset" in response.decode())
                        cursor = ids[-1]
                    elif name == "diagnostics":
                        for point in response["resources"]["history"]:
                            resources[point["recorded_at"]] = point["metrics"]
                highest_file_bytes = max(highest_file_bytes, size(database))
                highest_wal_bytes = max(highest_wal_bytes, size(Path(str(database) + "-wal")))
                tick = time.monotonic()
                if tick >= next_checkpoint:
                    assert tick - next_checkpoint < 90, "checkpoint cadence was interrupted"
                    volume_free_bytes = shutil.disk_usage(state).free
                    checkpoint = capture_checkpoint(database, time.time(), coverage, workflow_runs)
                    logs = expect(base, "/api/v1/diagnostic-events?level=warn", 200, key)
                    warnings.update(row["code"] for row in logs["events"])
                    if args.progress_file:
                        with args.progress_file.open("a") as progress:
                            print(json.dumps(dict(checkpoint, elapsed_seconds=round(tick - measurement_start, 2),
                                                  sqlite_bytes=size(database), work_volume_free_bytes=volume_free_bytes,
                                                  warning_codes=sorted(warnings))), file=progress)
                    if extended:
                        assert volume_free_bytes >= 128 * 1024 * 1024, "test volume has less than 128 MiB free"
                    if tick - measurement_start >= 60:
                        assert SERIES <= coverage.keys(), "an expected observation series never started"
                        assert all(age <= 90 for age in checkpoint["latest_observation_age_seconds"].values()), "an observation series stopped advancing"
                    next_checkpoint += 60
                next_tick += 5
                time.sleep(max(0, next_tick - time.monotonic()))
            observed_seconds = round(time.monotonic() - measurement_start, 3)
            latest = expect(base, "/api/v1/modules", 200, key)
            logs = expect(base, "/api/v1/diagnostic-events?level=warn", 200, key)
            warnings.update(row["code"] for row in logs["events"])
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
        checkpoint = capture_checkpoint(database, time.time(), coverage, workflow_runs)
        total = sum(row[2] for row in rows)
        verified = json.loads(run(env, APP, "verify"))["verified"]
        assert verified == total
        backup = root / "final.sqlite"
        run(env, APP, "backup", backup)
        restored = dict(env, OVERWATCH_STATE=str(root / "restored"))
        assert json.loads(run(restored, APP, "restore", backup))["verified"] == verified
        restored_database = Path(restored["OVERWATCH_STATE"]) / "overwatch.sqlite"
        assert retained(restored_database) == rows
        restored_rollup_rows = verified_restored_rollups(database, restored_database)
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
            "workflows": {name: list(reversed(runs.values())) for name, runs in workflow_runs.items()},
            "hourly_archived_observations": checkpoint["hourly_archived_observations"],
            "retained_bluetooth_startup_recoveries": checkpoint["retained_bluetooth_startup_recoveries"],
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
            "verified_restored_rollup_rows": restored_rollup_rows,
            "warning_codes": sorted(warnings),
            "shutdown_seconds": shutdown_seconds,
        }
        print(json.dumps(payload), flush=True)
        assert useful_cpu, "resource probes did not produce a CPU interval"
        assert all(payload["module_health"][module] == "ready" for module in MODULES)
        assert SERIES <= {(source, module) for source, module, count, _, _ in rows if count >= 4}
        assert SERIES <= coverage.keys() and all(coverage[key][1] - coverage[key][0] >= args.seconds - 55
                                                 for key in SERIES), "observation coverage did not span the run"
        assert all(runs and all(status == "completed" for status in runs.values())
                   for runs in workflow_runs.values()), "scheduled workflow did not complete"
        assert not extended or all(restored_rollup_rows.values()), "retention did not produce both archive tiers"
        assert not payload["warning_codes"], "supervised workload reported warnings"


if __name__ == "__main__":
    main()
