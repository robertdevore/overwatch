"""Qualify the native Windows runtime, private state, and loopback dashboard."""
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from recovery import wait_until


def verify(launcher):
    with tempfile.TemporaryDirectory(prefix="Overwatch windows check ") as folder:
        root = Path(folder)
        state = root / "private state"
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port))
        command = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(launcher)]

        def cli(*args, success=True, settings=env):
            result = subprocess.run([*command, *args], cwd=root, env=settings, text=True, capture_output=True, timeout=25)
            assert (result.returncode == 0) == success, (args, result.stdout, result.stderr)
            return result.stdout.strip(), result.stderr

        assert 'Windows headless preview' in cli("help")[0]
        assert cli("version")[0] == "0.1.0"
        capability = json.loads(cli("capabilities")[0])
        assert capability["platform"] == "windows" and capability["architecture"] == "x86_64"
        assert capability["native_adapter"] == "adapter-unavailable"
        assert {feature["status"] for feature in capability["features"]} == {"experimental", "unsupported"}
        key_path = state / "dashboard-key"
        reported, stderr = cli("auth-init")
        assert key_path.is_file() and Path(reported).is_file(), (reported, str(key_path), stderr)
        assert Path(reported).samefile(key_path)
        key = key_path.read_text().strip()
        assert len(key) == 64 and set(key) <= set("0123456789abcdef")
        cli("auth-init", success=False)
        assert key_path.read_text().strip() == key
        public = root / "public state"
        public.mkdir()
        assert "must be limited to its owner" in cli("init", success=False,
                                                      settings=dict(env, OVERWATCH_STATE=str(public)))[1]
        assert json.loads(cli("init")[0]) == {"status": "ready", "schema": 32}
        cli("demo")
        evidence = json.loads(cli("verify")[0])
        assert evidence["verified"] > 0
        with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
            assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
            assert db.execute("SELECT count(*) FROM observations WHERE source='local'").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM observations WHERE source='synthetic'").fetchone()[0] > 0

        def request(path, status, authorized=False, body=None):
            headers = {"X-Overwatch-Key": key} if authorized else {}
            if body is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(f"http://127.0.0.1:{port}/" + path, headers=headers, data=body)
            try:
                response = urllib.request.urlopen(req, timeout=3)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                assert response.status == status, (path, response.status)
                if path.startswith("api/"):
                    assert response.headers["Cache-Control"] == "no-store"
                payload = response.read()
                return json.loads(payload) if response.headers.get_content_type() == "application/json" else payload

        log = root / "dashboard.log"
        with log.open("w+b") as output, subprocess.Popen([*command, "dashboard"], cwd=root, env=env,
                                                          stdout=output, stderr=output) as server:
            try:
                def ready():
                    if server.poll() is not None:
                        raise AssertionError(log.read_text(errors="replace"))
                    return request("", 200)

                assert b'Overwatch' in wait_until(ready, timeout=20)
                assert request("overwatch.js", 200)
                request("api/v1/diagnostics", 401)
                assert request("api/v1/diagnostics", 200, authorized=True)["platform"] == capability
                assert request("api/v1/observations?source=synthetic", 200, authorized=True)
                request("api/v1/dashboard-layouts", 401, body=b'{}')
                assert request("api/v1/dashboard-layouts", 405, authorized=True, body=b'{}') == {
                    "error": "The Windows preview dashboard is read-only."
                }
                assert request("api/v1/dashboard-layouts", 200, authorized=True) == {"revision": 0, "preferences": None}
            finally:
                subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
                server.wait(timeout=10)
    print("Overwatch Windows headless CLI, private state, and dashboard checks passed")


if __name__ == "__main__":
    assert sys.platform == "win32"
    verify(Path(sys.argv[1]).resolve(strict=True))
