"""Qualify passive Linux collection and the headless release bundle."""
import json
import os
from pathlib import Path
import platform
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


def verify(root, launcher, native, env):
    def cli(*args):
        return json.loads(subprocess.check_output([launcher, *args], cwd=root, env=env))

    def adapter(*args, expected=0):
        result = subprocess.run([native, *args], capture_output=True, text=True, timeout=4)
        assert result.returncode == expected, result.stderr
        return json.loads(result.stdout) if expected == 0 else None

    caps = cli("capabilities")
    architecture = {"aarch64": "arm64", "x86_64": "x86_64"}[platform.machine()]
    assert caps["platform"] == "linux" and caps["architecture"] == architecture and caps["native_adapter"] == "ready"
    assert [row["status"] for row in caps["features"]].count("experimental") == 1
    assert all(row["status"] == "unsupported" for row in caps["features"][1:])
    state = Path(env["OVERWATCH_STATE"])
    assert not (state / "overwatch.sqlite").exists()
    discovery = cli("module-interfaces", "network")
    system_names = {label for _, label in socket.if_nameindex()} - {"lo"}
    assert discovery["status"] == "ready" and discovery["interfaces"]
    assert set(discovery["interfaces"]) == system_names
    snapshot = cli("network-configuration")
    assert snapshot["status"] == "ready" and snapshot["configuration"] == "unavailable"
    assert {row["name"] for row in snapshot["interfaces"]} == system_names
    assert any(entry["prefix_length"] is not None for row in snapshot["interfaces"] for entry in row["addresses"])
    assert not snapshot["gateways"] and not snapshot["dns_servers"]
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
    adapter("radio", expected=64)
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
                        assert json.load(response)["platform"] == caps
                    break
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
        finally:
            app.terminate()
            app.wait(timeout=17)


def main():
    root = Path(__file__).resolve().parents[1]
    if len(sys.argv) == 2:
        bundle = Path(sys.argv[1]).resolve()
        launcher = bundle / "bin/overwatch"
        native = bundle / "lib/overwatch/.build/workstation"
        runtime_path = "/usr/bin:/bin:/usr/sbin:/sbin"
    else:
        assert len(sys.argv) == 1
        launcher = root / "overwatch"
        native = root / ".build/workstation"
        runtime_path = os.environ["PATH"]
    with tempfile.TemporaryDirectory(prefix="overwatch-linux-") as directory:
        verify(root, launcher, native, dict(os.environ, OVERWATCH_STATE=directory, PATH=runtime_path))
    print("Overwatch Linux passive network and headless dashboard checks passed")


if __name__ == "__main__":
    main()
