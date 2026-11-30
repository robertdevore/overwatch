"""Exercise the normal CLI and loopback HTTP entry points with private temporary state."""
import json
import os
import shutil
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "overwatch"


def run(env, *args, ok=True):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
    return result.stdout


def expect(base, path, status, key=None, data=None, headers=None):
    values = dict(headers or {})
    if key:
        values["X-Overwatch-Key"] = key
    if data is not None:
        values["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, headers=values)
    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        assert response.status == status, (path, response.status, status)
        content = response.read()
        if response.headers.get_content_type() == "application/json":
            return json.loads(content)
        return content


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-check-") as temp:
        root = Path(temp)
        state = root / "state"
        env = dict(os.environ, OVERWATCH_STATE=str(state), KUJO_MODULE_PATH=str(ROOT))
        run(dict(env, OVERWATCH_STATE=str(root / "core")), APP, "init")
        output = run(dict(env, OVERWATCH_STATE=str(root / "core")), "kujo", "run", "tests/core.kujo")
        assert "Overwatch core checks passed" in output, output

        run(env, APP, "init")
        run(env, APP, "auth-init")
        key_file = state / "dashboard-key"
        assert state.stat().st_mode & 0o777 == 0o700
        assert key_file.stat().st_mode & 0o777 == 0o600
        key = key_file.read_text().strip()
        assert len(key) == 64
        run(env, APP, "demo")
        run(env, APP, "demo")
        assert json.loads(run(env, APP, "verify")) == {"verified": 36}
        backup = root / "snapshot.sqlite"
        run(env, APP, "backup", str(backup))
        restored = dict(env, OVERWATCH_STATE=str(root / "restored"))
        assert json.loads(run(restored, APP, "restore", str(backup))) == {"verified": 36}
        run(restored, APP, "restore", str(backup), ok=False)
        previous = root / "previous.sqlite"
        shutil.copyfile(backup, previous)
        with sqlite3.connect(previous) as database:
            database.executescript("DROP TABLE alerts; DROP TABLE alert_policy; PRAGMA user_version=1;")
        upgraded = dict(env, OVERWATCH_STATE=str(root / "upgraded"))
        assert json.loads(run(upgraded, APP, "restore", str(previous))) == {"verified": 36}
        assert len(json.loads(run(upgraded, APP, "alert-policy"))) == 4
        with sqlite3.connect(backup) as database:
            database.execute("UPDATE observations SET value=value+1 WHERE seq=1")
        rejected = dict(env, OVERWATCH_STATE=str(root / "rejected"))
        run(rejected, APP, "restore", str(backup), ok=False)
        assert not Path(rejected["OVERWATCH_STATE"]).exists()

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env["OVERWATCH_PORT"] = str(port)
        base = f"http://127.0.0.1:{port}"
        with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
            try:
                for _ in range(60):
                    try:
                        assert b"Command Center" in expect(base, "/", 200)
                        break
                    except urllib.error.URLError:
                        time.sleep(0.05)
                else:
                    raise RuntimeError("dashboard did not start")
                expect(base, "/api/v1/modules", 401)
                expect(base, "/api/v1/modules", 401, "0" * 64)
                expect(base, "/api/v1/modules", 401, key, headers={"Origin": "https://example.invalid"})
                expect(base, "/api/v1/modules", 401, key, headers={"Host": "rebind.example.invalid"})
                assert len(expect(base, "/api/v1/modules", 200, key)) == 4
                expect(base, "/api/v1/modules", 400, key, b'{"id": "wifi"}')
                expect(base, "/api/v1/modules", 413, key, b" " * 1025)
                expect(base, "/api/v1/modules", 401, data=b'{}')
                expect(base, "/api/v1/modules", 400, key, b'{"id":"wifi","enabled":1,"interval_s":1}')
                expect(base, "/api/v1/modules", 200, key, b'{"id":"wifi","enabled":1,"interval_s":15}')
                expect(base, "/api/v1/modules", 200, key, b'{"id":"wifi","enabled":0,"interval_s":15}')
                expect(base, "/api/v1/observations?module=bad", 400, key)
                assert expect(base, "/api/v1/observations", 200, key) == []
                rows = expect(base, "/api/v1/observations?source=synthetic", 200, key)
                assert len(rows) == 36
                digest = rows[0]["digest"]
                expect(base, f"/api/v1/evidence?digest={digest}", 404, key)
                assert expect(base, f"/api/v1/evidence?source=synthetic&digest={digest}", 200, key)["verified"]
                findings = expect(base, "/api/v1/findings?source=synthetic", 200, key)
                assert len(findings) == 6
                expect(base, "/api/v1/findings", 200, key, json.dumps({"id": findings[0]["id"], "state": "resolved"}).encode())
                alerts = expect(base, "/api/v1/alerts?source=synthetic", 200, key)
                assert len(alerts) == 3 and all(item["count"] == 2 for item in alerts)
                expect(base, "/api/v1/alerts", 200, key, json.dumps({"id": alerts[0]["id"], "state": "resolved"}).encode())
                if os.environ.get("OVERWATCH_BROWSER"):
                    print(run(env, "node", "tests/browser.mjs", base, str(key_file)).strip())
            finally:
                server.terminate()
                server.wait(timeout=6)
    print("Overwatch integration checks passed")


if __name__ == "__main__":
    main()
