"""CM4 camera carrier: netlist, BOM and pin map generator.

A minimal Raspberry Pi Compute Module 4 carrier that does one job: run a
Pi camera (CSI1, 2-lane) plus an I2S MEMS microphone, powered from a USB-C
power bank. Run `python carrier.py` to regenerate everything in `out/`.
"""

import builtins
import csv
import re
import sys
from pathlib import Path

from skidl import (
    ERC,
    KICAD8,
    POWER,
    SKIDL,
    TEMPLATE,
    Net,
    Part,
    Pin,
    erc_logger,
    generate_netlist,
    reset,
)

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"

FP_R0402 = "Resistor_SMD:R_0402_1005Metric"
FP_C0402 = "Capacitor_SMD:C_0402_1005Metric"
FP_C0805 = "Capacitor_SMD:C_0805_2012Metric"
FP_C1206 = "Capacitor_SMD:C_1206_3216Metric"
FP_LED = "LED_SMD:LED_0603_1608Metric"
# Built locally by fetch_cm4_footprint.sh from Raspberry Pi's CM4IO package.
FP_CM4_J1 = "CM4Carrier:CM4_DF40_J1_pins1-100"
FP_CM4_J2 = "CM4Carrier:CM4_DF40_J2_pins101-200"

T = Pin.types
# Repeated power pins on one connector would trip ERC's "power-out to
# power-out" rule, so module power pins are passive and the nets are driven
# explicitly with `net.drive = POWER`.
PIN_TYPES = {
    "power_in": T.PASSIVE,
    "power_out": T.PASSIVE,
    "input": T.INPUT,
    "output": T.OUTPUT,
    "bidirectional": T.BIDIR,
    "open_collector": T.OPENCOLL,
    "passive": T.PASSIVE,
}

# CM4 pins this board uses, by datasheet pin number.
CM4_PWR_5V = [77, 79, 81, 83, 85, 87]
CM4_3V3_OUT = [84, 86]
CM4_GPIO_VREF = 78
CM4_SCL0 = 80
CM4_SDA0 = 82
CM4_RUN_PG = 92
CM4_NRPIBOOT = 93
CM4_CAMERA_GPIO = 97
CM4_USB_N = 103
CM4_USB_P = 105
CM4_LED_ACT = 21
CM4_GPIO17 = 50  # stream status LED
CM4_GPIO18 = 49  # PCM_CLK -> mic SCK
CM4_GPIO19 = 26  # PCM_FS  -> mic WS
CM4_GPIO20 = 27  # PCM_DIN <- mic SD
CM4_CAM1 = {
    "D0_N": 115,
    "D0_P": 117,
    "D1_N": 121,
    "D1_P": 123,
    "C_N": 127,
    "C_P": 129,
}

# Raspberry Pi 15-way, 1.0 mm camera connector (same as Pi 4 / Pi 3).
CAM_PINOUT = {
    1: "GND",
    2: "D0_N",
    3: "D0_P",
    4: "GND",
    5: "D1_N",
    6: "D1_P",
    7: "GND",
    8: "C_N",
    9: "C_P",
    10: "GND",
    11: "IO0",
    12: "IO1",
    13: "SCL",
    14: "SDA",
    15: "3V3",
}


def load_cm4_pins():
    with open(HERE / "cm4_pins.csv", newline="") as f:
        return [(int(r["pin"]), r["name"], r["type"]) for r in csv.DictReader(f)]


def _template(name, ref_prefix, pins, footprint=None):
    return Part(
        tool=SKIDL,
        name=name,
        ref_prefix=ref_prefix,
        dest=TEMPLATE,
        footprint=footprint,
        pins=[Pin(num=str(n), name=nm, func=f) for n, nm, f in pins],
    )


def _two_pin(name, prefix, a, b, fp):
    return _template(name, prefix, [(1, a, T.PASSIVE), (2, b, T.PASSIVE)], fp)


