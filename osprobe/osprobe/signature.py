"""Stable crash signatures for deduplication and learning.

Two crashes that differ only in addresses, counters, or the exact fuzz bytes
should be recognised as the same bug. A signature is a short hash of the crash
status, signal, and the normalised crash-relevant output lines, so it can key
dedupe, "keep the smallest reproducer", and remembered developer feedback.
"""

from __future__ import annotations

import hashlib
import re

from .targets import ExecResult

_HEX = re.compile(r"0x[0-9a-f]+|\b[0-9a-f]{8,}\b")
_NUM = re.compile(r"\d+")
_INTERESTING = re.compile(
    r"panic|oops|fault|abort|overflow|sanitizer|smash|double free|corrupt|"
    r"segmentation|signal|timed out|assert|bug|exc_|fatal error|uncaught exception|"
    r"kernel trap|illegal instruction|crashed",
    re.IGNORECASE,
)


def normalize_text(text: str, max_lines: int = 3) -> str:
    """Reduce output to its crash-relevant, input-independent shape."""
    lines = [ln.strip().lower() for ln in text.splitlines() if ln.strip()]
    relevant = [ln for ln in lines if _INTERESTING.search(ln)] or lines
    normalised = []
    for line in relevant[:max_lines]:
        line = _HEX.sub("<h>", line)
        line = _NUM.sub("<n>", line)
        normalised.append(line)
    return "\n".join(normalised)


def crash_signature(result: ExecResult) -> str:
    parts = [
        result.status,
        (result.signal or "").upper(),
        normalize_text(result.detail or "", max_lines=1),
        normalize_text(result.output_text(1500)),
    ]
    return hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]


def static_signature(title: str) -> str:
    """Signature for source-review findings: the rule plus its location."""
    return hashlib.sha1(("static\x1f" + title).encode("utf-8")).hexdigest()[:16]
