"""Verify the built app, bundled CLI, embedded WebKit and backend shutdown."""
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import signal
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INSTALL_TIMEOUT = 45


def run(args, env=None, ok=True, timeout=15):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
    return result.stdout


def main():
    check_installer = "--install" in sys.argv[1:]
    check_stream = "--stream" in sys.argv[1:]
    check_hidden_stream = "--stream-hidden" in sys.argv[1:]
    check_report_download = "--report-download" in sys.argv[1:]
    if check_hidden_stream and (check_stream or check_report_download):
        raise SystemExit("Use --stream-hidden separately from the visible smoke checks")
    launch_services = "--launch-services" in sys.argv[1:]
    arguments = [arg for arg in sys.argv[1:] if arg not in
                 ("--install", "--stream", "--stream-hidden", "--report-download", "--launch-services")]
    bundle = Path(arguments[0]).resolve() if arguments else ROOT / ".build/Overwatch.app"
    assets = bundle / "Contents/Resources/Overwatch"
    run(["codesign", "--verify", "--deep", "--strict", bundle])
    run(["codesign", "--verify", "--strict", bundle / "Contents/MacOS/kujo"])
    metadata = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    assert metadata["CFBundleIdentifier"] == "local.overwatch.workstation"
    assert metadata["NSBluetoothAlwaysUsageDescription"]
    assert (assets / "kujo-runtime-notices/LICENSE").exists()
    for record in (".state", "dashboard-key", "overwatch.sqlite", ".git"):
        assert not list(bundle.rglob(record)), record

    with tempfile.TemporaryDirectory(prefix="overwatch-desktop-") as temp:
        installed = bundle
        if check_installer:
            applications = Path(temp) / "Isolated Applications"
            installer = ROOT / "scripts/install-macos"
            installed = Path(run([installer, bundle, applications], timeout=INSTALL_TIMEOUT).strip())
            assert installed == applications / "Overwatch.app"
            run([installer, bundle, applications], ok=False, timeout=INSTALL_TIMEOUT)
            run([installer, "--rollback", applications], ok=False, timeout=INSTALL_TIMEOUT)
            run([installer, "--upgrade", bundle, applications], timeout=INSTALL_TIMEOUT)
            previous = applications / "Overwatch.previous.app"
            assert previous.is_dir()
            run(["codesign", "--verify", "--deep", "--strict", previous])
            run([installer, "--upgrade", bundle, applications], ok=False, timeout=INSTALL_TIMEOUT)
            assert Path(run([installer, "--rollback", applications], timeout=INSTALL_TIMEOUT).strip()) == installed
            run(["codesign", "--verify", "--deep", "--strict", installed])
            run(["codesign", "--verify", "--deep", "--strict", previous])
            installed.rename(applications / "Interrupted.app")
            assert Path(run([installer, "--rollback", applications], timeout=INSTALL_TIMEOUT).strip()) == installed
            assert installed.is_dir() and not previous.exists()
            assert not list(applications.glob(".overwatch-install*"))
        cli = installed / "Contents/Resources/Overwatch/cli"
        main_binary = installed / "Contents/MacOS/Overwatch"
        state = Path(temp) / "private state"
        env = dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin", OVERWATCH_STATE=str(state))
        env.pop("OVERWATCH_DESKTOP_KEY", None)
        assert run([cli, "version"], env).strip() == "0.1.0"
        capabilities = json.loads(run([cli, "capabilities"], env))
        assert capabilities["platform"] == "macos" and capabilities["architecture"] == platform.machine()
        assert capabilities["native_adapter"] == "ready"
        configuration = json.loads(run([cli, "network-configuration"], env))
        assert configuration["status"] == "ready"
        assert all(row["name"] != "lo0" for row in configuration["interfaces"])
        routes = json.loads(run([cli, "network-routes"], env))
        assert routes["status"] == "ready"
        assert not (state / "overwatch.sqlite").exists()
        assert json.loads(run([cli, "init"], env))["status"] == "ready"
        assert json.loads(run([cli, "demo"], env))["status"] == "synthetic replay loaded"
        assert json.loads(run([cli, "verify"], env))["verified"] == 36
        assert state.stat().st_mode & 0o777 == 0o700
        smoke_mode = "--smoke-stream" if check_stream or check_hidden_stream else "--smoke"
        if check_report_download:
            smoke_mode = "--smoke-report-download"
        app = subprocess.Popen([main_binary, smoke_mode, state], cwd=ROOT, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               start_new_session=True)
        try:
            stdout, stderr = app.communicate(timeout=35)
        except subprocess.TimeoutExpired as error:
            os.killpg(app.pid, signal.SIGTERM)
            try:
                stdout, stderr = app.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(app.pid, signal.SIGKILL)
                stdout, stderr = app.communicate()
            raise AssertionError(("Desktop smoke test timed out", stdout, stderr)) from error
        if check_hidden_stream:
            assert app.returncode == 1, (stdout, stderr)
            assert "The WebKit stream check requires a visible window" in stderr, (stdout, stderr)
            with sqlite3.connect(state / "overwatch.sqlite") as db:
                assert db.execute("SELECT 1 FROM operational_log WHERE code='OW-COLLECTOR-STOPPED'").fetchone()
        else:
            assert app.returncode == 0, (stdout, stderr)
            assert "Desktop WebKit checked dashboard focus and rendered the authenticated 36-sample synthetic replay and finding evidence plots" in stdout, (stdout, stderr)
            if check_stream or check_report_download:
                assert "Desktop WebKit received a page on the authenticated persistent event stream" in stdout, (stdout, stderr)
            if check_report_download:
                assert "Desktop WebKit saved the authenticated report bundle" in stdout, (stdout, stderr)
                bundle = json.loads((state / "report-smoke.json").read_text())
                assert bundle["schema"] == "overwatch.evidence-bundle/v1"
                assert hashlib.sha256(bundle["payload_json"].encode()).hexdigest() == bundle["digest"]
                payload = json.loads(bundle["payload_json"])
                assert payload["kind"] == "daily" and payload["source"] == "synthetic"
                assert sum(row["samples"] for row in payload["measurements"]) == 36
        assert not list(state.glob(".collector.*"))
        assert not (state / "dashboard-key").exists()
        if check_hidden_stream:
            print("Hidden WebKit stream exited with status 1 after stopping the private service")
            return
        empty_state = Path(temp) / "fresh desktop"
        empty_error = ""
        if launch_services:
            output = Path(temp) / "launch-services.stdout"
            errors = Path(temp) / "launch-services.stderr"
            run(["/usr/bin/open", "-n", "-W", "-a", installed,
                 "--stdout", output, "--stderr", errors,
                 "--args", "--smoke-empty", empty_state], env, timeout=40)
            empty = output.read_text()
            empty_error = errors.read_text()
        else:
            empty = run([main_binary, "--smoke-empty", empty_state], env, timeout=25)
        assert "Desktop WebKit rendered a fresh private workstation, availability matrix and module policy controls" in empty, (empty, empty_error)
        assert (empty_state / "overwatch.sqlite").exists() and not (empty_state / "dashboard-key").exists()
        assert not list(empty_state.glob(".collector.*"))
        unsafe_state = Path(temp) / "public desktop"
        unsafe_state.mkdir()
        unsafe_state.chmod(0o755)
        run([main_binary, "--smoke-empty", unsafe_state], env, ok=False, timeout=20)
        assert not (unsafe_state / "overwatch.sqlite").exists()
    print("Overwatch desktop bundle checks passed")


if __name__ == "__main__":
    main()
