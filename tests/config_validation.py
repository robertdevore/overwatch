"""Check strict, redacted workstation settings through either launcher."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


DEFAULTS = {
    "OVERWATCH_PORT": 8754,
    "OVERWATCH_DASHBOARD_MAX_IN_FLIGHT": 12,
    "OVERWATCH_DB_MAX_PAGES": 16384,
    "OVERWATCH_RETENTION_DAYS": 30,
    "OVERWATCH_RAW_MAX_ROWS": 100000,
    "OVERWATCH_HOURLY_DAYS": 90,
    "OVERWATCH_DAILY_DAYS": 365,
    "OVERWATCH_LOG_LEVEL": "info",
}


def verify(launcher, state):
    windows = launcher.suffix == ".ps1"
    command = ["pwsh", "-NoProfile", "-File", str(launcher)] if windows else [str(launcher)]
    env = {name: value for name, value in os.environ.items() if name not in DEFAULTS}
    env["OVERWATCH_STATE"] = str(state)
    sentinel = "private-test-value"

    def call(*args, ok=True, **settings):
        result = subprocess.run([*command, *args], env=dict(env, **settings),
                                capture_output=True, text=True, timeout=15)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        assert sentinel not in result.stdout + result.stderr
        return result.stdout

    default = json.loads(call("config-validate"))
    assert default == {"schema": "overwatch.config-validation/v1", "status": "valid", "settings": DEFAULTS}
    assert not state.exists()
    overrides = json.loads(call("config-validate", OVERWATCH_PORT="+" + "0" * 20 + "65535", OVERWATCH_DB_MAX_PAGES="1024",
                                OVERWATCH_DASHBOARD_MAX_IN_FLIGHT="32",
                                OVERWATCH_RETENTION_DAYS=" 001 ", OVERWATCH_RAW_MAX_ROWS="1000",
                                OVERWATCH_HOURLY_DAYS="0", OVERWATCH_DAILY_DAYS="1095", OVERWATCH_LOG_LEVEL="warn"))
    assert overrides["settings"] == dict(zip(DEFAULTS, (65535, 32, 1024, 1, 1000, 0, 1095, "warn")))
    invalid = json.loads(call("config-validate", ok=False, OVERWATCH_PORT=sentinel,
                              OVERWATCH_DASHBOARD_MAX_IN_FLIGHT="33",
                              OVERWATCH_DB_MAX_PAGES="65537", OVERWATCH_RETENTION_DAYS="366",
                              OVERWATCH_RAW_MAX_ROWS="999", OVERWATCH_HOURLY_DAYS="-1",
                              OVERWATCH_DAILY_DAYS="9999999999999999999999999999999", OVERWATCH_LOG_LEVEL=sentinel))
    assert invalid["status"] == "invalid"
    assert {error["setting"] for error in invalid["errors"]} == set(DEFAULTS)
    assert json.loads(call("config-validate", sentinel, ok=False))["status"] == "invalid"
    assert not state.exists()

    call("init", ok=False, OVERWATCH_DB_MAX_PAGES=sentinel)
    assert not (state / "overwatch.sqlite").exists()
    call("auth-init")
    call("dashboard", ok=False, OVERWATCH_PORT=sentinel)
    assert not (state / "overwatch.sqlite").exists()
    for invalid_limit in ("7", "33", sentinel):
        result = call("dashboard", ok=False, OVERWATCH_DASHBOARD_MAX_IN_FLIGHT=invalid_limit)
        assert "OVERWATCH_DASHBOARD_MAX_IN_FLIGHT" in result
        assert not (state / "overwatch.sqlite").exists()
    call("init", OVERWATCH_DB_MAX_PAGES="1024")
    if not windows:
        call("retain", "30", ok=False, OVERWATCH_HOURLY_DAYS=sentinel)
        result = call("collect", ok=False, OVERWATCH_DAILY_DAYS=sentinel)
        assert "OW-RETENTION-CONFIG" in result


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    launcher = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else root / "overwatch"
    with tempfile.TemporaryDirectory(prefix="overwatch-config-") as temporary:
        verify(launcher, Path(temporary) / "state")
    print("Workstation settings preflight, runtime rejection and output redaction passed")
