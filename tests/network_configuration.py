"""Qualify the network configuration trust boundary with a fixed local adapter."""
import copy
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import tempfile

from check import APP, ROOT, expect
from recovery import wait_until

VALID = {
    "version": 1, "status": "ready", "configuration": "ready", "truncated": False,
    "rows": [
        {"name": "en7", "link": "running", "addresses": [
            {"family": "IPv4", "address": "192.0.2.30", "prefix_length": 24},
            {"family": "IPv6", "address": "2001:db8::2", "prefix_length": 64},
        ]},
        {"name": "en8", "link": "down", "addresses": []},
    ],
    "gateways": [{"family": "IPv6", "address": "fe80::1%en7", "interface": "en7"}],
    "dns_servers": ["192.0.2.53", "2001:db8::53"],
    "search_domains": ["lab.example"],
}


FAMILY_ROUTES = {
    "version": 1, "status": "ready", "truncated": False,
    "rows": [
        {"family": "IPv4", "destination": "0.0.0.0", "prefix_length": 0, "gateway": "192.0.2.1",
         "interface": "en7", "scoped": False, "state": "active"},
        {"family": "IPv6", "destination": "2001:db8::", "prefix_length": 64, "gateway": None,
         "interface": "en8", "scoped": True, "state": "active"},
    ],
}


