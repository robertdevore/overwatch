"""Exercise Linux resolver and USB reads inside a disposable mount namespace."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from linux_radio_receivers import verify_radio_receivers


def main():
    native = Path(sys.argv[1]).resolve(strict=True)
    uid, gid = (int(os.environ[name]) for name in ("SUDO_UID", "SUDO_GID"))
    assert uid != 0
    assert os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt")
    resolver_path = Path("/etc/resolv.conf").resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="overwatch-resolver-") as directory:
        fixture = Path(directory) / "resolv.conf"
        fixture.write_text(
            "# ignore comment\nnameserver 127.0.0.53\r\n"
            "nameserver fe80::1%owroute0 ; comment\n"
            "domain previous.example\nsearch example.test local.test # comment\n"
            "options timeout:2\n"
        )
        fixture.chmod(0o644)
        subprocess.run(["mount", "--bind", fixture, resolver_path], check=True)
        try:
            def read(mode="dns-configuration"):
                return json.loads(subprocess.check_output([native, mode], user=uid, group=gid, extra_groups=[]))

            expected = {
                "version": 1, "status": "ready", "rows": [], "truncated": False,
                "dns_servers": ["127.0.0.53", "fe80::1%owroute0"],
                "search_domains": ["example.test", "local.test"],
            }
            assert read() == expected
            summary = read("network-configuration")
            assert all(summary[key] == expected[key] for key in ("dns_servers", "search_domains"))
            fixture.write_text("search " + " ".join(f"d{i}.test" for i in range(9)) + "\n")
            limited = read()
            assert limited["truncated"] and limited["search_domains"] == [f"d{i}.test" for i in range(8)]
            fixture.write_text("search bad/domain\ndomain final.test ignored.test\nnameserver 256.0.0.1\n"
                               + "".join(f"nameserver 192.0.2.{i}\n" for i in range(1, 10)))
            limited = read()
            assert limited["truncated"] and limited["search_domains"] == ["final.test"]
            assert limited["dns_servers"] == [f"192.0.2.{i}" for i in range(1, 9)]
            fixture.write_text("search replace/me\nsearch final.test\n")
            assert not read()["truncated"]
            fixture.write_text("")
            assert read() == {**expected, "dns_servers": [], "search_domains": []}
            for content in (b"\x00", b"x" * 32769):
                fixture.write_bytes(content)
                assert read()["status"] == "resolver-state-unavailable"
                assert read("network-configuration")["configuration"] == "unavailable"
        finally:
            subprocess.run(["umount", resolver_path], check=True)
    print("Overwatch Linux resolver namespace checks passed")
    verify_radio_receivers(native, uid, gid)


if __name__ == "__main__":
    main()
