# Sourced by the other scripts. Prints the VM's host-only interface (VirtualBox Adapter 2):
# the interface with a 192.168.56.x address, else the second ethernet interface.
nm_hostonly_iface() {
    if [ -n "${IFACE:-}" ]; then echo "$IFACE"; return; fi
    local i
    i="$(ip -o -4 addr show | awk '$4 ~ /^192\.168\.56\./ {print $2; exit}')"
    if [ -z "$i" ]; then
        i="$(ls /sys/class/net | grep -E '^(en|eth)' | sort | sed -n 2p)"
    fi
    echo "$i"
}
