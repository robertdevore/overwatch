"""Exercise the packaged Windows installer, native window and state preservation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def verify(package, check_stream=False):
    with tempfile.TemporaryDirectory(prefix="Overwatch installation ") as folder:
        root = Path(folder)
        target = root / "Programs" / "Overwatch Workstation"
        previous = target.with_name(target.name + ".previous")
        state = root / "private state"
        env = dict(os.environ, OVERWATCH_STATE=str(state))
        powershell = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-File"]
        installer = package / "install-windows.ps1"

        def run(command, expected=True, timeout=30):
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=timeout)
            assert (result.returncode == 0) == expected, (result.stdout, result.stderr)
            return result.stdout if expected else result.stderr

        def install(*options, expected=True):
            return run([*powershell, installer, "-Destination", target, *options], expected)

        def cli(*options):
            return run([*powershell, target / "overwatch.ps1", *options])

        overlap = run([*powershell, installer, "-Destination", state / "Overwatch"], expected=False)
        assert "separate from the private state" in overlap and not state.exists()
        assert Path(install().strip()).samefile(target / "Overwatch.exe")
        assert "already installed" in install(expected=False)
        run([target / "Overwatch.exe", "--smoke"], timeout=52)
        cli("demo")
        evidence = json.loads(cli("verify"))["verified"]
        assert evidence > 0 and not (state / "dashboard-key").exists()
        original = (target / "ui" / "index.html").read_bytes()
        candidate = root / "Incoming desktop"
        shutil.copytree(package, candidate)
        updated_html = candidate / "ui" / "index.html"
        marker = b"\n<!-- installer qualification fixture -->\n"
        updated_html.write_bytes(original + marker)
        assert "checksum does not match" in install("-Upgrade", "-Source", candidate, expected=False)
        assert (target / "ui" / "index.html").read_bytes() == original and not previous.exists()
        manifest_file = candidate / "overwatch-install.json"
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        manifest["files"]["ui/index.html"] = hashlib.sha256(original + marker).hexdigest()
        manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
        install("-Upgrade", "-Source", candidate)
        assert (target / "ui" / "index.html").read_bytes() == original + marker
        assert (previous / "ui" / "index.html").read_bytes() == original
        assert "previous installation" in install("-Upgrade", "-Source", candidate, expected=False)
        assert json.loads(cli("verify"))["verified"] == evidence
        run([target / "Overwatch.exe", "--smoke"], timeout=52)
        install("-Rollback")
        assert (target / "ui" / "index.html").read_bytes() == original
        assert (previous / "ui" / "index.html").read_bytes() == original + marker
        target.rename(root / "retained desktop")
        install("-Rollback")
        assert (target / "ui" / "index.html").read_bytes() == original + marker
        assert json.loads(cli("verify"))["verified"] == evidence
        assert not previous.exists()
        assert not list(target.parent.glob(".overwatch-install-*"))
        assert not list(target.parent.glob("*.rollback-*"))
        if check_stream:
            run([target / "Overwatch.exe", "--smoke-stream"], timeout=52)
    print("Windows desktop install, checksum rejection, upgrade, rollback and state retention passed")
    if check_stream:
        print("Installed Windows WebView2 received an authenticated persistent event page after rollback")


if __name__ == "__main__":
    assert sys.platform == "win32"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    verify(args.package.resolve(strict=True), args.stream)
