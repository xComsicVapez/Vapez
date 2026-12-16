"""End-to-end fuzz + agent tests against the demo vulnerable parser."""

from __future__ import annotations

import sys
from pathlib import Path

from osprobe.agent import Agent
from osprobe.analyzer import heuristic_triage
from osprobe.config import Workspace
from osprobe.fuzzer import Fuzzer
from osprobe.memory import Memory
from osprobe.review import review_source
from osprobe.targets import CommandTarget, ExecResult, SourceTarget

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
PARSER = EXAMPLES / "vulnerable_parser.py"
DEMO_SRC = EXAMPLES / "demo_source"


def test_fuzzer_finds_crash(tmp_path):
    ws = Workspace(tmp_path / ".osprobe").ensure()
    # Seed the corpus with a near-crash input so mutations hit quickly.
    (ws.corpus_dir / "near.bin").write_bytes(b"MAGIC\x00" + b"A" * 20)
    mem = Memory.open(ws.db_path)
    mem.start_session(label="fuzz-test")
    target = CommandTarget(
        name="vuln",
        argv=[sys.executable, str(PARSER)],
        timeout=1.0,
        crash_exit_codes=[139, 134],
    )
    tid = mem.add_target(target.name, target.kind, target.spec())
    fuzzer = Fuzzer(
        target=target,
        workspace_corpus=ws.corpus_dir,
        workspace_crashes=ws.crashes_dir,
        memory=mem,
        target_id=tid,
        seed=123,
    )
    stats = fuzzer.run(iterations=200, stop_on_first_crash=True)
    assert stats.crashes + stats.hangs >= 1
    assert mem.list_findings()
    assert any(ws.crashes_dir.iterdir())
    mem.close()


def test_heuristic_triage_segv():
    r = ExecResult(status="crash", signal="SIGSEGV", detail="terminated by signal SIGSEGV")
    t = heuristic_triage(r, b"A" * 40)
    assert t.severity == "high"
    assert t.source == "heuristic"
    assert t.next_steps


def test_source_review_finds_gets():
    target = SourceTarget(name="src", path=str(DEMO_SRC))
    hits = review_source(target)
    titles = " ".join(h.title for h in hits)
    assert "gets" in titles
    assert "strcpy" in titles


def test_agent_loop(tmp_path):
    ws = Workspace(tmp_path / ".osprobe").ensure()
    (ws.corpus_dir / "near.bin").write_bytes(b"MAGIC\x00" + b"B" * 28)
    mem = Memory.open(ws.db_path)
    mem.start_session(label="agent-test")
    target = CommandTarget(
        name="vuln",
        argv=[sys.executable, str(PARSER)],
        timeout=1.0,
        crash_exit_codes=[139, 134],
    )
    tid = mem.add_target(target.name, target.kind, target.spec())
    agent = Agent(
        memory=mem,
        workspace=ws,
        target=target,
        target_id=tid,
        llm=None,
        fuzz_batch=80,
        seed=7,
    )
    results = agent.run(max_steps=1)
    assert results
    assert results[0].action == "fuzz+triage"
    # Memory must retain the run regardless of whether a crash landed this seed.
    assert mem.stats()["runs"] >= 1
    mem.close()


def test_cli_init_and_recall(tmp_path, monkeypatch):
    from osprobe.cli import main

    home = tmp_path / "ws"
    monkeypatch.chdir(tmp_path)
    assert main(["--home", str(home), "init"]) == 0
    assert (home / "memory.db").exists()
    assert main(["--home", str(home), "note", "serial baud 115200 on uart0"]) == 0
    assert main(["--home", str(home), "recall", "baud"]) == 0
    assert main(["--home", str(home), "status"]) == 0
