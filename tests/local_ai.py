"""Exercise preview, approval, evidence validation and loopback-only inference."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.server
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time

from check import APP, ROOT, run
from recovery import wait_until


MODEL = "fixture:small"


def check_external_review(env, app, state):
    args = ["synthetic-only", "gpt-4.1-mini", "compare", "synthetic", "1780000300", "1780000700", "6"]
    preview = json.loads(run(env, app, "ai-external-preview", *args))
    assert preview == json.loads(run(env, app, "ai-external-preview", *args))
    assert preview["execution_enabled"] is False
    assert preview["destination"] == "https://api.openai.com/v1/responses"
    encoded = preview["payload_json"]
    payload = json.loads(encoded)
    assert payload["store"] is False and payload["max_output_tokens"] == 512
    assert payload["text"]["format"]["strict"] is True
    content = json.loads(payload["input"])
    assert content["current"] and content["previous"]
    for group in content["current"] + content["previous"]:
        assert set(group) == {"ref", "module", "metric", "unit", "sample_count", "mean"}
        assert group["ref"] in preview["local_evidence_refs"]
    for fragment in ("lab-gateway", "Sensitive fixture note", "private-node", "Private equipment",
                     "private-scope", "observation-", "finding-", "1780000300", "1780000700"):
        assert fragment not in encoded
    with sqlite3.connect(state / "overwatch.sqlite") as database:
        assert not database.execute("SELECT 1 FROM audit WHERE action='external-ai-approved'").fetchone()
    approved = preview["approval_sha256"]
    run(env, app, "ai-external-approve", "0" * 64, *args, ok=False)
    run(env, app, "ai-external-approve", approved, *args[:-1], "5", ok=False)
    run(env, app, "ai-external-preview", *args[:3], "local", *args[4:], ok=False)
    run(env, app, "ai-external-preview", "local-aggregates", *args[1:3], "sensor", *args[4:], ok=False)
    for _ in range(2):
        result = json.loads(run(env, app, "ai-external-approve", approved, *args))
        assert result["status"] == "approval-recorded" and result["execution_enabled"] is False
    with sqlite3.connect(state / "overwatch.sqlite") as database:
        assert database.execute("SELECT subject FROM audit WHERE action='external-ai-approved'").fetchall() == [(approved,)]

    run(env, "kujo", "run", "tests/wifi_ap.kujo", "--", "browser-fixture")
    cutoff = int(time.time()) + 1
    local = ["local-aggregates", "gpt-4.1-mini", "summarize", "local", str(cutoff - 300), str(cutoff)]
    run(env, app, "ai-external-preview", *local, "1", ok=False)
    local_preview = json.loads(run(env, app, "ai-external-preview", *local))
    inner = local_preview["payload_json"]
    assert "Authorized fixture" not in inner and "wifi-east" not in inner
    assert all(row["sample_count"] >= 3 for row in json.loads(json.loads(inner)["input"])["current"])
    print("External AI preview and approval stayed offline and preserved aggregate-only redaction")


def check_external_execution(env, app, root):
    credential = root / "fixture-external-credential"
    credential.write_text("sk-fixture-only-for-tests\n")
    credential.chmod(0o600)
    disabled = dict(env, OVERWATCH_EXTERNAL_AI="0")
    assert json.loads(run(disabled, app, "ai-external-run", "0" * 64, credential, ok=False))["error"] == "external-ai-execution-disabled"
    enabled = dict(env, OVERWATCH_EXTERNAL_AI="1")
    selection = ["synthetic-only", "gpt-4.1-mini", "summarize", "synthetic", "1780000000", "1780000700", "4"]
    preview = json.loads(run(env, app, "ai-external-preview", *selection))
    invoke = (app, "ai-external-run", preview["approval_sha256"], credential, *selection)
    credential.chmod(0o644)
    run(enabled, *invoke, ok=False)
    credential.chmod(0o600)
    result = json.loads(run(enabled, *invoke, ok=False))
    assert result["error"] == "external-ai-pending-approval-required"
    wire = json.loads(run(enabled, "kujo", "run", "tests/external_ai_execution.kujo", "--", credential))
    run(env, app, "ai-external-approve", preview["approval_sha256"], *selection)
    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(run, enabled, "kujo", "run", "tests/external_ai_execution.kujo",
                                    "--", credential, "claim-once") for _ in range(2)]
        results = [json.loads(attempt.result()) for attempt in attempts]
    assert results.count({"status": "sent"}) == 1, results
    assert results.count({"error": "external-ai-pending-approval-required"}) == 1, results

    received = []

    class WireFixture(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            received.append((self.path, self.headers["Authorization"],
                             self.rfile.read(int(self.headers["Content-Length"])).decode()))
            self.send_response(200)
            self.end_headers()

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), WireFixture) as provider:
        thread = threading.Thread(target=provider.serve_forever, daemon=True)
        thread.start()
        try:
            address = f"http://127.0.0.1:{provider.server_port}/v1/responses"
            subprocess.run(["/usr/bin/curl", "--disable", "--silent", "--fail", "--noproxy", "*",
                            "--config", "-", address], input=wire["wire_config"], text=True,
                           check=True, capture_output=True, timeout=5)
            assert received == [("/v1/responses", "Bearer sk-fixture-only-for-tests", wire["payload"])]
        finally:
            provider.shutdown()
            thread.join(timeout=4)
    print("Approved external execution and exact curl wire formatting passed with fixtures and loopback")


def main(app):
    with tempfile.TemporaryDirectory(prefix="overwatch-ai-") as folder:
        root = Path(folder)
        env = dict(os.environ, OVERWATCH_STATE=str(root / "state"), KUJO_MODULE_PATH=str(ROOT),
                   HTTP_PROXY="http://127.0.0.1:1", ALL_PROXY="http://127.0.0.1:1")
        question = root / "question"
        question.write_text("Explain a retained observation.\n")
        run(env, app, "demo")
        run(env, app, "finding-note", "29", "Sensitive fixture note")
        run(env, app, "register", "private-node", "Private equipment", "router", "private-scope")
        calls = []
        mode = ["good"]
        started = threading.Event()
        closed = threading.Event()
        connection_seconds = []

        class Provider(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, data):
                encoded = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self):
                calls.append((self.path, None))
                self.reply({"models": [
                    {"name": MODEL, "size": 2000000, "digest": "a" * 64, "details": {"format": "gguf"}},
                    {"name": "fixture:cloud", "size": 2000000, "digest": "b" * 64, "details": {"format": "gguf"}},
                    {"name": "alias:small", "size": 2000000, "digest": "c" * 64, "details": {"format": "gguf"},
                     "remote_host": "https://example.invalid"},
                ]})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                body = json.loads(raw)
                calls.append((self.path, raw.decode()))
                if self.path == "/api/show":
                    self.reply({"details": {"format": "gguf"}, "model_info": {"general.architecture": "fixture"},
                                "remote_host": "https://example.invalid" if mode[0] == "remote" else "",
                                "capabilities": ["completion"]})
                    return
                if self.path != "/api/chat":
                    self.send_error(404)
                    return
                if mode[0] in ("cancel", "timeout"):
                    request_arrived = time.monotonic()
                    started.set()
                    self.connection.settimeout(8)
                    try:
                        if self.connection.recv(1) == b"":
                            connection_seconds.append(time.monotonic() - request_arrived)
                            closed.set()
                    except (TimeoutError, ConnectionError):
                        pass
                    return
                if mode[0] == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/unexpected")
                    self.end_headers()
                    return
                data = json.loads(body["messages"][1]["content"])
                ref = data["evidence"]["current"][0]["ref"]
                if mode[0] == "bad-ref":
                    ref = "observation-999999"
                answer = {"claims": [{"text": "A retained reading documents the observation.", "refs": [ref]}],
                          "insufficient": False}
                message = {"role": "assistant", "content": json.dumps(answer)}
                if mode[0] == "tool":
                    message["tool_calls"] = [{"function": {"name": "change_policy"}}]
                self.reply({"model": MODEL, "done": True, "message": message,
                            "done_reason": "length" if mode[0] == "output-length" else "stop",
                            "eval_count": body["options"]["num_predict"] + 1 if mode[0] == "output-over-budget" else 17,
                            "prompt_eval_count": 128, "total_duration": 30000000})

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider) as provider:
            thread = threading.Thread(target=provider.serve_forever, daemon=True)
            thread.start()
            try:
                port = str(provider.server_port)
                args = [MODEL, "compare", "synthetic", "1780000300", "1780000700", question, port, "3", "6"]
                preview = json.loads(run(env, app, "ai-preview", *args))
                assert calls == []
                encoded = preview["payload_json"]
                call = json.loads(encoded)
                assert call["stream"] is False and call["keep_alive"] == 0
                assert call["options"]["num_ctx"] == 4096 and call["format"]["additionalProperties"] is False
                selection = json.loads(call["messages"][1]["content"])["evidence"]
                assert len(selection["previous"]) == len(selection["current"]) == 6
                assert not any(fragment in encoded for fragment in (
                    "lab-gateway", "Sensitive fixture note", "private-node", "Private equipment", "private-scope",
                ))
                canonical = json.dumps([preview["destination"], preview["timeout_seconds"], encoded],
                                       separators=(",", ":"))
                approval = hashlib.sha256(canonical.encode()).hexdigest()
                assert approval == preview["approval_sha256"]
                budget_args = [*args[:-1], "2", "2048", "128"]
                budget = json.loads(run(env, app, "ai-preview", *budget_args))
                assert json.loads(budget["payload_json"])["options"] == {
                    "temperature": 0, "num_ctx": 2048, "num_predict": 128,
                }
                context_only = json.loads(run(env, app, "ai-preview", *budget_args[:-1]))
                assert json.loads(context_only["payload_json"])["options"]["num_predict"] == 512
                for bad_budget in (["1023", "128"], ["4097", "128"], ["2048", "63"], ["2048", "513"]):
                    run(env, app, "ai-preview", *budget_args[:-2], *bad_budget, ok=False)
                run(env, app, "ai-preview", *args[:-1], "16", "1024", "512", ok=False)
                run(env, app, "ai-run", budget["approval_sha256"], *budget_args[:-1], "129", ok=False)
                run(env, app, "ai-run", budget["approval_sha256"], *budget_args[:-2], "3072", "128", ok=False)
                run(env, app, "ai-run", "0" * 64, *args, ok=False)
                question.write_text("Changed question.\n")
                run(env, app, "ai-run", approval, *args, ok=False)
                question.write_text("Explain a retained observation.\n")
                assert calls == []
                assert [entry["name"] for entry in json.loads(run(env, app, "ai-models", port))["models"]] == [MODEL]
                output = json.loads(run(env, app, "ai-run", approval, *args))
                assert output["diagnostics"]["eval_count"] == 17 and output["model_digest"] == "a" * 64
                assert [item["ref"] for item in output["evidence"]] == output["answer"]["claims"][0]["refs"]
                assert calls[-1] == ("/api/chat", encoded)
                approved_budget = budget["approval_sha256"]
                assert json.loads(run(env, app, "ai-run", approved_budget, *budget_args))["diagnostics"]["eval_count"] == 17
                assert calls[-1] == ("/api/chat", budget["payload_json"])
                for exhausted in ("output-length", "output-over-budget"):
                    mode[0] = exhausted
                    run(env, app, "ai-run", approved_budget, *budget_args, ok=False)

                for fault in ("bad-ref", "tool", "redirect"):
                    mode[0] = fault
                    run(env, app, "ai-run", approval, *args, ok=False)
                mode[0] = "remote"
                before = len(calls)
                run(env, app, "ai-run", approval, *args, ok=False)
                assert [path for path, _ in calls[before:]] == ["/api/tags", "/api/show"]
                mode[0] = "timeout"
                run(env, app, "ai-run", approval, *args, ok=False)
                assert closed.wait(2)
                # Exclude runtime startup and model discovery from the request deadline.
                elapsed, = connection_seconds
                assert 1.75 <= elapsed < 4, elapsed

                started.clear()
                closed.clear()
                mode[0] = "cancel"
                proc = subprocess.Popen([app, "ai-run", approval, *args], cwd=ROOT, env=env,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        start_new_session=True)
                try:
                    wait_until(lambda: started.is_set() or proc.poll() is not None)
                    assert started.is_set(), "Provider request must start before testing cancellation"
                    os.killpg(proc.pid, signal.SIGINT)
                    assert proc.wait(timeout=5) != 0
                    assert closed.wait(3)
                finally:
                    if proc.poll() is None:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait(timeout=5)
                with sqlite3.connect(root / "state/overwatch.sqlite") as db:
                    audited = db.execute("SELECT DISTINCT subject FROM audit WHERE action='local-ai-approved'").fetchall()
                    assert {row[0] for row in audited} == {approval, approved_budget}
                    assert db.execute("SELECT SUM(enabled) FROM modules").fetchone()[0] == 0
            finally:
                provider.shutdown()
                thread.join(timeout=4)
        check_external_review(env, app, root / "state")
        check_external_execution(env, app, root)
    print("Overwatch opt-in local AI checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher", nargs="?", type=Path, default=APP)
    main(parser.parse_args().launcher.resolve(strict=True))
