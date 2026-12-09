# VapezCam — minimal CM4 Lite camera node

Ultra-compact Raspberry Pi Compute Module 4 **Lite** carrier for **Camera Module 3**, **Tailscale SSH**, **microSD boot**, and efficient USB-C power. Board outline matches the CM4 module — **no spare PCB area**.

## Goals

| Goal | Implementation |
| --- | --- |
| Pi Cam Module 3 | Edge 22-pin 0.5 mm FPC on **CAM1** (4-lane CSI-2) |
| Image quality | Short CSI escapes, 100 Ω differential, ferrite-isolated `CSI_3V3` |
| Tailscale + remote commands | CM4 **WiFi** SKU + Tailscale SSH (and optional HTTPS cam API) |
| Local/console commands | Same USB-C port as power → USB gadget serial (`ttyGS0`) — **no UART header** |
| SD card | Push-push microSD on CM4Lite SDIO |
| Power | USB-C 5 V only; no HDMI / Ethernet / PCIe / HAT |
| Size | **55.0 × 40.0 mm** outline coincident with CM4 (connectors edge-mounted only) |

## Recommended module

- **CM4 Lite WiFi**, ≥2 GB RAM (e.g. `CM4102000`)
- Lite required for external microSD boot
- WiFi required for Tailscale without Ethernet silicon

## How you connect and run commands

1. **Anywhere (primary):** Tailscale SSH — `ssh vapezcam@100.x.y.z` after first-time auth
2. **USB cable to a laptop:** USB gadget serial on the same USB-C connector — `screen /dev/ttyACM0 115200` (host device name may vary)
3. First boot / recovery: hold **BOOT** (nRPIBOOT) and use `rpiboot` over USB-C

No debug pin header: that would force unused board area.

## Block diagram

```
 USB-C (5V + USB2 gadget/SSH bootstrap)
        │
   fuse + TVS + ferrite
        │
     +5V_SYS ──────── CM4 Lite 55×40
                         │
            ┌────────────┼────────────┐
            │            │            │
         CSI_3V3      SD_3V3        WiFi
            │            │            │
        Cam FPC       microSD     Tailscale SSH
        (edge)        (edge)      + commands
```

## Size policy (hard rule)

- Outline = CM4 mechanical **55.0 × 40.0 mm**
- Mounting holes = CM4’s four M2.5 holes only
- Parts allowed only if they fit in the CM4 shadow or as **edge connectors** (USB-C, FPC, microSD) with zero decorative margin
- No spare “breakout” zones, no HAT area, no antenna PCB extension beyond CM4 keepout

## Omitted on purpose

- HDMI, Ethernet magjack, PCIe, DSI, 40-pin HAT, UART header, barrel jack, fan header

## Software

See `/software`: Raspberry Pi OS Lite, libcamera/IMX708, Tailscale SSH, USB gadget serial, power governors.
