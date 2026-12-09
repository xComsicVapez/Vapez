#!/usr/bin/env bash
# Pull Invisible Cam MJPEG into a local virtual camera for Discord.
# Linux (v4l2loopback) example. On Windows/macOS use OBS Browser Source instead.
set -euo pipefail

CAM_URL="${CAM_URL:-http://invisible-cam.local/stream}"
VDEV="${VDEV:-/dev/video10}"

if [[ ! -e "$VDEV" ]]; then
  echo "Missing $VDEV — load v4l2loopback first, e.g.:"
  echo "  sudo modprobe v4l2loopback devices=1 video_nr=10 card_label='InvisibleCam' exclusive_caps=1"
  exit 1
fi

echo "Bridging $CAM_URL → $VDEV"
exec ffmpeg -hide_banner -loglevel warning \
  -f mjpeg -i "$CAM_URL" \
  -f v4l2 -pix_fmt yuv420p "$VDEV"
