#!/usr/bin/env python3
"""Generate VapezCam KiCad project, netlist, and mechanical preview."""

from __future__ import annotations

import csv
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT / "hardware" / "vapezcam"
MECH = ROOT / "mechanical"
ART = Path("/opt/cursor/artifacts")


def uid() -> str:
    return str(uuid.uuid4())


def write_lib_tables() -> None:
    (HW / "fp-lib-table").write_text(
        '(fp_lib_table\n  (lib (name "CM4IO")(type "KiCad")'
        '(uri "${KIPRJMOD}/libraries/CM4IO.pretty")(options "")(descr "CM4IO / RPi design files"))\n)\n'
    )
    (HW / "sym-lib-table").write_text(
        '(sym_lib_table\n  (lib (name "CM4IO")(type "KiCad")'
        '(uri "${KIPRJMOD}/libraries/CM4IO.kicad_sym")(options "")(descr "CM4IO symbols"))\n)\n'
    )


def write_project() -> None:
    # Minimal KiCad 7 project file
    (HW / "vapezcam.kicad_pro").write_text(
        """{
  "board": {
    "design_settings": {
      "defaults": {
        "board_outline_line_width": 0.1,
        "copper_line_width": 0.2,
        "copper_text_size_h": 1.0,
        "copper_text_size_v": 1.0
      },
      "diff_pair_dimensions": [
        { "gap": 0.2, "via_gap": 0.25, "width": 0.2 }
      ],
      "rules": {
        "min_clearance": 0.1,
        "min_track_width": 0.1,
        "min_via_diameter": 0.45,
        "min_via_drill": 0.2
      },
      "track_widths": [ 0.1, 0.15, 0.2, 0.25, 0.3, 0.5 ],
      "via_dimensions": [ { "diameter": 0.45, "drill": 0.2 } ]
    }
  },
  "meta": {
    "filename": "vapezcam.kicad_pro",
    "version": 1
  },
  "sheets": [
    ["vapezcam.kicad_sch", "Root"],
    ["sheets/power.kicad_sch", "Power"],
    ["sheets/cm4.kicad_sch", "CM4"],
    ["sheets/camera.kicad_sch", "Camera"],
    ["sheets/storage_usb.kicad_sch", "StorageUSB"]
  ],
  "text_variables": {
    "BOARD_NAME": "VapezCam",
    "BOARD_SIZE": "55x40mm"
  }
}
"""
    )


def sch_header(title: str) -> str:
    return f"""(kicad_sch (version 20230121) (generator eeschema)
  (uuid "{uid()}")
  (paper "A4")
  (title_block
    (title "{title}")
    (date "2026-12-09")
    (rev "A")
    (company "Vapez")
    (comment 1 "Minimal CM4 Lite Cam3 + Tailscale SSH carrier")
    (comment 2 "55.0 x 40.0 mm — outline = CM4")
    (comment 3 "CM4IO library: Raspberry Pi design files / CC BY template lineage")
  )
"""


def write_root_sch() -> None:
    sheets = [
        ("Power", "sheets/power.kicad_sch", 40, 40),
        ("CM4", "sheets/cm4.kicad_sch", 100, 40),
        ("Camera", "sheets/camera.kicad_sch", 40, 100),
        ("StorageUSB", "sheets/storage_usb.kicad_sch", 100, 100),
    ]
    body = [sch_header("VapezCam Root"), "  (lib_symbols)\n"]
    for name, path, x, y in sheets:
        body.append(
            f"""  (sheet (at {x} {y}) (size 45.72 30.48)
    (stroke (width 0.1524) (type solid) (color 132 0 132 1))
    (fill (color 0 0 0 0.0000))
    (uuid "{uid()}")
    (property "Sheetname" "{name}" (at {x} {y - 0.6} 0)
      (effects (font (size 1.27 1.27)) (justify left bottom))
    )
    (property "Sheetfile" "{path}" (at {x} {y + 31.1} 0)
      (effects (font (size 1.27 1.27)) (justify left top))
    )
  )
"""
        )
    body.append(
        f"""  (text "VapezCam 55x40mm CM4 Lite camera node — Tailscale SSH + USB-C serial — Cam3 on CAM1 — microSD boot"
    (at 25.4 160 0) (effects (font (size 1.5 1.5)) (justify left top))
    (uuid "{uid()}")
  )

  (sheet_instances
    (path "/" (page "1"))
  )
)
"""
    )
    (HW / "vapezcam.kicad_sch").write_text("".join(body))


