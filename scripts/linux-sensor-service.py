#!/usr/bin/python3
"""Install a per-user systemd unit for a Linux Network sensor or its TLS receiver."""
import argparse
from ipaddress import IPv4Address, IPv4Network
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


def regular_file(path, label):
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"The {label} must be a regular file.")
    return path


def private_file(path, label):
    path = path.absolute()
    entry = path.lstat()
    if not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.getuid() or stat.S_IMODE(entry.st_mode) not in {0o400, 0o600}:
        raise ValueError(f"The {label} must be an owner-only regular file with mode 400 or 600.")
    return path


def install_unit(launcher, state, unit_name, description, arguments, separate_from):
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise ValueError("Run this command from an installed Overwatch Linux bundle.")
    state = state.resolve()
    config_home = xdg_home("XDG_CONFIG_HOME", ".config")
    target = config_home / "systemd/user" / unit_name
    for protected in (launcher.parent.parent, separate_from.resolve(), target.parent.resolve()):
        if state.is_relative_to(protected) or protected.is_relative_to(state):
            raise ValueError("Use a state directory separate from the application, other sensor roles and service configuration.")

    command = " ".join(map(unit_argument, (launcher, *arguments)))
    content = ("[Unit]\n"
               f"Description={description}\n\n"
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


def install(args, launcher):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", args.id) or args.id in {".", "..", "local", "synthetic", "workstation"}:
        raise ValueError("Use an enrolled sensor identifier containing letters, digits, dots, underscores or hyphens.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", args.host) or not re.fullmatch(r"[a-f0-9]{64}", args.pin):
        raise ValueError("Specify the receiver host and its lowercase SHA-256 certificate fingerprint.")
    ca = regular_file(args.ca, "receiver CA")
    token = private_file(args.token, "sensor credential")
    state_home = xdg_home("XDG_STATE_HOME", ".local/state")
    state = args.state or state_home / "overwatch-sensors" / args.id
    return install_unit(launcher, state, f"overwatch-sensor-{args.id}.service", f"Overwatch Network sensor {args.id}",
                        ("sensor-agent", args.id, args.host, args.port, ca, args.pin, token, "network", args.interval),
                        state_home / "overwatch")


def install_receiver(args, launcher):
    bind = IPv4Address(args.bind)
    private_ranges = (IPv4Network("10.0.0.0/8"), IPv4Network("172.16.0.0/12"), IPv4Network("192.168.0.0/16"))
    if bind != IPv4Address("127.0.0.1") and not any(bind in network for network in private_ranges):
        raise ValueError("Specify loopback or an explicit private IPv4 bind.")
    cert = regular_file(args.certificate, "receiver certificate")
    key = private_file(args.key, "receiver TLS key")
    state_home = xdg_home("XDG_STATE_HOME", ".local/state")
    return install_unit(launcher, args.state or state_home / "overwatch", "overwatch-receiver.service",
                        "Overwatch TLS sensor receiver", ("sensor-listen", bind, args.port, cert, key),
                        state_home / "overwatch-sensors")


def main():
    receiver = sys.argv[1:2] == ["--receiver"]
    parser = argparse.ArgumentParser(description=__doc__, epilog="Use --receiver --help for receiver configuration.")
    if receiver:
        parser.prog += " --receiver"
        parser.add_argument("bind")
        parser.add_argument("port", type=bounded_integer(1024, 65535))
        parser.add_argument("certificate", type=Path)
        parser.add_argument("key", type=Path)
    else:
        parser.add_argument("id")
        parser.add_argument("host")
        parser.add_argument("port", type=bounded_integer(1024, 65535))
        parser.add_argument("ca", type=Path)
        parser.add_argument("pin")
        parser.add_argument("token", type=Path)
        parser.add_argument("interval", type=bounded_integer(15, 120))
    parser.add_argument("--state", type=Path)
    args = parser.parse_args(sys.argv[2:] if receiver else None)
    if sys.platform != "linux":
        parser.exit(1, "This service installer requires Linux and systemd.\n")
    try:
        prepare = install_receiver if receiver else install
        print(prepare(args, Path(__file__).resolve().with_name("overwatch")))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not install the Overwatch sensor unit. {error}\n")


if __name__ == "__main__":
    main()
