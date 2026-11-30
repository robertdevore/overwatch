"""Test explicit local exchange with an independent standard-library signer."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time

from check import APP, ROOT, run


DOMAIN = b"overwatch-citadel/v1/"
FIXTURES = ROOT / "fixtures/citadel-exchange-v1"


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def authenticate(envelope, serialized, key):
    digest = hashlib.sha256(serialized.encode()).hexdigest()
    proof = hmac.new(key.encode(), DOMAIN + b"envelope/" + digest.encode(), hashlib.sha256).hexdigest()
    envelope.update(payload_json=serialized, digest=digest, mac=proof)
    return envelope


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-citadel-") as directory:
        work = Path(directory)
        env = dict(os.environ, OVERWATCH_STATE=str(work / "state"))
        stranger = dict(env, OVERWATCH_STATE=str(work / "absent-state"))
        key_file = work / "key"
        key = "11" * 32
        key_file.write_text(key + "\n")
        key_file.chmod(0o600)
        wrong = work / "wrong"
        wrong.write_text("22" * 32 + "\n")
        wrong.chmod(0o600)
        trusted = FIXTURES / "synthetic-summary.json"
        assert json.loads(run(stranger, APP, "citadel-verify", key_file, trusted))["verified"]
        assert not Path(stranger["OVERWATCH_STATE"]).exists()
        run(stranger, APP, "citadel-verify", key_file, FIXTURES / "tampered-summary.json", ok=False)
        run(stranger, APP, "citadel-verify", wrong, trusted, ok=False)
        key_file.chmod(0o644)
        run(stranger, APP, "citadel-verify", key_file, trusted, ok=False)
        key_file.chmod(0o600)
        alias = work / "alias"
        alias.symlink_to(key_file)
        run(stranger, APP, "citadel-verify", alias, trusted, ok=False)
        large = work / "large"
        large.write_bytes(b" " * 131073)
        run(stranger, APP, "citadel-verify", key_file, large, ok=False)

        run(env, APP, "demo")
        run(env, APP, "register", "scope-one", "Sensitive fixture owner", "access-point", "private-location")
        run(env, APP, "register", "scope-two", "Other lab asset", "router", "private-location")
        run(env, APP, "finding-note", "29", "Sensitive fixture note")
        run(env, APP, "finding", "29", "resolved")
        bundle_file = work / "bundle"
        with sqlite3.connect(work / "state/overwatch.sqlite") as db:
            original_digest = db.execute("SELECT digest FROM observations WHERE seq=29").fetchone()[0]

        def exported(kind, source="synthetic", profile="linked", selector=None, limit=None):
            since, until = limit or ("1780000000", "1780000700")
            arguments = [APP, "citadel-export", kind, source, since, until, profile, key_file]
            if selector is not None:
                arguments.append(selector)
            bundle_file.write_text(run(env, *arguments))
            outer = json.loads(bundle_file.read_text())
            check = authenticate(dict(outer), outer["payload_json"], key)
            assert check == outer
            result = json.loads(run(stranger, APP, "citadel-verify", key_file, bundle_file))
            assert result["verified"] and result["payload"]["kind"] == kind
            for private in ("lab-gateway", "Sensitive fixture", "private-location", "scope-one", original_digest, key):
                assert private not in json.dumps(result["payload"]), private
            return result["payload"]

        assert len(exported("summary")["records"]) == 4
        findings = exported("findings")
        assert all(row["state"] == "open" for row in findings["records"])
        coarse = exported("findings", profile="coarse")
        assert all(row["ref"] == "" and row["at"] % 60 == 0 for row in coarse["records"])
        evidence = exported("evidence", selector="29")
        primary = evidence["records"][0]
        assert primary["role"] == "primary"
        assert primary["ref"] in {row["ref"] for row in findings["records"]}
        assert primary["ref"] == hmac.new(
            key.encode(), DOMAIN + b"reference/observation/" + original_digest.encode(), hashlib.sha256
        ).hexdigest()
        assert len(evidence["records"]) > 5
        assert len({row["ref"] for row in evidence["records"]}) == len(evidence["records"])
        events = exported("events")
        assert any(row["event"] == "finding" and row["ref"] == primary["ref"] for row in events["records"])
        till = str(int(time.time()) + 1)
        start = str(int(till) - 100)
        selected = exported("assets", source="local", selector="scope-one", limit=(start,till))
        assert [row["category"] for row in selected["records"]] == ["access-point"]
        report = exported("reports", selector="daily", limit=("1780000300","1780000700"))
        assert report["report_kind"] == "daily" and report["report_findings"] == 6
        assert {"measurements", "previous_measurements"} <= {row["window"] for row in report["records"]}
        assert {row["module"]: row["samples"] for row in exported("health")["records"]} == {
            "wifi":9, "bluetooth":9, "network":9, "radio":9,
        }
        run(env, APP, "citadel-export", "assets", "synthetic", start, till, "coarse", key_file, "scope-one", ok=False)
        run(env, APP, "citadel-export", "assets", "local", start, till, "coarse", key_file, ok=False)
        run(env, APP, "citadel-export", "evidence", "local", "1780000000", "1780000700", "linked", key_file, "29", ok=False)

        base_envelope = json.loads(trusted.read_text())
        base_payload = json.loads(base_envelope["payload_json"])
        untrusted = work / "untrusted"
        for field, value in (("source","unrecognized"), ("profile","raw"), ("extra","private")):
            polluted = dict(base_payload, **{field:value})
            untrusted.write_text(encode(authenticate(dict(base_envelope), encode(polluted), key)))
            assert "invalid-citadel-payload" in run(stranger, APP, "citadel-verify", key_file, untrusted, ok=False)
        polluted = dict(base_payload, records=[dict(base_payload["records"][0], label="private")])
        serialized = encode(polluted)
        untrusted.write_text(encode(authenticate(dict(base_envelope), serialized, key)))
        assert "invalid-citadel-payload" in run(stranger, APP, "citadel-verify", key_file, untrusted, ok=False)
        recalculated = dict(base_envelope, payload_json=serialized, digest=hashlib.sha256(serialized.encode()).hexdigest())
        untrusted.write_text(encode(recalculated))
        assert "citadel-integrity-or-authentication-failed" in run(stranger, APP, "citadel-verify", key_file, untrusted, ok=False)
        doubled = base_envelope["payload_json"].replace('"samples":3', '"samples":4,"samples":3')
        untrusted.write_text(encode(authenticate(dict(base_envelope), doubled, key)))
        assert "invalid-citadel-payload" in run(stranger, APP, "citadel-verify", key_file, untrusted, ok=False)
        assert not Path(stranger["OVERWATCH_STATE"]).exists()
    print("Overwatch authenticated Citadel exchange checks passed")


if __name__ == "__main__":
    main()
