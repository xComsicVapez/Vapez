"""Bounded agent loop for hands-on OS testing.

Each step does real work against a registered target — fuzz and triage, or
source review — records what it did in memory, and adapts: when a step finds
nothing new the next one fuzzes harder, and when it finds something the
crashing input is already in the corpus for the next step to build on. The loop
is bounded by ``max_steps`` so it never runs unattended without you asking.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .analyzer import suggest_next_inputs, triage_pending
from .config import Workspace
from .fuzzer import Fuzzer
from .memory import Memory
from .review import record_hits, review_source
from .targets import SourceTarget, Target

MAX_ADAPTIVE_BATCH = 2000


@dataclass
class AgentStepResult:
    step: int
    action: str
    summary: str
    crashes: int = 0
    unique: int = 0
    findings_triaged: int = 0


@dataclass
class Agent:
    """Drive a short campaign of fuzz → triage → suggest cycles."""

    memory: Memory
    workspace: Workspace
    target: Target
    target_id: int | None
    llm: Any | None = None
    fuzz_batch: int = 50
    seed: int | None = 0

    def run(self, max_steps: int = 3) -> list[AgentStepResult]:
        results: list[AgentStepResult] = []
        self.memory.log(
            "agent.start",
            f"agent starting on {self.target.name} for up to {max_steps} steps",
            actor="agent",
        )

        batch = self.fuzz_batch
        for step in range(1, max_steps + 1):
            if isinstance(self.target, SourceTarget):
                result = self._step_review(step)
            else:
                result = self._step_fuzz_and_triage(step, batch)
                if result.unique == 0:
                    batch = min(batch * 2, MAX_ADAPTIVE_BATCH)
            results.append(result)
            self.memory.log(
                "agent.step",
                f"step {step}: {result.action} — {result.summary}",
                actor="agent",
                data={"crashes": result.crashes, "unique": result.unique,
                      "triaged": result.findings_triaged},
            )

            for suggestion in suggest_next_inputs(self.memory, self.llm, limit=3):
                self.memory.add_note(f"[agent suggestion] {suggestion}", author="agent", dedupe=True)

        self.memory.log("agent.done", f"agent finished after {len(results)} steps", actor="agent")
        return results

    def _step_fuzz_and_triage(self, step: int, batch: int) -> AgentStepResult:
        fuzzer = Fuzzer(
            target=self.target,
            workspace_corpus=self.workspace.corpus_dir,
            workspace_crashes=self.workspace.crashes_dir,
            memory=self.memory,
            target_id=self.target_id,
            seed=(self.seed or 0) + step,
        )
        stats = fuzzer.run(iterations=batch)
        triaged = self._triage_untriaged(static=False)
        return AgentStepResult(
            step=step,
            action="fuzz+triage",
            summary=(
                f"{stats.iterations} iters, {stats.crashes + stats.hangs} crash events "
                f"({stats.unique_crashes} new unique), {triaged} findings triaged"
            ),
            crashes=stats.crashes + stats.hangs,
            unique=stats.unique_crashes,
            findings_triaged=triaged,
        )

    def _step_review(self, step: int) -> AgentStepResult:
        assert isinstance(self.target, SourceTarget)
        hits = review_source(self.target)
        recorded = record_hits(self.memory, self.target_id, hits)
        triaged = self._triage_untriaged(static=True)
        return AgentStepResult(
            step=step,
            action="source-review",
            summary=f"{recorded} new static hits recorded, {triaged} triaged",
            crashes=0,
            unique=recorded,
            findings_triaged=triaged,
        )

    def _triage_untriaged(self, *, static: bool) -> int:
        rows = [
            r
            for r in self.memory.list_findings(limit=200, only_untriaged=True)
            if (r["signal"] == "static") == static
            and (self.target_id is None or r["target_id"] == self.target_id)
        ]
        if not rows:
            return 0
        return len(triage_pending(self.memory, self.llm, rows))
