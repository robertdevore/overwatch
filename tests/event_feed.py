"""Exercise authenticated event framing, cursor resumption and bounded delivery."""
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


def main():
    with tempfile.TemporaryDirectory(prefix="overwatch-events-") as directory:
        state = Path(directory) / "state"
        env = dict(os.environ, OVERWATCH_STATE=str(state))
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
            finally:
                server.terminate()
                server.wait(timeout=10)
    print("Overwatch authenticated event feed checks passed")


if __name__ == "__main__":
    main()
