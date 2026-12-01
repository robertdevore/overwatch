"""Exercise passive inventory and health probes on an isolated Ethernet pair."""
from contextlib import ExitStack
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

from check import ROOT, expect, run
from dns_health import name_wire
from recovery import wait_until

PORT = 15353
PEERS = ("192.0.2.2", "2001:db8:12::2")
QUERY = "across-link.example."
ANSWERS = ("198.51.100.8", "2001:db8:34::8")


def response(data, address, tcp):
    if address == PEERS[0]:
        family, record_type, answer = socket.AF_INET, 1, ANSWERS[0]
    else:
        family, record_type, answer = socket.AF_INET6, 28, ANSWERS[1]
    question = name_wire(QUERY) + struct.pack("!HH", record_type, 1)
    assert data[12:] == question
    print(f"{'tcp' if tcp else 'udp'} {address}", flush=True)
    if not tcp:
        return data[:2] + struct.pack("!HHHHH", 0x8380, 1, 0, 0, 0) + question
    value = socket.inet_pton(family, answer)
    record = b"\xc0\x0c" + struct.pack("!HHIH", record_type, 1, 30, len(value)) + value
    return data[:2] + struct.pack("!HHHHH", 0x8180, 1, 1, 0, 0) + question + record


class TruncatedUDP(socketserver.BaseRequestHandler):
    def handle(self):
        data, listener = self.request
        listener.sendto(response(data, self.server.server_address[0], tcp=False), self.client_address)


class AnswerTCP(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        size, = struct.unpack("!H", self.rfile.read(2))
        result = response(self.rfile.read(size), self.server.server_address[0], tcp=True)
        self.wfile.write(struct.pack("!H", len(result)) + result)


class UDP6(socketserver.UDPServer):
    address_family = socket.AF_INET6


class TCP6(socketserver.TCPServer):
    address_family = socket.AF_INET6


def peer():
    with ExitStack() as stack:
        servers = [
            stack.enter_context(server((address, PORT), handler))
            for address, udp, tcp in zip(PEERS, (socketserver.UDPServer, UDP6), (socketserver.TCPServer, TCP6))
            for server, handler in ((udp, TruncatedUDP), (tcp, AnswerTCP))
        ]
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        print("ready", flush=True)
        threading.Event().wait()


def client(launcher):
    with tempfile.TemporaryDirectory(prefix="overwatch-link-health-") as folder:
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        state = Path(folder)
        database = state / "overwatch.sqlite"
        env = dict(os.environ, OVERWATCH_STATE=folder, OVERWATCH_PORT=str(port))
        run(env, launcher, "auth-init")
        run(env, launcher, "schedule", "isolated-neighbors", "inventory-scan", "192.168.231.19/24", "5")
        scan_run = json.loads(run(env, launcher, "jobs-tick"))
        assert scan_run["name"] == "isolated-neighbors" and scan_run["status"] == "completed"
        scan = json.loads(run(env, launcher, "job-result", str(scan_run["id"])))
        assert scan["scope"] == "192.168.231.0/24"
        assert scan["neighbors"] == [{"address": "192.168.231.2", "interface": "ow-health0",
                                     "evidence": "cached IPv4 neighbor entry"}]
        run(env, launcher, "module", "network", "enable", "60")
        key = (state / "dashboard-key").read_text().strip()
        base = f"http://127.0.0.1:{port}"

        def setting(path):
            return expect(base, f"/api/v1/{path}-health", 200, key)

        def verified_rows(icmp_id, dns_id):
            with sqlite3.connect(database) as db:
                rows = db.execute("SELECT subject,metric,value,payload FROM observations WHERE subject IN (?,?)",
                                  (icmp_id, dns_id)).fetchall()
            if len(rows) == 4:
                return rows
            assert len(rows) < 4, rows
            return None

        with subprocess.Popen([launcher, "start"], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as supervisor:
            try:
                wait_until(lambda: expect(base, "/api/v1/observations?source=local&module=network", 200, key))
                for address, record_type in zip(PEERS, ("A", "AAAA")):
                    run(env, launcher, "dns-health", "authorize", address, str(PORT), QUERY, record_type)
                    run(env, launcher, "icmp-health", "authorize", address, "3")
                    dns_id = setting("dns")["probe"]["series"]
                    icmp_id = setting("icmp")["probe"]["series"]
                    with sqlite3.connect(database) as db:
                        db.execute("UPDATE modules SET last_attempt=NULL WHERE id='network'")
                    rows = wait_until(lambda: verified_rows(icmp_id, dns_id))
                    values = {metric: value for _, metric, value, _ in rows}
                    assert set(values) == {"dns_resolution", "dns_latency", "icmp_loss", "icmp_latency"}
                    assert values["dns_resolution"] == 1 and values["icmp_loss"] == 0, rows
                    assert 0 <= values["dns_latency"] <= 2500 and 0 <= values["icmp_latency"] <= 3500, rows
                    assert not any(value in json.dumps(rows) for value in (*PEERS, QUERY, *ANSWERS))
                assert json.loads(run(env, launcher, "verify"))["verified"] >= 8
            finally:
                supervisor.terminate()
                supervisor.wait(timeout=17)
    print("Overwatch isolated Ethernet DNS TCP fallback and ICMP checks passed")


if __name__ == "__main__":
    assert os.geteuid() != 0
    if sys.argv[1:] == ["peer"]:
        peer()
    else:
        assert len(sys.argv) == 3 and sys.argv[1] == "client"
        client(Path(sys.argv[2]).resolve(strict=True))
