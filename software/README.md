# VapezCam software

Minimal OS image config for:

1. **Camera Module 3** quality (`libcamera` / `rpicam-*`, IMX708)
2. **Tailscale SSH** — run commands from anywhere on your tailnet
3. **USB-C gadget serial** — run commands over the same cable that powers the board
4. Low power defaults

## Flash

1. Raspberry Pi Imager → **Raspberry Pi OS Lite (64-bit)**
2. Hostname: `vapezcam`
3. Enable SSH (password or key)
4. Preconfigure WiFi for first boot (or join later over USB serial)
5. Copy contents of `config/` into the boot partition overrides as noted
6. Boot on VapezCam (CM4 Lite + microSD)

## First login paths

```bash
# A) USB cable to laptop (gadget serial — after setup script)
screen /dev/ttyACM0 115200

# B) Same LAN SSH (before Tailscale)
ssh vapezcam@vapezcam.local

# C) Tailscale (after `sudo bash scripts/setup-vapezcam.sh`)
ssh vapezcam@<100.x.y.z>
```

## Setup

```bash
sudo bash scripts/setup-vapezcam.sh
sudo tailscale up   # authenticate once
```

## Camera smoke test

```bash
rpicam-hello -t 2000
rpicam-still -o /tmp/test.jpg --autofocus-mode auto --hdr
rpicam-vid -t 5000 -o /tmp/test.h264 --width 1920 --height 1080 --framerate 30
```
