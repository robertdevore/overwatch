#!/usr/bin/python3
"""Register this Overwatch installation in the current user's application menu."""
import argparse
import os
from pathlib import Path
import stat
import sys
import tempfile


DESKTOP_ID = "local.overwatch.workstation.desktop"


def desktop_entry(launcher):
    path = str(launcher)
    if any(ord(character) < 32 or ord(character) == 127 for character in path):
        raise ValueError("The desktop launcher path contains a control character.")
    # Desktop entry string escapes are decoded before the Exec argument is unquoted.
    quoted = "".join("\\" + character if character in '\\"`$' else character for character in path)
    command = quoted.replace("\\", "\\\\").replace("%", "%%")
    try_exec = path.replace("\\", "\\\\")
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Overwatch\n"
            "Comment=Local workstation intelligence\n"
            f'Exec=/bin/sh "{command}"\n'
            f"TryExec={try_exec}\n"
            "Icon=utilities-system-monitor\n"
            "Categories=System;Monitor;\n"
            "Terminal=false\n").encode()


def update(action, launcher, target):
    content = desktop_entry(launcher)
    if action == "install" and (not launcher.is_file() or not os.access(launcher, os.X_OK)):
        raise ValueError("The bundled Overwatch desktop launcher is missing or cannot be executed.")
    try:
        mode = target.lstat().st_mode
    except FileNotFoundError:
        if action == "remove":
            return
    else:
        if not stat.S_ISREG(mode) or target.stat().st_size != len(content) or target.read_bytes() != content:
            raise ValueError("The Overwatch menu entry already exists and belongs to another installation or was edited.")
        if action == "remove":
            target.unlink()
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".overwatch-menu-") as temporary:
        temporary.write(content)
        temporary.flush()
        os.link(temporary.name, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "remove"))
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.exit(1, "The application menu command requires Linux.\n")
    data_home = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data_home.is_absolute():
        data_home = Path.home() / ".local/share"
    launcher = Path(__file__).resolve().with_name("overwatch-desktop")
    target = data_home / "applications" / DESKTOP_ID
    try:
        update(args.action, launcher, target)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not update the Overwatch menu entry. {error}\n")
    if args.action == "install":
        print(target)


if __name__ == "__main__":
    main()
