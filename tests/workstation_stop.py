"""Check scoped cooperative stop against isolated workstation instances."""
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def modules(port, key):
    connection = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/api/v1/modules", headers={"X-Overwatch-Key": key})
        response = connection.getresponse()
        return response.status == 200 and bool(response.read())
    except OSError:
        return False
    finally:
        connection.close()


def verify(launcher, state):
    windows = launcher.suffix == ".ps1"
    command = ["pwsh", "-NoProfile", "-File", str(launcher)] if windows else [str(launcher)]
    env = {name: value for name, value in os.environ.items() if not name.startswith("OVERWATCH_")}
    env["OVERWATCH_STATE"] = str(state)

    def cli(*args, base=env, ok=True):
        result = subprocess.run([*command, *args], env=base, text=True, capture_output=True, timeout=25)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        return result.stdout

    @contextmanager
    def start():
        port = free_port()
        with subprocess.Popen([*command, "start"], env=dict(env, OVERWATCH_PORT=str(port)),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                deadline = time.monotonic() + 15
                while not modules(port, key):
                    assert process.poll() is None and time.monotonic() < deadline, "workstation failed to start"
                    time.sleep(0.1)
                yield process, port
            finally:
                try:
                    if process.poll() is None:
                        cli("stop", str(process.pid))
                        process.wait(timeout=8)
                finally:
                    if process.poll() is None:
                        if windows:
                            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                           capture_output=True, timeout=8, check=True)
                        else:
                            process.terminate()
                        process.wait(timeout=15)

    assert json.loads(cli("stop")) == {"status": "not-running"}
    assert "error" in json.loads(cli("stop", "0", ok=False))
    cli("auth-init")
    cli("init")
    key = (state / "dashboard-key").read_text().strip()
    with ExitStack() as sessions:
        first, first_port = sessions.enter_context(start())
        second, second_port = sessions.enter_context(start())
        assert json.loads(cli("stop", base=dict(env, OVERWATCH_STATE=str(state.parent / "other")))) == {"status": "not-running"}
        ambiguous = json.loads(cli("stop", ok=False))
        assert ambiguous["error"] == "multiple-workstations" and set(ambiguous["pids"]) == {first.pid, second.pid}
        assert modules(first_port, key) and modules(second_port, key)
        assert json.loads(cli("stop", str(first.pid))) == {"status": "stopped", "pid": first.pid}
        assert first.wait(timeout=8) == 0
        assert not modules(first_port, key) and modules(second_port, key)
        assert json.loads(cli("stop")) == {"status": "stopped", "pid": second.pid}
        assert second.wait(timeout=8) == 0
        assert not modules(second_port, key)
    assert not list(state.glob(".workstation-run.*"))
    assert not list(state.glob(".collector*"))
    stale = state / ".workstation-run.stale"
    if windows:
        cli("stop", base=dict(env, OVERWATCH_STATE=str(stale)))
        (stale / "owner.json").write_text(json.dumps({"pid": os.getpid(), "birthTicks": 1}))
    else:
        stale.mkdir(mode=0o700)
        (stale / "owner").write_text(f"{os.getpid()}\nwrong-process-start-time\n")
    assert json.loads(cli("stop")) == {"status": "not-running"}
    assert not (stale / "stop-request").exists()


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    launcher = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else root / "overwatch"
    with tempfile.TemporaryDirectory(prefix="overwatch-stop-") as directory:
        verify(launcher, Path(directory) / "workspace")
    print("Cooperative workstation stop passed scope, PID selection, and listener cleanup checks")
