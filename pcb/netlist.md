# Netlist (source of truth)

## Power

| Net | Members |
| --- | --- |
| `VBUS` | USB-C A4/A9/B4/B9 → F1 → node `VBUS_F` |
| `VBUS_F` | F1 out, C_bulk+, U2 VIN |
| `+3V3` | U2 VOUT, ESP32-S3 3V3 pins, U3 VIN, U4 VIN, pull-ups |
| `+2V8` | U3 VOUT, FPC AVDD (4), FPC DOVDD (11), RESET pull-up |
| `+1V5` | U4 VOUT, FPC DVDD (10) |
| `GND` | USB-C shields/GND, all LDO GNDs, module GND, FPC AGND/DGND, CC resistors |

## USB

| Net | Members |
| --- | --- |
| `USB_D+` | USB-C A6/B6 → ESP32-S3 GPIO20 (USB_D+) |
| `USB_D-` | USB-C A7/B7 → ESP32-S3 GPIO19 (USB_D-) |
| `CC1` | USB-C A5 → R_CC1 5.1 kΩ → GND |
| `CC2` | USB-C B5 → R_CC2 5.1 kΩ → GND |

## Control pads

| Net | Members |
| --- | --- |
| `BOOT` | Pad to GPIO0, 10 kΩ PU to 3V3; short to GND while reset to enter download |
| `EN` | Module EN, 10 kΩ PU to 3V3, 0.1 µF to GND; RST pad pulses EN low |

## Camera DVP

| FPC pin | Net | ESP32-S3 GPIO |
| ---: | --- | ---: |
| 1 | NC | — |
| 2 | GND | — |
| 3 | CAM_SDA | 4 |
| 4 | +2V8 | — |
| 5 | CAM_SCL | 5 |
| 6 | CAM_RESET | PU 10 kΩ to +2V8 (not to MCU) |
| 7 | CAM_VSYNC | 6 |
| 8 | CAM_PWDN | PD 10 kΩ to GND (not to MCU) |
| 9 | CAM_HREF | 7 |
| 10 | +1V5 | — |
| 11 | +2V8 | — |
| 12 | CAM_Y9 | 16 |
| 13 | CAM_XCLK | 15 |
| 14 | CAM_Y8 | 17 |
| 15 | GND | — |
| 16 | CAM_Y7 | 18 |
| 17 | CAM_PCLK | 13 |
| 18 | CAM_Y6 | 12 |
| 19 | CAM_Y2 | 11 |
| 20 | CAM_Y5 | 10 |
| 21 | CAM_Y3 | 9 |
| 22 | CAM_Y4 | 8 |
| 23 | NC | — |
| 24 | NC | — |

## Decoupling (minimum)

- 10 µF + 0.1 µF on `VBUS_F` near fuse
- 10 µF + 0.1 µF on `+3V3` at U2 and at module
- 2.2 µF + 0.1 µF on `+2V8` and `+1V5` near FPC
- Follow Espressif MINI reference for module capacitors if hand-placing extras