def write_text_sheet(name: str, filename: str, lines: list[str]) -> None:
    text = "\\n".join(lines)
    content = (
        sch_header(f"VapezCam — {name}")
        + "  (lib_symbols)\n"
        + f"""  (text "{text}"
    (at 25.4 25.4 0)
    (effects (font (size 1.5 1.5)) (justify left top))
    (uuid "{uid()}")
  )
  (sheet_instances
    (path "/" (page "1"))
  )
)
"""
    )
    (HW / "sheets" / filename).write_text(content)


def write_schematic_sheets() -> None:
    write_text_sheet(
        "Power",
        "power.kicad_sch",
        [
            "USB-C J1 VBUS -> F1 PTC 2.5A -> D1 TVS -> FB1 -> +5V_SYS",
            "+5V_SYS -> CM4 pins 77 79 81 83 85 87",
            "R_CC1 R_CC2 = 5.1k to GND (UFP sink)",
            "R_GE 10k: GLOBAL_EN (99) to +5V_SYS",
            "GPIO_VREF (78) tied to CM4_3V3 (84/86)",
            "C_BULK 220uF + 4x10uF on +5V_SYS near CM4",
            "FB2 + 10uF/0.1uF: CM4_3V3 -> CSI_3V3",
            "SD_3V3 = CM4_3V3 direct (SD always powered for boot)",
            "LED_PWR on PI_LED_nPWR via 1k",
        ],
    )
    write_text_sheet(
        "CM4",
        "cm4.kicad_sch",
        [
            "Module1 = ComputeModule4-CM4 (CM4IO lib)",
            "Footprint CM4IO:Raspberry-Pi-4-Compute-Module",
            "Mating: 2x DF40C-100DS-0.4V(51)",
            "SKU: CM4 Lite WiFi >=2GB RAM",
            "WiFi_nDisable / BT_nDisable: leave open (enabled)",
            "SD_VDD_OVERRIDE: NC",
            "Antenna keepouts per CM4 datasheet — no copper flood",
            "Unused: HDMI PCIe ETH DSI HAT pins — NC",
        ],
    )
    write_text_sheet(
        "Camera",
        "camera.kicad_sch",
        [
            "J2 = FH12-22S-0.5SH Camera Module 3 FPC",
            "CAM1_D0_N/P -> FPC 2/3 (CM4 115/117)",
            "CAM1_D1_N/P -> FPC 5/6 (121/123)",
            "CAM1_C_N/P  -> FPC 8/9 (127/129)",
            "CAM1_D2_N/P -> FPC 11/12 (133/135)",
            "CAM1_D3_N/P -> FPC 14/15 (139/141)",
            "Camera_GPIO  -> FPC 17 CAM_IO0 (97)",
            "SCL0/SDA0    -> FPC 20/21 (80/82)",
            "CSI_3V3      -> FPC 22",
            "Route 100 ohm diff; intra-pair <=0.15mm; shortest escape",
        ],
    )
    write_text_sheet(
        "Storage + USB",
        "storage_usb.kicad_sch",
        [
            "J3 microSD: CLK CMD DAT0-3 VDD=SD_3V3",
            "CM4: 57 CLK, 62 CMD, 63 DAT0, 67 DAT1, 69 DAT2, 61 DAT3",
            "USB: J1 D+/D- -> ESD -> CM4 USB_OTG_DP/DM (104/103)",
            "SW1 BOOT: nRPIBOOT (93) to GND (momentary)",
            "No UART header — commands via Tailscale SSH + USB gadget serial",
            "dtoverlay=dwc2 + g_serial / libcomposite (see /software)",
        ],
    )


