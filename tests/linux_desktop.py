"""Qualify the native Linux host in an isolated graphical session."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile


def verify(launcher, command, check_stream=False, check_report_download=False):
    with tempfile.TemporaryDirectory(prefix="Overwatch GTK desktop ") as temp:
        state = Path(temp) / "private state"
        env = dict(os.environ, OVERWATCH_STATE=str(state))
        env.pop("OVERWATCH_DESKTOP_KEY", None)
        subprocess.run([launcher, "demo"], env=env, check=True, stdout=subprocess.DEVNULL, timeout=10)
        smoke_mode = "--smoke-stream" if check_stream else "--smoke"
        if check_report_download:
            smoke_mode = "--smoke-report-download"
        result = subprocess.run([*command, smoke_mode], env=env, capture_output=True, text=True, timeout=110)
        assert result.returncode == 0, (result.stdout, result.stderr)
        marker = re.search(r"Linux WebKitGTK authenticated, focused and rendered 36 replay records on port (\d+)", result.stdout)
        assert marker is not None, (result.stdout, result.stderr)
        if check_stream or check_report_download:
            assert "Linux WebKitGTK received an authenticated persistent event page" in result.stdout, result.stdout
        if check_report_download:
            assert "Linux WebKitGTK saved the authenticated report bundle" in result.stdout, result.stdout
            bundle = json.loads((state / "report-smoke.json").read_text())
            assert bundle["schema"] == "overwatch.evidence-bundle/v1"
            assert sha256(bundle["payload_json"].encode()).hexdigest() == bundle["digest"]
            payload = json.loads(bundle["payload_json"])
            assert payload["kind"] == "daily" and payload["source"] == "synthetic"
            assert sum(row["samples"] for row in payload["measurements"]) == 36
            print("Linux GTK saved a report bundle with a verified digest and 36 synthetic measurements")
        port = int(marker[1])
        with socket.socket() as connection:
            connection.settimeout(2)
            assert connection.connect_ex(("127.0.0.1", port)) != 0
        assert not (state / "dashboard-key").exists()
        assert not list(state.glob(".collector.*"))
        with sqlite3.connect(state / "overwatch.sqlite") as db:
            codes = {row[0] for row in db.execute("SELECT code FROM operational_log")}
        assert {"OW-COLLECTOR-STARTED", "OW-COLLECTOR-STOPPED"} <= codes, codes
    print("Linux GTK desktop opened, replayed 36 records and stopped its private service")


if __name__ == "__main__":
    assert sys.platform == "linux"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stream", action="store_true")
    parser.add_argument("--report-download", action="store_true")
    parser.add_argument("launcher")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command:
        parser.error("a desktop command is required")
    verify(args.launcher, args.command, args.stream, args.report_download)
