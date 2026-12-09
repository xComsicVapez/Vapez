# Architecture

## Product idea

Same *look* as those fingertip “button” Wi‑Fi cams: a tiny visible lens.  
Different *guts*: your **OV3660**, a custom **ESP32-S3** board you program yourself, and **Tailscale**.

```
┌──────────────┐  75 mm FPC   ┌──────────────────────────┐  USB-C   ┌────────────┐
│ Lens puck    │──────────────│ Brain PCB ~26×36 mm      │─────────│ Power bank │
│ (~18 mm Ø)   │              │ ESP32-S3-MINI-1-N8R8     │         └────────────┘
│ OV3660 glass │              │ microSD (SPI)            │
└──────────────┘              │ Arduino / PlatformIO     │
      ↑ hide board            │ MJPEG + Tailscale        │
      only puck shows         └────────────┬─────────────┘
                                           │ Wi-Fi / Tailscale
                                           ▼
                                    OBS → Discord cam
```

Those $25 AliExpress pucks are closed chips + vendor apps. You cannot flash them or run Tailscale. This design keeps the small visible part and gives you a real ESP32-class coding workflow.

## What you code

Board shows up like any ESP32-S3:

- **PlatformIO / Arduino IDE** — `firmware/` MJPEG web server
- **ESPHome** — `esphome/invisible-cam.yaml` (camera + Tailscale)
- **ESP-IDF** — same pins; optional MicroLink Tailscale client later

Flash over the board’s USB-C (native USB on the S3). No ESP32-CAM motherboard.

## Parts you already have

| Keep | Leave aside |
| --- | --- |
| OV3660 3 MP module + 75 mm ribbon | ESP32-CAM + MB dongle (optional bench spare only) |

## Why ESP32-S3-MINI (not the CAM board)

| | AliExpress button cam | ESP32-CAM kit | This PCB |
| --- | --- | --- | --- |
| Size of what you see | ~15–20 mm puck | whole module visible | ~18 mm lens puck |
| Camera quality | usually soft 720p-ish | OV2640 / OV3660 | your OV3660 |
| You write firmware | no | yes | yes (Arduino-style) |
| Tailscale | no | painful on classic ESP32 | ESPHome / MicroLink |
| Power | tiny cell / USB | USB on MB | USB-C power bank |
| Local storage | often tiny eMMC/TF | microSD on CAM | microSD on this PCB |

## microSD (SPI)

| Signal | GPIO | Notes |
| --- | ---: | --- |
| SCK | 14 | avoid OPI pins 33–37 |
| MOSI | 21 | |
| MISO | 47 | |
| CS | 42 | |
| CD | 41 | active low, 10 kΩ PU |

Firmware: `GET /sd/save` writes `/clips/IMG_#####.jpg`, `GET /sd/list` lists files. Format cards FAT32.

## Camera connector

24-pin 0.5 mm bottom-contact FPC (AI-Thinker / Freenove / MeshCam family) — matches the PengLixin-style OV3660 ribbon.

| Pin | Net | Pin | Net |
| ---: | --- | ---: | --- |
| 1 | NC | 13 | XCLK |
| 2 | AGND | 14 | Y8 |
| 3 | SDA | 15 | DGND |
| 4 | AVDD 2.8 V | 16 | Y7 |
| 5 | SCL | 17 | PCLK |
| 6 | RESET (PU 2.8 V) | 18 | Y6 |
| 7 | VSYNC | 19 | Y2 |
| 8 | PWDN (PD GND) | 20 | Y5 |
| 9 | HREF | 21 | Y3 |
| 10 | DVDD 1.5 V | 22 | Y4 |
| 11 | DOVDD 2.8 V | 23 | NC |
| 12 | Y9 | 24 | NC |

## GPIO map (`CAMERA_MODEL_ESP32S3_EYE`)

| Camera | GPIO | Camera | GPIO |
| --- | ---: | --- | ---: |
| XCLK | 15 | Y2 | 11 |
| PCLK | 13 | Y3 | 9 |
| VSYNC | 6 | Y4 | 8 |
| HREF | 7 | Y5 | 10 |
| SDA | 4 | Y6 | 12 |
| SCL | 5 | Y7 | 18 |
| | | Y8 | 17 |
| | | Y9 | 16 |
| PWDN / RESET | not wired to MCU (−1) | | |

USB: GPIO19 = D−, GPIO20 = D+.

## Stream profiles (corner of room → setup)

| Name | Size | Intent |
| --- | --- | --- |
| `detail` | 1600×1200 | max still clarity |
| `stream` | 1280×1024 | default Discord / OBS |
| `smooth` | 1280×720 | more FPS |

## Tailscale

1. ESPHome Tailscale component on-device (easiest)
2. MicroLink (ESP-IDF) if you want a fuller client
3. Subnet router on a home PC if you want the cam on LAN only

## Invisible install

1. Seat OV3660 glass in the 3D-printed puck (`mechanical/lens-puck.scad`)
2. Hide the 26×36 mm brain + power bank
3. Flex through a small hole; only the puck shows