def main():
    subprocess.run(["kujo", "run", "tests/dns_configuration.kujo"], cwd=ROOT,
                   env=dict(os.environ, KUJO_MODULE_PATH=str(ROOT)), check=True, timeout=15)
    with tempfile.TemporaryDirectory(prefix="overwatch-network-config-") as temp:
        root = Path(temp)
        project, state = root / "app", root / "state"
        build = project / ".build"
        build.mkdir(parents=True)
        app = project / "overwatch"
        shutil.copy2(APP, app)
        shutil.copytree(ROOT / "src", project / "src")
        adapter = build / "workstation"
        adapter.write_text("""#!/bin/sh
[ "$#" = 1 ] || exit 64
case "$1" in
  network-routes)
    /bin/cat .build/network-routes.json
    printf . >> .build/route-polls
    ;;
  network-configuration)
    /bin/cat .build/network-config.json
    printf . >> .build/config-polls
    ;;
  network)
    printf '{"status":"ready","rows":[{"module":"network","subject":"workstation","metric":"interfaces_up","unit":"count","ts":%s,"value":1,"quality":"good"}]}' "$(/bin/date +%s)"
    ;;
  *) exit 64 ;;
esac
""")
        adapter.chmod(0o700)
        payload = build / "network-config.json"
        payload.write_text(json.dumps(VALID))
        routes_payload = build / "network-routes.json"
        routes_payload.write_text(json.dumps(FAMILY_ROUTES))
        env = dict(os.environ, OVERWATCH_STATE=str(state))

        def run(*args, ok=True):
            result = subprocess.run([app, *args], cwd=project, env=env, capture_output=True, text=True, timeout=8)
            assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
            return result.stdout

        live = json.loads(run("network-configuration"))
        assert live["interfaces"] == VALID["rows"] and live["gateways"] == VALID["gateways"]
        assert live["dns_servers"] == VALID["dns_servers"] and live["search_domains"] == VALID["search_domains"]
        routes = json.loads(run("network-routes"))
        assert routes["routes"] == FAMILY_ROUTES["rows"] and routes["truncated"] is False
        assert not (state / "overwatch.sqlite").exists(), "the CLI did not open a database"
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        env["OVERWATCH_PORT"] = str(port)
        run("auth-init")
        key = (state / "dashboard-key").read_text().strip()
        base, path = f"http://127.0.0.1:{port}", "/api/v1/network-configuration"
        with subprocess.Popen([app, "dashboard"], cwd=project, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as dash:
            try:
                wait_until(lambda: expect(base, path, 401))
                for query in ("?source=synthetic", "?source=router", "?until=1", "?since=1"):
                    expect(base, path + query, 400, key)
                assert expect(base, path, 200, key) == live
                routes_path = "/api/v1/network-routes"
                expect(base, routes_path, 401)
                for query in ("?source=synthetic", "?source=router", "?until=1", "?since=1"):
                    expect(base, routes_path + query, 400, key)
                assert expect(base, routes_path, 200, key) == routes
                resolvers_path = "/api/v1/dns-configuration"
                expect(base, resolvers_path, 401)
                for query in ("?source=synthetic", "?source=router", "?until=1", "?since=1"):
                    expect(base, resolvers_path + query, 400, key)
                resolvers = expect(base, resolvers_path, 200, key)
                if Path("/usr/sbin/scutil").is_file():
                    assert resolvers["status"] in {"ready", "resolver-state-unavailable"}
                    if resolvers["status"] == "ready":
                        assert 1 <= len(resolvers["resolvers"]) <= 32
                for invalid in (
                    {**FAMILY_ROUTES, "vendor": "unexpected metadata"},
                    {**FAMILY_ROUTES, "rows": FAMILY_ROUTES["rows"] * 65},
                    *({**FAMILY_ROUTES, "rows": [{**FAMILY_ROUTES["rows"][0], **error}]}
                      for error in ({"prefix_length": 33}, {"scoped": 0}, {"gateway": "2001:db8::1"}, {"interface": "not/a/name"})),
                ):
                    routes_payload.write_text(json.dumps(invalid))
                    assert expect(base, routes_path, 200, key) == {"status": "invalid-adapter-reading"}
                routes_payload.write_text(json.dumps({**FAMILY_ROUTES, "truncated": True}))
                assert expect(base, routes_path, 200, key)["truncated"] is True
                routes_payload.write_text(" " * 32769)
                assert expect(base, routes_path, 200, key) == {"status": "adapter-output-limit"}
                settings = "/api/v1/network-configuration-history"
                mode = b'{"id":"network","mode":"off"}'
                expect(base, settings, 401, data=mode)
                expect(base, settings + "?source=router", 400, key, mode)
                expect(base, settings + "?until=1", 400, key, mode)
                expect(base, settings, 400, key, b'{"id":"wifi","mode":"off"}')
                expect(base, settings, 200, key, mode)
                modules = expect(base, "/api/v1/modules", 200, key)
                assert next(row for row in modules if row["id"] == "network")["configuration_history"] == "off"
                for invalid in (
                    {**VALID, "metadata": "unexpected sensitive data"},
                    {**VALID, "dns_servers": ["192.0.2.53", "2001:::53"]},
                    {**VALID, "gateways": [{**VALID["gateways"][0], "address": "192.0.2.1::"}]},
                    {**VALID, "rows": VALID["rows"] * 17},
                ):
                    payload.write_text(json.dumps(invalid))
                    assert expect(base, path, 200, key) == {"status": "invalid-adapter-reading"}
                invalid_prefix = copy.deepcopy(VALID)
                invalid_prefix["rows"][0]["addresses"][0]["prefix_length"] = 33
                payload.write_text(json.dumps(invalid_prefix))
                assert json.loads(run("network-configuration", ok=False)) == {"status": "invalid-adapter-reading"}
                payload.write_text(" " * 32769)
                assert expect(base, path, 200, key) == {"status": "adapter-output-limit"}
                with sqlite3.connect(state / "overwatch.sqlite") as db:
                    assert all(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
                               for table in ("observations", "audit", "event_log"))
            finally:
                dash.terminate()
                dash.wait(timeout=8)
        payload.write_text(json.dumps(VALID))
        routes_payload.write_text(json.dumps(FAMILY_ROUTES))
        run("module", "network", "enable", "60")
        polls = build / "config-polls"
        route_polls = build / "route-polls"
        database = state / "overwatch.sqlite"
        initial = polls.stat().st_size
        initial_routes = route_polls.stat().st_size

        def collect_configuration(data, routes=FAMILY_ROUTES):
            payload.write_text(json.dumps(data))
            routes_payload.write_text(json.dumps(routes))
            before = polls.stat().st_size
            before_routes = route_polls.stat().st_size
            with sqlite3.connect(database) as db:
                db.execute("UPDATE modules SET last_attempt=NULL WHERE id='network'")
            wait_until(lambda: polls.stat().st_size > before and route_polls.stat().st_size > before_routes)

        def changes():
            events = expect(base, "/api/v1/timeline?source=local&module=network", 200, key)
            return [event["detail"] for event in events if event["detail"].startswith("network-configuration-change:")]

        with subprocess.Popen([app, "start"], cwd=project, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as supervisor:
            try:
                wait_until(lambda: expect(base, "/api/v1/modules", 200, key))
                wait_until(lambda: json.loads(run("observations", "network")))
                assert polls.stat().st_size == initial, "configuration history is opt-in"
                assert route_polls.stat().st_size == initial_routes, "route history is opt-in"
                expect(base, settings, 200, key, b'{"id":"network","mode":"on"}')
                collect_configuration(VALID)
                reordered = copy.deepcopy(VALID)
                reordered["rows"].reverse()
                reordered["rows"][1]["addresses"].reverse()
                collect_configuration(reordered, {**FAMILY_ROUTES, "rows": FAMILY_ROUTES["rows"][::-1]})
                incomplete = {**VALID, "rows": [], "truncated": True}
                collect_configuration(incomplete, {**FAMILY_ROUTES, "rows": [], "truncated": True})
                changed = copy.deepcopy(VALID)
                changed["rows"][0]["link"] = "up"
                changed["rows"][0]["addresses"][0]["address"] = "192.0.2.31"
                changed["rows"][1]["name"] = "en9"
                changed["gateways"][0]["address"] = "fe80::2%en7"
                changed["dns_servers"].reverse()
                collect_configuration(changed, {"status": "route-query-failed", "rows": []})
                combined = "network-configuration-change:interfaces,link-state,addresses,gateways,primary-dns"
                wait_until(lambda: combined in changes())
                assert changes() == [combined]
                changed_routes = copy.deepcopy(FAMILY_ROUTES)
                changed_routes["rows"][1]["state"] = "reject"
                collect_configuration(incomplete, changed_routes)
                route_change = "network-configuration-change:routes"
                wait_until(lambda: route_change in changes())
                assert changes() == [route_change, combined]
                run("network-configuration-history", "off")
                run("network-configuration-history", "on")
                collect_configuration(VALID)
                collect_configuration({**VALID, "search_domains": ["test.example"]}, {**FAMILY_ROUTES, "rows": []})
                dns = "network-configuration-change:primary-dns,routes"
                wait_until(lambda: dns in changes())
                assert changes() == [dns, route_change, combined], "both baselines are reseeded after opt-out"
                with sqlite3.connect(database) as db:
                    marked = db.execute("SELECT COUNT(*) FROM event_log WHERE source='local' AND module='network' AND kind='operational'").fetchone()[0]
                    assert marked >= 2
                    history = json.dumps(db.execute("SELECT action,subject FROM audit").fetchall())
                    assert all(item not in history for item in ("192.0.2", "test.example", "en7", "fe80:", "2001:db8", "reject"))
                assert not any("network-configuration-change:" in row["detail"]
                               for row in expect(base, "/api/v1/timeline?source=synthetic&module=network", 200, key))
            finally:
                supervisor.terminate()
                supervisor.wait(timeout=17)
    print("Overwatch authenticated local network configuration checks passed")


if __name__ == "__main__":
    main()
