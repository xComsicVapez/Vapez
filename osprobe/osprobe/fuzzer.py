"""Mutation fuzzer that drives a Target and persists crashes.

The fuzzer loads a seed corpus (or invents a tiny default one), mutates inputs
with :class:`~osprobe.mutator.Mutator`, exercises the target, and on every
crash/hang writes a reproducer to the crashes directory and records a finding
in memory. Corpus entries that exercise new behavior can be kept for further
mutation; the loop is intentionally simple and dependency-free so it runs
against any of the supported target kinds.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .memory import Memory
from .mutator import Mutator
from .targets import STATUS_OK, ExecResult, Target


@dataclass
class FuzzStats:
    iterations: int = 0
    crashes: int = 0
    hangs: int = 0
    errors: int = 0
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    @property
    def elapsed(self) -> float:
        end = self.finished_at if self.finished_at is not None else time.time()
        return max(0.0, end - self.started_at)


CrashCallback = Callable[[bytes, ExecResult, Path], None]


@dataclass
class Fuzzer:
    """Run a mutation-based fuzz campaign against a single Target."""

    target: Target
    workspace_corpus: Path
    workspace_crashes: Path
    memory: Memory | None = None
    target_id: int | None = None
    seed: int | None = None
    max_len: int = 1 << 16

    def __post_init__(self) -> None:
        self.mutator = Mutator(seed=self.seed, max_len=self.max_len)
        self.workspace_corpus.mkdir(parents=True, exist_ok=True)
        self.workspace_crashes.mkdir(parents=True, exist_ok=True)

    def load_corpus(self) -> list[bytes]:
        entries: list[bytes] = []
        for path in sorted(self.workspace_corpus.iterdir()):
            if path.is_file() and not path.name.startswith("."):
                entries.append(path.read_bytes())
        if not entries:
            # A tiny default seed corpus so a brand-new workspace still runs.
            defaults = [
                b"\x00",
                b"AAAA",
                b"\xff" * 16,
                b"GET / HTTP/1.0\r\n\r\n",
                b"{" + b"A" * 64 + b"}",
            ]
            for i, seed in enumerate(defaults):
                (self.workspace_corpus / f"seed_{i:02d}.bin").write_bytes(seed)
                entries.append(seed)
        return entries

    def _save_crash(self, data: bytes, result: ExecResult) -> Path:
        digest = hashlib.sha1(data).hexdigest()[:12]
        name = f"{result.status}_{digest}.bin"
        path = self.workspace_crashes / name
        path.write_bytes(data)
        meta = path.with_suffix(".txt")
        meta.write_text(
            f"status={result.status}\n"
            f"signal={result.signal}\n"
            f"returncode={result.returncode}\n"
            f"detail={result.detail}\n"
            f"duration={result.duration:.4f}\n"
            f"--- output ---\n{result.output_text()}\n",
            encoding="utf-8",
        )
        return path

    def run(
        self,
        iterations: int = 100,
        *,
        on_crash: CrashCallback | None = None,
        stop_on_first_crash: bool = False,
    ) -> FuzzStats:
        corpus = self.load_corpus()
        stats = FuzzStats()
        run_id: int | None = None
        if self.memory is not None:
            run_id = self.memory.start_run(self.target_id, strategy="mutation", data={
                "iterations": iterations,
                "target": self.target.name,
            })
            self.memory.log(
                "fuzz.start",
                f"fuzzing {self.target.name} for {iterations} iterations "
                f"(corpus={len(corpus)})",
            )

        try:
            for i in range(iterations):
                seed = corpus[i % len(corpus)]
                data = self.mutator.mutate(seed, corpus)
                result = self.target.exercise(data)
                stats.iterations += 1

                if result.status == STATUS_OK:
                    # Keep short interesting-looking inputs in the corpus.
                    if 0 < len(data) <= 256 and data not in corpus and (i % 17 == 0):
                        corpus.append(data)
                        digest = hashlib.sha1(data).hexdigest()[:10]
                        (self.workspace_corpus / f"kept_{digest}.bin").write_bytes(data)
                    continue

                if result.status == "hang":
                    stats.hangs += 1
                elif result.status == "crash":
                    stats.crashes += 1
                else:
                    stats.errors += 1
                    if self.memory is not None:
                        self.memory.log(
                            "fuzz.error",
                            f"iteration {i}: {result.detail or result.status}",
                        )
                    continue

                repro = self._save_crash(data, result)
                if self.memory is not None:
                    self.memory.add_finding(
                        run_id=run_id,
                        target_id=self.target_id,
                        severity="high" if result.status == "crash" else "medium",
                        title=f"{result.status} in {self.target.name}",
                        detail=result.detail or result.output_text(800),
                        repro_path=str(repro),
                        signal=result.signal,
                    )
                if on_crash is not None:
                    on_crash(data, result, repro)
                if stop_on_first_crash:
                    break
        finally:
            stats.finished_at = time.time()
            if self.memory is not None and run_id is not None:
                status = "done"
                if stop_on_first_crash and (stats.crashes or stats.hangs):
                    status = "stopped_on_crash"
                self.memory.finish_run(
                    run_id,
                    iterations=stats.iterations,
                    crashes=stats.crashes + stats.hangs,
                    status=status,
                )
                self.memory.log(
                    "fuzz.done",
                    f"fuzzing finished: {stats.iterations} iters, "
                    f"{stats.crashes} crashes, {stats.hangs} hangs "
                    f"in {stats.elapsed:.1f}s",
                )
        return stats
