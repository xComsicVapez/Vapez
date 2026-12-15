#!/usr/bin/env bash
# Installs a systemd timer that deletes recordings with no movement every 5 minutes.
# The timer is left off; the script prints a dry run and the command to turn it on.
set -euo pipefail

BRANCH="${BRANCH:-master}"
BASE_URL="${BASE_URL:-https://raw.githubusercontent.com/xComsicVapez/Vapez/${BRANCH}/picam}"
RECORDINGS_DIR="${RECORDINGS_DIR:-/home/pi/recordings/cam}"
# Extra motion_cleanup.py options, e.g. EXTRA_ARGS="--area-threshold 0.01" for less sensitivity.
EXTRA_ARGS="${EXTRA_ARGS:-}"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

if ! command -v ffmpeg >/dev/null; then
  apt-get install -y ffmpeg
fi

curl -fsSL "${BASE_URL}/motion_cleanup.py" -o /usr/local/bin/motion_cleanup.py
chmod 755 /usr/local/bin/motion_cleanup.py

# Runs as root because MediaMTX (running as root) owns the recordings.
cat >/etc/systemd/system/motion-cleanup.service <<EOF
[Unit]
Description=Delete Pi camera recordings with no movement

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /usr/local/bin/motion_cleanup.py --dir ${RECORDINGS_DIR} ${EXTRA_ARGS}
Nice=19
IOSchedulingClass=idle
EOF

cat >/etc/systemd/system/motion-cleanup.timer <<EOF
[Unit]
Description=Check Pi camera recordings for movement every 5 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload

echo "Dry run - nothing is deleted yet:"
# shellcheck disable=SC2086
nice -n 19 /usr/bin/python3 /usr/local/bin/motion_cleanup.py --dir "${RECORDINGS_DIR}" --dry-run ${EXTRA_ARGS}

echo
echo "If those results look right, turn on automatic deletion with:"
echo "  sudo systemctl enable --now motion-cleanup.timer"
echo "Then watch it with: journalctl -u motion-cleanup -f"
