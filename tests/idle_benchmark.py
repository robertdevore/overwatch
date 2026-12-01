"""Measure the supervised macOS workstation with all collectors disabled."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import time

from check import APP, expect, run
from mixed_soak import free_port, ready, service, signal_port
from recovery import children, wait_until


def process_counters(pids):
    output = subprocess.check_output(
        ["ps", "-o", "pid=,time=,rss=", "-p", ",".join(map(str, pids))], text=True
    )
    counters = {}
    for line in output.splitlines():
        pid, cpu_time, rss = line.split()
        seconds = 0.0
        for part in cpu_time.split(":"):
            seconds = seconds * 60 + float(part)
        counters[int(pid)] = (seconds, int(rss) * 1024)
    assert set(counters) == set(pids), "a measured service exited"
    return counters


def measure(state, seconds):
    port = free_port()
    env = {name: value for name, value in os.environ.items() if not name.startswith("OVERWATCH_")}
    env.update(OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port))
    run(env, APP, "auth-init")
    key = (state / "dashboard-key").read_text().strip()
    base = f"http://127.0.0.1:{port}"
    route = "/api/v1/modules"

    def modules():
        return expect(base, route, 200, key)

    started = time.monotonic()
    with service(env, "start") as supervisor:
        ready(supervisor, modules)
        startup_elapsed = time.monotonic() - started
        initial_modules = modules()
        assert initial_modules and all(not module["enabled"] for module in initial_modules)
        collector = wait_until(lambda: children(supervisor.pid, "src/collector.kujo"))[0]
        dashboard = wait_until(lambda: children(supervisor.pid, "src/server.kujo"))[0]
        pids = {"supervisor": supervisor.pid, "collector": collector, "dashboard": dashboard}
        time.sleep(3)

        first = process_counters(pids.values())
        peak_rss = {pid: rss for pid, (_, rss) in first.items()}
        combined_rss = sum(peak_rss.values())
        samples = 1
        start = time.monotonic()
        for offset in range(5, seconds + 1, 5):
            time.sleep(max(0, start + offset - time.monotonic()))
            last = process_counters(pids.values())
            combined_rss = max(combined_rss, sum(rss for _, rss in last.values()))
            for pid, (_, rss) in last.items():
                peak_rss[pid] = max(peak_rss[pid], rss)
            samples += 1

        elapsed = time.monotonic() - start
        assert all(not module["enabled"] for module in modules())
        warnings = expect(base, "/api/v1/diagnostic-events?level=warn", 200, key)["events"]
        assert not warnings, [row["code"] for row in warnings]
        shutdown = time.monotonic()

    shutdown_elapsed = time.monotonic() - shutdown
    assert supervisor.returncode == 0
    try:
        signal_port(port)
    except OSError:
        pass
    else:
        raise AssertionError("idle dashboard listener survived shutdown")

    cpu = {pid: (last[pid][0] - first[pid][0]) * 100 / elapsed for pid in pids.values()}
    assert all(percent >= 0 for percent in cpu.values())
    return {
        "schema": "overwatch.idle-benchmark/v1",
        "platform": {
            "machine": platform.machine(),
            "model": subprocess.check_output(["sysctl", "-n", "hw.model"], text=True).strip(),
            "macos": platform.mac_ver()[0],
            "physical_memory_bytes": int(subprocess.check_output(["sysctl", "-n", "hw.memsize"])),
        },
        "duration_seconds": round(elapsed, 3),
        "rss_samples": samples,
        "dashboard_ready_seconds": round(startup_elapsed, 3),
        "shutdown_seconds": round(shutdown_elapsed, 3),
        "combined_cpu_percent_of_one_core": round(sum(cpu.values()), 3),
        "peak_combined_rss_bytes": combined_rss,
        "processes": {
            name: {"cpu_percent_of_one_core": round(cpu[pid], 3), "peak_rss_bytes": peak_rss[pid]}
            for name, pid in pids.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    if platform.system() != "Darwin":
        parser.error("this benchmark uses macOS process accounting")
    if not 30 <= args.seconds <= 300 or args.seconds % 5:
        parser.error("seconds must be a multiple of five from 30 to 300")
    with tempfile.TemporaryDirectory(prefix="overwatch-idle-") as directory:
        result = measure(Path(directory) / "state", args.seconds)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
