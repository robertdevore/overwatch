"""Exercise the macOS startup deadline with no WebKit completion callbacks."""
from pathlib import Path
import os
import signal
import subprocess
import tempfile


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-deadline-") as temp:
        root = Path(temp)
        contents = root / "Deadline.app" / "Contents"
        binary = contents / "MacOS" / "TimerProbe"
        binary.parent.mkdir(parents=True)
        backend = contents / "Resources" / "Overwatch" / "cli"
        backend.parent.mkdir(parents=True)
        backend.write_text("#!/bin/sh\nexec sleep 30\n")
        backend.chmod(0o700)
        state = root / "state"
        state.mkdir(mode=0o700)
        source = Path(__file__).resolve().with_suffix(".m")
        subprocess.run([
            "clang", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
            "-fobjc-arc", "-mmacosx-version-min=13.0", "-framework", "AppKit",
            "-framework", "WebKit", "-framework", "Security", source, "-o", binary,
        ], check=True)
        with subprocess.Popen([binary, state], start_new_session=True) as process:
            try:
                result = process.wait(timeout=40)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                raise
            if result != 0:
                raise SystemExit(result)


if __name__ == "__main__":
    main()
