#!/bin/bash
# Turns on system protection: root-owned verified releases, firewall, automatic
# security updates. Runs as root from setup.sh, install.sh or bitveyra-system.service,
# which installs a newer copy from a signed release. Safe to repeat and to interrupt.
# After any change in this folder increase the number in the file "level".
# Games, saves and settings are not touched.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
[[ $EUID -eq 0 ]] || { echo "Нужны права администратора: sudo" >&2; exit 1; }
SRC=$(cd "$(dirname "$0")" && pwd)
GAME_USER=bitveyra-player
SECURE=/opt/bitveyra-secure
STORE=/var/lib/bitveyra-secure
id "$GAME_USER" >/dev/null
[[ -f /opt/bitveyra/update-public.pem ]] || { echo "BitVeyra OS не найдена" >&2; exit 1; }

# Replace a file in one step, so that a power cut never leaves half of it.
put(){ # source target [mode]
 local temporary; temporary=$(mktemp "$(dirname "$2")/.bitveyra-XXXXXX")
 cat "$1" >"$temporary"; chmod "${3:-644}" "$temporary"; sync "$temporary"
 mv -fT "$temporary" "$2"
}
# An update of an already protected console must work without the internet.
for package in nftables unattended-upgrades; do
 dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "ok installed" ||
  apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends "$package"
done

install -d -o root -g root -m 755 "$SECURE" "$STORE" "$STORE/releases"
put /opt/bitveyra/update-public.pem "$SECURE/release-public.pem"
[[ -f "$STORE/floor" ]] || { echo 0.5.10 >"$STORE/floor"; chmod 644 "$STORE/floor"; }
# Never install a guard that does not start. The working one is kept as a reserve.
/usr/bin/python3 -I -B "$SRC/guard.py" status
if [[ -f "$SECURE/guard.py" ]] && ! cmp -s "$SRC/guard.py" "$SECURE/guard.py"; then
 put "$SECURE/guard.py" "$SECURE/guard-previous.py"
fi
put "$SRC/guard.py" "$SECURE/guard.py"
put "$SRC/firewall.nft" "$SECURE/firewall.nft"
# The only place where the menu can leave a release for checking.
install -d -o "$GAME_USER" -g "$GAME_USER" -m 700 /var/lib/bitveyra-inbox

for unit in bitveyra-import.path bitveyra-import.service bitveyra-system.service bitveyra-firewall.service; do
 put "$SRC/$unit" "/etc/systemd/system/$unit"
done
put "$SRC/52bitveyra-security" /etc/apt/apt.conf.d/52bitveyra-security
for unit in apt-daily apt-daily-upgrade; do
 install -d "/etc/systemd/system/$unit.service.d"
 put "$SRC/apt-quiet.conf" "/etc/systemd/system/$unit.service.d/bitveyra.conf"
done

# Start the menu directly: scripts in the player's folder must not run at login.
put "$SRC/bitveyra-session" /usr/local/bin/bitveyra-session 755
put "$SRC/session-wrapper" "$SECURE/session-wrapper" 755
install -d /etc/lightdm/lightdm.conf.d
put "$SRC/lightdm-secure.conf" /etc/lightdm/lightdm.conf.d/91-bitveyra-secure.conf

systemctl daemon-reload
systemctl enable --now bitveyra-import.path
systemctl enable apt-daily.timer apt-daily-upgrade.timer
systemctl enable bitveyra-firewall.service bitveyra-system.service
systemctl restart bitveyra-firewall.service || echo "WARNING: the firewall did not start."
/usr/bin/python3 -I -B "$SECURE/guard.py" status
# Written last: an interrupted run is repeated at the next start.
put "$SRC/level" "$STORE/system-level"
sync
echo "[BitVeyra] System protection is on, level $(cat "$STORE/system-level")."
