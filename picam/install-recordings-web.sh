#!/usr/bin/env bash
# Installs the recordings download page as a systemd service that only listens on Tailscale.
# Every camera folder in RECORDINGS_ROOT (one per MediaMTX path) gets its own tab.
set -euo pipefail

BRANCH="${BRANCH:-master}"
BASE_URL="${BASE_URL:-https://raw.githubusercontent.com/xComsicVapez/Vapez/${BRANCH}/picam}"
RECORDINGS_ROOT="${RECORDINGS_ROOT:-/home/pi/recordings}"
SERVICE_USER="${SERVICE_USER:-pi}"
PORT="${PORT:-8080}"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

TS_IP="$(tailscale ip -4 | head -n1)"
if [[ -z "$TS_IP" ]]; then
  echo "Could not get the Tailscale IP. Is Tailscale running?" >&2
  exit 1
fi

curl -fsSL "${BASE_URL}/recordings_web.py" -o /usr/local/bin/recordings_web.py
curl -fsSL "${BASE_URL}/fmp4_index.py" -o /usr/local/bin/fmp4_index.py
chmod 755 /usr/local/bin/recordings_web.py

cat >/etc/systemd/system/recordings-web.service <<EOF
[Unit]
Description=Pi camera recordings download page
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
User=${SERVICE_USER}
ExecStart=/usr/bin/python3 /usr/local/bin/recordings_web.py --root ${RECORDINGS_ROOT} --bind ${TS_IP} --port ${PORT}
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable recordings-web >/dev/null
systemctl restart recordings-web

echo "Recordings page: http://${TS_IP}:${PORT}"
