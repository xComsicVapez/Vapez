"""Mutation fuzzer that drives a Target and persists crashes.

The fuzzer loads a seed corpus (or invents a tiny default one), mutates inputs
with :class:`~osprobe.mutator.Mutator`, exercises the target, and records what
it finds:

* Crashes and hangs are **deduplicated by signature**, so one bug that fires a
  hundred times becomes one finding with an occurrence count, not a hundred.
  Signatures are remembered in the database, so dedupe holds across runs.
* The **smallest** input seen for each signature is kept as its reproducer.
* A new crash's input is added to the corpus so later mutations explore its
  neighbourhood, and printable tokens from the corpus feed a mutation
  dictionary so magic values and keywords get reused.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .memory import Memory
from .mutator import Mutator
from .signature import crash_signature
from .targets import STATUS_HANG, STATUS_OK, ExecResult, Target

DEFAULT_TOKENS = [
    b"GET ", b"POST ", b"HTTP/1.1", b"\r\n", b"\x00\x00", b"%s", b"%n", b"../",
    # Mach-O (64/32-bit little endian, universal), property lists, Objective-C format.
    b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe",
    b"bplist00", b"<?xml version=\"1.0\"?>", b"<plist", b"<dict>", b"<key>", b"%@",
]
MAX_CORPUS = 256
MAX_CORPUS_ENTRY = 4096
_PRINTABLE_RUN = re.compile(rb"[\x20-\x7e]{3,16}")


@dataclass
class FuzzStats:
    iterations: int = 0
    crashes: int = 0
    hangs: int = 0
    errors: int = 0
    unique_crashes: int = 0
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    @property
    def elapsed(self) -> float:
        end = self.finished_at if self.finished_at is not None else time.time()
        return max(0.0, end - self.started_at)


CrashCallback = Callable[[bytes, ExecResult, Path], None]


@dataclass
class _Known:
    finding_id: int | None
    path: Path
    size: int


def extract_tokens(corpus: list[bytes], limit: int = 64) -> list[bytes]:
    """Printable runs from the corpus plus common protocol tokens."""
    found: dict[bytes, None] = dict.fromkeys(DEFAULT_TOKENS)
    for entry in corpus:
        for match in _PRINTABLE_RUN.findall(entry):
            found.setdefault(match, None)
            if len(found) >= limit:
                return list(found)
    return list(found)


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
        path = self.workspace_crashes / f"{result.status}_{digest}.bin"
        path.write_bytes(data)
        path.with_suffix(".txt").write_text(
            f"status={result.status}\n"
            f"signal={result.signal}\n"
            f"returncode={result.returncode}\n"
            f"detail={result.detail}\n"
            f"duration={result.duration:.4f}\n"
            f"--- output ---\n{result.output_text()}\n",
            encoding="utf-8",
        )
        return path

    def _discard(self, path: Path) -> None:
        for p in (path, path.with_suffix(".txt")):
            if p.exists():
                p.unlink()

    def _load_known(self) -> dict[str, _Known]:
        known: dict[str, _Known] = {}
        if self.memory is None:
            return known
        for signature, row in self.memory.findings_by_signature(self.target_id).items():
            repro = row["repro_path"]
            path = Path(repro) if repro else Path()
            size = path.stat().st_size if repro and path.is_file() else 1 << 30
            known[signature] = _Known(int(row["id"]), path, size)
        return known

    def run(
        self,
        iterations: int = 100,
        *,
        on_crash: CrashCallback | None = None,
        stop_on_first_crash: bool = False,
    ) -> FuzzStats:
        """Fuzz for ``iterations`` executions.

        ``on_crash`` is called once per *new* unique crash. ``stats.crashes`` and
        ``stats.hangs`` count every occurrence; ``stats.unique_crashes`` counts
        distinct signatures first seen in this run.
        """
        corpus = self.load_corpus()
        self.mutator.set_tokens(extract_tokens(corpus))
        stats = FuzzStats()
        known = self._load_known()
        run_id: int | None = None
        if self.memory is not None:
            run_id = self.memory.start_run(self.target_id, strategy="mutation", data={
                "iterations": iterations,
                "target": self.target.name,
            })
            self.memory.log(
                "fuzz.start",
                f"fuzzing {self.target.name} for {iterations} iterations "
                f"(corpus={len(corpus)}, known crashes={len(known)})",
            )

        try:
            for i in range(iterations):
                seed = corpus[i % len(corpus)]
                data = self.mutator.mutate(seed, corpus)
                result = self.target.exercise(data)
                stats.iterations += 1

                if result.status == STATUS_OK:
                    if 0 < len(data) <= 256 and data not in corpus and (i % 17 == 0) \
                            and len(corpus) < MAX_CORPUS:
                        corpus.append(data)
                        digest = hashlib.sha1(data).hexdigest()[:10]
                        (self.workspace_corpus / f"kept_{digest}.bin").write_bytes(data)
                    continue

                if result.status == STATUS_HANG:
                    stats.hangs += 1
                elif result.is_crash:
                    stats.crashes += 1
                else:
                    stats.errors += 1
                    if self.memory is not None:
                        self.memory.log(
                            "fuzz.error",
                            f"iteration {i}: {result.detail or result.status}",
                        )
                    continue

                signature = crash_signature(result)
                existing = known.get(signature)
                if existing is not None:
                    self._record_repeat(existing, signature, data, result, known)
                else:
                    self._record_new(
                        signature, data, result, run_id, known, corpus, stats, on_crash
                    )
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
                    f"({stats.unique_crashes} new unique) in {stats.elapsed:.1f}s",
                )
        return stats

    def _record_repeat(
        self,
        existing: _Known,
        signature: str,
        data: bytes,
        result: ExecResult,
        known: dict[str, _Known],
    ) -> None:
        if self.memory is not None and existing.finding_id is not None:
            self.memory.bump_finding(existing.finding_id)
        if len(data) < existing.size:
            path = self._save_crash(data, result)
            if path != existing.path:
                if existing.path.name:
                    self._discard(existing.path)
                if self.memory is not None and existing.finding_id is not None:
                    self.memory.update_finding_repro(existing.finding_id, str(path))
            known[signature] = _Known(existing.finding_id, path, len(data))

    def _record_new(
        self,
        signature: str,
        data: bytes,
        result: ExecResult,
        run_id: int | None,
        known: dict[str, _Known],
        corpus: list[bytes],
        stats: FuzzStats,
        on_crash: CrashCallback | None,
    ) -> None:
        stats.unique_crashes += 1
        repro = self._save_crash(data, result)
        finding_id: int | None = None
        if self.memory is not None:
            finding_id = self.memory.add_finding(
                run_id=run_id,
                target_id=self.target_id,
                severity="high" if result.status == "crash" else "medium",
                title=f"{result.status} in {self.target.name}",
                detail=result.detail or result.output_text(800),
                repro_path=str(repro),
                signal=result.signal,
                signature=signature,
            )
        known[signature] = _Known(finding_id, repro, len(data))
        if len(data) <= MAX_CORPUS_ENTRY and data not in corpus and len(corpus) < MAX_CORPUS:
            corpus.append(data)
        if on_crash is not None:
            on_crash(data, result, repro)
