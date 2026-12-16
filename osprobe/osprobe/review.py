"""Lightweight source-tree review for OS code you own.

Scans files under a :class:`~osprobe.targets.SourceTarget` for patterns that
often indicate unsafe code (unchecked copies, gets, gets-like, sprintf into
fixed buffers, TODO-security markers, panic sites). Results are recorded as
findings so they show up next to dynamic fuzz results in memory.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .memory import Memory
from .signature import static_signature
from .targets import SourceTarget

# Patterns are intentionally simple and high-signal; this is a triage aid, not
# a full static analyzer. Each entry: (regex, severity, title template).
RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\bgets\s*\("), "critical", "use of gets() — unbounded stack write"),
    (re.compile(r"\bstrcpy\s*\("), "high", "strcpy() without bounds check"),
    (re.compile(r"\bstrcat\s*\("), "high", "strcat() without bounds check"),
    (re.compile(r"\bsprintf\s*\("), "high", "sprintf() into a buffer — prefer snprintf"),
    (re.compile(r"\bscanf\s*\(\s*\"[^\"]*%s"), "high", "scanf %s without width limit"),
    (re.compile(r"\bmemcpy\s*\([^,]+,\s*[^,]+,\s*[^)]*\)"), "medium", "memcpy — verify length is trusted"),
    (re.compile(r"\bBUG_ON\s*\("), "medium", "BUG_ON site — confirm it cannot be attacker-triggered"),
    (re.compile(r"\bpanic\s*!\s*\("), "medium", "Rust panic! — check whether untrusted input can reach it"),
    (re.compile(r"\bunwrap\s*\(\s*\)"), "low", "unwrap() — panic on None/Err; prefer expect or ?"),
    (re.compile(r"TODO.*(?:security|unsafe|overflow|bounds)", re.IGNORECASE), "low", "security-related TODO"),
    (re.compile(r"\bunsafe\s*\{"), "low", "unsafe block — audit invariants"),
    # C / C++ / Objective-C / Swift / kernel-style code
    (re.compile(r"\balloca\s*\("), "high", "alloca() — attacker-sized stack allocation can overflow the stack"),
    (re.compile(r"\b(?:system|popen)\s*\("), "high", "system()/popen() — command injection if any input reaches it"),
    (re.compile(r"\b(?:printf|NSLog)\s*\(\s*[A-Za-z_]\w*\s*\)"), "high", "format string taken from a variable"),
    (re.compile(r"\b(?:copyin|copyout|copyinstr)\s*\("), "medium", "copyin/copyout — verify the user-supplied length is bounded"),
    (re.compile(r"\b(?:kalloc|IOMalloc|kmem_alloc)\w*\s*\("), "medium", "kernel allocation — check the size arithmetic cannot overflow"),
    (re.compile(r"\bmemmove\s*\([^,]+,\s*[^,]+,\s*[^)]*\)"), "medium", "memmove — verify length is trusted"),
    (re.compile(r"\bstrncpy\s*\("), "low", "strncpy does not NUL-terminate on truncation"),
    (re.compile(r"\bunsafeBitCast\b|\bUnsafe(?:Mutable)?(?:Raw)?(?:Buffer)?Pointer\b|\bwithUnsafe\w*"), "low",
     "Swift unsafe pointer API — audit bounds and lifetime"),
    (re.compile(r"\btry!|\bas!\s|\w!\.\w|\w!\["), "low",
     "Swift force try/cast/unwrap traps on bad input — reachable from untrusted data?"),
    (re.compile(r"\bNSTask\b|\bProcess\(\)"), "medium", "spawns a process — check argument and path injection"),
]


@dataclass
class ReviewHit:
    path: Path
    line: int
    severity: str
    title: str
    snippet: str


def review_source(target: SourceTarget, *, max_hits: int = 200) -> list[ReviewHit]:
    hits: list[ReviewHit] = []
    for path in target.iter_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), start=1):
            for pat, severity, title in RULES:
                if pat.search(line):
                    hits.append(ReviewHit(
                        path=path,
                        line=i,
                        severity=severity,
                        title=title,
                        snippet=line.strip()[:200],
                    ))
                    if len(hits) >= max_hits:
                        return hits
    return hits


def record_hits(
    memory: Memory,
    target_id: int | None,
    hits: list[ReviewHit],
) -> int:
    """Write review hits as findings. Returns how many *new* ones were recorded.

    A hit already known for this target (same rule, file, and line) is counted
    as another occurrence instead of creating a duplicate finding, so re-running
    a review is idempotent.
    """
    known = memory.findings_by_signature(target_id)
    count = 0
    for hit in hits:
        title = f"{hit.title} @ {hit.path}:{hit.line}"
        signature = static_signature(title)
        if signature in known:
            memory.bump_finding(int(known[signature]["id"]))
            continue
        fid = memory.add_finding(
            run_id=None,
            target_id=target_id,
            severity=hit.severity,
            title=title,
            detail=hit.snippet,
            repro_path=None,
            signal="static",
            signature=signature,
        )
        known[signature] = memory.get_finding(fid)
        count += 1
    memory.log("review.done", f"source review recorded {count} new hits ({len(hits)} total)")
    return count
