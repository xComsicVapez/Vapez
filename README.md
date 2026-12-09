# VapezCam

Minimal **55×40 mm** Raspberry Pi **CM4 Lite** carrier for **Camera Module 3**, **Tailscale**, and **USB-C** power — board outline matches the CM4 with **no spare PCB**.

## What you get

- Pi Camera Module 3 on **CAM1** (4-lane CSI) for quality imaging  
- **Tailscale SSH** to run commands from anywhere on your tailnet  
- **USB-C gadget serial** on the same connector as power (no UART header)  
- **microSD** boot (CM4 Lite)  
- Low power: no HDMI / Ethernet jack / PCIe / HAT area  

## Connect and run commands

| Path | How |
| --- | --- |
| Remote | `ssh user@$(tailscale ip -4)` after `tailscale up` |
| USB cable | `screen /dev/ttyACM0 115200` (gadget serial) |
| Recovery | Hold **BOOT**, use `rpiboot` |

Details: [`hardware/vapezcam/docs/access.md`](hardware/vapezcam/docs/access.md)

## Repo layout

```
hardware/vapezcam/   KiCad project, BOM, fab + layout docs
software/            OS config, Tailscale/SSH/gadget setup, camera helpers
mechanical/          Board preview SVG
tools/               Project generator
```

## Open in KiCad

```bash
python3 tools/generate_vapezcam.py   # refresh generated sheets/PCB/netlist if needed
# KiCad 7+: open hardware/vapezcam/vapezcam.kicad_pro
```

Schematic sheets document the full connection list; finish interactive CSI/USB routing in Pcbnew using [`docs/layout-rules.md`](hardware/vapezcam/docs/layout-rules.md) and [`docs/pinmap.md`](hardware/vapezcam/docs/pinmap.md).

## Hardware docs

- [Design](hardware/vapezcam/docs/design.md)  
- [Power](hardware/vapezcam/docs/power.md)  
- [Layout](hardware/vapezcam/docs/layout-rules.md)  
- [Fab](hardware/vapezcam/docs/fab-notes.md)  
- [BOM](hardware/vapezcam/bom/bom.csv)  

## Software

See [`software/README.md`](software/README.md).

```bash
sudo bash software/scripts/setup-vapezcam.sh
sudo tailscale up
vapezcam-snap /tmp/test.jpg
```

## Attribution

CM4IO footprints/symbols come from Raspberry Pi CM4 IO design-file lineage (see `hardware/vapezcam/THIRD_PARTY.md`).
