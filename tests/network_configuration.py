"""Qualify the network configuration trust boundary with a fixed local adapter."""
import copy
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import tempfile

from check import APP, ROOT, expect
from recovery import wait_until

VALID = {
    "version": 1, "status": "ready", "configuration": "ready", "truncated": False,
    "rows": [
        {"name": "en7", "link": "running", "addresses": [
            {"family": "IPv4", "address": "192.0.2.30", "prefix_length": 24},
            {"family": "IPv6", "address": "2001:db8::2", "prefix_length": 64},
        ]},
        {"name": "en8", "link": "down", "addresses": []},
    ],
    "gateways": [{"family": "IPv6", "address": "fe80::1%en7", "interface": "en7"}],
    "dns_servers": ["192.0.2.53", "2001:db8::53"],
    "search_domains": ["lab.example"],
}


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-network-config-") as temp:
        root = Path(temp)
        project, state = root / "app", root / "state"
        build = project / ".build"
        build.mkdir(parents=True)
        app = project / "overwatch"
        shutil.copy2(APP, app)
        shutil.copytree(ROOT / "src", project / "src")
        adapter = build / "workstation"
        adapter.write_text("""#!/bin/sh
[ "$#" = 1 ] && [ "$1" = network-configuration ] || exit 64
exec /bin/cat .build/network-config.json
""")
        adapter.chmod(0o700)
        payload = build / "network-config.json"
        payload.write_text(json.dumps(VALID))
        env = dict(os.environ, OVERWATCH_STATE=str(state))

        def run(*args, ok=True):
            result = subprocess.run([app, *args], cwd=project, env=env, capture_output=True, text=True, timeout=8)
            assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
            return result.stdout

        live = json.loads(run("network-configuration"))
        assert live["interfaces"] == VALID["rows"] and live["gateways"] == VALID["gateways"]
        assert live["dns_servers"] == VALID["dns_servers"] and live["search_domains"] == VALID["search_domains"]
        assert not (state / "overwatch.sqlite").exists(), "the CLI did not open a database"
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        env["OVERWATCH_PORT"] = str(port)
        run("auth-init")
        key = (state / "dashboard-key").read_text().strip()
        base, path = f"http://127.0.0.1:{port}", "/api/v1/network-configuration"
        with subprocess.Popen([app, "dashboard"], cwd=project, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as dash:
            try:
                wait_until(lambda: expect(base, path, 401))
                for query in ("?source=synthetic", "?source=router", "?until=1", "?since=1"):
                    expect(base, path + query, 400, key)
                assert expect(base, path, 200, key) == live
                for invalid in (
                    {**VALID, "metadata": "unexpected sensitive data"},
                    {**VALID, "dns_servers": ["192.0.2.53", "2001:::53"]},
                    {**VALID, "gateways": [{**VALID["gateways"][0], "address": "192.0.2.1::"}]},
                    {**VALID, "rows": VALID["rows"] * 17},
                ):
                    payload.write_text(json.dumps(invalid))
                    assert expect(base, path, 200, key) == {"status": "invalid-adapter-reading"}
                invalid_prefix = copy.deepcopy(VALID)
                invalid_prefix["rows"][0]["addresses"][0]["prefix_length"] = 33
                payload.write_text(json.dumps(invalid_prefix))
                assert json.loads(run("network-configuration", ok=False)) == {"status": "invalid-adapter-reading"}
                payload.write_text(" " * 32769)
                assert expect(base, path, 200, key) == {"status": "adapter-output-limit"}
                with sqlite3.connect(state / "overwatch.sqlite") as db:
                    assert all(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
                               for table in ("observations", "audit", "event_log"))
            finally:
                dash.terminate()
                dash.wait(timeout=8)
    print("Overwatch authenticated local network configuration checks passed")


if __name__ == "__main__":
    main()
