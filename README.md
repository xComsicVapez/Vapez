# Invisible Cam

Fingertip-sized **lens puck** + tiny custom **ESP32-S3** brain you program yourself (Arduino / PlatformIO), with a **good OV3660** and **Tailscale** for Discord setup shots.

Looks like those ultra-mini Wi‑Fi button cams. Unlike them, you own the firmware.

## What you’re building

| Visible | Hidden |
| --- | --- |
| ~18 mm lens puck (your OV3660 glass) | 26×36 mm PCB: ESP32-S3-MINI-1-N8R8 |
| | USB-C → power bank |
| | microSD for local snapshots/clips |
| | Wi‑Fi + Tailscale + MJPEG |

The AliExpress ESP32-CAM board is **not** used. Only the OV3660 ribbon you ordered plugs into this PCB.

## Code it like an ESP32

```bash
cd firmware
# copy include/secrets.example.h → include/secrets.h and edit Wi‑Fi
pio run -t upload
pio device monitor
```

Or flash `esphome/invisible-cam.yaml` for camera + Tailscale in one YAML.

Stream URL: `http://<device-ip>/stream` (or the Tailscale `100.x` address).

## Discord

OBS pulls the MJPEG stream → **Virtual Camera** → Discord. Helpers in `host/`.

## Docs

- [Architecture](docs/architecture.md)
- [Order PCB + parts](docs/ordering.md)
- [Assemble](docs/assembly.md)
- [Discord / OBS](docs/discord-obs.md)
- [PCB](pcb/README.md)

## Layout

```
firmware/     PlatformIO Arduino-style MJPEG server
esphome/      Camera + Tailscale
pcb/          KiCad + BOM + floorplan
mechanical/   Lens puck (OpenSCAD)
host/         ffmpeg / go2rtc bridge
docs/
```
