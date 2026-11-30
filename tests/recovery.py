"""Exercise bounded recovery by signaling only this test supervisor's children."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time

from check import APP, ROOT, expect, run


def children(parent_pid, entrypoint):
    command = subprocess.check_output(
        ["ps", "-axo", "pid=,ppid=,command="], text=True
    )
    matches = []
    for line in command.splitlines():
        fields = line.strip().split(maxsplit=2)
        if len(fields) == 3 and int(fields[1]) == parent_pid and entrypoint in fields[2].split():
            matches.append(int(fields[0]))
    assert len(matches) <= 1, matches
    return matches


def wait_until(check, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except OSError:
            pass
        time.sleep(0.1)
    raise AssertionError("Expected supervisor state did not appear")


def count_code(events, code):
    return sum(row["occurrences"] for row in events["events"] if row["code"] == code)


def launch(env):
    return subprocess.Popen(
        [APP, "start"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def check_missing_stop_directory(env, state, root, key):
    with launch(env) as parent:
        pids = []
        try:
            wait_until(lambda: expect(root, "/api/v1/modules", 200, key))
            pids.extend(wait_until(lambda: children(parent.pid, "src/server.kujo")))
            pids.extend(wait_until(lambda: children(parent.pid, "src/collector.kujo")))
            control, = state.glob(".collector.*")
            control.rmdir()
            os.kill(pids[0], signal.SIGSTOP)
            parent.terminate()
            assert parent.wait(timeout=12) == 0
            for pid in pids:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                raise AssertionError(f"child {pid} survived a failed stop-file write")
        finally:
            if parent.poll() is None:
                parent.terminate()
                parent.wait(timeout=15)
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def check_unavailable_adapter_spool(env, state, root, key):
    blocked = state / "not-a-directory"
    blocked.touch()
    run(env, APP, "bluetooth-register", "fixture", "Spool test equipment", "other", "00000000-0000-4000-8000-000000000098")
    run(env, APP, "module", "bluetooth", "enable", "15")
    with launch(dict(env, TMPDIR=str(blocked), OVERWATCH_LOG_LEVEL="debug")) as parent:
        try:
            def unavailable():
                events = expect(root, "/api/v1/diagnostic-events?level=debug", 200, key)
                return count_code(events, "OW-RESOURCES") and count_code(events, "OW-ADAPTER-DEGRADED")

            wait_until(unavailable)
            assert parent.poll() is None
            modules = {item["id"]: item for item in expect(root, "/api/v1/modules", 200, key)}
            assert modules["bluetooth"]["health"] == "adapter-unavailable"
        finally:
            if parent.poll() is None:
                parent.terminate()
                assert parent.wait(timeout=15) == 0


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-recovery-") as folder:
        state = Path(folder) / "state"
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        root = f"http://127.0.0.1:{port}"
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port), OVERWATCH_LOG_LEVEL="info")
        run(env, APP, "auth-init")
        key = (state / "dashboard-key").read_text().strip()

        with launch(env) as parent:
            try:
                wait_until(lambda: expect(root, "/api/v1/modules", 200, key))
                dashboard = wait_until(lambda: children(parent.pid, "src/server.kujo"))[0]
                collector = wait_until(lambda: children(parent.pid, "src/collector.kujo"))[0]
                for expected_attempt in (1, 2):
                    assert parent.poll() is None and children(parent.pid, "src/collector.kujo") == [collector]
                    os.kill(collector, signal.SIGKILL)
                    previous = collector
                    collector = wait_until(
                        lambda: next((pid for pid in children(parent.pid, "src/collector.kujo") if pid != previous), None)
                    )
                    assert children(parent.pid, "src/server.kujo") == [dashboard]
                    assert expect(root, "/api/v1/modules", 200, key)
                    events = expect(root, "/api/v1/diagnostic-events?level=warn", 200, key)
                    assert count_code(events, "OW-COLLECTOR-RETRY") == expected_attempt
                assert children(parent.pid, "src/collector.kujo") == [collector]
                os.kill(collector, signal.SIGKILL)
                assert parent.wait(timeout=14) != 0
            finally:
                if parent.poll() is None:
                    parent.terminate()
                    parent.wait(timeout=15)

        events = json.loads(run(env, APP, "diagnostic-events", "warn"))
        assert count_code(events, "OW-COLLECTOR-RETRY") == 2
        assert count_code(events, "OW-COLLECTOR-EXHAUSTED") == 1
        assert not list(state.glob(".collector.*")), "supervisor control directory remains"
        try:
            expect(root, "/", 200)
        except OSError:
            pass
        else:
            raise AssertionError("dashboard survived exhausted retries")

        invalid = dict(env, OVERWATCH_RETENTION_DAYS="invalid")
        with launch(invalid) as parent:
            try:
                assert parent.wait(timeout=14) != 0
            finally:
                if parent.poll() is None:
                    parent.terminate()
                    parent.wait(timeout=15)
        events = json.loads(run(env, APP, "diagnostic-events", "error"))
        assert count_code(events, "OW-RETENTION-CONFIG") == 1
        assert count_code(events, "OW-COLLECTOR-EXIT") == 1
        assert count_code(json.loads(run(env, APP, "diagnostic-events", "warn")), "OW-COLLECTOR-RETRY") == 2
        assert not list(state.glob(".collector.*"))
        check_missing_stop_directory(env, state, root, key)
        check_unavailable_adapter_spool(env, state, root, key)
    print("Overwatch bounded supervised recovery passed")


if __name__ == "__main__":
    main()
