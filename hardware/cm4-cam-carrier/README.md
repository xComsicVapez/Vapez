# CM4 camera carrier

A small Raspberry Pi Compute Module 4 carrier board that only does camera work:
one Pi camera on CSI1 (2 lanes), one I2S MEMS microphone, and USB-C power from a
power bank. It is built to be assembled by JLCPCB.

The CM4 has a hardware H.264 encoder (the CM5 and Pi 5 do not), so it can stream
Camera Module 3 at 1080p30 or 1536x864 at higher frame rates over Wi-Fi to
MediaMTX or Frigate.

```
 USB-C (power bank) ──┬─ TVS + 47u/22u/100n ──► CM4 +5V (6 pins)
   CC1/CC2: 5.1k Rd   └─ D+/D- ─ USBLC6 ESD ──► CM4 USB2 (rpiboot flashing)

 Pi camera 15p 1.0mm ◄─ CSI1 D0/D1/CLK, SDA0/SCL0, Camera_GPIO, CM4 3.3V
 ICS-43434 mic       ◄─ GPIO18 BCLK, GPIO19 LRCLK, GPIO20 DATA (PCM/I2S)
 BOOT button ─ nRPIBOOT     RESET button ─ 220R ─ RUN_PG
 LEDs: power (3.3V), activity (CM4 pin 21), stream (GPIO17)
```

## Files

| File | What it is |
|---|---|
| `carrier.py` | The design as SKiDL code. Run it to regenerate `out/`. |
| `cm4_pins.csv` | All 200 CM4 pins, taken from Raspberry Pi's official CM4IO KiCad symbol. |
| `out/cm4-cam-carrier.net` | KiCad netlist to import into the PCB editor. |
| `out/bom_jlcpcb.csv` | JLCPCB assembly BOM with LCSC part numbers. |
| `out/pinmap.md` | Every CM4 pin the board uses and what it connects to. |
| `fetch_cm4_footprint.sh` | Downloads the official CM4 footprint and splits it into J1/J2. |
| `check_footprints.py` | Checks every netlist pin exists on its footprint (KiCad 10.0.8 libraries). |
| `tests/` | pytest checks of ERC, key nets, BOM and that `out/` is up to date. |

## Regenerate and test

```bash
pip install -r requirements.txt
./fetch_cm4_footprint.sh          # builds lib/CM4Carrier.pretty
python carrier.py                 # ERC + writes out/
python -m pytest -q tests
python check_footprints.py
```

## Making the PCB (KiCad 10)

1. Run `./fetch_cm4_footprint.sh`, then in KiCad add `lib/CM4Carrier.pretty` as a
   footprint library named `CM4Carrier` (Preferences > Manage Footprint Libraries > Project).
2. Open the PCB editor and use File > Import > Netlist with `out/cm4-cam-carrier.net`.
3. Place **J1 and J2 at the same X/Y with the same rotation**. Each footprint keeps
   Raspberry Pi's original origin, so this puts the two DF40 headers at the exact
   CM4 spacing. J1 also carries the CM4 outline and the four M2.5 holes.
4. Board stack: 4 layers (signal / GND / power / signal), 1.6 mm.

Layout rules:

- CSI pairs (CAM1_D0, CAM1_D1, CAM1_C) and USB_DP/DN: 100 Ω differential (90 Ω for
  USB is also fine), skew within a pair under 0.15 mm, solid GND plane underneath,
  no vias if you can avoid them. Use JLCPCB's impedance calculator for the stack-up you pick.
- Keep the board clear of copper under and beside the CM4 Wi-Fi antenna corner, or
  use a CM4 with an external U.FL antenna (recommended inside an enclosure).
- The ICS-43434 is bottom-port: its footprint includes the sound hole through the PCB.
  Keep that hole clear of solder mask and paste on the back, and leave an opening in the case.
- Put C1/C2/D1 next to the USB-C connector and C3 next to the CM4 5 V pins.
- J4 is a bottom-contact FFC connector: the cable's exposed contacts face the PCB.

## Ordering from JLCPCB

1. Export Gerbers and drill files, and the component placement file (CPL).
2. Upload Gerbers, choose 4 layers and impedance control.
3. Choose PCBA, top side, upload `out/bom_jlcpcb.csv` and the CPL.
4. Check part rotation in JLCPCB's preview, especially J1/J2, J3, J4 and U2.
5. The CM4 itself is not assembled by JLCPCB: buy a CM4 with Wi-Fi and eMMC
   (for example CM4102032) and plug it in.

## Bring-up

1. Hold BOOT, plug USB-C into a PC, and flash Raspberry Pi OS Lite with `rpiboot`
   and Raspberry Pi Imager. Then power from the power bank.
2. In `/boot/firmware/config.txt`:

   ```
   camera_auto_detect=0
   dtoverlay=imx708          # Camera Module 3 on CSI1 (the CM4 default port)
   dtparam=i2s=on
   dtoverlay=googlevoicehat-soundcard   # generic I2S mic driver (or use an ics43432 overlay)
   ```

3. Test the camera with `rpicam-hello --list-cameras` and the mic with `arecord -l`.

## Notes

- SDA0/SCL0 already have 1.8 kΩ pull-ups inside the CM4, so the board adds none.
- The CM4 3.3 V output supplies up to 600 mA, which covers the camera, mic and LEDs.
- R3 (0 Ω, not fitted) can tie the camera enable high if Camera_GPIO is ever unused.
