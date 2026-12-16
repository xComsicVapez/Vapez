"""Tests for the mutation engine."""

from __future__ import annotations

from osprobe.mutator import Mutator


def test_mutate_is_deterministic_with_seed():
    a = Mutator(seed=42)
    b = Mutator(seed=42)
    seed = b"HELLO-WORLD"
    outs_a = [a.mutate(seed) for _ in range(20)]
    outs_b = [b.mutate(seed) for _ in range(20)]
    assert outs_a == outs_b


def test_mutate_changes_something():
    m = Mutator(seed=7)
    seed = b"\x00" * 32
    outs = {m.mutate(seed) for _ in range(40)}
    assert len(outs) > 1


def test_mutate_empty_and_max_len():
    m = Mutator(seed=1, max_len=64)
    out = m.mutate(b"")
    assert isinstance(out, bytes)
    assert 1 <= len(out) <= 64
