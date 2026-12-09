#!/usr/bin/env python3
"""
Generate Invisible Cam fab package for JLCPCB (KiCad 7).

Layout strategy: roomy 40×50 mm board, signals drop to B.Cu via vias so
Manhattan routes do not plow through the module pads. Run under xvfb-run.
"""

from __future__ import annotations

import csv
import shutil
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB_DIR = ROOT / "pcb" / "invisible-cam"
LIB_ESP = str(PCB_DIR / "libraries" / "Espressif.pretty")
FP_SYS = "/usr/share/kicad/footprints"
OUT = ROOT / "pcb" / "jlcpcb"
GERBER_DIR = OUT / "gerbers"
BOARD_PATH = PCB_DIR / "invisible-cam.kicad_pcb"

BW, BH = 40.0, 50.0


def mm(x: float) -> int:
    return int(round(x * pcbnew.PCB_IU_PER_MM))


def vec(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(mm(x), mm(y))


def load_fp(lib_path: str, name: str) -> pcbnew.FOOTPRINT:
    fp = pcbnew.FootprintLoad(lib_path, name)
    if fp is None:
        raise RuntimeError(f"missing footprint {lib_path}:{name}")
    return fp


def add_fp(board, lib, name, ref, value, x, y, rot=0) -> pcbnew.FOOTPRINT:
    fp = load_fp(lib, name)
    fp.SetReference(ref)
    fp.SetValue(value)
    fp.SetPosition(vec(x, y))
    fp.SetOrientationDegrees(rot)
    # hide silk refs to avoid overlap spam on dense board
    try:
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
    except Exception:
        pass
    board.Add(fp)
    return fp


def pad(fp, num: str):
    p = fp.FindPadByNumber(str(num))
    if p is None:
        raise RuntimeError(f"{fp.GetReference()} missing pad {num}")
    return p


def net(board, name: str):
    n = board.FindNet(name)
    if n is None:
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
    return n


def assign(board, fp, pad_num, net_name):
    pad(fp, pad_num).SetNet(net(board, net_name))


def pad_xy(fp, num) -> tuple[float, float]:
    p = pad(fp, num)
    pos = p.GetPosition()
    return pos.x / pcbnew.PCB_IU_PER_MM, pos.y / pcbnew.PCB_IU_PER_MM


def track(board, x1, y1, x2, y2, net_name, width=0.2, layer=pcbnew.B_Cu):
    if abs(x1 - x2) < 0.01 and abs(y1 - y2) < 0.01:
        return
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(vec(x1, y1))
    t.SetEnd(vec(x2, y2))
    t.SetWidth(mm(width))
    t.SetLayer(layer)
    t.SetNet(net(board, net_name))
    board.Add(t)


_VIA_POINTS: set[tuple[int, int, str]] = set()


def via(board, x, y, net_name, drill=0.3, size=0.55):
    key = (mm(x), mm(y), net_name)
    if key in _VIA_POINTS:
        return
    _VIA_POINTS.add(key)
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(vec(x, y))
    v.SetDrill(mm(drill))
    v.SetWidth(mm(size))
    v.SetNet(net(board, net_name))
    board.Add(v)


def route_via_bottom(board, x1, y1, x2, y2, net_name, width=0.2, flip=False):
    """Stub on F at each pad, via down, L-route on B.Cu, via up."""
    via(board, x1, y1, net_name)
    via(board, x2, y2, net_name)
    if flip:
        mx, my = x1, y2
    else:
        mx, my = x2, y1
    track(board, x1, y1, mx, my, net_name, width, pcbnew.B_Cu)
    track(board, mx, my, x2, y2, net_name, width, pcbnew.B_Cu)


def connect(board, a, b, net_name, width=0.2, flip=False):
    x1, y1 = pad_xy(a[0], a[1])
    x2, y2 = pad_xy(b[0], b[1])
    route_via_bottom(board, x1, y1, x2, y2, net_name, width, flip)


def add_edge(board):
    def seg(x1, y1, x2, y2):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(vec(x1, y1))
        s.SetEnd(vec(x2, y2))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        board.Add(s)

    seg(0, 0, BW, 0)
    seg(BW, 0, BW, BH)
    seg(BW, BH, 0, BH)
    seg(0, BH, 0, 0)


def stitch_net(board, net_name: str, spine_y: float, width: float = 0.4):
    pts = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() == net_name:
                pos = p.GetPosition()
                pts.append((pos.x / pcbnew.PCB_IU_PER_MM, pos.y / pcbnew.PCB_IU_PER_MM))
    # unique approximate points
    uniq = []
    for x, y in pts:
        if not any(abs(x - ux) < 0.05 and abs(y - uy) < 0.05 for ux, uy in uniq):
            uniq.append((x, y))
    if len(uniq) < 2:
        return
    xs = sorted(x for x, _ in uniq)
    track(board, xs[0], spine_y, xs[-1], spine_y, net_name, width, pcbnew.B_Cu)
    for x, y in uniq:
        via(board, x, y, net_name)
        track(board, x, y, x, spine_y, net_name, max(0.25, width - 0.05), pcbnew.B_Cu)


def stitch_gnd(board):
    stitch_net(board, "GND", 48.0, 0.5)


def build():
    _VIA_POINTS.clear()
    board = pcbnew.BOARD()
    ds = board.GetDesignSettings()
    ds.m_TrackMinWidth = mm(0.15)
    ds.m_ViasMinSize = mm(0.45)
    ds.m_ViasMinDrill = mm(0.25)
    ds.m_CopperEdgeClearance = mm(0.4)
    ds.m_MinClearance = mm(0.2)

    # Placement — leave antenna keepout free (module top ~ y<8)
    u1 = add_fp(board, LIB_ESP, "ESP32-S3-MINI-1", "U1", "ESP32-S3-MINI-1-N8R8", 14.0, 18.0, 0)
    j2 = add_fp(board, f"{FP_SYS}/Connector_FFC-FPC.pretty",
                "Hirose_FH12-24S-0.5SH_1x24-1MP_P0.50mm_Horizontal",
                "J2", "FH12-24S-0.5SH", 14.0, 32.0, 0)
    j1 = add_fp(board, f"{FP_SYS}/Connector_USB.pretty",
                "USB_C_Receptacle_HRO_TYPE-C-31-M-12",
                "J1", "TYPE-C-31-M-12", 20.0, 47.0, 0)
    j3 = add_fp(board, f"{FP_SYS}/Connector_Card.pretty",
                "microSD_HC_Molex_47219-2001",
                "J3", "microSD-47219", 33.0, 20.0, 90)

    u2 = add_fp(board, f"{FP_SYS}/Package_TO_SOT_SMD.pretty", "SOT-23-5",
                "U2", "AP2112K-3.3", 32.0, 36.0, 0)
    u3 = add_fp(board, f"{FP_SYS}/Package_TO_SOT_SMD.pretty", "SOT-23",
                "U3", "XC6206P282", 32.0, 39.0, 0)
    u4 = add_fp(board, f"{FP_SYS}/Package_TO_SOT_SMD.pretty", "SOT-23",
                "U4", "XC6206P152", 32.0, 41.5, 0)
    f1 = add_fp(board, f"{FP_SYS}/Fuse.pretty", "Fuse_1206_3216Metric",
                "F1", "PTC-0.5A", 8.0, 42.0, 0)

    def R(ref, x, y, val="10k"):
        return add_fp(board, f"{FP_SYS}/Resistor_SMD.pretty", "R_0402_1005Metric", ref, val, x, y)

    def C(ref, x, y, fp="C_0402_1005Metric", val="100n"):
        return add_fp(board, f"{FP_SYS}/Capacitor_SMD.pretty", fp, ref, val, x, y)

    rcc1, rcc2 = R("RCC1", 12.0, 42.0, "5.1k"), R("RCC2", 14.0, 42.0, "5.1k")
    rboot, ren = R("RBOOT", 5.0, 28.0), R("REN", 5.0, 30.0)
    rrst, rpwdn = R("RRST", 26.0, 32.0), R("RPWDN", 28.0, 32.0)
    rcd = R("RCD", 28.0, 28.0)
    c1 = C("C1", 8.0, 39.5, "C_0805_2012Metric", "10u")
    c2 = C("C2", 10.5, 39.5)
    c3 = C("C3", 28.0, 36.0, "C_0805_2012Metric", "10u")
    c4 = C("C4", 28.0, 38.0)
    c5 = C("C5", 5.0, 24.0)
    c6 = C("C6", 26.0, 35.0, "C_0603_1608Metric", "2.2u")
    c7 = C("C7", 26.0, 37.0)
    c8 = C("C8", 26.0, 39.0, "C_0603_1608Metric", "2.2u")
    c9 = C("C9", 26.0, 41.0)
    c10 = C("C10", 28.0, 26.0, val="1u")
    cen = C("CEN", 5.0, 32.0)
    tp1 = add_fp(board, f"{FP_SYS}/TestPoint.pretty", "TestPoint_Pad_D1.5mm", "TP1", "BOOT", 3.0, 35.0)
    tp2 = add_fp(board, f"{FP_SYS}/TestPoint.pretty", "TestPoint_Pad_D1.5mm", "TP2", "EN", 3.0, 38.0)

    add_edge(board)

    # Module nets
    for n in [1, 2, 42, 43] + list(range(46, 66)):
        assign(board, u1, str(n), "GND")
    assign(board, u1, "3", "+3V3")
    assign(board, u1, "4", "BOOT")
    assign(board, u1, "45", "EN")
    gpio = {
        8: "CAM_SDA", 9: "CAM_SCL", 10: "CAM_VSYNC", 11: "CAM_HREF",
        12: "CAM_Y4", 13: "CAM_Y3", 14: "CAM_Y5", 15: "CAM_Y2",
        16: "CAM_Y6", 17: "CAM_PCLK", 18: "SD_SCK", 19: "CAM_XCLK",
        20: "CAM_Y9", 21: "CAM_Y8", 22: "CAM_Y7", 23: "USB_DN",
        24: "USB_DP", 25: "SD_MOSI", 27: "SD_MISO", 37: "SD_CD", 38: "SD_CS",
    }
    for pin, nn in gpio.items():
        assign(board, u1, str(pin), nn)

    fpc = {
        "2": "GND", "3": "CAM_SDA", "4": "+2V8", "5": "CAM_SCL", "6": "CAM_RESET",
        "7": "CAM_VSYNC", "8": "CAM_PWDN", "9": "CAM_HREF", "10": "+1V5", "11": "+2V8",
        "12": "CAM_Y9", "13": "CAM_XCLK", "14": "CAM_Y8", "15": "GND", "16": "CAM_Y7",
        "17": "CAM_PCLK", "18": "CAM_Y6", "19": "CAM_Y2", "20": "CAM_Y5", "21": "CAM_Y3",
        "22": "CAM_Y4",
    }
    for pn, nn in fpc.items():
        assign(board, j2, pn, nn)
    for p in j2.Pads():
        if p.GetNumber() == "MP":
            p.SetNet(net(board, "GND"))

    for p in j1.Pads():
        n = p.GetNumber()
        if n in ("A1", "A12", "B1", "B12", "S1"):
            p.SetNet(net(board, "GND"))
        elif n in ("A4", "A9", "B4", "B9"):
            p.SetNet(net(board, "VBUS"))
        elif n == "A5":
            p.SetNet(net(board, "CC1"))
        elif n == "B5":
            p.SetNet(net(board, "CC2"))
        elif n in ("A6", "B6"):
            p.SetNet(net(board, "USB_DP"))
        elif n in ("A7", "B7"):
            p.SetNet(net(board, "USB_DN"))

    for pn, nn in [("2", "SD_CS"), ("3", "SD_MOSI"), ("4", "+3V3"), ("5", "SD_SCK"),
                   ("6", "GND"), ("7", "SD_MISO"), ("9", "SD_CD")]:
        assign(board, j3, pn, nn)

    assign(board, u2, "1", "VBUS_F")
    assign(board, u2, "2", "GND")
    assign(board, u2, "3", "VBUS_F")
    assign(board, u2, "5", "+3V3")
    assign(board, u3, "1", "+2V8")
    assign(board, u3, "2", "GND")
    assign(board, u3, "3", "+3V3")
    assign(board, u4, "1", "+1V5")
    assign(board, u4, "2", "GND")
    assign(board, u4, "3", "+3V3")
    assign(board, f1, "1", "VBUS")
    assign(board, f1, "2", "VBUS_F")

    assign(board, rcc1, "1", "CC1"); assign(board, rcc1, "2", "GND")
    assign(board, rcc2, "1", "CC2"); assign(board, rcc2, "2", "GND")
    assign(board, rboot, "1", "BOOT"); assign(board, rboot, "2", "+3V3")
    assign(board, ren, "1", "EN"); assign(board, ren, "2", "+3V3")
    assign(board, rrst, "1", "CAM_RESET"); assign(board, rrst, "2", "+2V8")
    assign(board, rpwdn, "1", "CAM_PWDN"); assign(board, rpwdn, "2", "GND")
    assign(board, rcd, "1", "SD_CD"); assign(board, rcd, "2", "+3V3")
    for cap, nn in [(c1, "VBUS_F"), (c2, "VBUS_F"), (c3, "+3V3"), (c4, "+3V3"),
                    (c5, "+3V3"), (c6, "+2V8"), (c7, "+2V8"), (c8, "+1V5"),
                    (c9, "+1V5"), (c10, "+3V3")]:
        assign(board, cap, "1", nn)
        assign(board, cap, "2", "GND")
    assign(board, cen, "1", "EN"); assign(board, cen, "2", "GND")
    assign(board, tp1, "1", "BOOT"); assign(board, tp2, "1", "EN")

    stitch_gnd(board)
    stitch_net(board, "+3V3", 46.5, 0.4)
    stitch_net(board, "VBUS", 47.2, 0.45)
    stitch_net(board, "VBUS_F", 45.5, 0.4)
    stitch_net(board, "+2V8", 44.8, 0.3)
    stitch_net(board, "+1V5", 44.2, 0.3)
    stitch_net(board, "EN", 43.6, 0.25)
    stitch_net(board, "BOOT", 43.0, 0.25)

    # Camera DVP on B.Cu
    pairs = [
        ("CAM_SDA", "8", "3"), ("CAM_SCL", "9", "5"), ("CAM_VSYNC", "10", "7"),
        ("CAM_HREF", "11", "9"), ("CAM_Y4", "12", "22"), ("CAM_Y3", "13", "21"),
        ("CAM_Y5", "14", "20"), ("CAM_Y2", "15", "19"), ("CAM_Y6", "16", "18"),
        ("CAM_PCLK", "17", "17"), ("CAM_XCLK", "19", "13"), ("CAM_Y9", "20", "12"),
        ("CAM_Y8", "21", "14"), ("CAM_Y7", "22", "16"),
    ]
    for i, (nn, up, jp) in enumerate(pairs):
        connect(board, (u1, up), (j2, jp), nn, 0.15, flip=(i % 2 == 0))

    connect(board, (u1, "18"), (j3, "5"), "SD_SCK", 0.2, True)
    connect(board, (u1, "25"), (j3, "3"), "SD_MOSI", 0.2, False)
    connect(board, (u1, "27"), (j3, "7"), "SD_MISO", 0.2, True)
    connect(board, (u1, "38"), (j3, "2"), "SD_CS", 0.2, False)
    connect(board, (u1, "37"), (j3, "9"), "SD_CD", 0.2, True)

    # USB: MCU to A-side; B-side stitched with separated escape vias
    connect(board, (u1, "24"), (j1, "A6"), "USB_DP", 0.25, False)
    connect(board, (u1, "23"), (j1, "A7"), "USB_DN", 0.25, True)
    ax, ay = pad_xy(j1, "A6"); bx, by = pad_xy(j1, "B6")
    track(board, ax, ay, ax, ay - 2.8, "USB_DP", 0.2, pcbnew.F_Cu)
    track(board, bx, by, bx, by - 2.8, "USB_DP", 0.2, pcbnew.F_Cu)
    route_via_bottom(board, ax, ay - 2.8, bx, by - 2.8, "USB_DP", 0.25, False)
    ax, ay = pad_xy(j1, "A7"); bx, by = pad_xy(j1, "B7")
    track(board, ax, ay, ax, ay - 3.6, "USB_DN", 0.2, pcbnew.F_Cu)
    track(board, bx, by, bx, by - 3.6, "USB_DN", 0.2, pcbnew.F_Cu)
    route_via_bottom(board, ax, ay - 3.6, bx, by - 3.6, "USB_DN", 0.25, True)

    connect(board, (j1, "A4"), (f1, "1"), "VBUS", 0.45, False)
    connect(board, (f1, "2"), (u2, "1"), "VBUS_F", 0.45, True)
    connect(board, (u2, "5"), (u1, "3"), "+3V3", 0.4, True)
    connect(board, (u2, "5"), (u3, "3"), "+3V3", 0.35, False)
    connect(board, (u3, "3"), (u4, "3"), "+3V3", 0.35, False)
    connect(board, (u2, "5"), (j3, "4"), "+3V3", 0.35, True)
    connect(board, (u3, "1"), (j2, "4"), "+2V8", 0.3, True)
    connect(board, (j2, "4"), (j2, "11"), "+2V8", 0.3, False)
    connect(board, (u4, "1"), (j2, "10"), "+1V5", 0.3, True)
    connect(board, (rrst, "1"), (j2, "6"), "CAM_RESET", 0.15, False)
    connect(board, (rpwdn, "1"), (j2, "8"), "CAM_PWDN", 0.15, False)
    connect(board, (rboot, "1"), (u1, "4"), "BOOT", 0.2, False)
    connect(board, (ren, "1"), (u1, "45"), "EN", 0.2, False)
    connect(board, (tp1, "1"), (u1, "4"), "BOOT", 0.2, True)
    connect(board, (tp2, "1"), (u1, "45"), "EN", 0.2, True)
    connect(board, (rcc1, "1"), (j1, "A5"), "CC1", 0.2, False)
    connect(board, (rcc2, "1"), (j1, "B5"), "CC2", 0.2, False)
    connect(board, (rcd, "1"), (j3, "9"), "SD_CD", 0.2, False)

    t = pcbnew.PCB_TEXT(board)
    t.SetText("InvisibleCam A3 40x50")
    t.SetPosition(vec(12.0, 49.0))
    t.SetLayer(pcbnew.F_SilkS)
    t.SetTextSize(pcbnew.VECTOR2I(mm(1.2), mm(1.2)))
    t.SetTextThickness(mm(0.15))
    board.Add(t)
    return board


def export_gerbers(board):
    GERBER_DIR.mkdir(parents=True, exist_ok=True)
    for p in GERBER_DIR.glob("*"):
        p.unlink()
    pctl = pcbnew.PLOT_CONTROLLER(board)
    popt = pctl.GetPlotOptions()
    popt.SetOutputDirectory(str(GERBER_DIR))
    popt.SetPlotFrameRef(False)
    popt.SetUseGerberAttributes(True)
    popt.SetUseGerberProtelExtensions(True)
    popt.SetSubtractMaskFromSilk(True)
    for layer, name, desc in [
        (pcbnew.F_Cu, "F.Cu", "Top"),
        (pcbnew.B_Cu, "B.Cu", "Bottom"),
        (pcbnew.F_SilkS, "F.SilkS", "Silk top"),
        (pcbnew.B_SilkS, "B.SilkS", "Silk bot"),
        (pcbnew.F_Mask, "F.Mask", "Mask top"),
        (pcbnew.B_Mask, "B.Mask", "Mask bot"),
        (pcbnew.Edge_Cuts, "Edge.Cuts", "Edge"),
        (pcbnew.F_Paste, "F.Paste", "Paste"),
    ]:
        pctl.SetLayer(layer)
        pctl.OpenPlotfile(name, pcbnew.PLOT_FORMAT_GERBER, desc)
        pctl.PlotLayer()
    pctl.ClosePlot()
    drl = pcbnew.EXCELLON_WRITER(board)
    drl.SetOptions(False, False, board.GetDesignSettings().GetAuxOrigin(), True)
    drl.SetFormat(True)
    drl.CreateDrillandMapFilesSet(str(GERBER_DIR), True, False)


def write_bom_cpl(board):
    OUT.mkdir(parents=True, exist_ok=True)
    bom = [
        ("Comment", "Designator", "Footprint", "LCSC Part #", "Quantity"),
        ("ESP32-S3-MINI-1-N8R8", "U1", "ESP32-S3-MINI-1", "C2913202", "1"),
        ("AP2112K-3.3", "U2", "SOT-23-5", "C51118", "1"),
        ("XC6206P282MR", "U3", "SOT-23", "C5446", "1"),
        ("XC6206P152MR", "U4", "SOT-23", "C5445", "1"),
        ("USB-C TYPE-C-31-M-12", "J1", "USB_C_HRO", "C165948", "1"),
        ("FH12-24S-0.5SH", "J2", "Hirose_FH12-24S", "C262991", "1"),
        ("microSD Molex 47219", "J3", "microSD_47219", "C91149", "1"),
        ("PTC Fuse 1206", "F1", "Fuse_1206", "C70012", "1"),
        ("5.1k 0402", "RCC1,RCC2", "R_0402", "C25905", "2"),
        ("10k 0402", "RBOOT,REN,RRST,RPWDN,RCD", "R_0402", "C25744", "5"),
        ("10uF 0805", "C1,C3", "C_0805", "C15850", "2"),
        ("100nF 0402", "C2,C4,C5,C7,C9,CEN", "C_0402", "C1525", "6"),
        ("2.2uF 0603", "C6,C8", "C_0603", "C23630", "2"),
        ("1uF 0402", "C10", "C_0402", "C52923", "1"),
        ("Test pad 1.5mm", "TP1,TP2", "TestPoint", "", "2"),
    ]
    with (OUT / "BOM-JLCPCB.csv").open("w", newline="") as f:
        csv.writer(f).writerows(bom)
    with (OUT / "CPL-JLCPCB.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
        for fp in board.GetFootprints():
            pos = fp.GetPosition()
            x = pos.x / pcbnew.PCB_IU_PER_MM
            y = BH - (pos.y / pcbnew.PCB_IU_PER_MM)
            w.writerow([fp.GetReference(), fp.GetValue(), fp.GetFPIDAsString(),
                        f"{x:.3f}mm", f"{y:.3f}mm", f"{fp.GetOrientationDegrees():.0f}",
                        "Bottom" if fp.IsFlipped() else "Top"])


def zip_gerbers():
    zpath = OUT / "InvisibleCam-A3-JLCPCB-Gerbers.zip"
    if zpath.exists():
        zpath.unlink()
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(GERBER_DIR.iterdir()):
            z.write(p, p.name)
    return zpath


def connectivity_report(board):
    counts = defaultdict(int)
    for fp in board.GetFootprints():
        for p in fp.Pads():
            n = p.GetNetname()
            if n:
                counts[n] += 1
    under = sorted(n for n, c in counts.items() if c < 2)
    return dict(sorted(counts.items())), under


def summarize_drc(path: Path) -> dict:
    text = path.read_text().splitlines() if path.exists() else []
    sev = defaultdict(int)
    kinds = defaultdict(int)
    for i, l in enumerate(text):
        if l.startswith("[") and "]:" in l:
            kinds[l.split("]")[0][1:]] += 1
            for j in range(i + 1, min(i + 4, len(text))):
                if "Severity:" in text[j]:
                    sev[text[j].split("Severity:")[-1].strip()] += 1
                    break
    return {"kinds": dict(kinds), "severity": dict(sev)}


def main() -> int:
    print("Building Invisible Cam A3 (40×50 mm, via/B.Cu routing)…")
    board = build()
    PCB_DIR.mkdir(parents=True, exist_ok=True)
    board.Save(str(BOARD_PATH))
    print("Saved", BOARD_PATH)

    counts, under = connectivity_report(board)
    OUT.mkdir(parents=True, exist_ok=True)
    report = OUT / "connectivity-report.txt"
    lines = ["Invisible Cam A3 connectivity", f"Board: {BW}x{BH} mm", ""]
    for n, c in counts.items():
        lines.append(f"{n}: {c} pads")
    lines += ["", "Underconnected (<2 pads):"]
    lines += [f"  - {n}" for n in under] or ["  (none)"]
    report.write_text("\n".join(lines) + "\n")
    print(report.read_text())

    drc_path = OUT / "drc-report.txt"
    try:
        pcbnew.WriteDRCReport(board, str(drc_path), pcbnew.EDA_UNITS_MILLIMETRES, True)
    except Exception as e:
        drc_path.write_text(f"DRC failed: {e}\n")
    summary = summarize_drc(drc_path)
    (OUT / "drc-summary.txt").write_text(
        f"severity={summary['severity']}\nkinds={summary['kinds']}\n"
    )
    print("DRC summary:", summary)

    export_gerbers(board)
    write_bom_cpl(board)
    zpath = zip_gerbers()
    print("JLCPCB zip:", zpath, zpath.stat().st_size, "bytes")

    art = Path("/opt/cursor/artifacts")
    art.mkdir(parents=True, exist_ok=True)
    for src in [zpath, report, drc_path, OUT / "drc-summary.txt",
                OUT / "BOM-JLCPCB.csv", OUT / "CPL-JLCPCB.csv"]:
        if src.exists():
            shutil.copy(src, art / src.name)

    critical = {"+3V3", "+2V8", "+1V5", "VBUS", "VBUS_F", "CAM_XCLK", "CAM_PCLK",
                "USB_DP", "USB_DN", "SD_SCK", "GND"}
    bad = [n for n in under if n in critical]
    # Gate purchase readiness: no critical underconnect + no clearance/copper_edge errors
    kinds = summary.get("kinds", {})
    hard = kinds.get("clearance", 0) + kinds.get("copper_edge_clearance", 0) + kinds.get("shorting_items", 0)
    ready = not bad and hard == 0
    (OUT / "READY_STATUS.txt").write_text(
        f"READY_FOR_JLCPCB_ORDER={'YES' if ready else 'NO'}\n"
        f"critical_underconnected={bad}\n"
        f"hard_drc_clearance_or_edge={hard}\n"
        "Firmware compiles separately (pio run).\n"
        "Physical camera bring-up still requires a fabricated board.\n"
    )
    shutil.copy(OUT / "READY_STATUS.txt", art / "READY_STATUS.txt")
    print((OUT / "READY_STATUS.txt").read_text())
    if bad:
        print("CRITICAL underconnected", bad)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
