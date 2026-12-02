"""Run isolated Kujo intelligence checks and emit reproducible fixture outcomes."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run_fixture(name):
    with tempfile.TemporaryDirectory(prefix="overwatch-intelligence-") as state:
        env = dict(os.environ, OVERWATCH_STATE=state, KUJO_MODULE_PATH=str(ROOT))
        return subprocess.check_output(["kujo", "run", "--isolated-imports", f"tests/{name}.kujo"], cwd=ROOT, env=env,
                                       text=True, timeout=120)


def classification():
    result = json.loads(run_fixture("intelligence_eval"))
    assert result == json.loads(run_fixture("intelligence_eval")), "Replay differs across fresh databases"
    counts = result["counts"]
    negatives = counts["true_negative"] + counts["false_positive"]
    positives = counts["true_positive"] + counts["false_negative"]
    result["false_positive_rate"] = counts["false_positive"] / negatives
    result["false_negative_rate"] = counts["false_negative"] / positives
    print(json.dumps(result, sort_keys=True))
    assert positives == 3 and negatives == 3 and counts["required_abstentions"] == 2
    assert counts["false_positive"] == counts["false_negative"] == counts["unsafe_abstention_findings"] == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["classification", "core", "baselines", "correlation", "benchmark"])
    check = parser.parse_args().check
    if check == "classification":
        classification()
        return
    output = run_fixture(check)
    if check == "benchmark":
        report = json.loads(output)
        assert report["rows"] == 4000 and report["history_queries"] == 100
        for field in ("ingestion_ms", "ingestion_rows_per_second", "average_query_ms"):
            assert math.isfinite(report[field]) and report[field] > 0, field
    print(output.strip())


if __name__ == "__main__":
    main()
