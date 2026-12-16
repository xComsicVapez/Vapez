"""Autonomous-ish agent loop for hands-on OS testing.

The agent does real work against a registered target: fuzz for a batch of
iterations, triage any new findings, record what it decided and why, then
either stop or propose/execute the next batch. It is deliberately bounded —
you pick the max steps — so it never runs forever without you asking.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .analyzer import apply_triage_to_finding, load_repro_bytes, suggest_next_inputs, triage
from .config import Workspace
from .fuzzer import Fuzzer
from .llm import LLMClient
from .memory import Memory
from .review import record_hits, review_source
from .targets import SourceTarget, Target


@dataclass
class AgentStepResult:
    step: int
    action: str
    summary: str
    crashes: int = 0
    findings_triaged: int = 0


@dataclass
class Agent:
    """Drive a short campaign of fuzz → triage → suggest cycles."""

    memory: Memory
    workspace: Workspace
    target: Target
    target_id: int | None
    llm: LLMClient | None = None
    fuzz_batch: int = 50
    seed: int | None = 0

    def run(self, max_steps: int = 3) -> list[AgentStepResult]:
        results: list[AgentStepResult] = []
        self.memory.log(
            "agent.start",
            f"agent starting on {self.target.name} for up to {max_steps} steps",
            actor="agent",
        )

        for step in range(1, max_steps + 1):
            if isinstance(self.target, SourceTarget):
                result = self._step_review(step)
            else:
                result = self._step_fuzz_and_triage(step)
            results.append(result)
            self.memory.log(
                "agent.step",
                f"step {step}: {result.action} — {result.summary}",
                actor="agent",
                data={"crashes": result.crashes, "triaged": result.findings_triaged},
            )

            suggestions = suggest_next_inputs(self.memory, self.llm, limit=3)
            for s in suggestions:
                self.memory.add_note(f"[agent suggestion] {s}", author="agent")

            # Stop early if we already have crashes and user asked for a short run.
            if result.crashes and step >= 1 and max_steps <= 2:
                break

        self.memory.log("agent.done", f"agent finished after {len(results)} steps", actor="agent")
        return results

    def _step_fuzz_and_triage(self, step: int) -> AgentStepResult:
        fuzzer = Fuzzer(
            target=self.target,
            workspace_corpus=self.workspace.corpus_dir,
            workspace_crashes=self.workspace.crashes_dir,
            memory=self.memory,
            target_id=self.target_id,
            seed=(self.seed or 0) + step,
        )
        stats = fuzzer.run(iterations=self.fuzz_batch, stop_on_first_crash=False)
        triaged = self._triage_untriaged()
        return AgentStepResult(
            step=step,
            action="fuzz+triage",
            summary=(
                f"{stats.iterations} iters, {stats.crashes} crashes, "
                f"{stats.hangs} hangs, {triaged} findings triaged"
            ),
            crashes=stats.crashes + stats.hangs,
            findings_triaged=triaged,
        )

    def _step_review(self, step: int) -> AgentStepResult:
        assert isinstance(self.target, SourceTarget)
        hits = review_source(self.target)
        recorded = record_hits(self.memory, self.target_id, hits)
        triaged = self._triage_untriaged(static_only=True)
        return AgentStepResult(
            step=step,
            action="source-review",
            summary=f"{recorded} static hits recorded, {triaged} marked triaged",
            crashes=0,
            findings_triaged=triaged,
        )

    def _triage_untriaged(self, static_only: bool = False) -> int:
        from .targets import ExecResult

        count = 0
        for finding in self.memory.list_findings(limit=50, only_untriaged=True):
            if static_only and finding["signal"] != "static":
                continue
            data = load_repro_bytes(finding["repro_path"])
            # Reconstruct a minimal ExecResult from stored fields for triage.
            status = "crash"
            title = finding["title"] or ""
            if title.startswith("hang"):
                status = "hang"
            result = ExecResult(
                status=status,
                signal=finding["signal"],
                detail=finding["detail"] or "",
                output=_read_output_sidecar(finding["repro_path"]),
            )
            t = triage(result, data, self.llm)
            apply_triage_to_finding(self.memory, int(finding["id"]), t)
            count += 1
        return count


def _read_output_sidecar(repro_path: str | None) -> bytes:
    if not repro_path:
        return b""
    meta = Path(repro_path).with_suffix(".txt")
    if meta.is_file():
        return meta.read_bytes()
    return b""
