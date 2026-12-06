nm_hostonly_iface() {
    if [ -n "${IFACE:-}" ]; then
        ip link show dev "$IFACE" >/dev/null || return 1
        echo "$IFACE"; return
    fi
    local i
    i="$(ip -o -4 addr show | awk '$4 ~ /^192\.168\.56\./ {print $2; exit}')"
    if [ -z "$i" ]; then
        echo "Host-only interface not found; set IFACE explicitly." >&2
        return 1
    fi
    echo "$i"
}
