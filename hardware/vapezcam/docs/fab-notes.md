# Fabrication notes

## Board

- Size: **55.0 × 40.0 mm** (exact CM4 outline)
- Layers: **4**
- Thickness: 1.6 mm
- Finish: **ENIG** (required for DF40 fine pitch)
- Min track/space: 0.1 / 0.1 mm (prefer 0.09/0.09 if fab allows for DF40 escapes)
- Min via: 0.2 mm drill / 0.45 mm pad
- Impedance: request 100 Ω CSI diff + 90 Ω USB diff on L1 vs L2 GND

## Assembly

- Place Hirose DF40 sockets and CM4 first; verify seating height
- Camera FPC: bottom-contact FH12 orientation — confirm pin-1 vs silkscreen before SMT
- microSD: card inserts off the short edge; keep eject path clear in enclosure
- Do not underfill antenna keepout with metal or thick conformal coat

## Test

1. Continuity: `+5V_SYS` to CM4 5V pins, `GPIO_VREF` to `CM4_3V3`, CC resistors present
2. Seat CM4 Lite WiFi + blank SD; USB-C 5 V — PWR LED
3. Flash OS; enable gadget serial; login over USB
4. `rpicam-hello`; then Tailscale + SSH from another machine