def write_netlist_csv() -> None:
    nets = [
        ("+5V_SYS", "J1.VBUS via F1/D1/FB1", "CM4.77,79,81,83,85,87", "Power"),
        ("GND", "J1.GND", "CM4 GNDs, J2 GNDs, J3 VSS", "Power"),
        ("CM4_3V3", "CM4.84,86", "GPIO_VREF, SD_3V3, FB2 in", "Power"),
        ("CSI_3V3", "FB2 out", "J2.22", "Camera"),
        ("GPIO_VREF", "CM4.78", "CM4_3V3", "Power"),
        ("GLOBAL_EN", "CM4.99", "R_GE to +5V_SYS", "Power"),
        ("USB_DP", "J1.D+", "ESD, CM4.104", "USB"),
        ("USB_DM", "J1.D-", "ESD, CM4.103", "USB"),
        ("nRPIBOOT", "CM4.93", "SW1 to GND", "Boot"),
        ("CAM1_D0_N", "CM4.115", "J2.2", "CSI"),
        ("CAM1_D0_P", "CM4.117", "J2.3", "CSI"),
        ("CAM1_D1_N", "CM4.121", "J2.5", "CSI"),
        ("CAM1_D1_P", "CM4.123", "J2.6", "CSI"),
        ("CAM1_C_N", "CM4.127", "J2.8", "CSI"),
        ("CAM1_C_P", "CM4.129", "J2.9", "CSI"),
        ("CAM1_D2_N", "CM4.133", "J2.11", "CSI"),
        ("CAM1_D2_P", "CM4.135", "J2.12", "CSI"),
        ("CAM1_D3_N", "CM4.139", "J2.14", "CSI"),
        ("CAM1_D3_P", "CM4.141", "J2.15", "CSI"),
        ("Camera_GPIO", "CM4.97", "J2.17", "Camera"),
        ("SCL0", "CM4.80", "J2.20", "Camera"),
        ("SDA0", "CM4.82", "J2.21", "Camera"),
        ("SD_CLK", "CM4.57", "J3.CLK", "SD"),
        ("SD_CMD", "CM4.62", "J3.CMD", "SD"),
        ("SD_DAT0", "CM4.63", "J3.DAT0", "SD"),
        ("SD_DAT1", "CM4.67", "J3.DAT1", "SD"),
        ("SD_DAT2", "CM4.69", "J3.DAT2", "SD"),
        ("SD_DAT3", "CM4.61", "J3.DAT3", "SD"),
        ("SD_3V3", "CM4_3V3", "J3.VDD", "SD"),
        ("PI_LED_nPWR", "CM4.95", "LED_PWR via R", "Status"),
    ]
    path = HW / "bom" / "netlist.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["net", "from", "to", "group"])
        w.writerows(nets)


