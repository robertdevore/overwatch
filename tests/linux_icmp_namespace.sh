#!/bin/sh
set -eu

test "$(readlink /proc/self/ns/net)" != "$(readlink /proc/1/ns/net)"
test -n "${SUDO_USER:-}"
ip link set lo up
# Drop one local echo destination while leaving the two reply fixtures reachable.
iptables -A INPUT -i lo -d 127.0.0.2 -p icmp --icmp-type echo-request -j DROP
exec runuser -u "$SUDO_USER" -- env PATH="$1" OVERWATCH_TEST_LINUX_ICMP_LOSS=1 python3 tests/icmp_health.py "$2"
