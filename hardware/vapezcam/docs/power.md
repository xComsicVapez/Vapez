# Power architecture

## Input

- Connector: USB-C receptacle, **5 V only** (CC resistors 5.1 kΩ to GND on both CC1/CC2 for UFP sink)
- Protection: 2.5 A PTC or eFuse → bidirectional TVS on VBUS → ferrite bead into `+5V_SYS`
- Bulk: ≥ 220 µF low-ESR electrolytic or polymer near CM4 `+5V` cluster + 10 µF / 0.1 µF ceramics

## Rails

| Net | Source | Use |
| --- | --- | --- |
| `+5V_SYS` | USB-C after protection | CM4 pins 77/79/81/83/85/87 |
| `CM4_3V3` | CM4 internal (pins 84/86) | GPIO_VREF, camera CSI_3V3 via ferrite, SD VDD, LEDs |
| `CM4_1V8` | CM4 internal (pins 88/90) | unused externally (do not load heavily) |
| `CSI_3V3` | `CM4_3V3` → 120–600 Ω @ 100 MHz ferrite → 0.1 µF + 10 µF | FPC pin 22 |
| `SD_3V3` | `CM4_3V3` direct | microSD VDD |

## Critical ties

- `GPIO_VREF` (pin 78) **must** tie to `CM4_3V3` (not floating)
- Leave `SD_VDD_OVERRIDE` (pin 73) **unconnected** for 3.3 V SD signalling
- `SD_PWR_ON` (pin 75): leave NC when SD is hard-wired to 3.3 V (boot always powered). Optional: load switch + 100 kΩ pull-up for future power gating experiments
- `GLOBAL_EN` (pin 99): pull high to `+5V_SYS` through 10 kΩ (or tie to 5 V) so the module runs when USB is plugged in
- `WiFi_nDisable` / `BT_nDisable`: leave floating or pull high to enable radios (default enable)

## Camera soft power

`Camera_GPIO` → FPC `CAM_IO0`. When software deasserts camera enable, the Cam Module 3 support circuitry powers down (~tens of mW saved when streaming is idle). Prefer this over cutting `CSI_3V3` hard without sequencing.

## Efficiency choices vs CM4IO

1. No 12 V → 5 V buck (feed 5 V directly)
2. No PCIe 3.3 V regulator
3. No HDMI 5 V current-limit switches
4. No Ethernet magnetics bias
5. Single camera path only