def write_pcb() -> None:
    """Minimal coincident CM4 outline with edge connector placeholders (KiCad 7).

    Footprint local silk is 40×55 mm; physical CM4 is the same 55×40 rectangle.
    Board Edge.Cuts = 40×55 so it coincides with CM4IO footprint silk.
    """
    # PCB axes: X=40 mm (module short side), Y=55 mm (module long side)
    w, h = 40.0, 55.0

    def ts() -> str:
        return uid()

    def gr_rect(x1, y1, x2, y2, layer, style="default") -> str:
        return (
            f'  (gr_rect (start {x1} {y1}) (end {x2} {y2}) '
            f'(stroke (width 0.1) (type {style})) (fill none) '
            f'(layer "{layer}") (tstamp {ts()}))'
        )

    def gr_text(text, x, y, layer, size=1.0, thick=0.15, angle=0) -> str:
        ang = f" {angle}" if angle else ""
        return (
            f'  (gr_text "{text}" (at {x} {y}{ang}) (layer "{layer}") (tstamp {ts()})\n'
            f"    (effects (font (size {size} {size}) (thickness {thick})))\n"
            "  )"
        )

    # Do not embed the legacy CM4 footprint body (old fp_arc angle syntax breaks KiCad 7).
    # Library footprint is available as CM4IO:Raspberry-Pi-4-Compute-Module — place at (3.5, 51.5).
    fp_embedded = "\n".join(
        [
            gr_text("U1 CM4IO:Raspberry-Pi-4-Compute-Module @ (3.5, 51.5)", 20, 30, "Cmts.User", 0.7, 0.1),
            gr_text("Add footprint from project CM4IO library in Pcbnew", 20, 32, "Cmts.User", 0.6, 0.1),
        ]
    )

    lines = [
        "(kicad_pcb (version 20221018) (generator pcbnew)",
        "  (general",
        "    (thickness 1.6)",
        "  )",
        '  (paper "A4")',
        "  (title_block",
        '    (title "VapezCam")',
        '    (date "2026-12-09")',
        '    (rev "A")',
        '    (comment 1 "Physical 55 x 40 mm — outline coincident with CM4")',
        '    (comment 2 "Edge: USB-C, Cam FPC, microSD — no spare area")',
        '    (comment 3 "Remote cmds: Tailscale SSH; local: USB gadget serial")',
        "  )",
        "  (layers",
        '    (0 "F.Cu" signal)',
        '    (1 "In1.Cu" signal)',
        '    (2 "In2.Cu" signal)',
        '    (31 "B.Cu" signal)',
        '    (32 "B.Adhes" user "B.Adhesive")',
        '    (33 "F.Adhes" user "F.Adhesive")',
        '    (34 "B.Paste" user)',
        '    (35 "F.Paste" user)',
        '    (36 "B.SilkS" user "B.Silkscreen")',
        '    (37 "F.SilkS" user "F.Silkscreen")',
        '    (38 "B.Mask" user)',
        '    (39 "F.Mask" user)',
        '    (40 "Dwgs.User" user "User.Drawings")',
        '    (41 "Cmts.User" user "User.Comments")',
        '    (42 "Eco1.User" user "User.Eco1")',
        '    (43 "Eco2.User" user "User.Eco2")',
        '    (44 "Edge.Cuts" user)',
        '    (45 "B.CrtYd" user "B.Courtyard")',
        '    (46 "F.CrtYd" user "F.Courtyard")',
        '    (47 "B.Fab" user)',
        '    (48 "F.Fab" user)',
        "  )",
        "  (setup",
        "    (pad_to_mask_clearance 0.05)",
        "  )",
        '  (net 0 "")',
        '  (net 1 "+5V_SYS")',
        '  (net 2 "GND")',
        '  (net 3 "CM4_3V3")',
        '  (net 4 "CSI_3V3")',
        '  (net 5 "USB_DP")',
        '  (net 6 "USB_DM")',
        gr_rect(0, 0, w, h, "Edge.Cuts"),
        gr_text("VapezCam", 20, 4, "F.SilkS", 1.4, 0.2),
        gr_text("55x40mm", 20, 51, "F.SilkS", 1.0, 0.15),
        gr_text("USB-C", 3, 27, "F.SilkS", 0.8, 0.12, 90),
        gr_text("CAM1", 36, 12, "F.SilkS", 0.8, 0.12),
        gr_text("microSD", 34, 44, "F.SilkS", 0.8, 0.12),
        gr_text("ANT", 10, 12, "Dwgs.User", 0.8, 0.1),
        gr_rect(0.5, 18, 8, 38, "Dwgs.User", "dash"),
        gr_rect(30, 4, 39, 16, "Dwgs.User", "dash"),
        gr_rect(28, 38, 39, 52, "Dwgs.User", "dash"),
        gr_text("Tailscale SSH + USB serial", 20, 28, "Cmts.User", 0.7, 0.1),
        fp_embedded,
        ")",
    ]
    (HW / "vapezcam.kicad_pcb").write_text("\n".join(lines))


