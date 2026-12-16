"""Crash triage and next-step suggestions.

Always available offline via :func:`heuristic_triage`. When an LLM is
configured, :func:`llm_triage` asks it to explain the crash and propose the
next mutations to try; failures fall back to heuristics so a flaky network
never blocks a campaign.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .llm import LLMClient
from .memory import Memory
from .targets import ExecResult


@dataclass
class Triage:
    """Structured triage result for a single finding or crash."""

    severity: str
    summary: str
    likely_cause: str
    next_steps: list[str]
    source: str  # "heuristic" | "llm"

    def as_text(self) -> str:
        steps = "\n".join(f"  - {s}" for s in self.next_steps) or "  (none)"
        return (
            f"[{self.severity}] {self.summary}\n"
            f"likely cause: {self.likely_cause}\n"
            f"next steps:\n{steps}\n"
            f"(source: {self.source})"
        )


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
                "Shrink the input (binary search) to find the minimal hang trigger.",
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

    if signal in {"SIGSEGV", "SIGBUS"} or "segmentation fault" in out or "segfault" in detail:
        return Triage(
            severity="high",
            summary=f"Crash via {signal or 'SIGSEGV'} — likely invalid memory access.",
            likely_cause="Null/wild pointer dereference, buffer overflow, or corrupted control flow.",
            next_steps=[
                "Replay the saved reproducer under a debugger (gdb / lldb).",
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

    if "panic" in out or "oops" in out:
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


_LLM_SYSTEM = (
    "You are a security engineer helping a developer test THEIR OWN operating "
    "system. Be concrete and actionable. Respond ONLY with a JSON object with "
    "keys: severity (critical|high|medium|low), summary, likely_cause, "
    "next_steps (array of short strings). No markdown fences."
)


def llm_triage(client: LLMClient, result: ExecResult, data: bytes | None = None) -> Triage:
    """Ask a configured LLM to triage a crash; falls back to heuristics on failure."""
    size = len(data) if data is not None else 0
    preview = data[:64].hex() if data else ""
    user = (
        f"status={result.status}\n"
        f"signal={result.signal}\n"
        f"returncode={result.returncode}\n"
        f"detail={result.detail}\n"
        f"input_size={size}\n"
        f"input_hex_prefix={preview}\n"
        f"--- output ---\n{result.output_text(2000)}\n"
    )
    try:
        text = client.chat(
            [
                {"role": "system", "content": _LLM_SYSTEM},
                {"role": "user", "content": user},
            ]
        )
        parsed = _parse_json_object(text)
        return Triage(
            severity=str(parsed.get("severity", "medium")),
            summary=str(parsed.get("summary", "LLM triage")),
            likely_cause=str(parsed.get("likely_cause", "")),
            next_steps=[str(s) for s in parsed.get("next_steps", [])][:8],
            source="llm",
        )
    except Exception:  # noqa: BLE001 — always fall back
        return heuristic_triage(result, data)


def triage(result: ExecResult, data: bytes | None, client: LLMClient | None) -> Triage:
    if client is not None and client.available:
        return llm_triage(client, result, data)
    return heuristic_triage(result, data)


def apply_triage_to_finding(memory: Memory, finding_id: int, triage_result: Triage) -> None:
    """Persist triage text onto a finding and mark it triaged."""
    detail = triage_result.as_text()
    memory.conn.execute(
        "UPDATE findings SET severity = ?, detail = ?, triaged = 1 WHERE id = ?",
        (triage_result.severity, detail, finding_id),
    )
    memory.conn.commit()
    memory.log("triage", f"finding #{finding_id} triaged ({triage_result.source})",
               data={"severity": triage_result.severity})


def suggest_next_inputs(memory: Memory, client: LLMClient | None, limit: int = 5) -> list[str]:
    """Propose the next things to try, using history + optional LLM."""
    findings = memory.list_findings(limit=20)
    recent = memory.events(limit=30)
    history_lines = [
        f"- [{r['severity']}] {r['title']} signal={r['signal']}" for r in findings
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


def _parse_json_object(text: str) -> dict:
    raw = _extract_json(text)
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def load_repro_bytes(repro_path: str | None) -> bytes | None:
    if not repro_path:
        return None
    path = Path(repro_path)
    if path.is_file():
        return path.read_bytes()
    return None
