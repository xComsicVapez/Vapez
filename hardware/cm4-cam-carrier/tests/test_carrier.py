import builtins
import csv
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import carrier  # noqa: E402
from skidl import ERC, erc_logger, reset  # noqa: E402


@pytest.fixture(scope="module")
def nets():
    reset()
    carrier.build()
    ERC()
    by_name = {}
    for net in builtins.default_circuit.nets:
        by_name[net.name] = {(p.part.ref, p.num) for p in net.pins}
    return by_name


def cm4(num):
    return ("J1" if num <= 100 else "J2", str(num))


def net_of(nets, node):
    hits = [name for name, nodes in nets.items() if node in nodes]
    assert len(hits) == 1, f"{node} is on {hits}"
    return hits[0]


def test_erc_clean(nets):
    assert erc_logger.error.count == 0
    assert erc_logger.warning.count == 0


def test_cm4_pin_table_matches_datasheet():
    rows = list(csv.DictReader(open(HERE / "cm4_pins.csv")))
    assert [int(r["pin"]) for r in rows] == list(range(1, 201))
    names = {int(r["pin"]): r["name"] for r in rows}
    assert names[77] == names[87] == "+5v_(Input)"
    assert names[84] == names[86] == "+3.3v_(Output)"
    assert names[93] == "nRPIBOOT"
    assert names[97] == "Camera_GPIO"
    assert (names[103], names[105]) == ("USB2_N", "USB2_P")
    assert (names[80], names[82]) == ("SCL0", "SDA0")
    assert names[115] == "CAM1_D0_N" and names[129] == "CAM1_C_P"
    assert (names[49], names[26], names[27]) == ("GPIO18", "GPIO19", "GPIO20")


def test_every_cm4_ground_is_grounded(nets):
    rows = csv.DictReader(open(HERE / "cm4_pins.csv"))
    gnd_pins = [int(r["pin"]) for r in rows if r["name"] == "GND"]
    assert len(gnd_pins) > 40
    for n in gnd_pins:
        assert cm4(n) in nets["GND"], n


def test_usb_c_power(nets):
    for n in carrier.CM4_PWR_5V:
        assert cm4(n) in nets["VBUS"]
    for pin in ("A4", "A9", "B4", "B9"):
        assert ("J3", pin) in nets["VBUS"]
    # Rd = 5.1k on each CC line, other end to GND.
    for cc, r in (("A5", "R1"), ("B5", "R2")):
        net = net_of(nets, ("J3", cc))
        assert nets[net] == {("J3", cc), (r, "1")}
        assert (r, "2") in nets["GND"]
    assert ("D1", "1") in nets["VBUS"] and ("D1", "2") in nets["GND"]  # pad 1 = cathode


def test_usb_data_to_cm4_with_esd(nets):
    assert {("J3", "A6"), ("J3", "B6"), cm4(105), ("U1", "1"), ("U1", "6")} == nets["USB_DP"]
    assert {("J3", "A7"), ("J3", "B7"), cm4(103), ("U1", "3"), ("U1", "4")} == nets["USB_DN"]


def test_camera_lanes_go_to_csi1(nets):
    for sig, cm4pin in carrier.CM4_CAM1.items():
        cam_pin = next(n for n, s in carrier.CAM_PINOUT.items() if s == sig)
        assert nets["CAM1_" + sig] == {("J4", str(cam_pin)), cm4(cm4pin)}


def test_camera_control(nets):
    assert nets["SCL0"] == {("J4", "13"), cm4(80)}
    assert nets["SDA0"] == {("J4", "14"), cm4(82)}
    assert nets["CAM_GPIO"] == {("J4", "11"), cm4(97), ("R3", "1")}
    assert ("J4", "15") in nets["+3V3"]
    for n in (1, 4, 7, 10):
        assert ("J4", str(n)) in nets["GND"]


def test_gpio_bank_is_3v3(nets):
    assert cm4(78) in nets["+3V3"]
    assert cm4(84) in nets["+3V3"] and cm4(86) in nets["+3V3"]


def test_microphone_on_pcm_pins(nets):
    assert nets["I2S_BCLK"] == {("U2", "4"), cm4(49)}
    assert nets["I2S_LRCLK"] == {("U2", "1"), cm4(26)}
    assert nets["I2S_DIN"] == {("U2", "6"), cm4(27), ("R4", "1")}
    assert ("U2", "5") in nets["+3V3"]
    assert ("U2", "3") in nets["GND"] and ("U2", "2") in nets["GND"]


def test_buttons(nets):
    assert nets["nRPIBOOT"] == {cm4(93), ("SW1", "1")}
    assert ("SW1", "2") in nets["GND"]
    assert nets["RUN_PG"] == {cm4(92), ("R5", "1")}
    assert ("SW2", "2") in nets["GND"]


def test_reserved_pins_unconnected(nets):
    for n in (76, 104, 106):
        assert cm4(n) in nets[builtins.NC.name]


def test_generated_bom(tmp_path):
    reset()
    carrier.build()
    bom = tmp_path / "bom.csv"
    carrier.write_bom(bom)
    rows = list(csv.DictReader(open(bom)))
    refs = {ref for r in rows for ref in r["Designator"].split(",")}
    assert "R3" not in refs  # DNP
    for r in rows:
        assert re.fullmatch(r"C\d+", r["LCSC Part #"]), r
    df40 = [r for r in rows if r["LCSC Part #"] == "C597931"]
    assert sorted(r["Designator"] for r in df40) == ["J1", "J2"]


def test_committed_outputs_are_current(tmp_path, monkeypatch):
    monkeypatch.setattr(carrier, "OUT", tmp_path)
    assert carrier.main() == 0
    for name in ("cm4-cam-carrier.net", "bom_jlcpcb.csv", "pinmap.md"):
        fresh = (tmp_path / name).read_text()
        committed = (HERE / "out" / name).read_text()
        fresh = re.sub(r'\(source "[^"]*"\)', "", fresh)
        committed = re.sub(r'\(source "[^"]*"\)', "", committed)
        assert fresh == committed, f"out/{name} is stale; run python carrier.py"
