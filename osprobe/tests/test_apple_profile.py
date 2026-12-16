"""Tests for the Apple-style profile: crash markers, triage, seeds, and the demo loader."""

from __future__ import annotations

import plistlib
import struct
import sys
from pathlib import Path

import pytest

from osprobe.analyzer import heuristic_triage
from osprobe.cli import main
from osprobe.config import Workspace
from osprobe.fuzzer import Fuzzer
from osprobe.memory import Memory
from osprobe.profiles import PROFILES, apple_seeds, seed_corpus
from osprobe.review import review_source
from osprobe.signature import crash_signature
from osprobe.targets import STATUS_CRASH, STATUS_HANG, STATUS_OK, CommandTarget, ExecResult, SourceTarget

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LOADER = EXAMPLES / "macho_loader.py"


def printer(text: str, code: int = 0) -> CommandTarget:
    script = f"import sys; sys.stderr.write({text!r}); raise SystemExit({code})"
    return CommandTarget(name="p", argv=[sys.executable, "-c", script], timeout=2.0)


def loader(timeout: float = 1.0) -> CommandTarget:
    return CommandTarget(name="loader", argv=[sys.executable, str(LOADER)], timeout=timeout)


@pytest.mark.parametrize(
    "text",
    [
        "Exception Type:  EXC_BAD_ACCESS (SIGSEGV)\n",
        "Exception Type:  EXC_BREAKPOINT (SIGTRAP)\n",
        "Thread 0 Crashed:: Dispatch queue: com.apple.main-thread\n",
        "Fatal error: Index out of range: file Array.swift, line 42\n",
        "*** Terminating app due to uncaught exception 'NSRangeException', reason: 'x'\n",
        "panic(cpu 0 caller 0xfffffe0012345678): Kernel trap at 0xfffffe00\n",
    ],
)
def test_apple_style_crash_output_is_detected_even_with_exit_zero(text):
    assert printer(text).exercise(b"").status == STATUS_CRASH


def test_benign_fatal_error_text_is_not_a_crash():
    assert printer("Fatal error: configuration file not found\n").exercise(b"").status == STATUS_OK


def result(signal: str | None = None, out: str = "", status: str = "crash") -> ExecResult:
    return ExecResult(status=status, signal=signal, output=out.encode(), detail="")


def test_triage_swift_trap():
    t = heuristic_triage(result("SIGTRAP", "Fatal error: Index out of range: file A.swift, line 9"))
    assert t.severity == "medium" and "Runtime trap" in t.summary and "lldb" in " ".join(t.next_steps)


def test_triage_objc_exception_beats_generic_abort():
    t = heuristic_triage(result("SIGABRT", "*** Terminating app due to uncaught exception 'NSRangeException'"))
    assert "Objective-C exception" in t.summary


def test_triage_exc_bad_access_and_kernel_trap():
    assert heuristic_triage(result(None, "Exception Type: EXC_BAD_ACCESS (SIGSEGV)")).severity == "high"
    t = heuristic_triage(result(None, "panic(cpu 1 caller 0x1): Kernel trap at 0xdead"))
    assert t.severity == "critical" and "panic" in t.summary.lower()


def test_signatures_distinguish_apple_crash_kinds():
    trap = ExecResult(status="crash", signal="SIGTRAP", output=b"Fatal error: Index out of range: file A.swift, line 9")
    trap2 = ExecResult(status="crash", signal="SIGTRAP", output=b"Fatal error: Index out of range: file A.swift, line 77")
    exc = ExecResult(status="crash", signal="SIGABRT", output=b"Terminating app due to uncaught exception 'NSRangeException'")
    assert crash_signature(trap) == crash_signature(trap2)
    assert crash_signature(trap) != crash_signature(exc)


def test_seeds_are_valid_structures():
    seeds = apple_seeds()
    assert plistlib.loads(seeds["info_xml.plist"])["CFBundleIdentifier"] == "com.example.test"
    assert plistlib.loads(seeds["info_binary.plist"])["CFBundleName"] == "Example"
    for name in ("macho_arm64_exec.bin", "macho_x86_64_exec.bin", "macho_dylib.bin"):
        data = seeds[name]
        magic, _, _, _, ncmds, sizeofcmds, _, _ = struct.unpack_from("<IiiIIIII", data, 0)
        assert magic == 0xFEEDFACF
        off = 32
        for _ in range(ncmds):
            off += struct.unpack_from("<II", data, off)[1]
        assert off == 32 + sizeofcmds == len(data)
    fat = seeds["macho_fat_two_arch.bin"]
    assert struct.unpack_from(">II", fat, 0) == (0xCAFEBABE, 2)
    for i in range(2):
        _, _, offset, _, align = struct.unpack_from(">iiIII", fat, 8 + 20 * i)
        assert offset % (1 << align) == 0 and fat[offset : offset + 4] == b"\xcf\xfa\xed\xfe"


