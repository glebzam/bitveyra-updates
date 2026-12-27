#!/bin/bash
set -euo pipefail
# Embedded by the Imager into a cloud-init shellscript MIME part.
# The payload is local to the SD card, not obtained from an unverified server.
mkdir -p /opt/bitveyra
base64 -d <<'BITVEYRA_PAYLOAD' | tar -xz --no-same-owner -C /opt/bitveyra
__PAYLOAD__
BITVEYRA_PAYLOAD
chown -R root:root /opt/bitveyra
chmod -R go-w,a+rX /opt/bitveyra
chmod 755 /opt/bitveyra /opt/bitveyra/setup.sh
cat >/etc/systemd/system/bitveyra-setup.service <<'EOF'
[Unit]
Description=BitVeyra first boot installation
After=network-online.target cloud-final.service
Wants=network-online.target
StartLimitIntervalSec=0
ConditionPathExists=!/var/lib/bitveyra/installed
[Service]
Type=oneshot
ExecStart=/opt/bitveyra/setup.sh
TimeoutStartSec=0
Restart=on-failure
RestartSec=90
StandardOutput=journal+console
StandardError=journal+console
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable bitveyra-setup.service
# The new service waits until cloud-final has finished; don't wait synchronously here.
systemctl --no-block start bitveyra-setup.service
