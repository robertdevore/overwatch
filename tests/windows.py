"""Qualify the native Windows runtime, private state, and loopback dashboard."""
from contextlib import closing
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from recovery import wait_until
from dns_health import Handler, Resolver, running_resolver, verify_windows_dns


def verify(launcher):
    with tempfile.TemporaryDirectory(prefix="Overwatch windows check ") as folder, \
            running_resolver(Resolver(("127.0.0.1", 0), Handler)) as dns:
        root = Path(folder)
        state = root / "private state"
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        env = dict(os.environ, OVERWATCH_STATE=str(state), OVERWATCH_PORT=str(port))
        command = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(launcher)]

        def cli(*args, success=True, settings=env):
            result = subprocess.run([*command, *args], cwd=root, env=settings, text=True, capture_output=True, timeout=25)
            assert (result.returncode == 0) == success, (args, result.stdout, result.stderr)
            return result.stdout.strip(), result.stderr

        assert 'Windows headless preview' in cli("help")[0]
        assert cli("version")[0] == "0.1.0"
        capability = json.loads(cli("capabilities")[0])
        assert capability["platform"] == "windows" and capability["architecture"] == "x86_64"
        assert capability["native_adapter"] == "ready", capability
        assert {"label": "Local interface and address inspection", "status": "experimental",
                "requirement": "Windows IP Helper adapter"} in capability["features"]
        assert {"label": "Local routing table", "status": "experimental",
                "requirement": "Windows IP Helper adapter"} in capability["features"]
        assert {feature["status"] for feature in capability["features"]} == {"experimental", "unsupported"}
        assert {"label": "Resource sampling", "status": "experimental",
                "requirement": "Windows workstation resource adapter"} in capability["features"]
        assert {"label": "Authorized ICMP echo checks", "status": "experimental",
                "requirement": "Windows IP Helper adapter and explicit target authorization"} in capability["features"]
        assert {"label": "Authorized DNS resolution checks", "status": "experimental",
                "requirement": "Windows workstation adapter and explicit resolver authorization"} in capability["features"]
        key_path = state / "dashboard-key"
        assert "auth-init first" in cli("start", success=False)[1]
        reported, stderr = cli("auth-init")
        assert key_path.is_file() and Path(reported).is_file(), (reported, str(key_path), stderr)
        assert Path(reported).samefile(key_path)
        key = key_path.read_text().strip()
        assert len(key) == 64 and set(key) <= set("0123456789abcdef")
        cli("auth-init", success=False)
        assert key_path.read_text().strip() == key
        resource_command = [str(launcher.parent / ".build" / "workstation.exe"), "resources"]
        verify_windows_dns(resource_command[0])
        denied = subprocess.run([resource_command[0], "icmp-health", "127.255.255.255", "3"], timeout=5,
                                capture_output=True, check=False)
        assert denied.returncode == 64 and not denied.stdout
        raw = json.loads(subprocess.check_output(
            resource_command, env=dict(env, OVERWATCH_RESOURCE_STATE=str(state)), timeout=5))
        assert raw["monotonic_ns"] > 0 and raw["collector_resident_bytes"] > 0
        assert 0 <= raw["host_memory_available_bytes"] <= raw["host_memory_bytes"]
        no_volume = json.loads(subprocess.check_output(
            resource_command, env=dict(env, OVERWATCH_RESOURCE_STATE=str(root / "missing")), timeout=5))
        assert no_volume["monotonic_ns"] >= raw["monotonic_ns"] and "volume_bytes" not in no_volume
        volume = shutil.disk_usage(state)
        assert raw["volume_bytes"] == volume.total and 0 <= raw["volume_available_bytes"] <= volume.total
        public = root / "public state"
        public.mkdir()
        assert "must be limited to its owner" in cli("init", success=False,
                                                      settings=dict(env, OVERWATCH_STATE=str(public)))[1]
        snapshot = json.loads(cli("network-configuration")[0])
        assert snapshot["status"] == "ready" and snapshot["configuration"] == "ready"
        assert {"label": "Configured gateways and system DNS", "status": "experimental",
                "requirement": "Windows IP Helper adapter"} in capability["features"]
        resolvers = json.loads(cli("dns-configuration")[0])
        assert resolvers["status"] == "ready" and 0 < len(resolvers["resolvers"]) <= 32
        assert snapshot["interfaces"] and not snapshot["truncated"]
        routes = json.loads(cli("network-routes")[0])
        assert routes["status"] == "ready" and 0 < len(routes["routes"]) <= 128
        assert not (state / "overwatch.sqlite").exists()

        def route_key(prefix, next_hop, interface):
            address, length = prefix.split("/", 1)
            network = ipaddress.ip_network(f'{address.split("%", 1)[0]}/{length}', strict=False)
            gateway = ipaddress.ip_address(next_hop.split("%", 1)[0]) if next_hop else None
            return network, gateway if gateway is not None and not gateway.is_unspecified else None, interface

        route_query = (
            "Get-NetRoute -PolicyStore ActiveStore | Select-Object DestinationPrefix,NextHop,InterfaceIndex,RouteMetric | "
            "ConvertTo-Json -AsArray -Compress"
        )
        os_routes = json.loads(subprocess.check_output(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", route_query], text=True, timeout=15))
        expected_routes = {route_key(row["DestinationPrefix"], row["NextHop"], f'if-{row["InterfaceIndex"]}')
                           for row in os_routes}
        read_routes = {route_key(f'{row["destination"]}/{row["prefix_length"]}', row["gateway"], row["interface"])
                       for row in routes["routes"]}
        matched_routes = read_routes & expected_routes
        assert {network.version for network, _, _ in matched_routes} == {4, 6}
        assert any(network.prefixlen == 0 and gateway for network, gateway, _ in matched_routes)
        assert any(network.prefixlen > 0 and gateway is None for network, gateway, _ in matched_routes)
        assert all(row["state"] in ("active", "inactive") for row in routes["routes"])
        print("Windows route rows independently matched for IPv4, IPv6, default gateway and on-link entries")
        metric_query = (
            "Get-NetIPInterface -PolicyStore ActiveStore | Select-Object InterfaceIndex,InterfaceMetric,"
            "@{Name='Family';Expression={[int]$_.AddressFamily}} | ConvertTo-Json -AsArray -Compress"
        )
        os_metrics = json.loads(subprocess.check_output(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", metric_query], text=True, timeout=15))
        metrics = {(f'if-{row["InterfaceIndex"]}', {2: 4, 23: 6}[row["Family"]]): row["InterfaceMetric"]
                   for row in os_metrics if row["Family"] in (2, 23)}
        running = {row["name"] for row in snapshot["interfaces"] if row["link"] == "running"}
        defaults = {}
        for row in os_routes:
            identity = route_key(row["DestinationPrefix"], row["NextHop"], f'if-{row["InterfaceIndex"]}')
            network, _, interface = identity
            metric = metrics.get((interface, network.version))
            if network.prefixlen == 0 and interface in running and metric is not None:
                defaults[identity] = row["RouteMetric"] + metric
        assert snapshot["gateways"]
        for gateway in snapshot["gateways"]:
            address = ipaddress.ip_address(gateway["address"])
            unspecified = "0.0.0.0/0" if address.version == 4 else "::/0"
            identity = route_key(unspecified, str(address), gateway["interface"])
            assert identity in matched_routes and identity in defaults
            assert defaults[identity] == min(score for route, score in defaults.items() if route[0].version == address.version)
        dns_query = (
            "Get-DnsClientServerAddress | Select-Object InterfaceIndex,ServerAddresses | "
            "ConvertTo-Json -AsArray -Compress"
        )
        os_dns = json.loads(subprocess.check_output(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", dns_query], text=True, timeout=15))

        def ip(value):
            return ipaddress.ip_address(value.split("%", 1)[0])

        expected_dns = {(f'if-{row["InterfaceIndex"]}', ip(server))
                        for row in os_dns for server in (row["ServerAddresses"] or [])}
        inspected_dns = {(row["interface"], ip(server)) for row in resolvers["resolvers"] for server in row["servers"]}
        assert inspected_dns & expected_dns
        assert all(row["scope"] == "interface" and row["interface"].startswith("if-") for row in resolvers["resolvers"])
        assert snapshot["dns_servers"] and {ip(server) for server in snapshot["dns_servers"]} <= {
            server for _, server in inspected_dns}
        print("Windows default gateways and interface DNS independently matched")
        native_interfaces = {row["name"] for row in snapshot["interfaces"]}
        interface_query = (
            "Get-NetIPAddress | Select-Object InterfaceIndex,IPAddress,PrefixLength | ConvertTo-Json -AsArray -Compress"
        )
        os_addresses = json.loads(subprocess.check_output(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", interface_query], text=True, timeout=15))
        expected = {(f'if-{row["InterfaceIndex"]}', ipaddress.ip_address(row["IPAddress"].split("%")[0]),
                     row["PrefixLength"]) for row in os_addresses}
        observed = {(row["name"], ipaddress.ip_address(address["address"]), address["prefix_length"])
                    for row in snapshot["interfaces"] for address in row["addresses"]}
        seen = observed & expected
        assert any(address.version == 4 and not address.is_loopback for _, address, _ in seen)
        assert all(address.version in (4, 6) and not address.is_loopback for _, address, _ in observed)
        for family in {address.version for name, address, _ in expected if name in native_interfaces}:
            assert any(address.version == family for _, address, _ in seen)
        assert json.loads(cli("init")[0]) == {"status": "ready", "schema": 41}
        cli("schedule", "fixture-notification", "notification-digest", "local", "5", success=False)
        stdout, stderr = cli("schedule", "fixture-arp", "inventory-scan", "192.168.222.99/32", "5", success=False)
        assert not stdout and "supported workflow types" in stderr
        discovery = json.loads(cli("module-interfaces", "network")[0])
        assert discovery["status"] == "ready" and set(discovery["interfaces"]) == native_interfaces
        print("Windows IP Helper address families independently matched:", ",".join(map(str, sorted({
            address.version for _, address, _ in seen
        }))))
        cli("demo")
        evidence = json.loads(cli("verify")[0])
        assert evidence["verified"] > 0
        with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
            assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
            assert db.execute("SELECT count(*) FROM observations WHERE source='local'").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM observations WHERE source='synthetic'").fetchone()[0] > 0

        def request(path, status, authorized=False, body=None):
            headers = {"X-Overwatch-Key": key} if authorized else {}
            if body is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(f"http://127.0.0.1:{port}/" + path, headers=headers, data=body)
            try:
                response = urllib.request.urlopen(req, timeout=3)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                assert response.status == status, (path, response.status)
                if path.startswith("api/"):
                    assert response.headers["Cache-Control"] == "no-store"
                payload = response.read()
                return json.loads(payload) if response.headers.get_content_type() == "application/json" else payload

        def stop_count():
            with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                return db.execute("SELECT coalesce(sum(occurrences), 0) FROM operational_log "
                                  "WHERE code='OW-COLLECTOR-STOPPED'").fetchone()[0]

        log = root / "dashboard.log"
        with log.open("w+b") as output, subprocess.Popen([*command, "dashboard"], cwd=root, env=env,
                                                          stdout=output, stderr=output) as server:
            try:
                def ready():
                    if server.poll() is not None:
                        raise AssertionError(log.read_text(errors="replace"))
                    return request("", 200)

                assert b'data-dashboard-access="read-only"' in wait_until(ready, timeout=20)
                assert request("overwatch.js", 200)
                request("api/v1/diagnostics", 401)
                diagnostics = request("api/v1/diagnostics", 200, authorized=True)
                assert diagnostics["platform"] == capability and diagnostics["resources"]["status"] == "unavailable"
                assert request("api/v1/observations?source=synthetic", 200, authorized=True)
                request("api/v1/network-configuration", 401)
                assert request("api/v1/network-configuration", 200, authorized=True) == snapshot
                request("api/v1/network-routes", 401)
                assert request("api/v1/network-routes", 200, authorized=True) == routes
                request("api/v1/network-routes?source=synthetic", 400, authorized=True)
                request("api/v1/network-routes?since=1", 400, authorized=True)
                request("api/v1/network-configuration?source=synthetic", 400, authorized=True)
                request("api/v1/dns-configuration", 401)
                assert request("api/v1/dns-configuration", 200, authorized=True) == resolvers
                request("api/v1/dns-configuration?source=synthetic", 400, authorized=True)
                request("api/v1/dns-configuration?since=1", 400, authorized=True)
                request("api/v1/dashboard-layouts", 401, body=b'{}')
                assert request("api/v1/dashboard-layouts", 405, authorized=True, body=b'{}') == {
                    "error": "The Windows preview dashboard is read-only."
                }
                assert request("api/v1/dashboard-layouts", 200, authorized=True) == {"revision": 0, "preferences": None}
                request("api/v1/icmp-health", 401)
                request("api/v1/icmp-health?source=synthetic", 400, authorized=True)
                request("api/v1/icmp-health", 405, authorized=True, body=b'{}')
                assert request("api/v1/alert-webhook", 200, authorized=True) == {"enabled": False, "supported": False}
                request("api/v1/alert-webhook", 405, authorized=True, body=b'{"enabled":false}')
                assert request("api/v1/icmp-health", 200, authorized=True)["probe"] is None
                request("api/v1/dns-health", 401)
                request("api/v1/dns-health?source=synthetic", 400, authorized=True)
                request("api/v1/dns-health", 405, authorized=True, body=b'{}')
                assert request("api/v1/dns-health", 200, authorized=True)["probe"] is None
                assert not dns.requests
                cli("dns-health", "authorize", "127.0.0.1", str(dns.server_address[1]), "ready.example.", "A")
                dns_profile = json.loads(cli("dns-health")[0])["probe"]
                assert dns_profile["last_state"] is None
                cli("icmp-health", "authorize", "224.0.0.1", "3", success=False)
                cli("icmp-health", "authorize", "fe80::1%Ethernet", "3", success=False)
                cli("icmp-health", "authorize", "fe80::1%4294967296", "3", success=False)
                cli("icmp-health", "authorize", "127.0.0.1", "3")
                ipv4 = json.loads(cli("icmp-health")[0])["probe"]
                cli("availability", "icmp", ipv4["series"], "2", "3")
                assert request("api/v1/icmp-health", 200, authorized=True)["monitor"] == {"required": 2, "priority": 3}
                cli("module", "wifi", "enable", "15", success=False)
                cli("module", "network", "enable", "15")
                configured = next(row["name"] for row in snapshot["interfaces"]
                                  if row["link"] == "running" and row["addresses"])
                cli("module-interface", "network", configured)
                cli("collect", "once")

                def local_rows():
                    with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                        return db.execute("SELECT subject,metric,value FROM observations WHERE source='local' "
                                          "AND metric NOT IN ('icmp_latency','icmp_loss','dns_resolution','dns_latency') "
                                          "ORDER BY seq").fetchall()

                initial = local_rows()
                assert {metric for _, metric, _ in initial} == {"interface_state", "interfaces_up"}
                assert all(subject == "if-" + configured for subject, _, _ in initial)
                stop = state / "collector-stop"
                log = root / "collector.log"
                with log.open("w+b") as collector_output, subprocess.Popen(
                        [*command, "collect"], cwd=root, env=dict(env, OVERWATCH_STOP_FILE=str(stop)),
                        stdout=collector_output, stderr=collector_output) as collector:
                    try:
                        def rates_ready():
                            if collector.poll() is not None:
                                raise AssertionError(log.read_text(errors="replace"))
                            rows = local_rows()
                            return rows if {metric for _, metric, _ in rows} >= {
                                "receive_throughput", "transmit_throughput"} else None

                        rows = wait_until(rates_ready, timeout=42)
                        assert all(subject == "if-" + configured for subject, _, _ in rows)
                        assert all(value >= 0 for _, metric, value in rows if "throughput" in metric)
                        assert request("api/v1/observations?source=local&module=network", 200, authorized=True)

                        def echo_result(profile):
                            if collector.poll() is not None:
                                raise AssertionError(log.read_text(errors="replace"))
                            reading = request("api/v1/icmp-health", 200, authorized=True)
                            assert reading["probe"]["series"] == profile["series"]
                            return {row["metric"]: row["value"] for row in reading["results"]}

                        ipv4_metrics = wait_until(lambda: echo_result(ipv4), timeout=20)
                        assert ipv4_metrics["icmp_loss"] == 0 and ipv4_metrics["icmp_latency"] >= 0, ipv4_metrics
                        dns_reading = request("api/v1/dns-health", 200, authorized=True)["probe"]
                        assert dns_reading["last_state"] == 1 and dns_reading["series"] == dns_profile["series"], (
                            dns_reading["last_state"], len(dns.requests), log.read_text(errors="replace"))
                        assert dns.requests
                        with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                            samples = db.execute("SELECT metric,payload FROM observations WHERE subject=?",
                                                 (dns_profile["series"],)).fetchall()
                        assert {metric for metric, _ in samples} == {"dns_resolution", "dns_latency"}
                        assert all(not any(value in payload for value in ("ready.example", "127.0.0.1", "192.0.2.27"))
                                   for _, payload in samples)
                        if os.environ.get("OVERWATCH_BROWSER"):
                            browser_test = Path(__file__).with_name("browser.mjs")
                            subprocess.run(["node", str(browser_test), f"http://127.0.0.1:{port}", str(key_path),
                                            "read-only"], check=True, timeout=40)
                        cli("dns-health", "disable")
                        assert request("api/v1/dns-health", 200, authorized=True)["probe"] is None
                        print("Windows scheduled DNS health and authenticated history passed")
                        cli("icmp-health", "authorize", "::1", "5")
                        ipv6 = json.loads(cli("icmp-health")[0])["probe"]
                        assert ipv6["series"] != ipv4["series"]
                        ipv6_metrics = wait_until(lambda: echo_result(ipv6), timeout=25)
                        assert ipv6_metrics["icmp_loss"] == 0 and ipv6_metrics["icmp_latency"] >= 0, ipv6_metrics
                        assert json.loads(cli("availability")[0]) == []
                        cli("availability", "icmp", ipv6["series"], "2", "3")
                        cli("availability-disable", "icmp", ipv6["series"])
                        assert request("api/v1/icmp-health", 200, authorized=True)["monitor"] is None
                        cli("icmp-health", "disable")
                        assert request("api/v1/icmp-health", 200, authorized=True)["probe"] is None
                        with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                            subjects = db.execute("SELECT DISTINCT subject FROM observations WHERE metric='icmp_loss'").fetchall()
                        assert {subject for subject, in subjects} == {ipv4["series"], ipv6["series"]}
                        print("Windows authorized IPv4 and IPv6 loopback ICMP diagnostics passed")

                        def interval_ready():
                            if collector.poll() is not None:
                                raise AssertionError(log.read_text(errors="replace"))
                            with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                                return db.execute("SELECT count(*) FROM resource_samples").fetchone()[0] >= 2

                        wait_until(interval_ready, timeout=75)
                        resources = request("api/v1/diagnostics", 200, authorized=True)["resources"]
                        assert resources["status"] == "sampled" and len(resources["history"]) >= 2
                        latest, first = resources["latest"]["metrics"], resources["history"][1]["metrics"]
                        assert first["interval_seconds"] is None and first["host_cpu_percent"] is None
                        assert first["collector_cpu_percent_of_core"] is None
                        assert latest["host_memory_bytes"] == raw["host_memory_bytes"]
                        assert 0 <= latest["host_memory_available_bytes"] <= latest["host_memory_bytes"]
                        assert latest["volume_bytes"] == volume.total and 0 <= latest["volume_available_bytes"] <= volume.total
                        assert 0 < latest["collector_resident_bytes"] <= latest["host_memory_bytes"]
                        assert 55 <= latest["interval_seconds"] <= 80
                        if "host_cpu_ticks" in raw:
                            assert 0 <= latest["host_cpu_percent"] <= 100
                        else:
                            assert latest["host_cpu_percent"] is None
                        assert latest["collector_cpu_percent_of_core"] >= 0
                        assert not ({"collector_started", "host_cpu_ticks", "monotonic_ns"} & latest.keys())
                        assert latest["collector_footprint_bytes"] is None
                        print("Windows resource diagnostics retained host memory, state volume, and interval CPU metrics")
                        stop.touch()
                        assert collector.wait(timeout=12) == 0
                    finally:
                        if collector.poll() is None:
                            subprocess.run(["taskkill", "/PID", str(collector.pid), "/T", "/F"],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                            collector.wait(timeout=10)
                cli("module-interface", "network", "if-9999999999")
                cli("collect", "once")
                assert ("if-if-9999999999", "interface_state", 0.0) in local_rows()
                cli("module-interface", "network", "auto")
                cli("collect", "once")
                automatic = [(metric, value) for subject, metric, value in local_rows() if subject == "workstation"]
                assert len(automatic) == 1 and automatic[0][0] == "interfaces_up" and automatic[0][1] >= 1
                assert json.loads(cli("verify")[0])["verified"] > evidence["verified"]
                print("Windows selected passive collector, throughput and cooperative stop passed")
                print("Windows automatic collection reseeded the workstation scope")
            finally:
                subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
                server.wait(timeout=10)

        def listener_closed():
            query = ("Get-NetTCPConnection -State Listen -ErrorAction Stop | "
                     f"Where-Object {{ $_.LocalAddress -eq '127.0.0.1' -and $_.LocalPort -eq {port} }} | "
                     "Select-Object -ExpandProperty OwningProcess")
            listeners = subprocess.check_output(
                ["pwsh", "-NoProfile", "-NonInteractive", "-Command", query], text=True, timeout=10)
            return not listeners.strip()

        wait_until(listener_closed)
        stopped_before = stop_count()
        stop = state / "supervisor-stop"
        log = root / "supervisor.log"
        with log.open("w+b") as output, subprocess.Popen(
                [*command, "start"], cwd=root, env=dict(env, OVERWATCH_STOP_FILE=str(stop)),
                stdout=output, stderr=output) as supervisor:
            try:
                def combined_ready():
                    if supervisor.poll() is not None:
                        raise AssertionError(log.read_text(errors="replace"))
                    if not request("api/v1/observations?source=local", 200, authorized=True):
                        return False
                    with closing(sqlite3.connect(state / "overwatch.sqlite")) as db:
                        return db.execute("SELECT coalesce(sum(occurrences), 0) FROM operational_log "
                                          "WHERE code='OW-COLLECTOR-STARTED'").fetchone()[0] >= 2

                wait_until(combined_ready, timeout=20)
                stop.touch()
                assert supervisor.wait(timeout=17) == 0, log.read_text(errors="replace")
            finally:
                if supervisor.poll() is None:
                    subprocess.run(["taskkill", "/PID", str(supervisor.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                    supervisor.wait(timeout=10)
        assert stop_count() == stopped_before + 1
        assert not list(state.glob(".collector-*.stop"))
        wait_until(listener_closed)
        print("Windows combined dashboard and collector stopped cooperatively")

        failure, errors = cli("start", success=False, settings=dict(env, OVERWATCH_RETENTION_DAYS="0"))
        assert "collector exited" in failure + errors
        wait_until(listener_closed)
        assert not list(state.glob(".collector-*.stop"))
        print("Windows supervisor stopped the dashboard after a collector configuration failure")

        stopped_before = stop_count()
        failure, errors = cli("start", success=False, settings=dict(env, OVERWATCH_DB_MAX_PAGES="1"))
        assert "Could not initialize Overwatch storage before starting the services." in failure + errors
        assert stop_count() == stopped_before and listener_closed()
        assert not list(state.glob(".collector-*.stop"))
        print("Windows storage preflight rejected invalid settings before launching the services")
    print("Overwatch Windows headless CLI, private state, and dashboard checks passed")


if __name__ == "__main__":
    assert sys.platform == "win32"
    verify(Path(sys.argv[1]).resolve(strict=True))
