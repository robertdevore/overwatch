"""Exercise redacted sensor supervisor and dashboard failure diagnostics."""
from contextlib import redirect_stderr
import errno
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
import subprocess
import sys
from pathlib import Path
import tempfile
from threading import Thread
import time
from unittest.mock import patch

from mixed_soak import probe_dashboard, service


def check_dashboard_failure():
    class TimeoutHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response_only(408)
            self.send_header("Content-Length", "0")
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), TimeoutHandler) as server:
        server.timeout = 5
        worker = Thread(target=server.handle_request)
        worker.start()
        key = "only-the-test-server-sees-this"
        captured = io.StringIO()
        clock = time.monotonic()
        route = "/api/v1/modules"
        try:
            with redirect_stderr(captured):
                probe_dashboard(f"http://127.0.0.1:{server.server_port}", route, key, {}, clock - 1, clock - 2)
        except AssertionError as error:
            assert error.args == ((route, 408, 200),)
        else:
            raise AssertionError("Dashboard timeout did not stop the probe")
        finally:
            worker.join(timeout=6)
            assert not worker.is_alive()
    assert key not in captured.getvalue()
    record = json.loads(captured.getvalue())
    assert record["schema"] == "overwatch.soak-dashboard-failure/v1"
    assert record["route"] == route and record["http_status"] == 408
    assert record["http_content_length"] == 0
    assert record["request_ms"] >= 0 and record["tick_lag_ms"] >= 1000 and record["elapsed_seconds"] >= 2


def check_cleanup_preserves_failure(root):
    launcher = root / "managed-service-fixture"
    launcher.write_text('''#!/bin/sh
trap '' TERM
/bin/sleep 60 &
printf '%s\n' "$!" > "$OVERWATCH_TEST_READY"
wait
''')
    launcher.chmod(0o700)
    ready = root / "child-pid"
    env = dict(os.environ, OVERWATCH_TEST_READY=str(ready))
    captured = io.StringIO()
    with patch("mixed_soak.APP", launcher), patch("mixed_soak.SERVICE_STOP_TIMEOUT", 0.1), redirect_stderr(captured):
        try:
            with service(env, "fixture"):
                deadline = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert ready.exists(), "fixture did not start its child"
                raise ValueError("original probe failure")
        except ValueError as error:
            assert str(error) == "original probe failure"
        else:
            raise AssertionError("fixture lost the original probe failure")
    assert json.loads(captured.getvalue()) == {
        "schema": "overwatch.soak-cleanup-failure/v1", "service": "fixture", "reason": "cooperative-stop-timeout",
    }
    pid = int(ready.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True).stdout.strip()
        if not status or "Z" in status:
            return
        time.sleep(0.02)
    raise AssertionError("service child survived the process-group cleanup")


def check_native_receipt_verdict(root):
    receipt = root / "native-receipt"
    receipt.mkdir()
    (receipt / "run.json").write_text(json.dumps({
        "source_commit": "a" * 40, "runtime_sha256": "b" * 64,
        "adapter_sha256": "c" * 64, "seconds": 172800,
    }))
    output = receipt / "result.log"
    status = receipt / "status.json"
    launcher = Path(__file__).with_name("run_native_soak.py").resolve()

    def verify(expected, verdict):
        result = subprocess.run([sys.executable, launcher, "--verify", receipt],
                                capture_output=True, text=True, timeout=4)
        assert result.returncode == expected and not result.stderr, result
        record = json.loads(result.stdout)
        assert record["verdict"] == verdict, record
        return record

    output.write_text(json.dumps({
        "duration_seconds": 172801, "verified_restored_observations": 36,
        "warning_codes": [], "observation_counts": [{"count": 36}],
        "verified_restored_rollup_rows": {"hourly": 5, "daily": 2},
    }))
    verify(2, "incomplete")
    status.write_text(json.dumps({"returncode": 73}))
    assert verify(1, "failed")["returncode"] == 73
    status.write_text(json.dumps({"returncode": 0}))
    record = verify(0, "passed")
    assert record["verified_restored_observations"] == 36 and len(record["result_sha256"]) == 64

    valid = json.loads(output.read_text())
    for change in ({"duration_seconds": 21600}, {"warning_codes": ["OW-TEST"]},
                   {"verified_restored_observations": 35},
                   {"verified_restored_rollup_rows": {"hourly": 5, "daily": 0}}):
        output.write_text(json.dumps({**valid, **change}))
        verify(1, "invalid")
    output.write_text("interrupted write")
    verify(1, "invalid")
    print("Native soak receipt verdict checks passed")


def main():
    check_dashboard_failure()
    with tempfile.TemporaryDirectory(prefix="overwatch-soak-diagnostics-") as folder:
        root = Path(folder)
        check_native_receipt_verdict(root)
        check_cleanup_preserves_failure(root)
        runtime = root / "kujo"
        runtime.write_text('''#!/bin/sh
if [ "$1" = --version ]; then
    echo 'kujo 1.10.0'
    exit 0
fi
case " $* " in
    *' src/sensor_agent.kujo '* ) ;;
    *) exit 72 ;;
esac
echo 'beginning of a long runtime log'
index=0
while [ "$index" -lt 3000 ]; do
    printf 'synthetic log entry %s\\n' "$index"
    index=$((index+1))
done
exit 71
''')
        runtime.chmod(0o700)
        credential = root / "private-fixture-path"
        credential.touch(mode=0o600)
        env = dict(os.environ, OVERWATCH_STATE=str(root / "state"), PATH=str(root) + os.pathsep + os.environ["PATH"])
        with patch("mixed_soak.tempfile.TemporaryFile", side_effect=OSError(errno.ENOSPC, "test volume is full")):
            try:
                with service(env, "sensor-agent", "fixture", "localhost", "1", credential,
                             "f" * 64, credential, "network", "15") as process:
                    assert process.wait(timeout=12) == 1
                    raise AssertionError("sensor agent stopped")
            except AssertionError as error:
                heading, output = str(error).split("output:\n", 1)
                assert "sensor-agent exited with status 1" in heading
                assert str(error.__cause__) == "sensor agent stopped"
                assert len(output.encode()) <= 4096 and "beginning of a long runtime log" not in output
                assert str(credential) not in output
                assert "synthetic log entry 2999" in output
                assert json.loads(output.splitlines()[-1]) == {
                    "schema": "overwatch.operational-log/v1", "level": "error",
                    "code": "OW-SENSOR-EXIT", "component": "supervisor", "exit_status": 71,
                }
            else:
                raise AssertionError("sensor exit was not reported")
    print("Bounded sensor exit and dashboard failure diagnostics passed")


if __name__ == "__main__":
    main()