def _templates():
    t = {
        "R": _two_pin("R", "R", "1", "2", FP_R0402),
        "C": _two_pin("C", "C", "1", "2", FP_C0402),
        "LED": _two_pin("LED", "D", "K", "A", FP_LED),
        "SW": _two_pin("SW_Push", "SW", "1", "2", "Button_Switch_SMD:SW_SPST_PTS810"),
        "TVS": _two_pin("D_TVS", "D", "K", "A", "Diode_SMD:D_SMB"),
    }
    t["ESD"] = _template(
        "USBLC6-2SC6",
        "U",
        [
            (1, "IO1", T.PASSIVE),
            (2, "GND", T.PASSIVE),
            (3, "IO2", T.PASSIVE),
            (4, "IO2", T.PASSIVE),
            (5, "VBUS", T.PASSIVE),
            (6, "IO1", T.PASSIVE),
        ],
        "Package_TO_SOT_SMD:SOT-23-6",
    )
    t["USBC"] = _template(
        "USB_C_Receptacle_USB2.0",
        "J",
        [
            ("A1", "GND", T.PASSIVE),
            ("A12", "GND", T.PASSIVE),
            ("B1", "GND", T.PASSIVE),
            ("B12", "GND", T.PASSIVE),
            ("A4", "VBUS", T.PASSIVE),
            ("A9", "VBUS", T.PASSIVE),
            ("B4", "VBUS", T.PASSIVE),
            ("B9", "VBUS", T.PASSIVE),
            ("A5", "CC1", T.BIDIR),
            ("B5", "CC2", T.BIDIR),
            ("A6", "DP1", T.BIDIR),
            ("B6", "DP2", T.BIDIR),
            ("A7", "DN1", T.BIDIR),
            ("B7", "DN2", T.BIDIR),
            ("A8", "SBU1", T.BIDIR),
            ("B8", "SBU2", T.BIDIR),
            ("SH", "SHIELD", T.PASSIVE),
        ],
        "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
    )
    t["CAM"] = _template(
        "Pi_Camera_15p",
        "J",
        [(n, nm, T.PASSIVE) for n, nm in CAM_PINOUT.items()] + [("MP", "MP", T.PASSIVE)],
        "Connector_FFC-FPC:JUSHUO_AFA07-S15FCA-00_1x15-1MP_P1.0mm_Horizontal",
    )
    t["MIC"] = _template(
        "ICS-43434",
        "U",
        [
            (1, "WS", T.INPUT),
            (2, "LR", T.INPUT),
            (3, "GND", T.PWRIN),
            (4, "SCK", T.INPUT),
            (5, "VDD", T.PWRIN),
            (6, "SD", T.TRISTATE),
        ],
        "Sensor_Audio:InvenSense_ICS-43434-6_3.5x2.65mm",
    )
    cm4 = load_cm4_pins()
    t["CM4_J1"] = _template(
        "CM4_DF40_1-100",
        "J",
        [(n, nm, PIN_TYPES[ty]) for n, nm, ty in cm4 if n <= 100],
        FP_CM4_J1,
    )
    t["CM4_J2"] = _template(
        "CM4_DF40_101-200",
        "J",
        [(n, nm, PIN_TYPES[ty]) for n, nm, ty in cm4 if n > 100],
        FP_CM4_J2,
    )
    return t


def _net(name, *pins):
    net = Net(name)
    net += pins
    return net


def _p(tmpl, value, lcsc, footprint=None, **kw):
    part = tmpl(value=value, tag=kw["ref"], **kw)
    if footprint:
        part.footprint = footprint
    part.fields["LCSC"] = lcsc
    return part


class CM4:
    """Both DF40 headers addressed by CM4 datasheet pin number."""

    def __init__(self, j1, j2):
        self.parts = (j1, j2)

    def __getitem__(self, num):
        return self.parts[0 if num <= 100 else 1][str(num)]

    @property
    def pins(self):
        return [p for part in self.parts for p in part.pins]


