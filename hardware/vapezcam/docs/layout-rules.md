# Layout rules — minimal 55×40 mm

## Outline

- **Exact CM4 silhouette:** 55.0 × 40.0 mm, 1.6 mm thick, ENIG
- Origin at CM4 footprint origin; Edge.Cuts coincides with CM4 fab outline
- Four CM4 M2.5 holes only — no extra mounting holes

## Edge connector budget (no interior waste)

| Part | Edge | Notes |
| --- | --- | --- |
| USB-C mid-mount | short edge near USB pads | Body sits on board; shell may flush to Edge.Cuts |
| microSD push-push | opposite short edge or long edge near SD pads | Card ejects off-board; socket stays inside outline |
| Cam FPC 22-pin 0.5 mm | long edge nearest CAM1 | Cable exits off-board |
| BOOT tactile | beside USB-C | 3×4 mm or smaller; no panel wasted |

## Stackup (4-layer)

| Layer | Use |
| --- | --- |
| L1 | Components, CSI escapes, USB |
| L2 | Solid GND |
| L3 | `+5V_SYS` / `CM4_3V3` pours |
| L4 | Leftover signals + GND |

Verify **100 Ω** CSI and **90 Ω** USB differential with the fab calculator.

## CSI

- Escape CAM1 immediately to FPC — shortest possible
- Intra-pair match ≤ 0.15 mm
- Ground stitch along pair corridor
- No plane splits under pairs

## Antenna

- Honor CM4 WiFi/BT copper keepouts; do not flood GND under antenna region
- Do not place metal connectors in the keepout

## Density

- Passives 0402 / 0201 where rated
- No silkscreen art that forces larger outline
- LEDs: two 0402 max (PWR + ACT), or omit ACT and use software-only status over SSH
