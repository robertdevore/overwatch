"""Qualify the private Windows desktop service session and its lifecycle."""
import argparse
from contextlib import closing, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from event_feed import read_stream_page
from recovery import wait_until


@contextmanager
def native_desktop_directory():
    directory = tempfile.TemporaryDirectory(prefix="Overwatch native desktop ")
    try:
        yield directory.name
    finally:
        # WebView2 can finish closing its profile after the desktop host exits.
        deadline = time.monotonic() + 5
        while True:
            try:
                directory.cleanup()
                break
            except OSError as error:
                if error.winerror not in (32, 145) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)


def qualify(launcher, check_stream=False):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    command = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(launcher), "desktop-session"]

    with tempfile.TemporaryDirectory(prefix="Overwatch desktop session ") as folder:
        root = Path(folder)
        state = root / "private state"
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        base = f"http://127.0.0.1:{port}/api/v1/"
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port))
        env.pop("OVERWATCH_DESKTOP_KEY", None)
        rejected = subprocess.run(command, cwd=root, env=env, text=True, capture_output=True, timeout=10)
        assert rejected.returncode != 0 and "desktop host must supply" in rejected.stderr
        assert not state.exists()
        ignored = root / "ignored-stop"
        ignored.touch()

        def request(route, status=200, key=None, host=None):
            headers = {"X-Overwatch-Key": key} if key else {}
            if host:
                headers["Host"] = host
            req = urllib.request.Request(base + route, headers=headers)
            try:
                response = urllib.request.urlopen(req, timeout=2)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                assert response.status == status, (route, response.status)
                assert response.headers["Cache-Control"] == "no-store"
                return json.load(response)

        def occurrences(code):
            with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                return db.execute("SELECT coalesce(sum(occurrences), 0) FROM operational_log WHERE code=?",
                                  (code,)).fetchone()[0]

        last_key = None
        for number, close_owner in enumerate((False, True), start=1):
            event_name = "Local\\Overwatch-" + secrets.token_hex(16)
            event = kernel.CreateEventW(None, True, False, event_name)
            if not event:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                                      stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as owner:
                    key = secrets.token_hex(32)
                    settings = dict(env, OVERWATCH_DESKTOP_KEY=key, OVERWATCH_DESKTOP_STOP_EVENT=event_name,
                                    OVERWATCH_DESKTOP_PARENT=str(owner.pid), OVERWATCH_STOP_FILE=str(ignored))
                    log = root / f"desktop-session-{number}.log"
                    with log.open("w+b") as output, subprocess.Popen(
                            command, cwd=root, env=settings, stdin=subprocess.DEVNULL,
                            stdout=output, stderr=output, creationflags=subprocess.CREATE_NO_WINDOW) as session:
                        try:
                            challenge = secrets.token_hex(32)
                            route = "desktop-proof?challenge=" + challenge
                            expected = hmac.new(key.encode(), ("overwatch-desktop/v1/" + challenge).encode(),
                                                hashlib.sha256).hexdigest()

                            def proof_ready():
                                if session.poll() is not None:
                                    raise AssertionError(log.read_text(errors="replace"))
                                return request(route)

                            assert wait_until(proof_ready, timeout=20) == {"proof": expected}
                            request("desktop-proof?challenge=invalid", 401)
                            request(route, 401, host=f"localhost:{port}")
                            request("modules", 401, key=last_key)
                            assert request("modules", key=key)
                            if check_stream:
                                path = request("capabilities", key=key)["events"]["stream_path"]
                                assert path == "/api/v1/events/stream"
                                stream = urllib.request.Request(base + "events/stream", headers={"X-Overwatch-Key": key})
                                with urllib.request.urlopen(stream, timeout=7) as response:
                                    assert response.chunked and read_stream_page(response)[-1][0] == "checkpoint"
                            wait_until(lambda: occurrences("OW-COLLECTOR-STARTED") == number)
                            assert not (state / "dashboard-key").exists()
                            if close_owner:
                                owner.stdin.close()
                                assert owner.wait(timeout=5) == 0
                            else:
                                assert kernel.SetEvent(event)
                            assert session.wait(timeout=17) == 0, log.read_text(errors="replace")
                            assert occurrences("OW-COLLECTOR-STOPPED") == number
                            assert key not in log.read_text(errors="replace")
                        finally:
                            if session.poll() is None:
                                subprocess.run(["taskkill", "/PID", str(session.pid), "/T", "/F"],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                                session.wait(timeout=10)
                            if owner.stdin and not owner.stdin.closed:
                                owner.stdin.close()
                last_key = key
            finally:
                kernel.CloseHandle(event)

        listeners = subprocess.check_output(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command",
             "Get-NetTCPConnection -State Listen -ErrorAction Stop | "
             f"Where-Object {{ $_.LocalAddress -eq '127.0.0.1' -and $_.LocalPort -eq {port} }} | "
             "Select-Object -ExpandProperty OwningProcess"], text=True, timeout=10)
        assert not listeners.strip()
        assert not list(state.glob(".collector-*.stop"))
    print("Windows private desktop session proof, key rotation, stop event and host exit passed")


if __name__ == "__main__":
    assert sys.platform == "win32"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher", type=Path)
    parser.add_argument("executable", type=Path, nargs="?")
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    qualify(args.launcher.resolve(strict=True), args.stream)
    if args.executable:
        executable = args.executable.resolve(strict=True)
        with native_desktop_directory() as folder:
            state = Path(folder) / "private state"
            env = dict(os.environ, OVERWATCH_STATE=str(state),
                       WEBVIEW2_BROWSER_EXECUTABLE_FOLDER=str(Path(folder) / "ignored"))
            smoke_mode = "--smoke-stream" if args.stream else "--smoke"
            result = subprocess.run([executable, smoke_mode], cwd=folder, env=env,
                                    capture_output=True, text=True, timeout=52)
            assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
            assert not (state / "dashboard-key").exists()
            with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                codes = {row[0] for row in db.execute("SELECT code FROM operational_log")}
            assert {"OW-COLLECTOR-STARTED", "OW-COLLECTOR-STOPPED"} <= codes, codes
        print("Windows native WebView2 command center unlocked, checked dashboard focus and stopped its private service")
        if args.stream:
            print("Windows WebView2 received an authenticated persistent event page")
