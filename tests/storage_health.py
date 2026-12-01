"""Exercise workstation doctor on isolated live, older, and corrupt databases."""
import json
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def verify(launcher, state):
    command = ["pwsh", "-NoProfile", "-File", str(launcher)] if launcher.suffix == ".ps1" else [str(launcher)]
    env = dict(os.environ, OVERWATCH_STATE=str(state))
    database = state / "overwatch.sqlite"
    marker = "private_integrity_fixture"

    def call(*args, ok=True):
        result = subprocess.run([*command, *args], env=env, capture_output=True, text=True, timeout=15)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        assert marker not in result.stdout + result.stderr
        return json.loads(result.stdout)

    assert call("doctor", ok=False)["database_status"] == "missing"
    assert not database.exists()
    assert "error" in call("doctor", marker, ok=False)
    initial = call("init")
    current_schema = initial["schema"]
    expected = call("status")
    assert expected["database_status"] == "ok" and expected["database"] == [{"quick_check": "ok"}]
    assert call("doctor") == expected

    with closing(sqlite3.connect(database)) as db:
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute(f"PRAGMA user_version={current_schema - 1}")
        db.commit()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        old = call("doctor", ok=False)
        assert old["database_status"] == "upgrade-required" and old["schema"] == current_schema - 1
        assert db.execute("PRAGMA user_version").fetchone() == (current_schema - 1,)
        db.execute(f"PRAGMA user_version={current_schema}")
        db.commit()
        with closing(sqlite3.connect(database.as_uri() + "?immutable=1", uri=True)) as without_wal:
            assert without_wal.execute("PRAGMA user_version").fetchone() == (current_schema - 1,)
        assert call("doctor")["schema"] == current_schema

        db.execute(f"CREATE TABLE {marker}(reading INTEGER)")
        db.execute("CREATE TABLE witness(reading INTEGER)")
        roots = dict(db.execute("SELECT name,rootpage FROM sqlite_schema WHERE name IN (?,?)", (marker, "witness")))
        db.execute("PRAGMA writable_schema=ON")
        db.execute("UPDATE sqlite_schema SET rootpage=? WHERE name=?", (roots["witness"], marker))
        db.commit()
        problem = call("doctor", ok=False)
        assert problem["database_status"] == "integrity-error"
        assert problem["database"] == [] and problem["modules"] == []
        assert db.execute("SELECT rootpage FROM sqlite_schema WHERE name=?", (marker,)).fetchone() == (roots["witness"],)
        db.execute("UPDATE sqlite_schema SET rootpage=? WHERE name=?", (roots[marker], marker))
        db.execute("PRAGMA writable_schema=OFF")
        db.execute(f"PRAGMA user_version={current_schema + 1}")
        db.commit()
        assert call("doctor", ok=False)["database_status"] == "unsupported-schema"
        assert db.execute("PRAGMA user_version").fetchone() == (current_schema + 1,)

    database.write_bytes(marker.encode() * 1000)
    broken = call("doctor", ok=False)
    assert broken["database_status"] == "unavailable"
    assert database.read_bytes() == marker.encode() * 1000


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    launcher = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else root / "overwatch"
    with tempfile.TemporaryDirectory(prefix="overwatch-doctor-") as temporary:
        verify(launcher, Path(temporary) / "private #% health")
    print("Doctor checked live WAL, old schemas, and corruption without migrating or echoing private details")
