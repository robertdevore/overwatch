#!/usr/bin/python3
"""Install a per-user systemd unit for an enrolled Linux Network sensor."""
import argparse
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


def xdg_home(variable, fallback):
    path = Path(os.environ.get(variable, ""))
    return path if path.is_absolute() else Path.home() / fallback


def unit_argument(value):
    text = str(value)
    if any(ord(character) < 32 or ord(character) == 127 for character in text):
        raise ValueError("Service paths and arguments must not contain control characters.")
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


def bounded_integer(low, high):
    def parse(value):
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"Use an integer between {low} and {high}.")
        return number
    return parse


def install(args, launcher):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", args.id) or args.id in {".", "..", "local", "synthetic", "workstation"}:
        raise ValueError("Use an enrolled sensor identifier containing letters, digits, dots, underscores or hyphens.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", args.host) or not re.fullmatch(r"[a-f0-9]{64}", args.pin):
        raise ValueError("Specify the receiver host and its lowercase SHA-256 certificate fingerprint.")
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise ValueError("Run this command from an installed Overwatch Linux bundle.")
    ca = args.ca.resolve(strict=True)
    if not ca.is_file():
        raise ValueError("The receiver CA must be a regular file.")
    token = args.token.absolute()
    credential = token.lstat()
    if not stat.S_ISREG(credential.st_mode) or credential.st_uid != os.getuid() or stat.S_IMODE(credential.st_mode) not in {0o400, 0o600}:
        raise ValueError("The sensor credential must be an owner-only regular file with mode 400 or 600.")
    state_home = xdg_home("XDG_STATE_HOME", ".local/state")
    state = (args.state or state_home / "overwatch-sensors" / args.id).resolve()
    config_home = xdg_home("XDG_CONFIG_HOME", ".config")
    target = config_home / "systemd/user" / f"overwatch-sensor-{args.id}.service"
    for protected in (launcher.parent.parent, (state_home / "overwatch").resolve(), target.parent.resolve()):
        if state.is_relative_to(protected) or protected.is_relative_to(state):
            raise ValueError("Use a sensor state directory separate from the application, workstation state and service configuration.")

    command = " ".join(map(unit_argument, (launcher, "sensor-agent", args.id, args.host, args.port,
                                           ca, args.pin, token, "network", args.interval)))
    content = ("[Unit]\n"
               f"Description=Overwatch Network sensor {args.id}\n\n"
               "[Service]\nType=exec\n"
               "Environment=PATH=/usr/bin:/bin\n"
               f"Environment={unit_argument('OVERWATCH_STATE=' + str(state))}\n"
               f"ExecStart=:/bin/sh {command}\n"
               "UMask=0077\nNoNewPrivileges=yes\nKillMode=mixed\nTimeoutStopSec=20s\nRestart=no\n\n"
               "[Install]\nWantedBy=default.target\n").encode()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".overwatch-sensor-") as temporary:
        temporary.write(content)
        temporary.flush()
        try:
            os.link(temporary.name, target)
        except FileExistsError:
            existing = target.lstat()
            if not stat.S_ISREG(existing.st_mode) or existing.st_size != len(content) or target.read_bytes() != content:
                raise ValueError("A different sensor unit already exists. Move it aside before installing the new configuration.")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id")
    parser.add_argument("host")
    parser.add_argument("port", type=bounded_integer(1024, 65535))
    parser.add_argument("ca", type=Path)
    parser.add_argument("pin")
    parser.add_argument("token", type=Path)
    parser.add_argument("interval", type=bounded_integer(15, 120))
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.exit(1, "This service installer requires Linux and systemd.\n")
    try:
        print(install(args, Path(__file__).resolve().with_name("overwatch")))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not install the Overwatch sensor unit. {error}\n")


if __name__ == "__main__":
    main()
