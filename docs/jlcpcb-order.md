# Order on JLCPCB

## Upload package

Zip (already built):

`pcb/jlcpcb/InvisibleCam-A3-JLCPCB-Gerbers.zip`

Also in the same folder:

| File | Use |
| --- | --- |
| `InvisibleCam-A3-JLCPCB-Gerbers.zip` | **PCB** cart → upload Gerber |
| `BOM-JLCPCB.csv` | SMT assembly BOM (optional) |
| `CPL-JLCPCB.csv` | SMT placement (optional) |
| `READY_STATUS.txt` | Agent preflight gate |
| `connectivity-report.txt` | Net pad counts |
| `drc-report.txt` / `drc-summary.txt` | KiCad DRC dump |

Regenerate anytime:

```bash
xvfb-run -a python3 scripts/generate_fab_board.py
```

## JLCPCB PCB settings

- Layers: **2**
- Size: **40 × 50 mm**
- Thickness: 1.6 mm (0.8 mm OK)
- Surface finish: **ENIG** (USB-C + FPC)
- Remove order number: Yes (or put in silk)
- Via: tented preferred

## What was tested here (no physical board)

| Check | Result |
| --- | --- |
| All design nets ≥2 pads | Pass |
| Copper clearance / board-edge copper DRC | Pass (latest generate) |
| Gerber + Excellon zip produces | Pass |
| Firmware `pio run` | Pass |
| Power-on / OV3660 image / Tailscale on hardware | **Not possible until you fab** |

Remaining DRC noise (silk, courtyard overlap, solder-mask aperture warnings, library footprint metadata) should be cleaned in KiCad GUI if you want a pristine first spin — open `pcb/invisible-cam/invisible-cam.kicad_pcb`, add a real GND pour, tidy silk, re-export.

## After the boards arrive

1. Inspect USB-C / FPC / module solder joints  
2. 5 V in → ~3.3 / 2.8 / 1.5 V rails  
3. Flash firmware over USB-C  
4. Seat OV3660 flex (contacts down)  
5. `/stream` then Tailscale / Discord path  

Order **5 pcs** first. Do not buy 50 until one board streams.
