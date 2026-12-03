"""Exercise real DNS probes only against controlled loopback resolvers."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import socketserver
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading

from check import APP, ROOT, expect, run
from recovery import wait_until


def name_wire(name):
    return b"".join(bytes([len(label)]) + label.encode() for label in name.rstrip(".").split(".")) + b"\0"


def response_for(data, mode):
    end = data.index(b"\0", 12) + 1
    question = data[12:end + 4]
    responses = {
        "resolved": (0, b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton("192.0.2.27"), 1),
        "ipv6": (0, b"\xc0\x0c" + struct.pack("!HHIH", 28, 1, 30, 16)
                 + socket.inet_pton(socket.AF_INET6, "2001:db8::27"), 1),
        "missing": (3, b"", 0),
        "empty": (0, b"", 0),
        "refused": (5, b"", 0),
        "truncated": (0x0200, b"", 0),
        "other-question": (0, b"", 0),
    }
    alias = name_wire("alias.example.")
    cname = b"\xc0\x0c" + struct.pack("!HHIH", 5, 1, 30, len(alias)) + alias
    other = alias + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton("192.0.2.27")
    responses["unrelated"] = (0, other, 1)
    responses["alias"] = (0, other + cname, 2)
    responses["missing-alias"] = (3, cname, 1)
    if mode == "other-question":
        question = name_wire("other.example.") + question[-4:]
    code, answer, count = responses[mode]
    return data[:2] + struct.pack("!HHHHH", 0x8180 | code, 1, count, 0, 0) + question + answer


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        data, conn = self.request
        end = data.index(b"\0", 12) + 1
        self.server.requests.append(data[12:end + 4])
        self.server.received.set()
        mode = self.server.mode
        if mode == "silence":
            return
        if mode == "held":
            self.server.release.wait(1)
            mode = "resolved"
        conn.sendto(response_for(data, mode), self.client_address)


class TCPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        length, = struct.unpack("!H", self.rfile.read(2))
        data = self.rfile.read(length)
        self.server.requests.append(data)
        response = response_for(data, "alias")
        self.wfile.write(struct.pack("!H", len(response)) + response)


class Resolver(socketserver.UDPServer):
    def serve(self):
        self.mode = "resolved"
        self.requests = []
        self.received = threading.Event()
        self.release = threading.Event()
        thread = threading.Thread(target=self.serve_forever, daemon=True)
        thread.start()
        return thread


class IPv6Resolver(Resolver):
    address_family = socket.AF_INET6


@contextmanager
def running_resolver(server):
    with server:
        thread = server.serve()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=2)


def verify_windows_dns(adapter):
    name = "ready.example."

    def resolve(resolver, record_type, mode, state):
        host, port = resolver.server_address[:2]
        resolver.mode = mode
        previous = len(resolver.requests)
        result = subprocess.run([adapter, "dns-health", host, str(port), name, record_type],
                                env={}, timeout=5, capture_output=True, text=True)
        assert len(resolver.requests) == previous + 1, (mode, result)
        assert resolver.requests[-1] == name_wire(name) + struct.pack("!HH", 1 if record_type == "A" else 28, 1)
        if state is None:
            assert result.returncode != 0 and not result.stdout, (mode, result)
            return
        assert result.returncode == 0, (mode, result)
        sample = json.loads(result.stdout)
        assert sample["state"] == state, (mode, sample)
        if state == 0:
            assert sample["latency"] is None
        else:
            assert 0 <= sample["latency"] <= 2500

    with running_resolver(Resolver(("127.0.0.1", 0), Handler)) as ipv4, \
            running_resolver(IPv6Resolver(("::1", 0), Handler)) as ipv6:
        for mode, state in (("resolved", 1), ("alias", 1), ("unrelated", 3), ("missing", 2), ("missing-alias", 2), ("empty", 3),
                            ("refused", 4), ("silence", 0), ("other-question", None)):
            resolve(ipv4, "A", mode, state)
        resolve(ipv6, "AAAA", "ipv6", 1)
        with socketserver.TCPServer(ipv4.server_address, TCPHandler) as tcp:
            tcp.requests = []
            thread = threading.Thread(target=tcp.serve_forever, daemon=True)
            thread.start()
            try:
                resolve(ipv4, "A", "truncated", 1)
                assert len(tcp.requests) == 1 and tcp.requests[0][12:] == ipv4.requests[-1]
            finally:
                tcp.shutdown()
                thread.join(timeout=2)
    print("Windows direct DNS checked answer, alias, empty, error, timeout, question match and TCP fallback")


def main():
    launcher = Path(sys.argv[1]).resolve(strict=True) if len(sys.argv) == 2 else APP
    with tempfile.TemporaryDirectory(prefix="overwatch-dns-health-") as folder, \
            Resolver(("127.0.0.1", 0), Handler) as resolver, IPv6Resolver(("::1", 0), Handler) as ipv6:
        threads = (resolver.serve(), ipv6.serve())
        try:
            qualify(Path(folder), resolver, ipv6, launcher)
        finally:
            for server, thread in zip((resolver, ipv6), threads):
                server.shutdown()
                thread.join(timeout=2)
    print("Overwatch authorized DNS health checks passed")


def qualify(state, resolver, ipv6, launcher):
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port))
    run(env, launcher, "auth-init")
    run(env, launcher, "module", "network", "enable", "60")
    key = (state / "dashboard-key").read_text().strip()
    base, path = f"http://127.0.0.1:{port}", "/api/v1/dns-health"
    database = state / "overwatch.sqlite"
    probe = {"address": "127.0.0.1", "port": resolver.server_address[1], "name": "ready.example.",
             "record_type": "A", "authorized": True}

    def put(data, code=200):
        return expect(base, path, code, key, json.dumps(data).encode())

    def due():
        with sqlite3.connect(database) as db:
            db.execute("UPDATE modules SET last_attempt=NULL WHERE id='network'")

    def observed(series):
        with sqlite3.connect(database) as db:
            return db.execute("SELECT metric,value FROM observations WHERE subject=? ORDER BY seq", (series,)).fetchall()

    def interface_samples():
        with sqlite3.connect(database) as db:
            return db.execute("SELECT count(*) FROM observations WHERE metric='interfaces_up'").fetchone()[0]

    def successful_result():
        probe = expect(base, path, 200, key)["probe"]
        return probe["last_resolved_at"], probe["last_resolved_digest"]

    def check_sample(mode, state, server=resolver, name=probe["name"], rr=1):
        server.mode = mode
        before = len(server.requests)
        settings = expect(base, path, 200, key)["probe"]
        series = settings["series"]
        old = observed(series)
        due()
        wait_until(lambda: len(observed(series)) > len(old))
        result = observed(series)[len(old):]
        assert len(server.requests) == before + 1
        assert server.requests[-1] == name_wire(name) + struct.pack("!HH", rr, 1)
        assert result[0] == ("dns_resolution", state), result
        assert len(result) == (1 if mode == "silence" else 2), result
        if len(result) == 2:
            assert result[1][0] == "dns_latency" and 0 <= result[1][1] <= 2500
        current = expect(base, path, 200, key)["probe"]
        assert current["last_state"] == state and current["last_sample"]
        return series

    with subprocess.Popen([launcher, "start"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as supervisor:
        try:
            wait_until(lambda: expect(base, path, 200, key))
            wait_until(lambda: expect(base, "/api/v1/observations?source=local&module=network", 200, key))
            assert not resolver.requests and not ipv6.requests
            assert expect(base, path, 200, key)["probe"] is None
            expect(base, path, 401)
            expect(base, path, 401, data=json.dumps(probe).encode())
            for query in ("?source=synthetic", "?source=router", "?since=1", "?until=1"):
                expect(base, path + query, 400, key)
                expect(base, path + query, 400, key, json.dumps(probe).encode())
            for invalid in ({"authorized": False}, {"authorized": 1}, {"name": "relative.example"},
                            {"name": "-q.example."}, {"port": 0}, {"address": "dns.example"},
                            {"address": "224.0.0.1"}, {"address": "::ffff:e000:1"}, {"record_type": "ANY"}):
                put({**probe, **invalid}, 400)
            put(probe)
            first = check_sample("resolved", 1)
            put(probe)
            assert expect(base, path, 200, key)["probe"]["series"] == first
            for mode, state in (("alias", 1), ("unrelated", 3), ("missing", 2), ("empty", 3),
                                ("refused", 4)):
                assert check_sample(mode, state) == first
            resolved_at, resolved_digest = successful_result()
            assert resolved_at and resolved_digest
            for _ in range(3):
                interfaces_before = interface_samples()
                assert check_sample("silence", 0) == first
                assert interface_samples() > interfaces_before
                assert successful_result() == (resolved_at, resolved_digest)
                assert supervisor.poll() is None
            evidence = expect(base, f"/api/v1/evidence?digest={resolved_digest}&source=local", 200, key)
            assert evidence["verified"] and evidence["record"]["subject"] == first
            assert evidence["record"]["value"] == 1 and evidence["record"]["ts"] == resolved_at
            assert check_sample("resolved", 1) == first
            recovered_at, recovered_digest = successful_result()
            assert recovered_at > resolved_at and recovered_digest != resolved_digest
            # Replacing the target gives its history a separate anonymous series.
            run(env, launcher, "dns-health", "authorize", "::1", str(ipv6.server_address[1]), "v6.example.", "AAAA")
            assert successful_result() == (None, None)
            second = check_sample("ipv6", 1, ipv6, "v6.example.", 28)
            assert second != first
            filtered = "/api/v1/module-observations"
            expect(base, filtered, 200, key, b'{"id":"network","metrics":["interfaces_up"]}')
            with sqlite3.connect(database) as db:
                old_interfaces = db.execute("SELECT count(*) FROM observations WHERE metric='interfaces_up'").fetchone()[0]
            due()

            def interface_polled():
                with sqlite3.connect(database) as db:
                    return db.execute("SELECT count(*) FROM observations WHERE metric='interfaces_up'").fetchone()[0] > old_interfaces

            wait_until(interface_polled)
            assert len(ipv6.requests) == 1
            expect(base, filtered, 200, key, b'{"id":"network","metrics":null}')
            with sqlite3.connect(database) as db:
                db.executescript("""
                    CREATE TABLE finished_polls (attempt INTEGER);
                    CREATE TRIGGER test_dns_cycle AFTER UPDATE OF health ON modules WHEN new.id='network'
                    BEGIN INSERT INTO finished_polls VALUES (new.last_attempt); END;
                """)
            ipv6.mode = "held"
            before = observed(second)
            ipv6.received.clear()
            due()
            assert ipv6.received.wait(10)
            put({"enabled": False})
            ipv6.release.set()

            def finished_polls():
                with sqlite3.connect(database) as db:
                    return db.execute("SELECT count(*) FROM finished_polls").fetchone()[0]

            wait_until(finished_polls)
            assert observed(second) == before, "revocation discards the in-flight reply"
            due()
            wait_until(lambda: finished_polls() == 2)
            assert expect(base, path, 200, key)["probe"] is None
            with sqlite3.connect(database) as db:
                evidence = json.dumps(db.execute("SELECT payload FROM observations WHERE metric LIKE 'dns_%'").fetchall())
                audit = json.dumps(db.execute("SELECT action,subject FROM audit").fetchall())
            assert all(raw not in evidence + audit for raw in ("127.0.0.1", "::1", "ready.example", "v6.example", "192.0.2.27"))
            assert "dns-health-enabled" in audit and "dns-health-disabled" in audit
            timeline = expect(base, "/api/v1/timeline?source=local&module=network", 200, key)
            assert {"dns-health-enabled", "dns-health-updated", "dns-health-disabled"} <= {row["detail"] for row in timeline}
            assert json.loads(run(env, launcher, "verify"))["verified"] >= len(observed(first)) + len(before)
            assert observed(second) == before
            assert len(ipv6.requests) == 2
        finally:
            supervisor.terminate()
            supervisor.wait(timeout=17)


if __name__ == "__main__":
    main()
