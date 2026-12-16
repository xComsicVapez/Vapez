"""Crash triage and next-step suggestions.

Always available offline via :func:`heuristic_triage`. When one or more LLM
backends are configured, :func:`llm_triage` asks them to explain the crash:

* With a single backend, its answer is used (failing back to heuristics on any
  error).
* With two or more, every backend answers in parallel and :func:`consensus`
  combines them by weighted vote, reporting how strongly they agreed. This is
  how adding hardware makes triage more reliable.

The tool improves over time through two mechanisms that need no training:
prompts include similar past findings and the developer's recorded
corrections as examples, and the offline heuristics apply any severity the
developer previously assigned to the same crash signature.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .memory import Memory
from .targets import ExecResult

SEVERITIES = ["low", "medium", "high", "critical"]


@dataclass
class Triage:
    """Structured triage result for a single finding or crash."""

    severity: str
    summary: str
    likely_cause: str
    next_steps: list[str]
    source: str  # "heuristic" | "llm" | "llm-ensemble(n)" (+ "+feedback")
    agreement: float | None = None
    models: list[str] = field(default_factory=list)

    def as_text(self) -> str:
        steps = "\n".join(f"  - {s}" for s in self.next_steps) or "  (none)"
        extra = ""
        if self.agreement is not None:
            extra = f"\nmodel agreement: {self.agreement:.0%} ({', '.join(self.models)})"
        return (
            f"[{self.severity}] {self.summary}\n"
            f"likely cause: {self.likely_cause}\n"
            f"next steps:\n{steps}\n"
            f"(source: {self.source}){extra}"
        )


def normalize_severity(value: object) -> str:
    text = str(value).strip().lower()
    return text if text in SEVERITIES else "medium"


# -- heuristics (offline, free) ----------------------------------------------
def heuristic_triage(result: ExecResult, data: bytes | None = None) -> Triage:
    """Local, free triage that needs no network and no API key."""
    signal = (result.signal or "").upper()
    detail = (result.detail or "").lower()
    out = result.output_text().lower()
    size = len(data) if data is not None else 0

    if result.status == "hang":
        return Triage(
            severity="medium",
            summary="Target hung (timeout) on this input.",
            likely_cause="Infinite loop, deadlock, or blocking I/O waiting on the input.",
            next_steps=[
                "Re-run with a shorter timeout to confirm hang vs. slow path.",
                "Shrink the input (`osprobe minimize`) to find the minimal hang trigger.",
                "If this is a kernel, check whether the input stalls a syscall or driver.",
            ],
            source="heuristic",
        )

    if "asan" in out or "addresssanitizer" in out:
        return Triage(
            severity="critical",
            summary="AddressSanitizer reported a memory error.",
            likely_cause="Heap/stack buffer overflow, use-after-free, or similar memory bug.",
            next_steps=[
                "Save the ASan report and the reproducer together.",
                "Rebuild with symbols (-g) and re-run the reproducer for a stack trace.",
                "Minimize the input and file a finding with the stack.",
            ],
            source="heuristic",
        )

    if "uncaught exception" in out:
        return Triage(
            severity="medium",
            summary="Uncaught Objective-C exception terminated the process.",
            likely_cause="An NSException (bad index, nil argument, invalid state) escaped to the "
                         "top level, usually from unvalidated input reaching a framework call.",
            next_steps=[
                "Read the exception name/reason and the throwing call in the backtrace.",
                "Add input validation before the throwing API, or catch and reject the input.",
                "Check whether attacker-controlled data can pick which exception is thrown.",
            ],
            source="heuristic",
        )

    if signal in {"SIGTRAP", "SIGILL"} or re.search(r"exc_breakpoint|exc_bad_instruction", out) \
            or re.search(r"fatal error:.*\bline \d+", out) or "illegal instruction" in out:
        return Triage(
            severity="medium",
            summary=f"Runtime trap ({signal or 'EXC_BREAKPOINT'}) — a deliberate runtime check failed.",
            likely_cause="Swift precondition (array bounds, integer overflow, force-unwrap of nil, "
                         "forced cast) or __builtin_trap. Typically a crash/DoS rather than memory "
                         "corruption, unless the surrounding code uses unsafe pointers.",
            next_steps=[
                "Run the reproducer under lldb and `bt` to find the failing check.",
                "Look for force-unwraps (!), try!, as!, and unchecked arithmetic on input fields.",
                "Confirm no unsafe pointer code is reachable before the trap (that would raise severity).",
            ],
            source="heuristic",
        )

    if signal in {"SIGSEGV", "SIGBUS"} or "segmentation fault" in out or "segfault" in detail \
            or "exc_bad_access" in out:
        return Triage(
            severity="high",
            summary=f"Crash via {signal or 'SIGSEGV / EXC_BAD_ACCESS'} — likely invalid memory access.",
            likely_cause="Null/wild pointer dereference, buffer overflow, or corrupted control flow.",
            next_steps=[
                "Replay the saved reproducer under a debugger (lldb / gdb); for EXC_BAD_ACCESS "
                "check the faulting address and `KERN_INVALID_ADDRESS` vs `KERN_PROTECTION_FAILURE`.",
                "Check whether larger or longer inputs also crash (overflow vs. magic value).",
                "If fuzzing a kernel, look for Oops / page-fault lines in the serial log.",
            ],
            source="heuristic",
        )

    if signal == "SIGABRT" or "stack smashing" in out or "double free" in out:
        return Triage(
            severity="high",
            summary=f"Abort ({signal or 'SIGABRT'}) — assertion, abort(), or heap check failed.",
            likely_cause="Failed assert, heap corruption detected by the allocator, or stack canary.",
            next_steps=[
                "Capture stderr around the abort for the assertion message.",
                "Replay under ASan/UBSan if not already.",
                "Bisect the input length around the current size "
                f"({size} bytes) to see if length is the trigger.",
            ],
            source="heuristic",
        )

    if "panic" in out or "oops" in out or "kernel trap" in out:
        return Triage(
            severity="critical",
            summary="Kernel panic / Oops detected in target output.",
            likely_cause="Kernel bug triggered by the crafted input (syscall, driver, or parser).",
            next_steps=[
                "Preserve the full serial log with the panic backtrace.",
                "Confirm the reproducer is deterministic across reboots.",
                "Map the panic PC / symbol to the responsible subsystem.",
            ],
            source="heuristic",
        )

    return Triage(
        severity="medium",
        summary=f"Target reported status={result.status}: {result.detail or 'no detail'}.",
        likely_cause="Unhandled error path or unexpected exit; needs closer inspection.",
        next_steps=[
            "Inspect the saved output (.txt next to the reproducer).",
            "Replay the reproducer manually to confirm.",
            "Ask the agent to propose related mutations once more crashes accumulate.",
        ],
        source="heuristic",
    )


def static_triage(title: str, severity: str) -> Triage:
    return Triage(
        severity=normalize_severity(severity),
        summary=title or "static finding",
        likely_cause="Flagged by a source-review pattern match.",
        next_steps=[
            "Inspect the surrounding function for bounds checks.",
            "Add a regression test once fixed.",
        ],
        source="heuristic",
    )


# -- LLM triage ---------------------------------------------------------------
_LLM_SYSTEM = (
    "You are a security engineer helping a developer test THEIR OWN operating "
    "system. Be concrete and actionable. Respond ONLY with a JSON object with "
    "keys: severity (critical|high|medium|low), summary, likely_cause, "
    "next_steps (array of short strings). No markdown fences."
)


def build_prompt(result: ExecResult, data: bytes | None, context: str = "") -> str:
    size = len(data) if data is not None else 0
    preview = data[:64].hex() if data else ""
    prompt = (
        f"status={result.status}\n"
        f"signal={result.signal}\n"
        f"returncode={result.returncode}\n"
        f"detail={result.detail}\n"
        f"input_size={size}\n"
        f"input_hex_prefix={preview}\n"
        f"--- output ---\n{result.output_text(2000)}\n"
    )
    if context:
        prompt += f"\n--- what this project has already learned ---\n{context}\n"
    return prompt


def gather_context(memory: Memory, row: Any) -> str:
    """Examples from memory to include in a prompt: similar findings + corrections."""
    lines: list[str] = []
    for similar in memory.similar_findings(
        int(row["id"]), row["signature"], row["signal"], limit=3
    ):
        first = (similar["detail"] or "").splitlines()[0:1]
        lines.append(
            f"- similar past finding '{similar['title']}' was triaged "
            f"severity={similar['severity']} {first[0] if first else ''}".rstrip()
        )
    for fb in memory.feedback_examples(limit=4):
        sev = f" severity should be '{fb['corrected_severity']}'" if fb["corrected_severity"] else ""
        note = f" — {fb['note']}" if fb["note"] else ""
        lines.append(
            f"- developer marked '{fb['title']}' (signal={fb['signal']}) "
            f"{fb['verdict']}{sev}{note}"
        )
    return "\n".join(lines)


def _parse_reply(text: str) -> dict[str, Any]:
    data = json.loads(_extract_json(text))
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def _normalize_step(step: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", step.lower()).strip()


def consensus(parsed: list[tuple[str, float, dict[str, Any]]]) -> Triage:
    """Combine per-model answers into one triage by weighted vote.

    ``parsed`` holds ``(backend name, weight, answer)``. Severity is chosen by
    total weight; ties go to the higher severity (the conservative call). Next
    steps are merged and ranked by how many weighted models proposed them.
    """
    scores: dict[str, float] = defaultdict(float)
    for _, weight, answer in parsed:
        scores[normalize_severity(answer.get("severity"))] += weight
    total = sum(scores.values()) or 1.0
    top = max(scores, key=lambda s: (scores[s], SEVERITIES.index(s)))

    lead_name, _, lead = max(
        (p for p in parsed if normalize_severity(p[2].get("severity")) == top),
        key=lambda p: p[1],
    )
    step_scores: dict[str, float] = defaultdict(float)
    step_text: dict[str, str] = {}
    order: dict[str, int] = {}
    for _, weight, answer in parsed:
        for step in answer.get("next_steps", []) or []:
            key = _normalize_step(str(step))
            if not key:
                continue
            step_scores[key] += weight
            step_text.setdefault(key, str(step))
            order.setdefault(key, len(order))
    ranked = sorted(step_scores, key=lambda k: (-step_scores[k], order[k]))[:8]
    return Triage(
        severity=top,
        summary=str(lead.get("summary", "LLM triage")),
        likely_cause=str(lead.get("likely_cause", "")),
        next_steps=[step_text[k] for k in ranked],
        source=f"llm-ensemble({len(parsed)})",
        agreement=scores[top] / total,
        models=[name for name, _, _ in parsed],
    )


def llm_triage(
    client: Any, result: ExecResult, data: bytes | None = None, context: str = ""
) -> Triage:
    """Triage with a configured client or pool; falls back to heuristics on failure."""
    messages = [
        {"role": "system", "content": _LLM_SYSTEM},
        {"role": "user", "content": build_prompt(result, data, context)},
    ]
    try:
        if getattr(client, "use_ensemble", False):
            parsed: list[tuple[str, float, dict[str, Any]]] = []
            for reply in client.chat_many(messages):
                try:
                    parsed.append((reply.backend.name, reply.backend.weight, _parse_reply(reply.text)))
                except (ValueError, json.JSONDecodeError):
                    continue
            if parsed:
                return consensus(parsed)
        else:
            answer = _parse_reply(client.chat(messages))
            return Triage(
                severity=normalize_severity(answer.get("severity")),
                summary=str(answer.get("summary", "LLM triage")),
                likely_cause=str(answer.get("likely_cause", "")),
                next_steps=[str(s) for s in answer.get("next_steps", [])][:8],
                source="llm",
            )
    except Exception:  # noqa: BLE001 — always fall back
        pass
    return heuristic_triage(result, data)


def triage(
    result: ExecResult,
    data: bytes | None,
    client: Any | None,
    *,
    context: str = "",
    learned_severity: str | None = None,
) -> Triage:
    """Triage one crash. Pure function of its arguments, safe to run in a thread."""
    if client is not None and client.available:
        t = llm_triage(client, result, data, context)
    else:
        t = heuristic_triage(result, data)
    if learned_severity and learned_severity != t.severity:
        t.severity = normalize_severity(learned_severity)
        t.source += "+feedback"
    return t


def apply_triage_to_finding(memory: Memory, finding_id: int, triage_result: Triage) -> None:
    """Persist triage text onto a finding and mark it triaged."""
    memory.conn.execute(
        "UPDATE findings SET severity = ?, detail = ?, triaged = 1 WHERE id = ?",
        (triage_result.severity, triage_result.as_text(), finding_id),
    )
    memory.conn.commit()
    memory.log(
        "triage",
        f"finding #{finding_id} triaged ({triage_result.source})",
        data={"severity": triage_result.severity, "agreement": triage_result.agreement},
    )


def _result_from_row(row: Any) -> ExecResult:
    status = "hang" if (row["title"] or "").startswith("hang") else "crash"
    meta = Path(row["repro_path"]).with_suffix(".txt") if row["repro_path"] else None
    output = meta.read_bytes() if meta is not None and meta.is_file() else b""
    return ExecResult(
        status=status, signal=row["signal"], detail=row["detail"] or "", output=output
    )


def triage_pending(
    memory: Memory, client: Any | None, rows: list[Any], *, max_workers: int | None = None
) -> list[tuple[int, Triage]]:
    """Triage findings, in parallel across backends, and persist the results.

    Database reads and writes stay on the calling thread; only the (slow) model
    calls run in workers, bounded by the pool's total capacity. More backends
    therefore means more findings triaged at once.
    """
    jobs: list[tuple[int, Any, ExecResult | None, bytes | None, str, str | None]] = []
    for row in rows:
        fid = int(row["id"])
        if row["signal"] == "static":
            jobs.append((fid, row, None, None, "", None))
            continue
        jobs.append(
            (
                fid,
                row,
                _result_from_row(row),
                load_repro_bytes(row["repro_path"]),
                gather_context(memory, row) if client is not None and client.available else "",
                memory.learned_severity(row["signature"]),
            )
        )

    def work(job: tuple) -> Triage:
        fid, row, result, data, context, learned = job
        if result is None:
            t = static_triage(row["title"], row["severity"])
            if learned and learned != t.severity:
                t.severity = normalize_severity(learned)
                t.source += "+feedback"
            return t
        return triage(result, data, client, context=context, learned_severity=learned)

    workers = max_workers or getattr(client, "total_capacity", 1) or 1
    workers = max(1, min(workers, len(jobs), 16))
    if workers == 1:
        triaged = [work(j) for j in jobs]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            triaged = list(pool.map(work, jobs))

    if client is not None and hasattr(client, "drain_events"):
        for kind, message in client.drain_events():
            memory.log(kind, message)

    done: list[tuple[int, Triage]] = []
    for job, t in zip(jobs, triaged):
        apply_triage_to_finding(memory, job[0], t)
        done.append((job[0], t))
    return done


def suggest_next_inputs(memory: Memory, client: Any | None, limit: int = 5) -> list[str]:
    """Propose the next things to try, using history + optional LLM."""
    findings = memory.list_findings(limit=20)
    recent = memory.events(limit=30)
    history_lines = [
        f"- [{r['severity']}] {r['title']} signal={r['signal']} x{r['occurrences']}"
        for r in findings
    ] + [f"- event:{e['kind']} {e['summary']}" for e in recent[-10:]]

    if client is not None and client.available and history_lines:
        prompt = (
            "Based on this testing history for an OS the developer owns, suggest "
            f"up to {limit} concrete next inputs or tests as a JSON array of short "
            "strings. No markdown.\n\n" + "\n".join(history_lines[-40:])
        )
        try:
            text = client.chat(
                [
                    {"role": "system", "content": "You help plan the next OS security tests."},
                    {"role": "user", "content": prompt},
                ]
            )
            parsed = json.loads(_extract_json(text))
            if isinstance(parsed, list):
                return [str(x) for x in parsed][:limit]
        except Exception:  # noqa: BLE001
            pass

    suggestions: list[str] = []
    if any((f["signal"] or "").upper() == "SIGSEGV" for f in findings):
        suggestions.append("Mutate around the SIGSEGV reproducer: grow length by 2x/4x and flip header bytes.")
    if any(f["title"].startswith("hang") for f in findings):
        suggestions.append("Binary-search the hang input length; also try zero-length and max-length payloads.")
    if any(f["signature"] and not f["triaged"] for f in findings):
        suggestions.append("Run `osprobe minimize <id>` on untriaged crashes to get minimal reproducers.")
    if not findings:
        suggestions.append("Seed the corpus with a few real packets/syscalls from your OS and run 500 iterations.")
    suggestions.append("Review the source tree for unchecked copy loops and panic! / BUG_ON sites.")
    suggestions.append("If QEMU is available, attach a raw drive input and watch the serial log for Oops lines.")
    return suggestions[:limit]


def _extract_json(text: str) -> str:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        return fence.group(1).strip()
    return text


def load_repro_bytes(repro_path: str | None) -> bytes | None:
    if not repro_path:
        return None
    path = Path(repro_path)
    if path.is_file():
        return path.read_bytes()
    return None


__all__ = [
    "Triage",
    "apply_triage_to_finding",
    "consensus",
    "gather_context",
    "heuristic_triage",
    "llm_triage",
    "load_repro_bytes",
    "normalize_severity",
    "static_triage",
    "suggest_next_inputs",
    "triage",
    "triage_pending",
]
