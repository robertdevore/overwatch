"""Measure source composition from the immutable Git tree at a revision."""
import argparse
from collections import Counter
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = {
    ".c": "C", ".cpp": "C++", ".css": "CSS", ".h": "C", ".html": "HTML",
    ".js": "JavaScript", ".kujo": "Kujo", ".m": "Objective-C", ".mjs": "JavaScript",
    ".ps1": "PowerShell", ".py": "Python", ".sh": "POSIX shell",
}
VERIFICATION_SCRIPTS = {"scripts/benchmark", "scripts/source-composition.py"}


def git(*args, data=None):
    return subprocess.check_output(["git", *args], input=data, cwd=ROOT)


def source_blobs(commit):
    entries = git("ls-tree", "-rz", commit, "--", "adapters", "desktop", "scripts", "src", "tests", "ui",
                  "overwatch", "overwatch.ps1")
    blobs = []
    for entry in entries.split(b"\0"):
        if entry:
            info, name = entry.split(b"\t", 1)
            mode, kind, oid = info.split()
            if kind == b"blob" and mode in (b"100644", b"100755"):
                blobs.append((PurePosixPath(name.decode()), oid))
    contents = BytesIO(git("cat-file", "--batch", data=b"\n".join(oid for _, oid in blobs) + b"\n"))
    for path, oid in blobs:
        actual, own_type, length = contents.readline().split()
        if actual != oid or own_type != b"blob":
            raise ValueError(f"Git returned an unexpected object for {path}")
        payload = contents.read(int(length))
        if contents.read(1) != b"\n":
            raise ValueError(f"Git returned an invalid blob boundary for {path}")
        yield path, payload


def language(path, payload):
    if path.suffix == ".h" and any(line.startswith(b"#import ") for line in payload.splitlines()):
        return "Objective-C"
    if not path.suffix:
        shebang = payload.partition(b"\n")[0]
        if shebang in (b"#!/bin/sh", b"#!/usr/bin/env sh"):
            return "POSIX shell"
    return LANGUAGES.get(path.suffix)


def composition(revision):
    commit = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    lines = {"production": Counter(), "verification": Counter()}
    files = dict.fromkeys(lines, 0)
    for path, payload in source_blobs(commit):
        kind = language(path, payload)
        if kind is None:
            continue
        group = "verification" if path.parts[0] == "tests" or path.as_posix() in VERIFICATION_SCRIPTS else "production"
        lines[group][kind] += payload.count(b"\n") + bool(payload and not payload.endswith(b"\n"))
        files[group] += 1
    return {
        "source_commit": commit,
        "units": "physical lines, including blank lines and comments",
        "file_counts": files,
        **{group: dict(sorted(counts.items())) for group, counts in lines.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD")
    print(json.dumps(composition(parser.parse_args().revision), indent=2))
