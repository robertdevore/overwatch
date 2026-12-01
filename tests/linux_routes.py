"""Exercise the native route reader in a disposable Linux network namespace."""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys


def ip(*args, **options):
    return subprocess.run(["ip", *args], check=True, **options)


def snapshot(native, mode="network-routes"):
    uid = int(os.environ["SUDO_UID"])
    gid = int(os.environ["SUDO_GID"])
    assert uid != 0
    return json.loads(subprocess.check_output([native, mode], user=uid, group=gid, extra_groups=[]))


def row(network, *, gateway=None, device=None, state="active"):
    prefix = ipaddress.ip_network(network)
    return {
        "family": f"IPv{prefix.version}", "destination": str(prefix.network_address),
        "prefix_length": prefix.prefixlen, "gateway": gateway, "interface": device,
        "scoped": False, "state": state,
    }


def main():
    native = Path(sys.argv[1]).resolve(strict=True)
    assert os.readlink("/proc/self/ns/net") != os.readlink("/proc/1/ns/net")
    ip("link", "set", "lo", "up")
    ip("link", "add", "owroute0", "type", "dummy")
    ip("link", "set", "owroute0", "up")
    ip("address", "add", "192.0.2.2/24", "dev", "owroute0")
    ip("-6", "address", "add", "2001:db8:1::2/64", "dev", "owroute0", "nodad")
    ip("route", "add", "default", "via", "192.0.2.1", "dev", "owroute0", "metric", "100")
    ip("-6", "route", "add", "default", "via", "2001:db8:1::1", "dev", "owroute0")
    ip("route", "add", "blackhole", "198.51.100.0/24")
    ip("route", "add", "prohibit", "203.0.113.0/24")
    ip("route", "add", "203.0.113.16/28", "dev", "owroute0", "table", "101")
    complete = snapshot(native)
    assert complete["version"] == 1 and complete["status"] == "ready" and not complete["truncated"], complete
    for expected in [
        row("192.0.2.0/24", device="owroute0"), row("2001:db8:1::/64", device="owroute0"),
        row("0.0.0.0/0", gateway="192.0.2.1", device="owroute0"),
        row("::/0", gateway="2001:db8:1::1", device="owroute0"),
        row("198.51.100.0/24", state="blackhole"), row("203.0.113.0/24", state="reject"),
    ]:
        assert expected in complete["rows"], expected
    assert all(entry["destination"] not in {"203.0.113.16", "192.0.2.2", "2001:db8:1::2"} for entry in complete["rows"])
    ip("route", "add", "198.51.100.33/32", "nexthop", "via", "192.0.2.1", "dev", "owroute0",
       "nexthop", "via", "192.0.2.3", "dev", "owroute0")
    multipath = snapshot(native)
    assert multipath["status"] == "ready" and multipath["truncated"]
    assert multipath["rows"] == complete["rows"]
    ip("route", "del", "198.51.100.33/32")
    assert not snapshot(native)["truncated"]
    ip("-batch", "-", input="".join(f"route add 198.51.100.{i}/32 dev owroute0\n" for i in range(130)), text=True)
    bounded = snapshot(native)
    assert bounded["status"] == "ready" and bounded["truncated"] and len(bounded["rows"]) == 128
    defaults = [
        {"family": "IPv4", "address": "192.0.2.1", "interface": "owroute0"},
        {"family": "IPv6", "address": "2001:db8:1::1", "interface": "owroute0"},
    ]
    configuration = snapshot(native, "network-configuration")
    assert configuration["gateways"] == defaults
    assert not configuration["truncated"] or snapshot(native, "dns-configuration")["truncated"]
    ip("route", "add", "default", "via", "192.0.2.3", "dev", "owroute0", "metric", "50")
    assert snapshot(native, "network-configuration")["gateways"] == [{**defaults[0], "address": "192.0.2.3"}, defaults[1]]
    ip("route", "add", "blackhole", "default", "metric", "40")
    assert snapshot(native, "network-configuration")["gateways"] == [defaults[1]]
    ip("route", "del", "blackhole", "default", "metric", "40")
    ip("route", "add", "default", "metric", "25", "nexthop", "via", "192.0.2.1", "dev", "owroute0",
       "nexthop", "via", "192.0.2.3", "dev", "owroute0")
    partial = snapshot(native, "network-configuration")
    assert partial["truncated"] and partial["gateways"] == [defaults[1]]
    print("Overwatch Linux IPv4 and IPv6 route and gateway namespace checks passed")


if __name__ == "__main__":
    main()
