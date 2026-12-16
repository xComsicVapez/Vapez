"""Shrink a crashing input to the smallest one that still triggers the same bug.

Smaller reproducers are easier to read, debug, and turn into regression tests,
and they make the *cause* visible (for example, "a 33-byte input starting with
this magic value" rather than 4,000 random bytes). The algorithm is delta
debugging: repeatedly delete chunks while the crash signature is unchanged,
halving the chunk size down to single bytes, then try simplifying the
surviving bytes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .signature import crash_signature
from .targets import Target


@dataclass
class MinimizeResult:
    data: bytes
    original_size: int
    executions: int
    reproducible: bool

    @property
    def reduced_by(self) -> int:
        return self.original_size - len(self.data)


def minimize(
    target: Target, data: bytes, *, max_execs: int = 400, simplify_byte: int = 0x41
) -> MinimizeResult:
    """Return the smallest input found that reproduces ``data``'s crash signature."""
    executions = 0

    baseline = target.exercise(data)
    executions += 1
    if not baseline.is_crash:
        return MinimizeResult(data, len(data), executions, reproducible=False)
    wanted = crash_signature(baseline)

    def still_crashes(candidate: bytes) -> bool:
        nonlocal executions
        if executions >= max_execs or not candidate:
            return False
        executions += 1
        result = target.exercise(candidate)
        return result.is_crash and crash_signature(result) == wanted

    current = data
    chunk = max(1, len(current) // 2)
    while chunk >= 1 and executions < max_execs:
        changed = False
        i = 0
        while i < len(current) and executions < max_execs:
            candidate = current[:i] + current[i + chunk :]
            if still_crashes(candidate):
                current = candidate
                changed = True
            else:
                i += chunk
        if chunk == 1 and not changed:
            break
        chunk = chunk if (chunk == 1 and changed) else max(1, chunk // 2)

    simplified = bytearray(current)
    for idx in range(len(simplified)):
        if executions >= max_execs:
            break
        if simplified[idx] == simplify_byte:
            continue
        trial = bytes(simplified[:idx]) + bytes([simplify_byte]) + bytes(simplified[idx + 1 :])
        if still_crashes(trial):
            simplified[idx] = simplify_byte
    return MinimizeResult(bytes(simplified), len(data), executions, reproducible=True)
