#!/usr/bin/env bash
# Executed as root by a dedicated first-boot systemd unit, not by the user.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
mkdir -p /var/lib/bitveyra
exec > >(tee -a /var/lib/bitveyra/install.log) 2>&1
echo "[BitVeyra] Preparing system. Keep power and internet connected."
if [[ -f /var/lib/bitveyra/installed ]]; then exit 0; fi
if [[ "$(dpkg --print-architecture)" != arm64 ]]; then
 echo "BitVeyra requires Raspberry Pi OS Lite 64-bit." >&2; exit 1
fi
# Only manage the dedicated game account that this installer created.
# Never lock an existing administrator account with the same name.
GAME_USER=bitveyra-player
if id "$GAME_USER" >/dev/null 2>&1; then
 if [[ ! -f /var/lib/bitveyra/game-user-created ]]; then
  echo "Reserved user $GAME_USER already exists; refusing to alter it." >&2; exit 1
 fi
else
 useradd --create-home --shell /bin/bash "$GAME_USER"
 touch /var/lib/bitveyra/game-user-created
fi
groupadd -f autologin
for g in audio video input render plugdev autologin; do
 if getent group "$g" >/dev/null; then usermod -aG "$g" "$GAME_USER"; fi
done
passwd -l "$GAME_USER"
install -d /usr/local/bin /usr/share/xsessions /etc/lightdm/lightdm.conf.d
cat >/usr/share/xsessions/bitveyra.desktop <<'EOF'
[Desktop Entry]
Name=BitVeyra OS
Comment=BitVeyra game session
Exec=/usr/local/bin/bitveyra-session
Type=Application
DesktopNames=BitVeyra
EOF
cat >/etc/lightdm/lightdm.conf.d/90-bitveyra.conf <<'EOF'
[Seat:*]
user-session=bitveyra
autologin-user=bitveyra-player
autologin-user-timeout=0
autologin-session=bitveyra
EOF
# Prevent package post-install scripts starting a partially configured game session.
# Respect any pre-existing policy rather than replacing it.
POLICY_CREATED=0
if [[ ! -e /usr/sbin/policy-rc.d ]]; then
 printf '#!/bin/sh\n# BitVeyra temporary policy\nexit 101\n' >/usr/sbin/policy-rc.d
 chmod 755 /usr/sbin/policy-rc.d
 POLICY_CREATED=1
elif grep -Fq '# BitVeyra temporary policy' /usr/sbin/policy-rc.d; then
 POLICY_CREATED=1
fi
cleanup(){ if (( POLICY_CREATED )); then rm -f /usr/sbin/policy-rc.d; fi; }
trap cleanup EXIT
apt-get -o Acquire::Retries=3 -o Acquire::http::Timeout=40 -o Acquire::https::Timeout=40 update
apt-get -o DPkg::Lock::Timeout=120 install -y --no-install-recommends \
 python3 python3-pygame fonts-dejavu-core xserver-xorg xserver-xorg-input-libinput \
 x11-xserver-utils matchbox-window-manager lightdm lightdm-gtk-greeter dbus-x11 \
 retroarch dosbox udisks2 polkitd util-linux ca-certificates openssl \
 bubblewrap xserver-xephyr libx11-6 libgl1-mesa-dri
for pkg in retroarch-assets retroarch-joypad-autoconfig libretro-nestopia libretro-gambatte libretro-mgba libretro-snes9x libretro-genesisplusgx libretro-pcsx-rearmed; do
 if apt-cache show "$pkg" >/dev/null 2>&1; then
  apt-get -o DPkg::Lock::Timeout=120 install -y --no-install-recommends "$pkg" || echo "Optional package unavailable: $pkg"
 fi
done
# Groups may have been created by the packages.
for g in audio video input render plugdev autologin; do
 if getent group "$g" >/dev/null; then usermod -aG "$g" "$GAME_USER"; fi
done
cd /opt/bitveyra
runuser -u "$GAME_USER" -- env HOME="/home/$GAME_USER" python3 -c 'from bitveyra.model import initialize,data_root; initialize(data_root())'
# Games may only use root-owned system cores. Download as the game user, install as root.
CORES=$(mktemp -d); chown "$GAME_USER" "$CORES"
runuser -u "$GAME_USER" -- env HOME="/home/$GAME_USER" python3 /opt/bitveyra/install-cores.py --output "$CORES" || echo "Some optional cores are unavailable. The launcher can still start."
install -d -o root -g root -m 755 /usr/local/lib/libretro
for core in "$CORES"/*_libretro.so; do
 if [[ -f "$core" && ! -L "$core" ]]; then install -o root -g root -m 644 "$core" /usr/local/lib/libretro/; fi
done
rm -rf "$CORES"
# Games start only inside the sandbox, so report a broken one in install.log.
runuser -u "$GAME_USER" -- env HOME="/home/$GAME_USER" python3 - <<'PY' || echo "WARNING: game isolation is unavailable, games will not start."
import subprocess
from bitveyra import sandbox as s
for tool in (s.BWRAP,s.SETPRIV,s.XEPHYR,s.PYTHON,s.RETROARCH): s.validate_tool(tool)
if subprocess.run([*s.base_args(),"--","/usr/bin/true"],timeout=20).returncode: raise SystemExit(1)
print("Game isolation: OK")
if not s.trusted_system_file(s.XRANDR): print("WARNING: xrandr is missing, the picture will be small.")
PY
# Basic live boot checks before switching to the graphical session.
runuser -u "$GAME_USER" -- env HOME="/home/$GAME_USER" SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 - <<'PY'
import tempfile
from pathlib import Path
from bitveyra.launcher import Launcher
import pygame
with tempfile.TemporaryDirectory() as d:
    launcher=Launcher(Path(d),True)
    launcher.draw(); launcher.present()
    launcher.nav("ok"); launcher.draw(); launcher.present()
    launcher.nav("settings"); launcher.draw(); launcher.present()
    pygame.quit()
PY
cleanup
POLICY_CREATED=0
# Verified system storage, firewall and automatic security updates.
bash /opt/bitveyra/system/protect.sh
systemctl enable lightdm.service
systemctl set-default graphical.target
systemctl --no-block restart lightdm.service
touch /var/lib/bitveyra/installed
# Clear the rollback copy only after setup has finished.
rm -f /boot/firmware/bitveyra-original-user-data /boot/firmware/bitveyra-original-network-config
systemctl disable bitveyra-setup.service || true
echo "[BitVeyra] Ready. Game shell should start automatically."
