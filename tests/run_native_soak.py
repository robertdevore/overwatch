"""Launch a single native macOS soak and keep a private receipt for its original exit."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def supervise(directory):
    config = json.loads((directory / "run.json").read_text())
    receipt = Path(config.get("receipt_directory", directory))
    with (receipt / "started.json").open("x") as started:
        json.dump({"pid": os.getpid(), "started_unix": time.time()}, started)

    child = None

    def stop(signum, _frame):
        if child is not None and child.poll() is None:
            child.send_signal(signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    outcome = {}
    try:
        with (receipt / "result.log").open("xb") as output:
            child = subprocess.Popen(
                [sys.executable, "-u", ROOT / "tests/mixed_soak.py",
                 "--seconds", str(config["seconds"]), "--progress-file", receipt / "progress.jsonl"],
                cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
            outcome["returncode"] = child.wait()
    except OSError as error:
        outcome["launch_error"] = str(error)
    finally:
        outcome["finished_unix"] = time.time()
        temporary = receipt / "status.tmp"
        temporary.write_text(json.dumps(outcome) + "\n")
        temporary.replace(receipt / "status.json")
    code = outcome.get("returncode", 1)
    return code if code >= 0 else 128 - code


def read_receipt(directory):
    config = json.loads((directory / "run.json").read_text())
    metadata = {key: config[key] for key in ("source_commit", "runtime_sha256", "adapter_sha256", "seconds")}
    if any(not re.fullmatch(f"[0-9a-f]{{{length}}}", metadata[key])
           for key, length in (("source_commit", 40), ("runtime_sha256", 64), ("adapter_sha256", 64))):
        raise ValueError("Invalid source or binary digests")
    target = metadata["seconds"]
    if type(target) is not int or not 90 <= target <= 172800:
        raise ValueError("Invalid configured duration")

    status_file = directory / "status.json"
    if not status_file.exists():
        return {**metadata, "verdict": "incomplete", "reason": "No terminal status"}
    status = json.loads(status_file.read_text())
    returncode = status.get("returncode")
    if type(returncode) is not int or returncode != 0:
        return {**metadata, "verdict": "failed", "reason": "Workload did not exit successfully",
                "returncode": returncode if type(returncode) is int else None}

    result_file = directory / "result.log"
    result = json.loads(result_file.read_text())
    duration = result["duration_seconds"]
    observations = result["verified_restored_observations"]
    rollups = result["verified_restored_rollup_rows"]
    counts = [row["count"] for row in result["observation_counts"]]
    minimum_rollup_count = 1 if target > 86400 else 0
    if (type(duration) not in (float, int) or not math.isfinite(duration) or duration < target
            or result["warning_codes"] != []
            or type(observations) is not int or observations <= 0
            or any(type(count) is not int or count <= 0 for count in counts)
            or observations != sum(counts)
            or any(type(rollups[tier]) is not int or rollups[tier] < minimum_rollup_count
                   for tier in ("hourly", "daily"))):
        raise ValueError("Terminal workload result did not satisfy the configured run")
    return {**metadata, "verdict": "passed", "duration_seconds": duration,
            "verified_restored_observations": observations, "verified_restored_rollup_rows": rollups,
            "result_sha256": sha256(result_file), "status_sha256": sha256(status_file)}


def verify_receipt(directory):
    try:
        result = read_receipt(directory)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        result = {"verdict": "invalid", "reason": "Malformed or missing receipt data"}
    print(json.dumps(result))
    return {"passed": 0, "incomplete": 2}.get(result["verdict"], 1)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--supervise":
        return supervise(Path(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--verify":
        return verify_receipt(Path(sys.argv[2]))
    parser = argparse.ArgumentParser(description=__doc__, epilog="Verify a saved receipt with --verify RECEIPT_DIRECTORY.")
    parser.add_argument("work_volume", type=Path, help="directory for private run state and logs")
    parser.add_argument("--receipt-dir", type=Path, help="separate parent directory for private run receipts")
    parser.add_argument("--seconds", type=int, default=172800)
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("the launchd wrapper requires macOS")
    if not 90 <= args.seconds <= 172800:
        parser.error("seconds must be between 90 and 172800")
    runtime = shutil.which("kujo")
    adapter = ROOT / ".build/workstation"
    if not runtime or not adapter.is_file():
        parser.error("put the intended Kujo executable on PATH and run scripts/build-native")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    directory = Path(tempfile.mkdtemp(prefix="overwatch-endurance.", dir=args.work_volume.resolve(strict=True)))
    (directory / "tmp").mkdir(mode=0o700)
    receipt = directory
    if args.receipt_dir is not None:
        receipt = args.receipt_dir.resolve(strict=True) / directory.name
        receipt.mkdir(mode=0o700)
    label = "local.overwatch.endurance." + directory.name.rsplit(".", 1)[-1]
    domain = f"gui/{os.getuid()}"
    metadata = {
        "source_commit": revision, "runtime_sha256": sha256(Path(runtime)), "adapter_sha256": sha256(adapter),
        "seconds": args.seconds, "job_target": f"{domain}/{label}",
        "work_directory": str(directory), "receipt_directory": str(receipt),
    }
    metadata_text = json.dumps(metadata, indent=2) + "\n"
    (directory / "run.json").write_text(metadata_text)
    if receipt != directory:
        (receipt / "run.json").write_text(metadata_text)
    plist = {
        "Label": label, "RunAtLoad": True, "KeepAlive": False, "ExitTimeOut": 60,
        "ProgramArguments": ["/usr/bin/caffeinate", "-is", sys.executable, str(Path(__file__).resolve()),
                             "--supervise", str(directory)],
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": {"PATH": os.environ["PATH"], "TMPDIR": str(directory / "tmp"),
                                 "PYTHONDONTWRITEBYTECODE": "1"},
        "StandardOutPath": str(receipt / "supervisor.stdout"),
        "StandardErrorPath": str(receipt / "supervisor.stderr"),
    }
    service = directory / "agent.plist"
    service.write_bytes(plistlib.dumps(plist))
    print(directory, flush=True)
    subprocess.run(["/bin/launchctl", "bootstrap", domain, service], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
