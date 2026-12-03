#!/usr/bin/env bash

set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/network_measurements"
IP="${NM_SERVER_IP:-192.168.56.10}"
PORT=5005

echo "==> 1/5 Installing packages"
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    build-essential iproute2 iperf3 ufw openssh-server tcpdump

echo "==> 2/5 Host-only interface -> $IP/24"
. "$SRC/scripts/nm_iface.sh"
IFACE="$(nm_hostonly_iface)"
[ -n "$IFACE" ] || { echo "ERROR: host-only interface not found (is Adapter 2 = Host-only?)"; exit 1; }
echo "    interface: $IFACE"
if command -v nmcli >/dev/null 2>&1 && systemctl is-active --quiet NetworkManager; then
    sudo nmcli connection delete network-measurements-hostonly >/dev/null 2>&1 || true
    sudo nmcli connection add type ethernet ifname "$IFACE" con-name network-measurements-hostonly \
        ipv4.method manual ipv4.addresses "$IP/24" ipv4.never-default yes \
        ipv6.method disabled connection.autoconnect yes connection.autoconnect-priority 100 >/dev/null
    sudo nmcli connection up network-measurements-hostonly >/dev/null
else
    sudo tee /etc/netplan/60-network-measurements-hostonly.yaml >/dev/null <<EOF
network:
  version: 2
  ethernets:
    $IFACE:
      dhcp4: false
      addresses: [$IP/24]
EOF
    sudo chmod 600 /etc/netplan/60-network-measurements-hostonly.yaml
    sudo netplan apply
fi
ip -4 addr show dev "$IFACE" | grep inet

echo "==> 3/5 Firewall"
sudo ufw allow 22/tcp >/dev/null
sudo ufw allow "$PORT"/udp >/dev/null
sudo ufw allow 5201 >/dev/null
sudo ufw --force enable >/dev/null
sudo ufw status | sed 's/^/    /'

echo "==> 4/5 Copying code to $DEST and building"
mkdir -p "$DEST"
rm -rf "$DEST/c" "$DEST/scripts"
cp -r "$SRC/c" "$SRC/scripts" "$DEST/"
rm -f "$DEST"/c/build/*.exe
chmod +x "$DEST"/scripts/*.sh
make -C "$DEST/c" server

echo "==> 5/5 Done"
cat <<EOF

  Server IP:   $IP  (interface $IFACE)
  Start it:    cd ~/network_measurements && ./c/build/server $PORT      (files go to ~/network_measurements/received/)
  netem:       sudo ~/network_measurements/scripts/netem_apply.sh delay 50ms
               sudo ~/network_measurements/scripts/netem_clear.sh
  From Windows: ping $IP   then   python gui.py
EOF