def write_svg() -> None:
    MECH.mkdir(parents=True, exist_ok=True)
    ART.mkdir(parents=True, exist_ok=True)
    svg = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="700" height="520" viewBox="0 0 700 520">
  <defs>
    <linearGradient id="pcb" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#1a5c3a"/>
      <stop offset="100%" stop-color="#0d3d26"/>
    </linearGradient>
    <filter id="shadow" x="-10%" y="-10%" width="120%" height="120%">
      <feDropShadow dx="4" dy="6" stdDeviation="6" flood-opacity="0.35"/>
    </filter>
  </defs>
  <rect width="700" height="520" fill="#0b1220"/>
  <text x="40" y="42" fill="#e8f0ea" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="28" font-weight="700">VapezCam</text>
  <text x="40" y="70" fill="#8fb89a" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="14">55.0 × 40.0 mm — outline = CM4 · no spare PCB</text>

  <!-- scale: 10px = 1mm → 550x400 -->
  <g transform="translate(75,110)" filter="url(#shadow)">
    <rect x="0" y="0" width="550" height="400" rx="6" fill="url(#pcb)" stroke="#6dffb0" stroke-width="2"/>
    <!-- CM4 body -->
    <rect x="120" y="60" width="310" height="280" rx="4" fill="#121212" stroke="#3a3a3a" stroke-width="2"/>
    <text x="275" y="200" text-anchor="middle" fill="#cfcfcf" font-family="IBM Plex Mono, monospace" font-size="20">CM4 Lite WiFi</text>
    <text x="275" y="228" text-anchor="middle" fill="#888" font-family="IBM Plex Mono, monospace" font-size="12">55×40 module fills board</text>
    <!-- USB-C edge -->
    <rect x="-18" y="150" width="40" height="100" rx="8" fill="#c0c4c8" stroke="#222" stroke-width="2"/>
    <text x="2" y="270" text-anchor="middle" fill="#b8e0c4" font-family="IBM Plex Sans, sans-serif" font-size="12">USB-C</text>
    <text x="2" y="288" text-anchor="middle" fill="#7a9" font-family="IBM Plex Sans, sans-serif" font-size="10">5V + SSH gadget</text>
    <!-- Camera FPC -->
    <rect x="500" y="40" width="60" height="120" rx="3" fill="#222" stroke="#f0d878" stroke-width="2"/>
    <text x="530" y="175" text-anchor="middle" fill="#f0d878" font-family="IBM Plex Sans, sans-serif" font-size="12">CAM1</text>
    <text x="530" y="192" text-anchor="middle" fill="#bba" font-family="IBM Plex Sans, sans-serif" font-size="10">Cam Module 3</text>
    <!-- microSD -->
    <rect x="500" y="260" width="70" height="90" rx="3" fill="#1a1a1a" stroke="#9ec0ff" stroke-width="2"/>
    <rect x="545" y="275" width="40" height="60" rx="2" fill="#2a2a2a" stroke="#9ec0ff" stroke-width="1"/>
    <text x="530" y="370" text-anchor="middle" fill="#9ec0ff" font-family="IBM Plex Sans, sans-serif" font-size="12">microSD</text>
    <!-- BOOT -->
    <circle cx="55" cy="80" r="14" fill="#333" stroke="#fff" stroke-width="2"/>
    <text x="55" y="110" text-anchor="middle" fill="#ddd" font-family="IBM Plex Sans, sans-serif" font-size="11">BOOT</text>
    <!-- antenna keepout -->
    <rect x="130" y="70" width="90" height="70" fill="none" stroke="#ff7a7a" stroke-width="1.5" stroke-dasharray="6 4"/>
    <text x="175" y="108" text-anchor="middle" fill="#ff7a7a" font-family="IBM Plex Sans, sans-serif" font-size="11">ANT</text>
    <!-- holes -->
    <circle cx="145" cy="85" r="8" fill="#0b1220" stroke="#6dffb0"/>
    <circle cx="405" cy="85" r="8" fill="#0b1220" stroke="#6dffb0"/>
    <circle cx="145" cy="315" r="8" fill="#0b1220" stroke="#6dffb0"/>
    <circle cx="405" cy="315" r="8" fill="#0b1220" stroke="#6dffb0"/>
  </g>

  <g font-family="IBM Plex Sans, sans-serif" fill="#c5d6cb" font-size="13">
    <text x="40" y="545"></text>
  </g>
  <text x="40" y="490" fill="#9db8a8" font-family="IBM Plex Sans, sans-serif" font-size="13">Commands: Tailscale SSH anywhere · USB-C serial when plugged in · no UART header</text>
  <text x="40" y="510" fill="#6f8f7c" font-family="IBM Plex Sans, sans-serif" font-size="12">Outline = CM4 only (55×40 mm). Connectors are edge-mounted; zero spare PCB.</text>
</svg>
"""
    (MECH / "board-preview.svg").write_text(svg)
    (ART / "vapezcam-board-preview.svg").write_text(svg)


def write_readme_bits() -> None:
    (HW / "THIRD_PARTY.md").write_text(
        """# Third-party attribution

- CM4 symbol/footprint library derived from Raspberry Pi Compute Module 4 IO Board design files
  and the CC BY 4.0 carrier template lineage (Shawn Hymel / community CM4IO ports).
- Follow Raspberry Pi design-file license terms for the CM4IO library contents.
"""
    )


def main() -> None:
    HW.mkdir(parents=True, exist_ok=True)
    (HW / "sheets").mkdir(parents=True, exist_ok=True)
    write_lib_tables()
    write_project()
    write_root_sch()
    write_schematic_sheets()
    write_netlist_csv()
    write_pcb()
    write_svg()
    write_readme_bits()
    print(f"Generated KiCad project under {HW}")


if __name__ == "__main__":
    main()
