"""Exercise the extracted Linux installer and keep state across version changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

from event_feed import read_changed_stream_page, read_stream_page


REPLAY_STARTUP_SECONDS = 20


def verify(package, check_stream=False):
    with tempfile.TemporaryDirectory(prefix="Overwatch Linux install ") as directory:
        root = Path(directory)
        data = root / "User applications"
        target = data / "overwatch"
        previous = data / "overwatch.previous"
        state = root / "User state" / "overwatch"
        env = dict(os.environ, XDG_DATA_HOME=str(data), XDG_STATE_HOME=str(state.parent), PATH="/usr/bin:/bin")
        env.pop("OVERWATCH_STATE", None)

        def run(program, *args, succeeds=True):
            result = subprocess.run([program, *args], cwd=root, env=env, capture_output=True, text=True, timeout=15)
            assert (result.returncode == 0) == succeeds, (result.stdout, result.stderr)
            return result.stdout.strip() if succeeds else result.stderr

        installer = package / "install.sh"
        launch = target / "bin/overwatch"
        assert "separate from the private state" in run(installer, state / "app", succeeds=False)
        assert "separate from the private state" in run(installer, state.parent, succeeds=False)
        assert not state.parent.exists() and not data.exists()
        assert run(installer) == str(launch)
        assert "already present" in run(installer, succeeds=False)
        assert "No verified previous" in run(installer, "--rollback", succeeds=False)
        assert not state.exists() and run(launch, "version") == "0.1.0"
        capabilities = json.loads(run(launch, "capabilities"))
        assert capabilities["platform"] == "linux" and capabilities["native_adapter"] == "ready"
        key_path = Path(run(launch, "auth-init"))
        assert key_path == state / "dashboard-key"
        run(launch, "init")
        run(launch, "demo")
        assert json.loads(run(launch, "verify"))["verified"] == 36
        assert stat.S_IMODE(state.stat().st_mode) == 0o700

        relative_html = Path("lib/overwatch/ui/index.html")
        original = (target / relative_html).read_bytes()
        candidate = shutil.copytree(package, root / "Incoming application")
        update = candidate / relative_html
        update.write_bytes(original + b"\n<!-- installer qualification fixture -->\n")
        assert "source bundle checksum" in run(candidate / "install.sh", "--upgrade", target, succeeds=False)
        assert (target / relative_html).read_bytes() == original and not previous.exists()
        manifest = candidate / "install.sha256"
        entries = dict(line.split("  ", 1)[::-1] for line in manifest.read_text().splitlines())
        entries[f"./{relative_html.as_posix()}"] = hashlib.sha256(update.read_bytes()).hexdigest()
        manifest.write_text("".join(line + "\n" for line in sorted(f"{digest}  {name}" for name, digest in entries.items())))
        symlink = candidate / "unexpected"
        symlink.symlink_to(key_path)
        assert "source bundle checksum" in run(candidate / "install.sh", "--upgrade", target, succeeds=False)
        symlink.unlink()
        extra = candidate / "unexpected"
        extra.touch()
        assert "source bundle checksum" in run(candidate / "install.sh", "--upgrade", target, succeeds=False)
        extra.unlink()
        lock = target.with_name(target.name + ".install-lock")
        lock.mkdir()
        assert "Another installation" in run(candidate / "install.sh", "--upgrade", target, succeeds=False)
        lock.rmdir()
        assert run(candidate / "install.sh", "--upgrade", target) == str(launch)
        assert (target / relative_html).read_bytes() == update.read_bytes()
        assert (previous / relative_html).read_bytes() == original
        assert "previous Overwatch installation" in run(candidate / "install.sh", "--upgrade", target, succeeds=False)

        assert run(installer, "--rollback") == str(launch)
        assert (target / relative_html).read_bytes() == original
        assert (previous / relative_html).read_bytes() == update.read_bytes()
        target.rename(data / "interrupted current")
        assert run(installer, "--rollback") == str(launch)
        assert (target / relative_html).read_bytes() == update.read_bytes()
        assert json.loads(run(launch, "verify"))["verified"] == 36
        assert not previous.exists() and not lock.exists() and not list(data.glob(".overwatch-install.*"))

        with socket.socket() as port_socket:
            port_socket.bind(("127.0.0.1", 0))
            port = port_socket.getsockname()[1]
        with subprocess.Popen([launch, "dashboard"], cwd=root, env=dict(env, OVERWATCH_PORT=str(port)),
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as server:
            try:
                request = Request(f"http://127.0.0.1:{port}/api/v1/observations?source=synthetic",
                                  headers={"X-Overwatch-Key": key_path.read_text().strip()})
                deadline = time.monotonic() + REPLAY_STARTUP_SECONDS
                last_error = None
                while (remaining := deadline - time.monotonic()) > 0:
                    if server.poll() is not None:
                        raise AssertionError(f"Installed dashboard exited with {server.returncode}: {server.stderr.read()}")
                    try:
                        with urlopen(request, timeout=min(1, remaining)) as response:
                            assert len(json.load(response)) == 36
                        break
                    except OSError as error:
                        last_error = error
                        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
                else:
                    raise AssertionError(f"The installed dashboard did not respond within {REPLAY_STARTUP_SECONDS}s") from last_error
                if check_stream:
                    base = f"http://127.0.0.1:{port}"
                    headers = {"X-Overwatch-Key": key_path.read_text().strip()}
                    with urlopen(Request(base + "/api/v1/capabilities", headers=headers), timeout=5) as response:
                        stream_path = json.load(response)["events"]["stream_path"]
                    assert stream_path == "/api/v1/events/stream"
                    with urlopen(Request(base + stream_path, headers=headers), timeout=7) as stream:
                        assert stream.chunked
                        initial = read_stream_page(stream)
                        assert len(initial) == 1 and initial[0][0] == "checkpoint"
                        run(launch, "register", "installed-stream", "Installed stream fixture", "computer", "linux-test")
                        change, checkpoint = read_changed_stream_page(stream, initial)
                        assert change[0] == "change" and change[2]["kind"] == "operational"
                        assert checkpoint[0] == "checkpoint" and checkpoint[2]["sequence"] >= change[2]["sequence"]
            finally:
                server.terminate()
                server.wait(timeout=5)
    print("Linux install, manifest verification, upgrade, rollback and authenticated replay passed")
    if check_stream:
        print("Installed Linux dashboard delivered an authenticated live event after rollback")


if __name__ == "__main__":
    assert sys.platform == "linux"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    verify(args.package.resolve(strict=True), args.stream)
