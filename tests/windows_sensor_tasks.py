"""Qualify the installed Windows sensor tasks with the real Task Scheduler."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import uuid

from recovery import wait_until


def verify(archive):
    powershell = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive"]
    openssl = shutil.which("openssl") or Path(os.environ["ProgramFiles"]) / "Git/usr/bin/openssl.exe"
    with tempfile.TemporaryDirectory(prefix="Overwatch scheduled sensors ") as directory:
        root = Path(directory)
        install = root / "Overwatch application & tools"
        receiver_state = root / "receiver's state"
        agent_state = root / "agent $ working state"
        enrollment = "task-" + uuid.uuid4().hex[:10]
        created = []

        def run(*args, settings=os.environ, ok=True):
            result = subprocess.run([*powershell, *args], cwd=root, env=settings,
                                    capture_output=True, text=True, timeout=40)
            assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
            return result.stdout.strip() if ok else result.stdout + result.stderr

        def cli(*args, state=receiver_state):
            return run("-File", install / "overwatch.ps1", *args,
                       settings=dict(os.environ, OVERWATCH_STATE=str(state)))

        def schedule(name, script):
            return run("-Command", "$ErrorActionPreference = 'Stop'; " + script,
                       settings=dict(os.environ, OVERWATCH_TEST_TASK=name))

        def task_info(name):
            return json.loads(schedule(name, r"""
                $task = Get-ScheduledTask -TaskName $env:OVERWATCH_TEST_TASK -TaskPath '\'
                $info = $task | Get-ScheduledTaskInfo
                @{
                    State = $task.State.ToString()
                    Enabled = $task.Settings.Enabled
                    Logon = $task.Principal.LogonType.ToString()
                    Level = $task.Principal.RunLevel.ToString()
                    MultipleInstances = $task.Settings.MultipleInstances.ToString()
                    RestartCount = $task.Settings.RestartCount
                    Execute = $task.Actions.Execute
                    Arguments = $task.Actions.Arguments
                    Result = [long]$info.LastTaskResult
                } | ConvertTo-Json -Compress
            """))

        def task(*args, ok=True):
            return run("-File", install / "install-sensor-task.ps1", *args, ok=ok)

        def activate(name):
            schedule(name, "Enable-ScheduledTask -TaskName $env:OVERWATCH_TEST_TASK | Out-Null; "
                           "Start-ScheduledTask -TaskName $env:OVERWATCH_TEST_TASK")

        def stop(name):
            schedule(name, "Stop-ScheduledTask -TaskName $env:OVERWATCH_TEST_TASK")

        run("-File", archive / "install-windows.ps1", "-Destination", install)
        token_file = Path(cli("sensor-token-init", state=root / "identity & credentials"))
        token = token_file.read_text().strip()
        certificate = token_file.parent / "receiver's certificate.pem"
        key = token_file.parent / "receiver $ key.pem"
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key,
                        "-out", certificate], cwd=root, check=True, capture_output=True, timeout=15)
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate.read_text())).hexdigest()
        cli("sensor-enroll", enrollment, "Scheduled fixture", "authorized-lab", "network", token_file)
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = str(reserve.getsockname()[1])
        settings = ("-Id", enrollment, "-Port", port, "-Certificate", certificate)
        receiver_args = ("-Receiver", *settings, "-Address", "127.0.0.1", "-Credential", key,
                         "-State", receiver_state)
        agent_args = ("-Agent", *settings, "-Address", "127.0.0.1", "-Credential", token_file,
                      "-State", agent_state, "-Pin", pin, "-Interval", "120")

        def listening():
            try:
                with socket.create_connection(("127.0.0.1", int(port)), timeout=0.3):
                    return True
            except OSError:
                return False

        def listening_state(expected, name):
            try:
                wait_until(lambda: listening() == expected, timeout=20)
            except AssertionError as error:
                info = task_info(name)
                raise AssertionError((info["State"], info["Result"], expected)) from error

        try:
            assert "explicit private IPv4 bind" in task("-Receiver", *settings, "-Address", "0.0.0.0",
                                                        "-Credential", key, ok=False)
            receiver = task(*receiver_args)
            created.append(receiver)
            agent = task(*agent_args)
            created.append(agent)
            for name in created:
                info = task_info(name)
                assert not info["Enabled"] and info["State"] == "Disabled", info["State"]
                assert info["Logon"] in ("Interactive", "InteractiveToken") and info["Level"] == "Limited"
                assert info["MultipleInstances"] == "IgnoreNew" and info["RestartCount"] == 0
                executable = info["Execute"].strip('"')
                assert Path(executable).samefile(install / ".build/supervisor.exe"), executable
                assert token not in info["Arguments"] and "BEGIN PRIVATE KEY" not in info["Arguments"]
            assert "existing task" in task(*agent_args, ok=False)
            assert not listening()

            activate(receiver)
            listening_state(True, receiver)
            activate(agent)

            def delivered():
                sensor, = json.loads(cli("sensors"))
                return sensor["last_sequence"] == 1 and sensor["adapter"] == "windows-host-v1"

            wait_until(delivered, timeout=25)
            stop_file = agent_state / "sensor-stop"
            stop_file.touch()
            wait_until(lambda: task_info(agent)["State"] == "Ready", timeout=15)
            assert task_info(agent)["Result"] == 0
            assert json.loads(cli("verify"))["verified"] == 1
            stop(receiver)
            listening_state(False, receiver)
            activate(receiver)
            listening_state(True, receiver)
            assert json.loads(cli("verify"))["verified"] == 1
        finally:
            for name in reversed(created):
                schedule(name, "Stop-ScheduledTask -TaskName $env:OVERWATCH_TEST_TASK -ErrorAction SilentlyContinue; "
                               "Unregister-ScheduledTask -TaskName $env:OVERWATCH_TEST_TASK -Confirm:$false")
            wait_until(lambda: not listening(), timeout=15)
    print("Installed Windows sensor tasks were opt-in, delivered pinned TLS evidence, and stopped their workers")


if __name__ == "__main__":
    assert sys.platform == "win32"
    verify(Path(sys.argv[1]).resolve(strict=True))
