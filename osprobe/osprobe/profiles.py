"""Structured seed corpora for common OS file formats.

Random bytes almost never get past a loader's magic-number check, so a fuzzer
fed only noise exercises the first few lines of a parser and nothing else.
Starting from *valid* inputs lets mutations reach the interesting code: load
command walkers, section tables, length fields, string offsets.

The ``apple`` profile writes small, well-formed Mach-O executables and
dylibs, a universal ("fat") binary, and XML and binary property lists. They are
built from the documented layouts (``mach-o/loader.h``, ``mach-o/fat.h``) and
are meant to exercise *your* loader/parser, not to run on a real macOS.
"""

from __future__ import annotations

import plistlib
import struct
from pathlib import Path
from typing import Callable

MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC = 0xCAFEBABE
MH_EXECUTE = 0x2
MH_DYLIB = 0x6
CPU_TYPE_X86_64 = 0x01000007
CPU_TYPE_ARM64 = 0x0100000C
CPU_SUBTYPE_X86_64_ALL = 3
CPU_SUBTYPE_ARM64_ALL = 0

LC_SEGMENT_64 = 0x19
LC_UUID = 0x1B
LC_LOAD_DYLIB = 0xC
LC_MAIN = 0x80000028

MACH_HEADER_64_SIZE = 32
SEGMENT_COMMAND_64_SIZE = 72
SECTION_64_SIZE = 80


def _pad8(data: bytes) -> bytes:
    return data + b"\x00" * (-len(data) % 8)


def section_64(sectname: bytes, segname: bytes, addr: int, size: int, offset: int) -> bytes:
    return struct.pack(
        "<16s16sQQIIIIIIII",
        sectname.ljust(16, b"\x00"), segname.ljust(16, b"\x00"),
        addr, size, offset, 4, 0, 0, 0x80000400, 0, 0, 0,
    )


def segment_64(
    name: bytes, vmaddr: int, vmsize: int, fileoff: int, filesize: int,
    prot: int = 5, sections: list[bytes] | None = None,
) -> bytes:
    sections = sections or []
    body = b"".join(sections)
    return struct.pack(
        "<II16sQQQQiiII",
        LC_SEGMENT_64, SEGMENT_COMMAND_64_SIZE + len(body), name.ljust(16, b"\x00"),
        vmaddr, vmsize, fileoff, filesize, prot, prot, len(sections), 0,
    ) + body


def uuid_command(uuid: bytes = bytes(range(16))) -> bytes:
    return struct.pack("<II16s", LC_UUID, 24, uuid)


def main_command(entryoff: int = 0x1000, stacksize: int = 0) -> bytes:
    return struct.pack("<IIQQ", LC_MAIN, 24, entryoff, stacksize)


def dylib_command(path: bytes = b"/usr/lib/libSystem.B.dylib") -> bytes:
    name = _pad8(path + b"\x00")
    return struct.pack("<IIIIII", LC_LOAD_DYLIB, 24 + len(name), 24, 2, 0x010000, 0x010000) + name


def macho_64(cputype: int, subtype: int, filetype: int, commands: list[bytes], payload: bytes = b"") -> bytes:
    body = b"".join(commands)
    header = struct.pack(
        "<IiiIIIII", MH_MAGIC_64, cputype, subtype, filetype, len(commands), len(body), 0x00200085, 0
    )
    return header + body + payload


def _text_segment(code_len: int) -> bytes:
    return segment_64(
        b"__TEXT", 0x100000000, 0x4000, 0, 0x4000, 5,
        [section_64(b"__text", b"__TEXT", 0x100001000, code_len, 0x1000)],
    )


def fat_binary(slices: list[tuple[int, int, bytes]]) -> bytes:
    """Universal binary: ``slices`` is ``[(cputype, cpusubtype, macho_bytes), ...]``."""
    align = 12
    page = 1 << align
    offset = ((8 + 20 * len(slices)) + page - 1) // page * page
    header = struct.pack(">II", FAT_MAGIC, len(slices))
    arches, blobs = b"", b""
    for cputype, subtype, blob in slices:
        arches += struct.pack(">iiIII", cputype, subtype, offset, len(blob), align)
        padded = blob + b"\x00" * (-len(blob) % page)
        blobs += padded
        offset += len(padded)
    table = header + arches
    return table + b"\x00" * (-len(table) % page) + blobs


def apple_seeds() -> dict[str, bytes]:
    code = b"\xc0\x03\x5f\xd6" * 8  # arm64 `ret` repeated, just filler bytes
    arm_exec = macho_64(
        CPU_TYPE_ARM64, CPU_SUBTYPE_ARM64_ALL, MH_EXECUTE,
        [_text_segment(len(code)), uuid_command(), main_command(), dylib_command()],
    )
    x86_exec = macho_64(
        CPU_TYPE_X86_64, CPU_SUBTYPE_X86_64_ALL, MH_EXECUTE,
        [_text_segment(len(code)), uuid_command(), main_command(), dylib_command()],
    )
    dylib = macho_64(
        CPU_TYPE_ARM64, CPU_SUBTYPE_ARM64_ALL, MH_DYLIB,
        [_text_segment(len(code)), uuid_command(), dylib_command(b"@rpath/libexample.dylib")],
    )
    info = {
        "CFBundleIdentifier": "com.example.test",
        "CFBundleName": "Example",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "1.0",
    }
    launchd = {
        "Label": "com.example.daemon",
        "ProgramArguments": ["/usr/libexec/example", "--flag"],
        "RunAtLoad": True,
        "KeepAlive": False,
    }
    return {
        "macho_arm64_exec.bin": arm_exec,
        "macho_x86_64_exec.bin": x86_exec,
        "macho_dylib.bin": dylib,
        "macho_fat_two_arch.bin": fat_binary(
            [(CPU_TYPE_X86_64, CPU_SUBTYPE_X86_64_ALL, x86_exec),
             (CPU_TYPE_ARM64, CPU_SUBTYPE_ARM64_ALL, arm_exec)]
        ),
        "info_xml.plist": plistlib.dumps(info, fmt=plistlib.FMT_XML),
        "info_binary.plist": plistlib.dumps(info, fmt=plistlib.FMT_BINARY),
        "launchd_xml.plist": plistlib.dumps(launchd, fmt=plistlib.FMT_XML),
    }


PROFILES: dict[str, Callable[[], dict[str, bytes]]] = {"apple": apple_seeds}


def seed_corpus(profile: str, dest: Path, *, overwrite: bool = False) -> list[Path]:
    """Write a profile's seeds into ``dest``; returns the files actually written."""
    try:
        seeds = PROFILES[profile]()
    except KeyError:
        raise ValueError(f"unknown profile '{profile}'. Available: {', '.join(PROFILES)}") from None
    dest.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, data in seeds.items():
        path = dest / name
        if path.exists() and not overwrite:
            continue
        path.write_bytes(data)
        written.append(path)
    return written
