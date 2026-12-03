#!/usr/bin/env bash
# NetMetrics VM setup. Run inside the Ubuntu VM, from the read-only shared folder:
#
#   sudo apt update && sudo apt install -y virtualbox-guest-utils
#   sudo mount -t vboxsf -o ro netmetrics /mnt
#   bash /mnt/scripts/vm_setup.sh
#
# It installs the tools, gives the host-only adapter a static IP, opens the firewall,
# copies c/ and scripts/ to ~/netmetrics and builds the server. Safe to run again.
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/netmetrics"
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
    sudo nmcli connection delete netmetrics-hostonly >/dev/null 2>&1 || true
    sudo nmcli connection add type ethernet ifname "$IFACE" con-name netmetrics-hostonly \
        ipv4.method manual ipv4.addresses "$IP/24" ipv4.never-default yes \
        ipv6.method disabled connection.autoconnect yes connection.autoconnect-priority 100 >/dev/null
    sudo nmcli connection up netmetrics-hostonly >/dev/null
else
    sudo tee /etc/netplan/60-netmetrics-hostonly.yaml >/dev/null <<EOF
network:
  version: 2
  ethernets:
    $IFACE:
      dhcp4: false
      addresses: [$IP/24]
EOF
    sudo chmod 600 /etc/netplan/60-netmetrics-hostonly.yaml
    sudo netplan apply
fi
ip -4 addr show dev "$IFACE" | grep inet

echo "==> 3/5 Firewall"
sudo ufw allow 22/tcp >/dev/null
sudo ufw allow "$PORT"/udp >/dev/null
sudo ufw allow 5201 >/dev/null          # iperf3 (tcp and udp)
sudo ufw --force enable >/dev/null
sudo ufw status | sed 's/^/    /'

echo "==> 4/5 Copying code to $DEST and building"
mkdir -p "$DEST"
rm -rf "$DEST/c" "$DEST/scripts"
cp -r "$SRC/c" "$SRC/scripts" "$DEST/"
rm -f "$DEST"/c/build/*.exe
chmod +x "$DEST"/scripts/*.sh
make -C "$DEST/c" server test

echo "==> 5/5 Done"
cat <<EOF

  Server IP:   $IP  (interface $IFACE)
  Start it:    ~/netmetrics/c/build/netmetrics_server --port $PORT
  netem:       sudo ~/netmetrics/scripts/netem_apply.sh delay 50ms
               sudo ~/netmetrics/scripts/netem_clear.sh
  From Windows: ping $IP   then   python -m app.cli probe
EOF
