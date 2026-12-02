"""Exercise authenticated event framing, cursor resumption and bounded delivery."""
from contextlib import ExitStack, closing
import http.client
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from check import APP, ROOT, expect, run


def event_page(base, key, cursor=None, source="local"):
    headers = {}
    if cursor is not None:
        headers["Last-Event-ID"] = cursor
    body = expect(base, f"/api/v1/events?source={source}", 200, key, headers=headers)
    frames = []
    for block in body.decode().strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        data = json.loads(fields["data"])
        assert data["schema"] == "overwatch.events/v1" and data["source"] == source
        assert fields["id"].endswith(f":{source}:{data['sequence']}")
        frames.append((fields["event"], fields["id"], data))
    return frames


def read_stream_page(response):
    fields, frames = {}, []
    while True:
        line = response.readline().decode()
        assert line, "event stream ended without a complete page"
        if line == "\n":
            frames.append((fields["event"], fields["id"], json.loads(fields["data"])))
            if fields["event"] in ("checkpoint", "reset"):
                return frames
            fields = {}
        else:
            name, value = line.rstrip("\n").split(": ", 1)
            fields[name] = value


def read_changed_stream_page(response, checkpoint, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        page = read_stream_page(response)
        if page != checkpoint:
            return page
    raise AssertionError("Persistent stream did not advance from its checkpoint")


def check_persistent_feed(base, env, key, path):
    expect(base, path, 401)
    expect(base, path, 401, key, headers={"Origin": "https://example.invalid"})
    expect(base, path, 400, key, headers={"Last-Event-ID": "invalid"})
    with closing(http.client.HTTPConnection("127.0.0.1", int(env["OVERWATCH_PORT"]), timeout=7)) as client:
        client.request("GET", path + "?source=local", headers={"X-Overwatch-Key": key})
        with client.getresponse() as stream:
            assert stream.status == 200 and stream.chunked
            initial = read_stream_page(stream)
            assert len(initial) == 1 and initial[0][0] == "checkpoint"
            with ExitStack() as connections:
                # Eight streams fit at a configured limit of nine. The default allows eleven.
                for _ in range(7):
                    request = urllib.request.Request(base + path + "?source=synthetic", headers={"X-Overwatch-Key": key})
                    extra = connections.enter_context(urllib.request.urlopen(request, timeout=7))
                    assert extra.chunked and read_stream_page(extra)[-1][0] == "checkpoint"
                limit = expect(base, path + "?source=synthetic", 429, key)
                assert limit["error"] == "Streaming response capacity exhausted"
                expect(base, "/api/v1/modules", 200, key)
            heartbeat = read_stream_page(stream)
            assert heartbeat == initial, "idle stream did not retain its resume checkpoint"
            run(env, APP, "register", "stream-fixture", "Private stream fixture", "computer", "feed-lab")
            page = read_changed_stream_page(stream, heartbeat)
            assert len(page) == 2 and page[0][2]["kind"] == "operational"
            assert "Private stream fixture" not in json.dumps(page)
            last = page[-1][1]
    run(env, APP, "register", "stream-resume-fixture", "Private resume fixture", "computer", "feed-lab")
    for _ in range(8):
        with closing(http.client.HTTPConnection("127.0.0.1", int(env["OVERWATCH_PORT"]), timeout=7)) as client:
            client.request("GET", path + "?source=local", headers={"X-Overwatch-Key": key, "Last-Event-ID": last})
            with client.getresponse() as stream:
                if stream.status != 429:
                    assert stream.status == 200 and stream.chunked
                    resumed = read_stream_page(stream)
                    assert len(resumed) == 2 and resumed[0][2]["kind"] == "operational"
                    assert resumed[0][2]["sequence"] > page[-1][2]["sequence"]
                    print("Overwatch live event stream reserved request capacity and resumed by cursor")
                    return
        # The runtime releases the previous stream's slot when it detects the disconnect.
        time.sleep(1)
    raise AssertionError("Disconnected stream did not release its capacity")


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-events-") as directory:
        state = Path(directory) / "state"
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_DASHBOARD_MAX_IN_FLIGHT="+0009")
        run(env, APP, "auth-init")
        key = (state / "dashboard-key").read_text().strip()
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            env["OVERWATCH_PORT"] = str(port.getsockname()[1])
        base = "http://127.0.0.1:" + env["OVERWATCH_PORT"]
        with subprocess.Popen([APP, "dashboard"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
            try:
                for _ in range(80):
                    try:
                        expect(base, "/api/v1/capabilities", 401)
                        break
                    except urllib.error.URLError:
                        time.sleep(0.05)
                else:
                    raise AssertionError("feed server did not start")
                capabilities = expect(base, "/api/v1/capabilities", 200, key)
                assert capabilities["events"]["max_page"] == 64
                expect(base, "/api/v1/events", 401)
                expect(base, "/api/v1/events", 401, key, headers={"Origin": "https://example.invalid"})
                expect(base, "/api/v1/events", 400, key, headers={"Last-Event-ID": "invalid"})
                expect(base, "/api/v1/events?source=any", 400, key)
                local = event_page(base, key)[0]
                synthetic = event_page(base, key, source="synthetic")[0]
                assert local[0] == synthetic[0] == "checkpoint"
                webhook = "/api/v1/alert-webhook"
                expect(base, webhook, 200, key, b'{"enabled":false}')
                assert expect(base, webhook, 200, key) == {"enabled": False}
                run(env, APP, "demo")
                run(env, APP, "register", "feed-fixture", "Omit this asset label", "computer", "feed-lab")
                first = event_page(base, key, local[1])
                assert len(first) == 2 and first[0][2]["kind"] == "operational"
                assert "Omit this asset label" not in json.dumps(first)
                assert event_page(base, key, first[-1][1])[0][0] == "checkpoint"
                demo = event_page(base, key, synthetic[1], "synthetic")
                assert {frame[2]["kind"] for frame in demo[:-1]} == {"observation", "finding", "alert"}
                assert len(demo) > 36
                assert event_page(base, key, synthetic[1])[0][0] == "reset"
                assert event_page(base, key, f"{'0'*32}:local:0")[0][0] == "reset"

                # The open transaction must remain invisible to a concurrent poll.
                cursor = first[-1][1]
                with sqlite3.connect(state / "overwatch.sqlite") as db:
                    db.execute("INSERT INTO event_log(source,kind,module,recorded_at) VALUES ('local','test','wifi',CAST(strftime('%s','now') AS INTEGER))")
                    assert event_page(base, key, cursor)[0][0] == "checkpoint"
                    db.rollback()

                with sqlite3.connect(state / "overwatch.sqlite") as db:
                    db.executemany("INSERT INTO event_log(source,kind,module,recorded_at) VALUES ('local','test','wifi',CAST(strftime('%s','now') AS INTEGER))", [()] * 140)
                page_one = event_page(base, key, cursor)
                page_two = event_page(base, key, page_one[-1][1])
                page_three = event_page(base, key, page_two[-1][1])
                assert len(page_one) == len(page_two) == 65
                assert page_one[-1][2]["more"] and page_two[-1][2]["more"] and not page_three[-1][2]["more"]
                sequences = [frame[2]["sequence"] for page in [page_one,page_two,page_three] for frame in page[:-1]]
                assert len(sequences) == len(set(sequences)) == 140 and sequences == sorted(sequences)

                with sqlite3.connect(state / "overwatch.sqlite") as db:
                    db.executemany("INSERT INTO event_log(source,kind,module,recorded_at) VALUES ('sensor','test','wifi',CAST(strftime('%s','now') AS INTEGER))", [()] * 4300)
                    assert db.execute("SELECT count(*) FROM event_log").fetchone()[0] <= 4223
                assert event_page(base, key, cursor)[0][0] == "reset"

                throttled = False
                for _ in range(90):
                    req = urllib.request.Request(base + "/api/v1/events?source=router",
                                                 headers={"X-Overwatch-Key": key})
                    try:
                        with urllib.request.urlopen(req, timeout=5) as response:
                            assert response.headers.get_content_type() == "text/event-stream"
                    except urllib.error.HTTPError as error:
                        with error:
                            assert error.code == 429 and 1 <= int(error.headers["Retry-After"]) <= 5
                        throttled = True
                        break
                assert throttled
                expect(base, "/api/v1/modules", 200, key)
                stream_path = capabilities["events"].get("stream_path")
                if os.environ.get("OVERWATCH_REQUIRE_LIVE_EVENTS") == "1":
                    assert stream_path == "/api/v1/events/stream", "runtime did not advertise live delivery"
                if stream_path:
                    check_persistent_feed(base, env, key, stream_path)
                else:
                    expect(base, "/api/v1/events/stream", 503, key)
            finally:
                server.terminate()
                server.wait(timeout=10)
    print("Overwatch authenticated event feed checks passed")


if __name__ == "__main__":
    main()
