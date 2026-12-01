"""Verify per-user desktop entry installation and freedesktop Exec handling."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def verify(installed):
    with tempfile.TemporaryDirectory(prefix="Overwatch applications menu ") as folder:
        root = Path(folder)
        env = dict(os.environ, XDG_DATA_HOME=str(root / "Desktop data"))
        entry = Path(env["XDG_DATA_HOME"]) / "applications/local.overwatch.workstation.desktop"

        def run(*args, succeeds=True):
            result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=15)
            assert (result.returncode == 0) == succeeds, (result.stdout, result.stderr)
            return result.stdout.strip() if succeeds else result.stderr

        register = installed / "bin/overwatch-menu"
        assert run(register, "install") == str(entry)
        assert str(installed / "bin/overwatch-desktop") in entry.read_text()
        run("desktop-file-validate", entry)
        discovery = "from gi.repository import Gio; print(Gio.DesktopAppInfo.new('local.overwatch.workstation.desktop').get_filename())"
        assert run("/usr/bin/python3", "-c", discovery) == str(entry)
        assert run(register, "install") == str(entry)

        alternate = root / 'Overwatch "space" %f $literal `name` \\ home'
        alternate.mkdir()
        menu = shutil.copy2(register, alternate / "overwatch-menu")
        launcher = alternate / "overwatch-desktop"
        launcher.write_text('#!/bin/sh\nprintf "%s" "$0" > "$OVERWATCH_MENU_PROBE"\n')
        launcher.chmod(0o755)
        assert "another installation" in run(menu, "install", succeeds=False)
        assert "another installation" in run(menu, "remove", succeeds=False)
        run(register, "remove")
        run(register, "remove")
        assert not entry.exists()

        foreign = root / "foreign entry"
        foreign.write_text("Unrelated menu settings")
        entry.symlink_to(foreign)
        assert "another installation" in run(menu, "install", succeeds=False)
        assert "another installation" in run(menu, "remove", succeeds=False)
        assert entry.is_symlink() and foreign.read_text() == "Unrelated menu settings"
        entry.unlink()

        assert run(menu, "install") == str(entry)
        run("desktop-file-validate", entry)
        marker = root / "menu launched"
        env["OVERWATCH_MENU_PROBE"] = str(marker)
        run("gio", "launch", entry)
        for _ in range(50):
            if marker.exists() and marker.read_text() == str(launcher):
                break
            time.sleep(0.1)
        else:
            raise AssertionError("The menu did not launch the expected literal path")
        run(menu, "remove")
        assert not entry.exists() and not list(entry.parent.iterdir())
    print("Linux desktop menu registration, literal launch path and owner-only removal passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(strict=True))
