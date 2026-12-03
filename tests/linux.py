"""Qualify passive Linux collection and the headless release bundle."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request


def verify(root, launcher, native, env):
    def cli(*args):
        return json.loads(subprocess.check_output([launcher, *args], cwd=root, env=env))

    def adapter(*args, expected=0, extra_env=None):
        result = subprocess.run([native, *args], env=extra_env, capture_output=True, text=True, timeout=4)
        assert result.returncode == expected, result.stderr
        return json.loads(result.stdout) if expected == 0 else None

    caps = cli("capabilities")
    architecture = {"aarch64": "arm64", "x86_64": "x86_64"}[platform.machine()]
    assert caps["platform"] == "linux" and caps["architecture"] == architecture and caps["native_adapter"] == "ready"
    experimental = {row["label"] for row in caps["features"] if row["status"] == "experimental"}
    assert experimental == {"Passive interface state and throughput", "Local routing table", "Configured gateways and system DNS", "Resource sampling",
                            "Authorized ICMP echo checks", "Authorized DNS resolution checks", "RTL-SDR spectrum capture",
                            "USB radio candidate identification"}
    assert all(row["status"] == "unsupported" for row in caps["features"] if row["label"] not in experimental)
    state = Path(env["OVERWATCH_STATE"])
    assert not (state / "overwatch.sqlite").exists()
    resources = adapter("resources", extra_env={"OVERWATCH_RESOURCE_STATE":str(state)})
    volume = os.statvfs(state)
    assert resources["volume_bytes"] == volume.f_blocks * volume.f_frsize
    assert 0 <= resources["volume_available_bytes"] <= resources["volume_bytes"]
    assert 0 <= resources["host_memory_available_bytes"] <= resources["host_memory_bytes"]
    assert resources["collector_resident_bytes"] > 0 and resources["collector_cpu_ns"] >= 0
    assert len(resources["host_cpu_ticks"]) == 4 and sum(resources["host_cpu_ticks"]) > 0
    assert "volume_bytes" not in adapter("resources", extra_env={"OVERWATCH_RESOURCE_STATE":"relative-path"})
    system_names = {label for _, label in socket.if_nameindex()} - {"lo"}
    routes = cli("network-routes")
    assert routes["status"] == "ready" and routes["routes"]
    assert all(row["interface"] in system_names or row["interface"] in (None, "lo") for row in routes["routes"])
    assert any(row["prefix_length"] == 0 and row["gateway"] for row in routes["routes"])
    assert not (state / "overwatch.sqlite").exists()
    snapshot = cli("network-configuration")
    resolvers = cli("dns-configuration")
    assert not (state / "overwatch.sqlite").exists()
    discovery = cli("module-interfaces", "network")
    assert discovery["status"] == "ready" and discovery["interfaces"]
    assert set(discovery["interfaces"]) == system_names
    assert snapshot["status"] == "ready" and snapshot["configuration"] == "ready"
    assert {row["name"] for row in snapshot["interfaces"]} == system_names
    assert any(entry["prefix_length"] is not None for row in snapshot["interfaces"] for entry in row["addresses"])
    configured = routes["routes"]
    assert snapshot["gateways"] and all(any(
        route["prefix_length"] == 0 and route["state"] == "active" and
        route["family"] == gateway["family"] and route["gateway"] == gateway["address"] and
        route["interface"] == gateway["interface"] for route in configured
    ) for gateway in snapshot["gateways"])
    assert resolvers["status"] == "ready" and len(resolvers["resolvers"]) == 1
    config = resolvers["resolvers"][0]
    assert config["scope"] == "default" and config["servers"] == snapshot["dns_servers"]
    assert config["search_domains"] == snapshot["search_domains"] and config["servers"]
    native_poll = adapter("network")
    counters = native_poll["counters"]
    assert native_poll["rows"][0]["value"] == len(counters["interfaces"])
    name, (index, rx, tx) = next(iter(counters["interfaces"].items()))
    assert socket.if_nametoindex(name) == index
    assert rx <= int(Path(f"/sys/class/net/{name}/statistics/rx_bytes").read_text())
    assert tx <= int(Path(f"/sys/class/net/{name}/statistics/tx_bytes").read_text())
    assert adapter("network", "owmissing0")["status"] == "interface-selection-unavailable"
    adapter("network", "../bad", expected=64)
    adapter("wifi", expected=64)
    adapter("bluetooth", expected=64)
    usb = adapter("radio")
    assert usb["status"] in {"no-known-rtl-usb-id", "possible-rtl-receiver", "possible-airspy-receiver", "usb-query-unavailable"}
    assert usb["live_sampling"] is False
    assert all(isinstance(usb[name], int) and usb[name] >= 0 for name in ("rtl_candidates", "airspy_candidates"))
    assert cli("radio") == usb
    adapter("radio", "unexpected", expected=64)
    cli("module", "network", "enable", "15")
    cli("module-interface", "network", name)
    for attempt in range(2):
        if attempt:
            time.sleep(1.1)
            with sqlite3.connect(state / "overwatch.sqlite") as db:
                db.execute("UPDATE modules SET last_attempt=NULL WHERE id='network'")
        subprocess.run([launcher, "collect", "once"], cwd=root, env=env, check=True, timeout=10,
                       stdout=subprocess.DEVNULL)
    readings = cli("observations", "network")
    assert {row["metric"] for row in readings} == {"interfaces_up", "interface_state", "receive_throughput", "transmit_throughput"}
    assert len(readings) == 6 and all(row["subject"] == f"if-{name}" for row in readings)
    assert cli("verify")["verified"] == 6
    # Isolate the settings reads below from scheduled collection.
    cli("module", "network", "disable", "15")

    subprocess.run([launcher, "auth-init"], cwd=root, env=env, check=True, stdout=subprocess.DEVNULL)
    key = (state / "dashboard-key").read_text().strip()
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    env["OVERWATCH_PORT"] = str(port)
    with subprocess.Popen([launcher, "start"], cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as app:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/diagnostics", headers={"X-Overwatch-Key": key})
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(req, timeout=3) as response:
                        assert response.headers["Cache-Control"] == "no-store"
                        diagnostics = json.load(response)
                        assert diagnostics["platform"] == caps
                        if diagnostics["resources"]["status"] == "sampled":
                            metrics = diagnostics["resources"]["latest"]["metrics"]
                            assert metrics["volume_bytes"] == volume.f_blocks * volume.f_frsize
                            assert metrics["host_memory_bytes"] == resources["host_memory_bytes"]
                            assert 0 <= metrics["host_memory_available_bytes"] <= metrics["host_memory_bytes"]
                            assert metrics["collector_resident_bytes"] > 0 and "collector_started" not in metrics
                            break
                        time.sleep(.15)
                except OSError:
                    if app.poll() is not None:
                        raise
                    time.sleep(.15)
            else:
                raise AssertionError("Linux dashboard did not start")
            try:
                urllib.request.urlopen(req.full_url, timeout=3)
            except urllib.error.HTTPError as error:
                assert error.code == 401
            else:
                raise AssertionError("Linux diagnostics accepted an unauthenticated request")
            for endpoint, expected in [("network-routes", routes), ("network-configuration", snapshot),
                                       ("dns-configuration", resolvers)]:
                path = f"http://127.0.0.1:{port}/api/v1/{endpoint}"
                for url, provided_key, expected_status in [
                    (path, None, 401), (path + "?source=synthetic", key, 400), (path + "?since=1", key, 400),
                ]:
                    request = urllib.request.Request(url, headers={"X-Overwatch-Key": provided_key} if provided_key else {})
                    try:
                        urllib.request.urlopen(request, timeout=3)
                    except urllib.error.HTTPError as error:
                        assert error.code == expected_status
                    else:
                        raise AssertionError(f"Linux {endpoint} should have returned {expected_status}")
                request = urllib.request.Request(path, headers={"X-Overwatch-Key": key})
                with urllib.request.urlopen(request, timeout=3) as response:
                    assert response.headers["Cache-Control"] == "no-store"
                    assert json.load(response) == expected
            assert cli("verify")["verified"] == 6
        finally:
            app.terminate()
            app.wait(timeout=17)


def verify_resource_intervals(runtime, app_root, test_source):
    with tempfile.TemporaryDirectory(prefix="overwatch-linux-resource-deltas-") as directory:
        state = Path(directory)
        entry = state / test_source.name
        shutil.copyfile(test_source, entry)
        env = dict(os.environ, OVERWATCH_STATE=directory, KUJO_MODULE_PATH=str(app_root))
        subprocess.run([runtime, "run", "--isolated-imports", "--untrusted", "--allow-clock", "--allow-env-read",
                        "--allow-database", "--allow-fs-read", "--allow-process-exec", entry],
                       cwd=app_root, env=env, check=True, timeout=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, nargs="?", help="extracted or installed Linux package")
    parser.add_argument("--resources-only", action="store_true", help="check CPU and memory intervals without network checks")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.bundle:
        bundle = args.bundle.resolve()
        launcher = bundle / "bin/overwatch"
        runtime = bundle / "bin/kujo"
        app_root = bundle / "lib/overwatch"
        runtime_path = "/usr/bin:/bin:/usr/sbin:/sbin"
    else:
        launcher = root / "overwatch"
        runtime = "kujo"
        app_root = root
        runtime_path = os.environ["PATH"]
    verify_resource_intervals(runtime, app_root, root / "tests/linux_resources.kujo")
    if args.resources_only:
        return
    with tempfile.TemporaryDirectory(prefix="overwatch-linux state-") as directory:
        verify(root, launcher, app_root / ".build/workstation", dict(os.environ, OVERWATCH_STATE=directory, PATH=runtime_path))
    print("Overwatch Linux passive network and headless dashboard checks passed")


if __name__ == "__main__":
    main()
