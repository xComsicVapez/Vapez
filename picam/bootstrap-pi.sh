#!/usr/bin/env bash
# Rebuilds the full picam stack on a fresh Raspberry Pi OS install (after the SD card is replaced).
# Prerequisites: Tailscale is up with SSH, and this script is run as root on the Pi.
#
#   curl -fsSL https://raw.githubusercontent.com/xComsicVapez/Vapez/cursor/hubble-bridge-86a4/picam/bootstrap-pi.sh \
#     | sudo BRANCH=cursor/hubble-bridge-86a4 bash
#
# Optional: copy /etc/hubble-bridge.json into place before this runs (mode 0600, owner pi)
# so the Hubble installer does not ask for the account password.
set -euo pipefail

BRANCH="${BRANCH:-cursor/hubble-bridge-86a4}"
BASE_URL="${BASE_URL:-https://raw.githubusercontent.com/xComsicVapez/Vapez/${BRANCH}/picam}"
SERVICE_USER="${SERVICE_USER:-pi}"
ENABLE_MOTION_TIMER="${ENABLE_MOTION_TIMER:-yes}"
INSTALL_HUBBLE="${INSTALL_HUBBLE:-yes}"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

if ! command -v tailscale >/dev/null; then
  echo "Install Tailscale first: curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up --ssh --hostname=picam-1" >&2
  exit 1
fi
if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  echo "User ${SERVICE_USER} does not exist. Create it (Raspberry Pi Imager usually creates pi) and re-run." >&2
  exit 1
fi

run_installer() {
  local name="$1"
  shift
  echo "==> ${name}"
  curl -fsSL "${BASE_URL}/${name}" | BRANCH="$BRANCH" BASE_URL="$BASE_URL" "$@" bash
}

run_installer install-mediamtx.sh
run_installer install-recordings-web.sh
run_installer install-motion-cleanup.sh
if [[ "$ENABLE_MOTION_TIMER" == "yes" ]]; then
  systemctl enable --now motion-cleanup.timer
fi

if [[ "$INSTALL_HUBBLE" == "yes" ]]; then
  if [[ ! -s /etc/hubble-bridge.json ]]; then
    echo "No /etc/hubble-bridge.json yet — the Hubble installer will ask for the Hubble email and password."
  fi
  # Hubble installer is interactive when the config is missing; feed it from the existing file when present.
  run_installer install-hubble-bridge.sh
fi

TS_IP="$(tailscale ip -4 | head -n1 || true)"
echo
echo "Done. Check services:"
echo "  systemctl is-active mediamtx recordings-web hubble-bridge motion-cleanup.timer"
echo "Recordings page: http://${TS_IP:-<tailscale-ip>}:8080"
echo "Live Pi camera:  http://${TS_IP:-<tailscale-ip>}:8889/cam"
echo "Live Hubble:     rtsp://${TS_IP:-<tailscale-ip>}:8554/hubble"
