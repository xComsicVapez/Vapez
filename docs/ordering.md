# Ordering

## 1. PCB (JLCPCB / PCBWay)

- Upload Gerbers exported from `pcb/invisible-cam/` (KiCad → Fabrication Outputs).
- Upload `pcb/jlcpcb/InvisibleCam-A3-JLCPCB-Gerbers.zip` (see [jlcpcb-order.md](jlcpcb-order.md)).
- 2-layer, **40 × 50 mm**, ENIG, 1.6 mm (or 0.8 mm).
- Quantity: **5** for first spin.

## 2. Parts

See `pcb/bom.csv`. Critical:

| Item | Why |
| --- | --- |
| ESP32-S3-**MINI-1-N8R8** or **N16R8** | Must include **PSRAM** (`R8`) for OV3660 JPEG |
| 24-pin **bottom-contact** 0.5 mm FPC | Wrong contact side = no image |
| AP2112K-3.3 (or ≥600 mA 3.3 V LDO) | Wi‑Fi + camera current spikes |
| 2.8 V + 1.5 V LDOs | OV3660 rails (match your flex docs; some want 1.2 V core) |
| USB-C 16P | Power bank + flashing |
| microSD push-push + FAT32 card | Local snapshots / clips |

## 3. You already own

- OV3660 3 MP / 68° / 75 mm ribbon
- USB power bank (5 V, prefer 2 A)

## 4. Optional

- 3D print `mechanical/lens-puck.scad` in matte black PLA/PETG
- Short USB-C cable or right-angle adapter for tight hides