def test_seed_corpus_is_idempotent_and_validates_profile(tmp_path):
    first = seed_corpus("apple", tmp_path)
    assert len(first) == len(PROFILES["apple"]())
    assert seed_corpus("apple", tmp_path) == []
    (tmp_path / "info_xml.plist").write_bytes(b"custom")
    assert seed_corpus("apple", tmp_path) == []
    assert (tmp_path / "info_xml.plist").read_bytes() == b"custom"
    assert len(seed_corpus("apple", tmp_path, overwrite=True)) == len(first)
    with pytest.raises(ValueError):
        seed_corpus("windows", tmp_path)


def test_demo_loader_accepts_every_valid_seed():
    t = loader()
    for name, data in apple_seeds().items():
        assert t.exercise(data).status == STATUS_OK, name


def patched(offset: int, fmt: str, value: int) -> bytes:
    data = bytearray(apple_seeds()["macho_arm64_exec.bin"])
    struct.pack_into(fmt, data, offset, value)
    return bytes(data)


@pytest.mark.parametrize(
    "payload,status,signal",
    [
        (patched(32 + 64, "<I", 9999), STATUS_CRASH, "SIGTRAP"),
        (patched(32 + 152 + 24 + 8, "<Q", 1 << 40), STATUS_CRASH, "SIGSEGV"),
        (patched(32 + 152 + 24 + 24 + 8, "<I", 5000), STATUS_CRASH, "SIGABRT"),
        (plistlib.dumps({"Label": "x" * 80}), STATUS_CRASH, "SIGABRT"),
        (patched(32 + 152 + 4, "<I", 0), STATUS_HANG, None),
    ],
    ids=["swift-trap", "bad-access", "objc-exception", "plist-smash", "cmdsize-zero-hang"],
)
def test_each_planted_loader_bug_is_classified(payload, status, signal):
    r = loader(timeout=0.7).exercise(payload)
    assert r.status == status and r.signal == signal


def test_malformed_input_is_rejected_gracefully_not_crashed():
    t = loader()
    for junk in (b"", b"\xcf\xfa\xed\xfe", apple_seeds()["macho_arm64_exec.bin"][:40], b"<?xml broken"):
        r = t.exercise(junk)
        assert r.status == STATUS_OK and r.returncode == 1 and b"invalid image" in r.output


def campaign(tmp_path: Path, name: str, seeded: bool, iterations: int, seed: int):
    ws = Workspace(tmp_path / name).ensure()
    if seeded:
        seed_corpus("apple", ws.corpus_dir)
    mem = Memory.open(ws.db_path)
    mem.start_session(label=name)
    target = loader(timeout=0.5)
    tid = mem.add_target(target.name, target.kind, target.spec())
    stats = Fuzzer(target, ws.corpus_dir, ws.crashes_dir, memory=mem, target_id=tid, seed=seed).run(iterations)
    findings = mem.list_findings()
    mem.close()
    return stats, findings


def test_seeds_let_the_fuzzer_reach_bugs_that_random_bytes_cannot(tmp_path):
    control, control_findings = campaign(tmp_path, "control", seeded=False, iterations=200, seed=1)
    assert control.crashes + control.hangs == 0 and not control_findings

    stats, findings = campaign(tmp_path, "seeded", seeded=True, iterations=300, seed=1)
    kinds = {f["signal"] or "hang" for f in findings}
    assert len(findings) >= 2, f"expected several distinct bugs, got {kinds}"
    assert kinds & {"SIGTRAP", "SIGSEGV", "SIGABRT", "hang"}
    assert stats.crashes + stats.hangs > len(findings), "repeats collapse into counted findings"


def test_review_flags_swift_objc_and_kernel_patterns():
    hits = review_source(SourceTarget(name="s", path=str(EXAMPLES / "demo_source")))
    titles = " | ".join(h.title for h in hits)
    for expected in ("Swift unsafe pointer", "force try/cast/unwrap", "format string",
                     "system()/popen()", "copyin/copyout", "kernel allocation", "spawns a process"):
        assert expected in titles, expected
    assert {h.path.suffix for h in hits} >= {".swift", ".m", ".c"}


def test_cli_corpus_seed_list_and_source_glob(tmp_path, capsys):
    home = ["--home", str(tmp_path / "ws")]
    assert main([*home, "init"]) == 0
    assert main([*home, "corpus", "seed", "--profile", "apple"]) == 0
    capsys.readouterr()
    assert main([*home, "corpus", "list"]) == 0
    listing = capsys.readouterr().out
    assert "macho_arm64_exec.bin" in listing and "info_binary.plist" in listing
    assert main([*home, "corpus", "seed"]) == 0
    assert "skipped 7" in capsys.readouterr().out

    assert main([*home, "target", "add", "sw", "--kind", "source",
                 "--path", str(EXAMPLES / "demo_source"), "--glob", "**/*.swift"]) == 0
    assert main([*home, "review", "sw"]) == 0
    out = capsys.readouterr().out
    assert "loader.swift" in out and "kernel_bits.c" not in out
