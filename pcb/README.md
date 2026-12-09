# Invisible Cam PCB

Target outline: **26.0 × 36.0 mm** (Rev A2), 2-layer, 1.6 mm FR-4 (or 0.8 mm if you want it thinner). Grew from 22×30 to fit a push-push microSD.

## What’s on the board

- `U1` ESP32-S3-MINI-1-N8R8 (or N16R8) — antenna along the short top edge
- `J1` USB-C 16-pin receptacle — power + native USB to the S3
- `J2` 24-pin 0.5 mm bottom-contact FPC — your OV3660 ribbon
- `J3` microSD push-push (SPI: CS42 / MOSI21 / SCK14 / MISO47 / CD41)
- `U2` 3.3 V LDO (AP2112K-3.3)
- `U3` 2.8 V LDO (XC6206P282 / ME6211C28 class)
- `U4` 1.5 V LDO (XC6206P152 class)
- Fuse, CC resistors, decoupling, BOOT + RST pads

No CH340. No ESP32-CAM footprint. Flash over USB-C.

## Rev A2 status

Board **outline, keepouts, courtyards, silk labels, netlist, and BOM** are in-repo (includes microSD).  
Before you order Gerbers: open the KiCad 8 project, drop in official footprints (`ESP32-S3-MINI-1`, USB-C 16P, FH12-24S-0.5 bottom-contact, microSD push-push, SOT-23 LDOs), wire from `netlist.md`, then DRC.

## Files

| File | Purpose |
| --- | --- |
| `invisible-cam/invisible-cam.kicad_pro` | KiCad 8 project |
| `invisible-cam/invisible-cam.kicad_sch` | Schematic design contract |
| `invisible-cam/invisible-cam.kicad_pcb` | 22×30 mm outline + courtyard floorplan |
| `bom.csv` | JLCPCB / DigiKey oriented BOM |
| `netlist.md` | Human-readable nets (source of truth for routing) |
| `preview/board-layout.svg` | Dimensioned floorplan |
| `preview/system-concept.svg` | Puck + brain + Tailscale / Discord flow |

## Fab notes (JLCPCB)

- Layers: 2
- Thickness: 1.6 mm (0.8 mm OK)
- Copper: 1 oz
- Finish: ENIG preferred (USB-C + FPC)
- Min hole: 0.2 mm
- Keep **3 mm copper-free** under the MINI antenna (hatched keepout in the PCB)
- FPC connector: bottom contact, contacts toward PCB, stiffener up

## Stack height

Rough assembled height without camera: module (~3.4 mm) + PCB + USB-C ~ **6–7 mm**. Camera lens sits remote on the flex.