def build():
    """Instantiate every part and wire the nets."""
    t = _templates()

    vbus = Net("VBUS")
    gnd = Net("GND")
    v3 = Net("+3V3")
    for n in (vbus, gnd, v3):
        n.drive = POWER

    # --- CM4 module (two DF40 receptacles) --------------------------------
    j1 = _p(t["CM4_J1"], "DF40C-100DS-0.4V(51)", "C597931", ref="J1")
    j2 = _p(t["CM4_J2"], "DF40C-100DS-0.4V(51)", "C597931", ref="J2")
    cm4 = CM4(j1, j2)

    for pin in cm4.pins:
        if pin.name == "GND":
            gnd += pin
    for n in CM4_PWR_5V:
        vbus += cm4[n]
    for n in CM4_3V3_OUT:
        v3 += cm4[n]
    v3 += cm4[CM4_GPIO_VREF]  # 3.3 V GPIO bank

    # --- USB-C power + rpiboot data --------------------------------------
    usb = _p(t["USBC"], "USB-C", "C165948", ref="J3")
    vbus += usb["A4"], usb["A9"], usb["B4"], usb["B9"]
    gnd += usb["A1"], usb["A12"], usb["B1"], usb["B12"], usb["SH"]
    # 5.1 k Rd on each CC: tells the power bank we are a sink (up to 3 A @ 5 V).
    for cc, net_name, ref in (("A5", "CC1", "R1"), ("B5", "CC2", "R2")):
        r = _p(t["R"], "5.1k", "C25905", ref=ref)
        _net(net_name, usb[cc], r[1])
        gnd += r[2]
    usb["A8"] += builtins.NC
    usb["B8"] += builtins.NC

    dp = _net("USB_DP", usb["A6"], usb["B6"], cm4[CM4_USB_P])
    dn = _net("USB_DN", usb["A7"], usb["B7"], cm4[CM4_USB_N])
    esd = _p(t["ESD"], "USBLC6-2SC6", "C7519", ref="U1")
    dp += esd[1], esd[6]
    dn += esd[3], esd[4]
    vbus += esd[5]
    gnd += esd[2]

    tvs = _p(t["TVS"], "SMBJ5.0A", "C2925436", ref="D1")
    vbus += tvs["K"]
    gnd += tvs["A"]
    for ref, val, lcsc, fp in (
        ("C1", "47uF 10V", "C96123", FP_C1206),
        ("C2", "22uF 25V", "C45783", FP_C0805),
        ("C3", "100nF", "C1525", None),
    ):
        c = _p(t["C"], val, lcsc, fp, ref=ref)
        vbus += c[1]
        gnd += c[2]

    # --- Camera (CSI1, 2 lanes) ------------------------------------------
    cam = _p(t["CAM"], "Pi Camera 15p 1mm", "C262721", ref="J4")
    for n, nm in CAM_PINOUT.items():
        if nm == "GND":
            gnd += cam[str(n)]
    gnd += cam["MP"]
    for sig, cm4pin in CM4_CAM1.items():
        _net("CAM1_" + sig, cam[sig], cm4[cm4pin])
    _net("SCL0", cam["SCL"], cm4[CM4_SCL0])
    _net("SDA0", cam["SDA"], cm4[CM4_SDA0])
    cam_io0 = _net("CAM_GPIO", cam["IO0"], cm4[CM4_CAMERA_GPIO])
    cam["IO1"] += builtins.NC
    v3 += cam["3V3"]
    # DNP: forces the camera enable high if Camera_GPIO is ever left unused.
    r_en = _p(t["R"], "0R", "C17168", ref="R3")
    r_en.fields["DNP"] = "1"
    cam_io0 += r_en[1]
    v3 += r_en[2]
    for ref, val, lcsc in (("C4", "10uF", "C7467116"), ("C5", "100nF", "C1525")):
        c = _p(t["C"], val, lcsc, ref=ref)
        v3 += c[1]
        gnd += c[2]

    # --- I2S MEMS microphone (ICS-43434, left channel) -------------------
    mic = _p(t["MIC"], "ICS-43434", "C5656610", ref="U2")
    v3 += mic["VDD"]
    gnd += mic["GND"], mic["LR"]
    _net("I2S_BCLK", mic["SCK"], cm4[CM4_GPIO18])
    _net("I2S_LRCLK", mic["WS"], cm4[CM4_GPIO19])
    i2s_din = _net("I2S_DIN", mic["SD"], cm4[CM4_GPIO20])
    r_sd = _p(t["R"], "100k", "C25741", ref="R4")  # SD tri-states for half of each frame
    i2s_din += r_sd[1]
    gnd += r_sd[2]
    c = _p(t["C"], "100nF", "C1525", ref="C6")
    v3 += c[1]
    gnd += c[2]

    # --- Buttons ---------------------------------------------------------
    sw_boot = _p(t["SW"], "BOOT", "C221895", ref="SW1")
    _net("nRPIBOOT", sw_boot[1], cm4[CM4_NRPIBOOT])
    gnd += sw_boot[2]

    sw_rst = _p(t["SW"], "RESET", "C221895", ref="SW2")
    r_rst = _p(t["R"], "220R", "C25091", ref="R5")
    _net("RUN_PG", cm4[CM4_RUN_PG], r_rst[1])
    _net("RST_SW", r_rst[2], sw_rst[1])
    gnd += sw_rst[2]

    # --- LEDs ------------------------------------------------------------
    r = _p(t["R"], "1k", "C11702", ref="R6")
    d = _p(t["LED"], "RED", "C2286", ref="D2")
    v3 += r[1]
    _net("LED_PWR_A", r[2], d["A"])
    gnd += d["K"]

    # CM4 activity pin is active-low open drain.
    r = _p(t["R"], "1k", "C11702", ref="R7")
    d = _p(t["LED"], "GREEN", "C12624", ref="D3")
    v3 += r[1]
    _net("LED_ACT_A", r[2], d["A"])
    _net("nLED_ACT", d["K"], cm4[CM4_LED_ACT])

    r = _p(t["R"], "1k", "C11702", ref="R8")
    d = _p(t["LED"], "GREEN", "C12624", ref="D4")
    _net("LED_STREAM", cm4[CM4_GPIO17], r[1])
    _net("LED_STREAM_A", r[2], d["A"])
    gnd += d["K"]

    for pin in cm4.pins:
        if not pin.is_connected():
            pin += builtins.NC

    return cm4


