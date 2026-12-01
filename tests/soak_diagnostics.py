"""Exercise redacted sensor supervisor diagnostics when file logging is unavailable."""
import errno
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from mixed_soak import service


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-soak-diagnostics-") as folder:
        root = Path(folder)
        runtime = root / "kujo"
        runtime.write_text('''#!/bin/sh
if [ "$1" = --version ]; then
    echo 'kujo 1.10.0'
    exit 0
fi
case " $* " in
    *' src/sensor_agent.kujo '* ) ;;
    *) exit 72 ;;
esac
echo 'beginning of a long runtime log'
index=0
while [ "$index" -lt 3000 ]; do
    printf 'synthetic log entry %s\\n' "$index"
    index=$((index+1))
done
exit 71
''')
        runtime.chmod(0o700)
        credential = root / "private-fixture-path"
        credential.touch(mode=0o600)
        env = dict(os.environ, OVERWATCH_STATE=str(root / "state"), PATH=str(root) + os.pathsep + os.environ["PATH"])
        with patch("mixed_soak.tempfile.TemporaryFile", side_effect=OSError(errno.ENOSPC, "test volume is full")):
            try:
                with service(env, "sensor-agent", "fixture", "localhost", "1", credential,
                             "f" * 64, credential, "network", "15") as process:
                    assert process.wait(timeout=12) == 1
                    raise AssertionError("sensor agent stopped")
            except AssertionError as error:
                heading, output = str(error).split("output:\n", 1)
                assert "sensor-agent exited with status 1" in heading
                assert str(error.__cause__) == "sensor agent stopped"
                assert len(output.encode()) <= 4096 and "beginning of a long runtime log" not in output
                assert str(credential) not in output
                assert "synthetic log entry 2999" in output
                assert json.loads(output.splitlines()[-1]) == {
                    "schema": "overwatch.operational-log/v1", "level": "error",
                    "code": "OW-SENSOR-EXIT", "component": "supervisor", "exit_status": 71,
                }
            else:
                raise AssertionError("sensor exit was not reported")
    print("Bounded sensor exit diagnostics passed without temporary log files")


if __name__ == "__main__":
    main()
