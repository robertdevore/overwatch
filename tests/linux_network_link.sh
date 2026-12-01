#!/bin/sh
set -eu

# The workflow provides a private mount and network namespace before calling this.
test "$(readlink /proc/self/ns/net)" != "$(readlink /proc/1/ns/net)"
test "$(readlink /proc/self/ns/mnt)" != "$(readlink /proc/1/ns/mnt)"
test -n "${SUDO_USER:-}"
scratch=$(mktemp -d)
peer=ow-health-peer-$$
resolver=
created_run_dir=
mounted=
peer_added=
cleanup() {
    if [ -n "$resolver" ]; then
        kill "$resolver" 2>/dev/null || :
        wait "$resolver" 2>/dev/null || :
    fi
    if [ -n "$peer_added" ]; then
        for pid in $(ip netns pids "$peer" 2>/dev/null || :); do
            kill "$pid" 2>/dev/null || :
        done
        ip netns del "$peer" 2>/dev/null || :
    fi
    if [ -n "$mounted" ]; then
        umount /run/netns 2>/dev/null || :
    fi
    if [ -n "$created_run_dir" ]; then
        rmdir /run/netns 2>/dev/null || :
    fi
    rm -rf "$scratch"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

# The namespace name and all link configuration stay inside this run.
if [ ! -d /run/netns ]; then
    mkdir /run/netns
    created_run_dir=1
fi
mkdir "$scratch/netns"
mount --bind "$scratch/netns" /run/netns
mounted=1
ip netns add "$peer"
peer_added=1
ip link set lo up
ip link add ow-health0 type veth peer name ow-health1
ip link set ow-health1 netns "$peer"
ip address add 192.0.2.1/30 dev ow-health0
ip -6 address add 2001:db8:12::1/64 dev ow-health0 nodad
ip link set ow-health0 up
ip -n "$peer" link set lo up
ip -n "$peer" address add 192.0.2.2/30 dev ow-health1
ip -n "$peer" -6 address add 2001:db8:12::2/64 dev ow-health1 nodad
ip -n "$peer" link set ow-health1 up
test -z "$(ip route show default)"
test -z "$(ip -6 route show default)"
test -z "$(ip -n "$peer" route show default)"
test -z "$(ip -n "$peer" -6 route show default)"

# Seed only the isolated local neighbor cache. The workflow must read the authorized entry without contacting it.
ip neigh replace 192.168.231.2 lladdr 02:00:00:00:23:12 nud permanent dev ow-health0
ip neigh replace 192.168.232.2 lladdr 02:00:00:00:23:22 nud permanent dev ow-health0

ip netns exec "$peer" runuser -u "$SUDO_USER" -- python3 tests/linux_network_link.py peer > "$scratch/resolver.log" &
resolver=$!
for step in 1 2 3 4 5 6 7 8 9 10; do
    if grep -qx ready "$scratch/resolver.log"; then
        break
    fi
    kill -0 "$resolver"
    sleep 0.2
done
grep -qx ready "$scratch/resolver.log"
runuser -u "$SUDO_USER" -- env PATH="$1" python3 tests/linux_network_link.py client "$2"
awk '
    /^(udp|tcp) (192\.0\.2\.2|2001:db8:12::2)$/ { count[$0]++; total++ }
    END {
        exit !(total == 4 && count["udp 192.0.2.2"] == 1 && count["tcp 192.0.2.2"] == 1 &&
                    count["udp 2001:db8:12::2"] == 1 && count["tcp 2001:db8:12::2"] == 1)
    }
' "$scratch/resolver.log"
