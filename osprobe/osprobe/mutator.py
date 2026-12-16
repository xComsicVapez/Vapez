"""Mutation engine for the fuzzer.

A small, dependency-free mutator that produces new test inputs from a seed
corpus using classic coverage-fuzzer techniques: bit/byte flips, arithmetic
nudges, insertion of "interesting" boundary values, block duplication/removal,
and splicing two inputs together. The RNG is seedable so runs can be made
deterministic, which matters for reproducing crashes and for tests.
"""

from __future__ import annotations

import random
import struct
from typing import Callable

# Boundary values that disproportionately trigger off-by-one and overflow bugs.
INTERESTING_8 = [0x00, 0x01, 0x7F, 0x80, 0xFF]
INTERESTING_16 = [0x0000, 0x0001, 0x7FFF, 0x8000, 0xFFFF, 0x0100, 0x1000]
INTERESTING_32 = [0x00000000, 0x00000001, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x0000FFFF]

MAX_LEN = 1 << 16


class Mutator:
    """Produces mutated byte strings from a seed and an optional corpus."""

    def __init__(self, seed: int | None = None, max_len: int = MAX_LEN) -> None:
        self.rng = random.Random(seed)
        self.max_len = max_len
        self.tokens: list[bytes] = []
        self._strategies: list[Callable[[bytearray], bytearray]] = [
            self._flip_bits,
            self._flip_bytes,
            self._set_interesting8,
            self._set_interesting16,
            self._set_interesting32,
            self._arith,
            self._insert_block,
            self._delete_block,
            self._duplicate_block,
            self._overwrite_random,
        ]

    def mutate(self, data: bytes, corpus: list[bytes] | None = None) -> bytes:
        """Return one mutated copy of ``data``.

        With some probability the mutation is a splice against a random corpus
        entry; otherwise a random stack of 1-4 point mutations is applied.
        """
        if corpus and len(corpus) > 1 and self.rng.random() < 0.15:
            return self._splice(data, corpus)

        buf = bytearray(data) if data else bytearray(b"\x00")
        rounds = self.rng.randint(1, 4)
        for _ in range(rounds):
            if self.tokens and self.rng.random() < 0.2:
                strategy = self._use_token
            else:
                strategy = self.rng.choice(self._strategies)
            buf = strategy(buf)
            if not buf:
                buf = bytearray(b"\x00")
            if len(buf) > self.max_len:
                del buf[self.max_len :]
        return bytes(buf)

    # -- point mutations ----------------------------------------------------
    def _flip_bits(self, buf: bytearray) -> bytearray:
        n = self.rng.randint(1, 8)
        for _ in range(n):
            pos = self.rng.randrange(len(buf))
            bit = 1 << self.rng.randrange(8)
            buf[pos] ^= bit
        return buf

    def _flip_bytes(self, buf: bytearray) -> bytearray:
        pos = self.rng.randrange(len(buf))
        buf[pos] ^= 0xFF
        return buf

    def _set_interesting8(self, buf: bytearray) -> bytearray:
        pos = self.rng.randrange(len(buf))
        buf[pos] = self.rng.choice(INTERESTING_8)
        return buf

    def _set_interesting16(self, buf: bytearray) -> bytearray:
        if len(buf) < 2:
            return self._set_interesting8(buf)
        pos = self.rng.randrange(len(buf) - 1)
        val = self.rng.choice(INTERESTING_16)
        buf[pos : pos + 2] = struct.pack("<H", val)
        return buf

    def _set_interesting32(self, buf: bytearray) -> bytearray:
        if len(buf) < 4:
            return self._set_interesting16(buf)
        pos = self.rng.randrange(len(buf) - 3)
        val = self.rng.choice(INTERESTING_32)
        buf[pos : pos + 4] = struct.pack("<I", val)
        return buf

    def _arith(self, buf: bytearray) -> bytearray:
        pos = self.rng.randrange(len(buf))
        delta = self.rng.randint(-35, 35)
        buf[pos] = (buf[pos] + delta) & 0xFF
        return buf

    def _overwrite_random(self, buf: bytearray) -> bytearray:
        n = self.rng.randint(1, max(1, len(buf) // 8))
        for _ in range(n):
            pos = self.rng.randrange(len(buf))
            buf[pos] = self.rng.randrange(256)
        return buf

    # -- dictionary mutations ------------------------------------------------
    def set_tokens(self, tokens: list[bytes]) -> None:
        """Set the dictionary of meaningful byte strings (magic values, keywords)."""
        self.tokens = [t for t in tokens if t]

    def _use_token(self, buf: bytearray) -> bytearray:
        token = self.rng.choice(self.tokens)
        pos = self.rng.randrange(len(buf) + 1)
        if self.rng.random() < 0.5:
            buf[pos:pos] = token
        else:
            buf[pos : pos + len(token)] = token
        return buf

    # -- structural mutations ----------------------------------------------
    def _insert_block(self, buf: bytearray) -> bytearray:
        block = bytes(self.rng.randrange(256) for _ in range(self.rng.randint(1, 16)))
        pos = self.rng.randrange(len(buf) + 1)
        buf[pos:pos] = block
        return buf

    def _delete_block(self, buf: bytearray) -> bytearray:
        if len(buf) <= 1:
            return buf
        size = self.rng.randint(1, max(1, len(buf) // 2))
        pos = self.rng.randrange(len(buf) - size + 1)
        del buf[pos : pos + size]
        return buf

    def _duplicate_block(self, buf: bytearray) -> bytearray:
        if len(buf) < 2:
            return buf
        size = self.rng.randint(1, max(1, len(buf) // 2))
        pos = self.rng.randrange(len(buf) - size + 1)
        block = buf[pos : pos + size]
        insert_at = self.rng.randrange(len(buf) + 1)
        buf[insert_at:insert_at] = block
        return buf

    def _splice(self, data: bytes, corpus: list[bytes]) -> bytes:
        other = self.rng.choice(corpus)
        if not data or not other:
            return data or other
        cut_a = self.rng.randrange(1, len(data) + 1) if len(data) > 1 else len(data)
        cut_b = self.rng.randrange(0, len(other)) if len(other) > 1 else 0
        spliced = data[:cut_a] + other[cut_b:]
        return spliced[: self.max_len]
