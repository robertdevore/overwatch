"""Verify USB receiver discovery against isolated Linux sysfs fixtures."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def verify_radio_receivers(native, uid, gid):
    if uid == 0 or os.readlink("/proc/self/ns/mnt") == os.readlink("/proc/1/ns/mnt"):
        raise RuntimeError("Receiver fixtures require a private mount namespace and unprivileged caller")
    sysfs = Path("/sys")
    with tempfile.TemporaryDirectory(prefix="receiver-sysfs-fixture-") as work:
        root = Path(work)
        root.chmod(0o755)
        view = root / "sys"
        visible = view / "bus/usb/devices"
        visible.mkdir(mode=0o755, parents=True)
        physical = root / "hardware"
        physical.mkdir(mode=0o755)

        def usb(name, vendor, product):
            device = physical / name
            device.mkdir(mode=0o755)
            (visible / name).symlink_to(device, target_is_directory=True)
            (device / "idVendor").write_text(vendor)
            (device / "idProduct").write_text(product)
            (device / "serial").write_text("fixture-private-identifier\n")
            return device

        first = usb("1-1", "0bda\n", "2832\n")
        second = usb("1-2", "0BDA\n", "2838\n")
        airspy = usb("1-3", "1d50\n", "60a1\n")
        usb("1-4", "0bda\n", "0001\n")
        usb("1-5", "0bda\n", "2832junk\n")
        swapped = usb("1-6", "0bda\n", "2832\n")
        (swapped / "idProduct").unlink()
        (swapped / "idProduct").symlink_to(first / "idProduct")
        (visible / "1-7").symlink_to(physical / "removed", target_is_directory=True)
        subprocess.run(["mount", "--bind", str(view), str(sysfs)], check=True)
        try:
            def read():
                return json.loads(subprocess.check_output([native, "radio"], user=uid, group=gid, extra_groups=[]))

            assert read() == {"status":"possible-rtl-receiver", "rtl_candidates":2, "airspy_candidates":1, "live_sampling":False}
            (first / "idProduct").write_text("")
            (second / "idVendor").write_text("zzzz\n")
            assert read() == {"status":"possible-airspy-receiver", "rtl_candidates":0, "airspy_candidates":1, "live_sampling":False}
            (airspy / "idProduct").unlink()
            assert read() == {"status":"no-known-rtl-usb-id", "rtl_candidates":0, "airspy_candidates":0, "live_sampling":False}
            for index in range(513):
                (visible / f"interface-{index}").touch()
            assert read() == {"status":"usb-query-unavailable", "rtl_candidates":0, "airspy_candidates":0, "live_sampling":False}
        finally:
            subprocess.run(["umount", str(sysfs)], check=True)
    print("Linux USB sysfs namespace fixtures passed")
