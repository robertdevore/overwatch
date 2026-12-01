"""Qualify genuine Overwatch exports against a separately installed Citadel CLI."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time

from check import APP, run


def verify_consumer(consumer, work):
    producer_env = dict(os.environ, OVERWATCH_STATE=str(work / "producer"))
    consumer_env = dict(os.environ, CITADEL_HOME=str(work / "recipient"))
    share_key = secrets.token_hex(32)
    password = secrets.token_hex(24)
    share_file = work / "share.key"
    share_file.touch(mode=0o600)
    share_file.write_text(share_key + "\n")
    scope = {"passphrase": password}

    def receive(*command, ok=True, **fields):
        args = [consumer, "--json", *command, "--stdin"]
        result = subprocess.run(args, input=json.dumps({**scope, **fields}) + "\n", cwd=consumer.parent,
                                env=consumer_env, text=True, capture_output=True, timeout=30)
        output = result.stdout + result.stderr
        assert share_key not in output and password not in output, command
        envelope = json.loads(result.stdout)
        assert (result.returncode == 0) == envelope["ok"] == ok, (command, envelope.get("error"))
        return envelope.get("result")

    run(producer_env, APP, "demo")
    run(producer_env, APP, "register", "exchange-asset", "Private synthetic equipment label",
        "access-point", "private-fixture-scope")
    scope["vault"] = receive("vault", "create", name="Synthetic exchange vault")["vault"]
    scope["compartment"] = receive("compartment", "create", name="Authorized fixture", classification=1)["id"]
    other = receive("compartment", "create", name="Separate fixture", classification=3)["id"]

    now = int(time.time())
    fixtures = {
        "summary": ("synthetic", 1780000000, 1780000700, "coarse", []),
        "findings": ("synthetic", 1780000000, 1780000700, "linked", []),
        "evidence": ("synthetic", 1780000000, 1780000700, "linked", ["29"]),
        "reports": ("synthetic", 1780000300, 1780000700, "linked", ["daily"]),
        "events": ("synthetic", 1780000000, 1780000700, "coarse", []),
        "assets": ("local", now - 120, now + 1, "linked", ["exchange-asset"]),
        "health": ("synthetic", 1780000000, 1780000700, "coarse", []),
    }
    projected = {"findings": "finding", "events": "event", "assets": "entity"}
    packets = {}
    imported = {}
    references = set()
    for kind, (source, since, until, profile, selector) in fixtures.items():
        packet = run(producer_env, APP, "citadel-export", kind, source, str(since), str(until), profile,
                     share_file, *selector)
        outer = json.loads(packet)
        payload = json.loads(outer["payload_json"])
        for value in ("exchange-asset", "Private synthetic equipment label", "private-fixture-scope", "lab-gateway"):
            assert value not in packet
        fields = {
            "source": packet, "expected_digest": hashlib.sha256(outer["payload_json"].encode()).hexdigest(),
            "title": f"Synthetic Overwatch {kind}", "share_key": share_key, "classification": 0,
        }
        packets[kind] = fields
        review = receive("overwatch", "review", **fields)
        assert review["authenticated"] and not review["already_imported"]
        assert review["classification"] == 2
        accepted = receive("overwatch", "import", authorized=True, **fields)
        assert accepted["details"]["exchange_kind"] == kind
        assert accepted["object"]["sha256"] == hashlib.sha256(packet.encode()).hexdigest()
        expected = {"dossier", projected[kind]} if kind in projected else {"dossier"}
        assert {row["kind"] for row in accepted["registered"]} == expected
        assert receive("evidence", "verify", id=accepted["id"])["verified"]
        imported[kind] = accepted
        if kind == "findings":
            references.update(row["ref"] for row in payload["records"])
        if kind == "evidence":
            assert payload["records"][0]["ref"] in references

    summary = packets["summary"]
    assert receive("overwatch", "import", authorized=True, **summary) == {
        "duplicate": True, "id": imported["summary"]["id"],
    }
    duplicate = receive("overwatch", "review", **summary)
    assert duplicate["already_imported"]
    separate = receive("overwatch", "import", authorized=True, compartment=other, **summary)
    assert separate["id"] != imported["summary"]["id"] and separate["classification"] == 3
    documents = receive("documents", "list")["records"]
    receive("overwatch", "import", authorized=False, ok=False, **summary)
    receive("overwatch", "review", ok=False, **{**summary, "share_key": secrets.token_hex(32)})
    receive("overwatch", "review", ok=False, **{**summary, "expected_digest": "0" * 64})
    modified = dict(json.loads(summary["source"]), mac="0" * 64)
    receive("overwatch", "import", authorized=True, ok=False, **{**summary, "source": json.dumps(modified)})
    assert receive("documents", "list")["records"] == documents

    linked_findings = 0
    for row in imported["findings"]["registered"]:
        if row["kind"] == "finding":
            proof = receive("overwatch", "evidence", id=row["id"])
            if [item["id"] for item in proof["evidence"]] == [imported["evidence"]["id"]]:
                linked_findings += 1
    assert linked_findings == 1
    print("Citadel independently reviewed, imported and verified all seven Overwatch export kinds")
    print("Citadel rejected unapproved and invalid packets, preserved compartment scope and linked signed evidence")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("citadel_cli", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="overwatch-citadel-consumer-") as directory:
        verify_consumer(args.citadel_cli.resolve(strict=True), Path(directory))
