#!/usr/bin/env bash
# Installs the Hubble camera bridge as a systemd service and adds a "hubble" MediaMTX path that records it.
set -euo pipefail

BRANCH="${BRANCH:-master}"
BASE_URL="${BASE_URL:-https://raw.githubusercontent.com/xComsicVapez/Vapez/${BRANCH}/picam}"
INTEGRATION_VERSION="${INTEGRATION_VERSION:-0.1.2-beta.3}"
INTEGRATION_URL="https://github.com/jingle-jew/hubble-connected-home-assistant/archive/refs/tags/v${INTEGRATION_VERSION}.tar.gz"
SERVICE_USER="${SERVICE_USER:-pi}"
PORT="${PORT:-8655}"
CONFIG=/etc/hubble-bridge.json
LIB_DIR=/usr/local/lib/hubble-bridge
MEDIAMTX_CONFIG="${MEDIAMTX_CONFIG:-/usr/local/etc/mediamtx.yml}"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-aiohttp python3-cryptography ffmpeg >/dev/null

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$INTEGRATION_URL" | tar -xz -C "$tmp"
src="$(echo "$tmp"/*/custom_components/hubble_connected)"
rm -rf "$LIB_DIR/hubble_lib"
mkdir -p "$LIB_DIR/hubble_lib"
cp "$src"/{cloud,const,stream_bindings,discovery,identity,local,manual_orbweb,rtsp}.py "$LIB_DIR/hubble_lib/"
cp -r "$src/orbweb" "$LIB_DIR/hubble_lib/"
touch "$LIB_DIR/hubble_lib/__init__.py"
# The integration only looks up a few model codes on shared/subscription accounts; add the SkyVision AI Pro (0864).
sed -i 's/^_SUBSCRIPTION_LOOKUP_MODELS = frozenset({/&"0864", /' "$LIB_DIR/hubble_lib/cloud.py"
grep -q '"0864"' "$LIB_DIR/hubble_lib/cloud.py"
curl -fsSL "${BASE_URL}/hubble_bridge.py" -o "$LIB_DIR/hubble_bridge.py"

if [[ ! -s "$CONFIG" ]]; then
  if [[ -n "${HUBBLE_LOGIN:-}" && -n "${HUBBLE_PASSWORD:-}" ]]; then
    login="$HUBBLE_LOGIN"
    password="$HUBBLE_PASSWORD"
  elif [[ -t 0 ]]; then
    read -rp "Hubble account email: " login
    read -rsp "Hubble account password: " password
    echo
  else
    echo "Missing ${CONFIG}. Create it (mode 0600) or set HUBBLE_LOGIN and HUBBLE_PASSWORD." >&2
    exit 1
  fi
  umask 077
  python3 -c 'import json, sys; print(json.dumps({"login": sys.argv[1], "password": sys.argv[2]}))' \
    "$login" "$password" >"$CONFIG"
fi
chown "$SERVICE_USER" "$CONFIG"
chmod 600 "$CONFIG"

cat >/etc/systemd/system/hubble-bridge.service <<EOF
[Unit]
Description=Hubble camera RTSP bridge
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
User=${SERVICE_USER}
WorkingDirectory=${LIB_DIR}
ExecStart=/usr/bin/python3 ${LIB_DIR}/hubble_bridge.py --config ${CONFIG} --port ${PORT}
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
EOF

if ! grep -q '^  hubble:' "$MEDIAMTX_CONFIG"; then
  cp "$MEDIAMTX_CONFIG" "${MEDIAMTX_CONFIG}.bak-before-hubble"
  # MP4 can't hold the camera's G.711 audio, so it is converted to AAC; video is copied untouched.
  # The camera's own timestamps sometimes jump backwards, so frames are stamped with the Pi's clock
  # (the small audio jitter that causes is corrected by ffmpeg, so its warnings are not logged).
  python3 - "$MEDIAMTX_CONFIG" "$PORT" <<'EOF'
import sys
path, port = sys.argv[1], sys.argv[2]
block = (
    "  hubble:\n"
    "    runOnInit: bash -c 'ffmpeg -hide_banner -loglevel error -rtsp_transport tcp -use_wallclock_as_timestamps 1"
    f" -i rtsp://user:pass@127.0.0.1:{port}/blinkhd -c:v copy -c:a aac -b:a 32k"
    " -f rtsp -rtsp_transport tcp rtsp://localhost:$RTSP_PORT/$MTX_PATH'\n"
    "    runOnInitRestart: yes\n"
)
text = open(path, encoding="utf-8").read()
marker = "\n  all_others:"
if marker not in text:
    sys.exit("Could not find the all_others path in " + path)
open(path, "w", encoding="utf-8").write(text.replace(marker, "\n" + block.rstrip("\n") + marker, 1))
EOF
fi

systemctl daemon-reload
systemctl enable hubble-bridge >/dev/null
systemctl restart hubble-bridge
systemctl restart mediamtx

echo "Hubble camera: rtsp://$(tailscale ip -4 | head -n1):8554/hubble (recordings in /home/pi/recordings/hubble)"
