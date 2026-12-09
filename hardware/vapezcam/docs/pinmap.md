# Critical pin map

Signal names follow the CM4 datasheet. Connector pin numbers are board-side.

## USB-C → CM4

| USB-C | Net | CM4 pin |
| --- | --- | --- |
| VBUS | `+5V_SYS` (via fuse/TVS/ferrite) | 77, 79, 81, 83, 85, 87 |
| GND | `GND` | multiple GND pins |
| D+ | `USB_DP` | CM4 USB_OTG_DP (pin 104) |
| D− | `USB_DM` | CM4 USB_OTG_DM (pin 103) |
| CC1/CC2 | 5.1 kΩ to GND each | — |

## CAM1 → 22-pin FPC (Camera Module 3 / Zero style)

| FPC pin | Name | CM4 signal | CM4 pin |
| ---: | --- | --- | ---: |
| 1 | GND | GND | — |
| 2 | CAM_DN0 | CAM1_D0_N | 115 |
| 3 | CAM_DP0 | CAM1_D0_P | 117 |
| 4 | GND | GND | — |
| 5 | CAM_DN1 | CAM1_D1_N | 121 |
| 6 | CAM_DP1 | CAM1_D1_P | 123 |
| 7 | GND | GND | — |
| 8 | CAM_CN | CAM1_C_N | 127 |
| 9 | CAM_CP | CAM1_C_P | 129 |
| 10 | GND | GND | — |
| 11 | CAM_DN2 | CAM1_D2_N | 133 |
| 12 | CAM_DP2 | CAM1_D2_P | 135 |
| 13 | GND | GND | — |
| 14 | CAM_DN3 | CAM1_D3_N | 139 |
| 15 | CAM_DP3 | CAM1_D3_P | 141 |
| 16 | GND | GND | — |
| 17 | CAM_IO0 | Camera_GPIO | 97 |
| 18 | CAM_IO1 | NC (or GPIO if needed) | — |
| 19 | GND | GND | — |
| 20 | SCL | SCL0 | 80 |
| 21 | SDA | SDA0 | 82 |
| 22 | 3V3 | CSI_3V3 | via ferrite from 84/86 |

## microSD (CM4Lite)

| SD pad | CM4 signal | CM4 pin |
| --- | --- | ---: |
| CLK | SD_CLK | 57 |
| CMD | SD_CMD | 62 |
| DAT0 | SD_DAT0 | 63 |
| DAT1 | SD_DAT1 | 67 |
| DAT2 | SD_DAT2 | 69 |
| DAT3 | SD_DAT3 | 61 |
| VDD | SD_3V3 | from CM4_3V3 |
| VSS | GND | — |
| CD | optional to GPIO | — |

DAT4–DAT7 unused for SD (eMMC-width only). Leave CM4 SD_DAT4–7 unconnected.

## Control

| Function | CM4 pin | Board |
| --- | ---: | --- |
| GPIO_VREF | 78 | tie to CM4_3V3 |
| GLOBAL_EN | 99 | 10 kΩ to +5V_SYS |
| nRPIBOOT | 93 | BOOT button to GND |
| RUN_PG | 92 | LED optional / monitor |
| PI_LED_nPWR | 95 | PWR LED (active low) |
| Activity | GPIO via EEPROM/firmware | ACT LED (optional 0402) |
| USB_OTG_DP/DM | 104 / 103 | USB-C D+/D− (gadget serial + rpiboot) |

Remote commands: Tailscale SSH. Local commands: USB gadget serial on `ttyGS0`. No UART header (keeps outline at 55×40).
