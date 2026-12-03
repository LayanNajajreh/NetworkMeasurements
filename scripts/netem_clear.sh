#!/bin/bash
# Remove any netem condition from the host-only interface.   sudo ./netem_clear.sh
. "$(dirname "$0")/nm_iface.sh"
IFACE="$(nm_hostonly_iface)"
tc qdisc del dev "$IFACE" root 2>/dev/null && echo "cleared $IFACE" || echo "nothing to clear on $IFACE"
tc qdisc show dev "$IFACE"
