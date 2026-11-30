#!/usr/bin/env bash
# Explicit administrative migration, after publishing a socket-aware release.
set -euo pipefail
test "$(id -u)" = 0 || { echo 'Run with sudo' >&2; exit 1; }
root=/home/ubuntu/freddeazy
source_dir=$(cd -- "$(dirname -- "$0")" && pwd)
test -s "$root/shared/wg-vpn.conf"
test -f "$root/shared/server.env"
test ! -e /etc/systemd/system/freddeazy.service || { echo 'VPN service already installed; inspect before replacing' >&2; exit 1; }
mkdir -p /usr/local/libexec /etc/wireguard
install -o root -g root -m 600 "$root/shared/wg-vpn.conf" /etc/wireguard/freddeazy.conf
install -o root -g root -m 755 "$source_dir/vpn-network.py" /usr/local/libexec/freddeazy-vpn-network.py
install -o root -g root -m 644 "$source_dir/freddeazy-vpn.service" /etc/systemd/system/freddeazy-vpn.service
install -o root -g root -m 644 "$source_dir/freddeazy.socket" /etc/systemd/system/freddeazy.socket
install -o root -g root -m 644 "$source_dir/freddeazy-vpn-app.service" /etc/systemd/system/freddeazy.service
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
cat > "$tmp" <<'RULES'
# Only fixed Freddeazy service operations, never arbitrary systemctl commands.
ubuntu ALL=(root) NOPASSWD: /usr/bin/systemctl start freddeazy.service, /usr/bin/systemctl stop freddeazy.service, /usr/bin/systemctl restart freddeazy.service, /usr/bin/systemctl show --property=ExecStart --value freddeazy.service, /usr/bin/systemctl show --property=ActiveState --value freddeazy.service
RULES
visudo -cf "$tmp"
install -o root -g root -m 440 "$tmp" /etc/sudoers.d/freddeazy-service
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/freddeazy.service /etc/systemd/system/freddeazy.socket /etc/systemd/system/freddeazy-vpn.service
echo 'Installed. Stop the old user service, set serviceScope=system, then start the system service. See docs/ORACLE_VPN.md.'
