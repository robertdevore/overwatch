"""Verify GTK startup proof outcomes without a graphical session."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import hmac
import importlib.util
import json
from pathlib import Path
from threading import Thread
from time import monotonic
from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("overwatch_gtk", ROOT / "desktop/linux.py")
desktop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(desktop)
KEY = "a" * 64


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        challenge = parse_qs(urlparse(self.path).query)["challenge"][0]
        expected = hmac.digest(KEY.encode(), f"overwatch-desktop/v1/{challenge}".encode(), "sha256").hex()
        status, body = self.server.reply
        if body is None:
            body = json.dumps({"proof": expected}).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def main():
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            for reply, status in (
                ((200, None), "verified"),
                ((200, b'{"proof":"fixture"}'), "proof mismatch"),
                ((200, b"malformed"), "invalid proof response"),
                ((503, b"unavailable"), "HTTP 503"),
            ):
                server.reply = reply
                assert desktop.service_proof_status(server.server_port, KEY) == status
        finally:
            server.shutdown()
            thread.join()

    for exception, status in ((ConnectionRefusedError, "connection refused"), (TimeoutError, "HTTP probe timed out")):
        with patch.object(desktop.HTTPConnection, "request", side_effect=exception):
            assert desktop.service_proof_status(1, KEY) == status

    backend = Mock()
    backend.poll.side_effect = [None, 4]
    observed = []
    with patch.object(desktop, "service_proof_status", return_value="verified"):
        assert not desktop.wait_for_verified_service(1, KEY, monotonic() + 2, backend, observed.append)
    assert observed == ["verified"]
    print("Linux GTK startup proof outcomes passed")


if __name__ == "__main__":
    main()
