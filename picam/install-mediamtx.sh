#!/usr/bin/env bash
# Installs MediaMTX and the Pi Camera Module 3 path (wide sensor mode → 1280x720 @ 25 fps).
# Recordings go to /home/pi/recordings/<path>/ and are deleted after 1 day.
set -euo pipefail

SERVICE_USER="${SERVICE_USER:-pi}"
RECORDINGS_ROOT="${RECORDINGS_ROOT:-/home/pi/recordings}"
MEDIAMTX_BIN=/usr/local/bin/mediamtx
MEDIAMTX_CONFIG=/usr/local/etc/mediamtx.yml

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg curl >/dev/null

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
arch="$(uname -m)"
case "$arch" in
  aarch64|arm64) mtx_arch=arm64 ;;
  armv7l|armhf) mtx_arch=armv7 ;;
  x86_64) mtx_arch=amd64 ;;
  *) echo "Unsupported architecture: $arch" >&2; exit 1 ;;
esac
url="$(curl -fsSL https://api.github.com/repos/bluenviron/mediamtx/releases/latest \
  | grep -o "https://[^\"]*linux_${mtx_arch}[^\"]*\\.tar\\.gz" | head -1)"
if [[ -z "$url" ]]; then
  echo "Could not find a MediaMTX release for linux_${mtx_arch}." >&2
  exit 1
fi
curl -fsSL "$url" -o "$tmp/mediamtx.tar.gz"
tar -xzf "$tmp/mediamtx.tar.gz" -C "$tmp"
install -m 755 "$tmp/mediamtx" "$MEDIAMTX_BIN"
mkdir -p /usr/local/etc "$RECORDINGS_ROOT/cam"
chown -R "$SERVICE_USER" "$RECORDINGS_ROOT"

if [[ ! -f "$MEDIAMTX_CONFIG" ]]; then
  cp "$tmp/mediamtx.yml" "$MEDIAMTX_CONFIG"
fi
cp "$MEDIAMTX_CONFIG" "${MEDIAMTX_CONFIG}.bak-before-cam" 2>/dev/null || true

python3 - "$MEDIAMTX_CONFIG" "$RECORDINGS_ROOT" <<'EOF'
import re, sys
path, recordings = sys.argv[1], sys.argv[2]
text = open(path, encoding="utf-8").read()
# Turn on fMP4 recording under the recordings root (one folder per MediaMTX path).
replacements = {
    r"(?m)^(  record: ).*$": r"\g<1>true",
    r"(?m)^(  recordPath: ).*$": rf"\g<1>{recordings}/%path/%Y-%m-%d_%H-%M-%S-%f",
    r"(?m)^(  recordFormat: ).*$": r"\g<1>fmp4",
    r"(?m)^(  recordPartDuration: ).*$": r"\g<1>1s",
    r"(?m)^(  recordSegmentDuration: ).*$": r"\g<1>10m",
    r"(?m)^(  recordDeleteAfter: ).*$": r"\g<1>1d",
}
for pattern, repl in replacements.items():
    text, n = re.subn(pattern, repl, text, count=1)
    if n != 1:
        sys.exit(f"Could not set {pattern} in {path}")
cam = (
    "  cam:\n"
    "    runOnInit: bash -c 'rpicam-vid -t 0 -n --mode 2304:1296:10:P --width 1280 --height 720"
    " --framerate 25 --bitrate 2000000 --intra 25 --inline --autofocus-mode continuous -o -"
    " | ffmpeg -hide_banner -loglevel warning -use_wallclock_as_timestamps 1 -f h264 -i -"
    " -c copy -f rtsp -rtsp_transport tcp rtsp://localhost:$RTSP_PORT/$MTX_PATH'\n"
    "    runOnInitRestart: yes\n"
)
if re.search(r"(?m)^  cam:", text):
    text = re.sub(
        r"(?ms)^  cam:.*?(?=^  [A-Za-z_]|^all_others:|\Z)",
        cam,
        text,
        count=1,
    )
else:
    marker = "\n  all_others:"
    if marker not in text and "\npaths:" not in text:
        sys.exit("Could not find paths: in " + path)
    if marker in text:
        text = text.replace(marker, "\n" + cam.rstrip("\n") + marker, 1)
    else:
        text = text.rstrip() + "\n" + cam
open(path, "w", encoding="utf-8").write(text)
EOF

cat >/etc/systemd/system/mediamtx.service <<EOF
[Unit]
Description=MediaMTX
Wants=network-online.target
After=network-online.target

[Service]
ExecStart=${MEDIAMTX_BIN} ${MEDIAMTX_CONFIG}
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable mediamtx >/dev/null
systemctl restart mediamtx

echo "MediaMTX installed. Pi camera path: rtsp://$(hostname -I | awk '{print $1}'):8554/cam"
echo "Recordings: ${RECORDINGS_ROOT}/cam"
