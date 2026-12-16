#!/usr/bin/env python3
"""Intentionally buggy Mach-O / plist loader used as a demo fuzz target.

THIS IS A TRAINING TARGET. It stands in for the image loader of an Apple-style
OS so osprobe can demonstrate finding structured-format bugs. Do not deploy it.

Reads a file from stdin. Well-formed input exits 0; malformed input is rejected
gracefully with exit 1. The planted bugs mimic classic loader mistakes and die
the way their native equivalents would (real signals, native-looking messages):

  * LC_SEGMENT_64 whose nsects overruns its cmdsize  -> Swift-style trap (SIGTRAP)
  * a load command with cmdsize 0                    -> walker never advances (hang)
  * LC_MAIN entryoff beyond the file                 -> EXC_BAD_ACCESS (SIGSEGV)
  * LC_LOAD_DYLIB name offset beyond its cmdsize     -> uncaught NSException (SIGABRT)
  * plist Label longer than 64 bytes                 -> stack smashing (SIGABRT)
"""

from __future__ import annotations

import os
import plistlib
import signal
import struct
import sys

MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC = 0xCAFEBABE
LC_SEGMENT_64 = 0x19
LC_LOAD_DYLIB = 0xC
LC_MAIN = 0x80000028


def reject(reason: str) -> int:
    sys.stderr.write(f"invalid image: {reason}\n")
    return 1


def swift_trap(message: str) -> None:
    sys.stderr.write(f"Fatal error: {message}: file MachOLoader.swift, line 212\n")
    sys.stderr.flush()
    signal.raise_signal(signal.SIGTRAP)


def bad_access(address: int) -> None:
    sys.stderr.write(
        "Exception Type:  EXC_BAD_ACCESS (SIGSEGV)\n"
        f"Exception Codes: KERN_INVALID_ADDRESS at 0x{address:016x}\n"
    )
    sys.stderr.flush()
    signal.raise_signal(signal.SIGSEGV)


def objc_exception(reason: str) -> None:
    sys.stderr.write(
        "*** Terminating app due to uncaught exception 'NSRangeException', "
        f"reason: '{reason}'\n"
    )
    sys.stderr.flush()
    os.abort()


def load_macho(data: bytes) -> int:
    if len(data) < 32:
        return reject("truncated header")
    _, _, _, _, ncmds, sizeofcmds, _, _ = struct.unpack_from("<IiiIIIII", data, 0)
    off, end, seen = 32, 32 + sizeofcmds, 0
    while off < end and seen < ncmds:
        if off + 8 > len(data):
            return reject("truncated load command")
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == LC_SEGMENT_64:
            if off + 72 > len(data):
                return reject("truncated segment")
            nsects = struct.unpack_from("<I", data, off + 64)[0]
            if 72 + nsects * 80 > cmdsize:
                swift_trap("Index out of range")
        elif cmd == LC_MAIN:
            if off + 16 > len(data):
                return reject("truncated LC_MAIN")
            entryoff = struct.unpack_from("<Q", data, off + 8)[0]
            if entryoff >= len(data) * 64:
                bad_access(entryoff)
        elif cmd == LC_LOAD_DYLIB:
            if off + 12 > len(data):
                return reject("truncated dylib command")
            nameoff = struct.unpack_from("<I", data, off + 8)[0]
            if nameoff > cmdsize:
                objc_exception(f"index {nameoff} beyond bounds [0 .. {cmdsize}]")
        # BUG: a zero cmdsize never advances `off`, so this loop spins forever.
        off += cmdsize
        seen += 1 if cmdsize else 0
    sys.stdout.write(f"ok macho ncmds={ncmds}\n")
    return 0


def load_fat(data: bytes) -> int:
    if len(data) < 8:
        return reject("truncated fat header")
    nfat = struct.unpack_from(">I", data, 4)[0]
    if nfat == 0 or nfat > 16:
        return reject("bad arch count")
    loaded = 0
    for i in range(nfat):
        if 8 + 20 * (i + 1) > len(data):
            return reject("truncated fat_arch")
        _, _, offset, size, _ = struct.unpack_from(">iiIII", data, 8 + 20 * i)
        piece = data[offset : offset + size]
        if piece[:4] != struct.pack("<I", MH_MAGIC_64):
            return reject("slice is not Mach-O 64")
        status = load_macho(piece)
        if status:
            return status
        loaded += 1
    sys.stdout.write(f"ok fat slices={loaded}\n")
    return 0


def load_plist(data: bytes) -> int:
    try:
        parsed = plistlib.loads(data)
    except Exception as exc:  # noqa: BLE001 - malformed plists are rejected, not crashes
        return reject(f"plist: {type(exc).__name__}")
    if isinstance(parsed, dict):
        label = parsed.get("Label")
        if isinstance(label, str) and len(label.encode("utf-8", "replace")) > 64:
            sys.stderr.write("*** stack smashing detected ***: terminated\n")
            sys.stderr.flush()
            os.abort()
    sys.stdout.write("ok plist\n")
    return 0


def main() -> int:
    data = sys.stdin.buffer.read()
    if data[:4] == struct.pack("<I", MH_MAGIC_64):
        return load_macho(data)
    if data[:4] == struct.pack(">I", FAT_MAGIC):
        return load_fat(data)
    if data.startswith((b"bplist00", b"<?xml")):
        return load_plist(data)
    return reject("unknown format")


if __name__ == "__main__":
    raise SystemExit(main())
