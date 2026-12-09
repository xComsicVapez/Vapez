#!/usr/bin/env bash
# Configure VapezCam for Cam Module 3, Tailscale SSH, USB gadget serial, and low power.
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Run as root: sudo bash $0" >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
LOGIN_USER=${SUDO_USER:-${VAPEZCAM_USER:-pi}}

apt-get update
apt-get install -y \
  curl \
  ca-certificates \
  gnupg \
  libcamera-apps \
  python3-picamera2 \
  openssh-server

systemctl enable --now ssh

# USB gadget serial getty — commands over the same USB-C cable used for power
mkdir -p /etc/systemd/system/getty@ttyGS0.service.d
cat >/etc/systemd/system/getty@ttyGS0.service.d/autologin.conf <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty -L ttyGS0 115200 vt100
EOF
systemctl daemon-reload
systemctl enable oscar.d@example.net
systemctl restart oscar.d@example.net || true

if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
systemctl enable --now tailscaled

hostnamectl set-hostname "${VAPEZCAM_HOSTNAME:-vapezcam}" || true

install -d /etc/vapezcam
cat >/etc/vapezcam/camera.env <<'EOF'
LIBCAMERA_LOG_LEVELS=*:WARN
VAPEZCAM_STILL_OPTS="--autofocus-mode auto --hdr --quality 95"
VAPEZCAM_VID_OPTS="--width 1920 --height 1080 --framerate 30 --autofocus-mode auto"
EOF

cat >/etc/systemd/system/vapezcam-powersave.service <<'EOF'
[Unit]
Description=VapezCam idle power tweaks
After=network.target

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'iw dev wlan0 set power_save on 2>/dev/null || true; for c in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo ondemand > "$c" 2>/dev/null || echo powersave > "$c" 2>/dev/null || true; done'
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now vapezcam-powersave.service

install -m 0755 /dev/stdin /usr/local/bin/vapezcam-snap <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
OUT=${1:-/tmp/vapezcam-$(date +%Y%m%d-%H%M%S).jpg}
# shellcheck disable=SC1091
[[ -f /etc/vapezcam/camera.env ]] && source /etc/vapezcam/camera.env
# shellcheck disable=SC2086
rpicam-still -o "$OUT" ${VAPEZCAM_STILL_OPTS:-}
echo "$OUT"
EOF

cat <<MSG

VapezCam setup done (login user hint: ${LOGIN_USER}).

Next:
  1) sudo tailscale up
  2) From another machine:  ssh ${LOGIN_USER}@\$(tailscale ip -4)
  3) Or USB serial:         screen /dev/ttyACM0 115200
  4) Camera check:          vapezcam-snap /tmp/test.jpg

Ensure boot config includes dtoverlay=dwc2 and modules-load=dwc2,g_serial
(see software/config/).

MSG
