"""Compare dashboard refreshes while writing synthetic observations to a private retained snapshot."""

import argparse
import concurrent.futures
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from check import APP, ROOT, UnexpectedHTTPStatus, expect, run
from mixed_soak import free_port, latency, ready, service


WRITER = """from src.store import connection, migrate, failed
from src.observations import ingest

db := connection()
assert(!failed(db) && migrate(db),"open mixed refresh fixture")
for index in range(0,180) {
    row := {"module":"wifi","subject":"mixed-refresh-fixture","ts":to_int(now()),"metric":"signal",
        "unit":"dBm","value":-50 + index % 5,"quality":"good"}
    assert(ingest(db,row,"synthetic")=="stored","write mixed refresh sample")
    if index==0 {
        print("ready")
    }
    sleep(1000)
}
"""


def observations(database):
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as connection:
        return dict(connection.execute("SELECT source,count(*) FROM observations GROUP BY source"))


def timed_request(base, path, key):
    start = time.monotonic()
    try:
        expect(base, path, 200, key)
    except UnexpectedHTTPStatus as error:
        return time.monotonic() - start, str(error.status)
    except OSError as error:
        return time.monotonic() - start, type(error).__name__
    return time.monotonic() - start, "200"


def measure(state, backup, count, period, min_findings):
    database = state / "overwatch.sqlite"
    state.mkdir(mode=0o700)
    with closing(sqlite3.connect(f"{backup.as_uri()}?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(database)) as target:
            source.backup(target)
    before = observations(database)
    assert before.get("local", 0) >= 1000, "provide a retained workstation snapshot"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port),
               OVERWATCH_DB_MAX_PAGES="8192", KUJO_MODULE_PATH=str(ROOT))
    run(env, APP, "auth-init")
    key = (state / "dashboard-key").read_text().strip()
    writer_script = state.parent / "writer.kujo"
    writer_script.write_text(WRITER)
    paths = {
        "observations": "/api/v1/observations?source=local&latest=1",
        "findings": "/api/v1/findings?source=local&latest=1",
        "modules": "/api/v1/modules",
        "assets": "/api/v1/assets?source=local&latest=1",
        "alerts": "/api/v1/alerts?source=local&latest=1",
        "timeline": "/api/v1/timeline?source=local&latest=1",
    }
    outcomes = {mode: {name: [] for name in (*paths, "refresh")} for mode in ("full", "summary")}
    with service(env, "dashboard") as dashboard:
        ready(dashboard, lambda: expect(base, paths["modules"], 200, key))
        rows = expect(base, paths["findings"], 200, key)
        assert len(rows) >= min_findings, (
            f"retained findings page contains {len(rows)} rows, expected at least {min_findings}"
        )
        summaries = expect(base, paths["findings"] + "&summary=1", 200, key)
        assert [row["id"] for row in summaries] == [row["id"] for row in rows]
        observed_rows = expect(base, paths["observations"], 200, key)
        with subprocess.Popen(
                ["kujo", "run", writer_script], cwd=ROOT, env=env, text=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as writer:
            try:
                initial_synthetic = before.get("synthetic", 0)
                ready(writer, lambda: writer_ready(database, initial_synthetic))
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(paths)) as requests:
                    started = time.monotonic()
                    for index in range(2 * count):
                        time.sleep(max(0, started + index * period - time.monotonic()))
                        assert dashboard.poll() is None and writer.poll() is None, "mixed workload process exited"
                        mode = "summary" if index % 2 else "full"
                        request_paths = dict(paths)
                        if mode == "summary":
                            request_paths["findings"] += "&summary=1"
                        cycle_start = time.monotonic()
                        pending = {name: requests.submit(timed_request, base, path, key)
                                   for name, path in request_paths.items()}
                        results = {name: future.result() for name, future in pending.items()}
                        failures = [status for _, status in results.values() if status != "200"]
                        results["refresh"] = time.monotonic() - cycle_start, failures[0] if failures else "200"
                        for name, result in results.items():
                            outcomes[mode][name].append(result)
            finally:
                writer.terminate()
                writer.wait(timeout=8)
    after = observations(database)
    assert after.get("synthetic", 0) > before.get("synthetic", 0) + 5
    assert after["local"] == before["local"]
    verified = json.loads(run(env, APP, "verify", timeout=90))["verified"]
    assert verified == sum(after.values())

    def summarize(samples):
        succeeded = [1000 * elapsed for elapsed, status in samples if status == "200"]
        failures = {}
        for _, status in samples:
            if status != "200":
                failures[status] = failures.get(status, 0) + 1
        return {"attempts": len(samples), "latency": latency(succeeded) if succeeded else None,
                "failures": failures}

    return {
        "schema": "overwatch.retained-refresh/v1",
        "retained_observations_by_source": before,
        "synthetic_observations_written": after["synthetic"] - before.get("synthetic", 0),
        "retained_findings_per_refresh": len(rows),
        "retained_observations_per_refresh": len(observed_rows),
        "verified_observations_after_test": verified,
        "refresh_rate_seconds": period,
        "routes": {mode: {name: summarize(samples) for name, samples in routes.items()}
                   for mode, routes in outcomes.items()},
    }


def writer_ready(database, initial_synthetic):
    if observations(database).get("synthetic", 0) <= initial_synthetic:
        raise OSError("fixture observation writer has not committed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="local SQLite source opened read-only")
    parser.add_argument("--refreshes", type=int, default=30, help="number of refreshes per mode")
    parser.add_argument("--period", type=float, default=1.0, help="seconds between alternating refreshes")
    parser.add_argument("--min-findings", type=int, default=250,
                        help="minimum local findings on the initial page (default: 250)")
    args = parser.parse_args()
    if not 1 <= args.min_findings <= 250:
        parser.error("request a minimum of 1–250 retained findings")
    if not 10 <= args.refreshes <= 60 or not 0.5 <= args.period <= 2 or 2 * args.refreshes * args.period >= 165:
        parser.error("request 10–60 refreshes per mode at a 0.5–2 second period and under 165 seconds total")
    with tempfile.TemporaryDirectory(prefix="overwatch-retained-refresh-") as temp:
        result = measure(Path(temp) / "state", args.database.resolve(strict=True),
                         args.refreshes, args.period, args.min_findings)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
