"""Tests for target execution and crash detection."""

from __future__ import annotations

import sys
from pathlib import Path

from osprobe.targets import STATUS_CRASH, STATUS_HANG, STATUS_OK, CommandTarget

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "vulnerable_parser.py"


def _parser() -> CommandTarget:
    return CommandTarget(
        name="vuln",
        argv=[sys.executable, str(EXAMPLES)],
        timeout=1.0,
        crash_exit_codes=[139, 134],
    )


def test_ok_path():
    t = _parser()
    r = t.exercise(b"hello")
    assert r.status == STATUS_OK
    assert b"ok len=" in r.output


def test_segfault_like_crash():
    t = _parser()
    r = t.exercise(b"MAGIC\x00" + b"A" * 40)
    assert r.status == STATUS_CRASH
    assert "segmentation" in r.output_text().lower() or r.returncode == 139


def test_panic_marker():
    t = _parser()
    r = t.exercise(b"xxPANICNOWyy")
    assert r.status == STATUS_CRASH
    assert "panic" in r.detail.lower() or "panic" in r.output_text().lower()


def test_hang_detection():
    t = _parser()
    r = t.exercise(b"HANG-me")
    assert r.status == STATUS_HANG


def test_file_placeholder(tmp_path):
    # Write a tiny script that exits 42 if the @@ file starts with X
    script = tmp_path / "check.py"
    script.write_text(
        "import sys\n"
        "data=open(sys.argv[1],'rb').read()\n"
        "raise SystemExit(42 if data.startswith(b'X') else 0)\n"
    )
    t = CommandTarget(
        name="file",
        argv=[sys.executable, str(script), "@@"],
        timeout=2.0,
        crash_exit_codes=[42],
    )
    assert t.exercise(b"X-crash").status == STATUS_CRASH
    assert t.exercise(b"safe").status == STATUS_OK
