#!/usr/bin/env python3
"""Intentionally vulnerable parser used as a demo fuzz target.

THIS IS A TRAINING TARGET. It exists so osprobe can demonstrate finding real
crashes against something you own. Do not deploy it.

Bugs planted on purpose:
  * Input starting with MAGIC\\x00 and longer than 32 bytes → exit 139 (segfault-like)
  * Input containing PANICNOW → prints a kernel-panic-style marker and exits 1
  * Input starting with HANG → sleeps forever (hang detection demo)
  * Input with length exactly 0x4141 (16705) → abort-style exit 134
"""

from __future__ import annotations

import sys
import time


def main() -> int:
    data = sys.stdin.buffer.read()
    if data.startswith(b"HANG"):
        while True:
            time.sleep(60)

    if b"PANICNOW" in data:
        sys.stderr.write("kernel panic - not syncing: demo panic triggered\n")
        sys.stderr.flush()
        return 1

    if data.startswith(b"MAGIC\x00") and len(data) > 32:
        # Simulate a fatal signal exit the way a real segfault looks to the fuzzer.
        sys.stderr.write("segmentation fault (demo)\n")
        sys.stderr.flush()
        return 139

    if len(data) == 0x4141:
        sys.stderr.write("Aborted (demo heap check)\n")
        return 134

    # Happy path: echo a short ack.
    sys.stdout.write(f"ok len={len(data)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
