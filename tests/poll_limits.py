"""Exercise poll deadlines and byte limits in a temporary application copy."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from check import APP, ROOT


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-poll-limits-") as folder:
        root = Path(folder)
        project = root / "isolated"
        project.mkdir()
        shutil.copy2(APP, project / "overwatch")
        shutil.copytree(ROOT / "src", project / "src")
        native = project / ".build/workstation"
        native.parent.mkdir()
        native.write_text("""#!/bin/sh
case "$1" in
    wifi|wifi-registered) exec /bin/sleep 2 ;;
    bluetooth|bluetooth-registered) exec /usr/bin/printf '%02000d' 1 ;;
    network)
        now=$(/bin/date +%s)
        printf '{"status":"ready","rows":[{"module":"network","subject":"workstation","metric":"interfaces_up","unit":"count","value":1,"ts":%s,"quality":"good"}]}\\n' "$now"
        ;;
    *) exit 1 ;;
esac
""")
        native.chmod(0o700)
        env = dict(os.environ, OVERWATCH_STATE=str(root / "state"), OVERWATCH_LOG_LEVEL="info")

        def run(*args):
            return subprocess.run([project / "overwatch", *args], cwd=project, env=env, check=True,
                                  capture_output=True, timeout=10, text=True).stdout

        for module in ("wifi", "bluetooth", "network"):
            run("module", module, "enable", "15")
        run("module-poll-limits", "wifi", "250", "inherit")
        run("module-poll-limits", "bluetooth", "inherit", "256")
        run("collect", "once")
        modules = {row["id"]: row for row in json.loads(run("status"))["modules"]}
        assert modules["wifi"]["health"] == "adapter-timeout"
        assert modules["bluetooth"]["health"] == "adapter-output-limit"
        assert modules["network"]["health"] == "ready"
        assert modules["network"]["poll_timeout_ms"] is None
        samples = json.loads(run("observations"))
        assert len(samples) == 1 and samples[0]["module"] == "network"
        events = json.loads(run("diagnostic-events", "warn"))["events"]
        assert {(row["module"], row["code"]) for row in events} == {
            ("wifi", "OW-ADAPTER-TIMEOUT"), ("bluetooth", "OW-ADAPTER-OUTPUT-LIMIT"),
        }
    print("Overwatch isolated adapter poll limits passed")


if __name__ == "__main__":
    main()