def write_bom(path):
    """JLCPCB assembly BOM (Comment, Designator, Footprint, LCSC Part #)."""
    groups = {}
    for part in builtins.default_circuit.parts:
        if part.fields.get("DNP") == "1":
            continue
        key = (part.value, part.footprint.split(":")[-1], part.fields.get("LCSC", ""))
        groups.setdefault(key, []).append(part.ref)

    def ref_key(ref):
        prefix = ref.rstrip("0123456789")
        return prefix, int(ref[len(prefix):])

    rows = sorted(
        ((k, sorted(v, key=ref_key)) for k, v in groups.items()),
        key=lambda kv: ref_key(kv[1][0]),
    )
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (value, fp, lcsc), refs in rows:
            w.writerow([value, ",".join(refs), fp, lcsc])


def write_pinmap(path):
    """Markdown table of every CM4 pin this board connects."""
    rows = []
    for net in builtins.default_circuit.nets:
        if net is builtins.NC or net.name == "GND":
            continue
        cm4_pins = [p for p in net.pins if p.part.ref in ("J1", "J2")]
        others = sorted(
            {f"{p.part.ref}.{p.num} ({p.name})" for p in net.pins if p.part.ref not in ("J1", "J2")}
        )
        for p in cm4_pins:
            rows.append((int(p.num), p.name, net.name, ", ".join(others)))
    with open(path, "w") as f:
        f.write("| CM4 pin | CM4 name | Net | Connects to |\n|---|---|---|---|\n")
        for num, name, net, other in sorted(rows):
            f.write(f"| {num} | {name} | {net} | {other} |\n")


def main():
    reset()
    build()
    OUT.mkdir(exist_ok=True)
    ERC()
    erc_errors = erc_logger.error.count
    netlist = OUT / "cm4-cam-carrier.net"
    generate_netlist(file_=str(netlist), tool=KICAD8)
    # Drop the timestamp so regenerating an unchanged design gives no diff.
    text = re.sub(r'\(date "[^"]*"\)', '(date "")', netlist.read_text())
    text = re.sub(r'"[^"]*?carrier\.py:(\d+)"', r'"carrier.py:\1"', text)
    netlist.write_text(text)
    write_bom(OUT / "bom_jlcpcb.csv")
    write_pinmap(OUT / "pinmap.md")
    return 1 if erc_errors else 0


if __name__ == "__main__":
    sys.exit(main())
