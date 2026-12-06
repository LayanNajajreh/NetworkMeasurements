#!/usr/bin/env bash
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${NM_DEST:-$HOME/network_measurements}"
IP="${NM_SERVER_IP:-192.168.56.20}"
sudo apt-get update
sudo apt-get install -y build-essential iproute2 tcpdump
mkdir -p "$DEST/c/build" "$DEST/scripts"
cp "$SRC"/c/*.c "$SRC"/c/*.h "$SRC/c/Makefile" "$DEST/c/"
cp "$SRC"/scripts/*.sh "$DEST/scripts/"
make -C "$DEST/c"
cat <<EOF
Built current server and relay in $DEST/c/build.
Configure the VM host-only interface as $IP/24 before testing.
Allow UDP 69 and 5006 from the client host through your firewall.
Run from $DEST: sudo ./c/build/tftp_server
Files are stored in $DEST/shared when launched there.
Use a dedicated lab VM; do not run a competing TFTP/WDS listener.
EOF
