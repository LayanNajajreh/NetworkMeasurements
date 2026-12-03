#!/bin/bash

set -e
. "$(dirname "$0")/nm_iface.sh"
IFACE="$(nm_hostonly_iface)"

if [ "$#" -eq 0 ]; then
    echo "usage: sudo $0 <netem options>   e.g. delay 50ms | loss 5% | rate 5mbit" >&2
    exit 1
fi

tc qdisc del dev "$IFACE" root 2>/dev/null || true
tc qdisc add dev "$IFACE" root netem "$@"
echo "applied on $IFACE: netem $*"
tc qdisc show dev "$IFACE"
