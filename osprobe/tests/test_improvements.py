"""Tests for dedupe, minimization, learning from feedback, migration, and CLI e2e."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

from conftest import triage_reply
from osprobe.agent import Agent
from osprobe.analyzer import triage_pending
from osprobe.backends import Backend, LLMPool
from osprobe.cli import main
from osprobe.config import Workspace
from osprobe.fuzzer import Fuzzer
from osprobe.memory import Memory
from osprobe.minimize import minimize
from osprobe.review import record_hits, review_source
from osprobe.signature import crash_signature, normalize_text
from osprobe.targets import CommandTarget, ExecResult, SourceTarget

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
PARSER = EXAMPLES / "vulnerable_parser.py"


def vuln_target() -> CommandTarget:
    return CommandTarget(
        name="vuln",
        argv=[sys.executable, str(PARSER)],
        timeout=1.0,
        crash_exit_codes=[139, 134],
    )


@pytest.fixture
def env(tmp_path):
    ws = Workspace(tmp_path / ".osprobe").ensure()
    mem = Memory.open(ws.db_path)
    mem.start_session(label="test")
    yield ws, mem
    mem.close()


def test_signature_ignores_addresses_and_counters():
    a = ExecResult(status="crash", signal="SIGSEGV", output=b"fault at 0xdeadbeef after 12 steps")
    b = ExecResult(status="crash", signal="SIGSEGV", output=b"fault at 0x1234abcd after 7 steps")
    c = ExecResult(status="crash", signal="SIGABRT", output=b"fault at 0xdeadbeef after 12 steps")
    assert crash_signature(a) == crash_signature(b)
    assert crash_signature(a) != crash_signature(c)
    assert normalize_text("Fault at 0xDEADBEEF count=99") == "fault at <h> count=<n>"


def test_fuzzer_dedupes_crashes_and_keeps_smallest_repro(env):
    ws, mem = env
    (ws.corpus_dir / "near.bin").write_bytes(b"MAGIC\x00" + b"A" * 60)
    target = vuln_target()
    tid = mem.add_target(target.name, target.kind, target.spec())
    fuzzer = Fuzzer(target, ws.corpus_dir, ws.crashes_dir, memory=mem, target_id=tid, seed=5)
    stats = fuzzer.run(iterations=250)

    total_events = stats.crashes + stats.hangs
    findings = mem.list_findings()
    assert total_events > len(findings) >= 1, "many crash events must collapse into few findings"
    assert stats.unique_crashes == len(findings)
    assert sum(f["occurrences"] for f in findings) == total_events
    assert len({f["signature"] for f in findings}) == len(findings)

    segv = next(f for f in findings if "139" in (f["detail"] or "") or "segmentation" in (f["detail"] or ""))
    assert Path(segv["repro_path"]).stat().st_size <= 66, "smallest seen input is kept"


def test_dedupe_persists_across_runs(env):
    ws, mem = env
    (ws.corpus_dir / "near.bin").write_bytes(b"MAGIC\x00" + b"A" * 40)
    target = vuln_target()
    tid = mem.add_target(target.name, target.kind, target.spec())
    Fuzzer(target, ws.corpus_dir, ws.crashes_dir, memory=mem, target_id=tid, seed=1).run(150)
    first = len(mem.list_findings())
    second_stats = Fuzzer(target, ws.corpus_dir, ws.crashes_dir, memory=mem, target_id=tid, seed=2).run(150)
    assert second_stats.unique_crashes == 0 or len(mem.list_findings()) <= first + 1
    sigs = [f["signature"] for f in mem.list_findings()]
    assert len(sigs) == len(set(sigs))


def test_minimizer_shrinks_to_the_trigger():
    target = vuln_target()
    big = b"MAGIC\x00" + bytes(range(1, 200)) * 3
    result = minimize(target, big, max_execs=600)
    assert result.reproducible
    assert result.data.startswith(b"MAGIC\x00")
    assert len(result.data) <= 34  # 6-byte magic + just over 32 total is the real trigger
    assert target.exercise(result.data).is_crash
    assert result.reduced_by > 500


def test_minimizer_reports_non_reproducible():
    result = minimize(vuln_target(), b"harmless")
    assert not result.reproducible and result.data == b"harmless"


def test_feedback_teaches_the_offline_heuristics(env):
    ws, mem = env
    (ws.corpus_dir / "near.bin").write_bytes(b"MAGIC\x00" + b"A" * 40)
    target = vuln_target()
    tid = mem.add_target(target.name, target.kind, target.spec())
    Fuzzer(target, ws.corpus_dir, ws.crashes_dir, memory=mem, target_id=tid, seed=3).run(120)
    findings = mem.list_findings()
    triage_pending(mem, None, findings)
    segv = next(f for f in mem.list_findings() if "segmentation" in (f["detail"] or "").lower()
                or "SIGSEGV" in (f["detail"] or ""))
    assert segv["severity"] == "high"

    mem.add_feedback(segv["id"], "wrong", severity="low", note="demo parser; not exploitable")
    assert mem.learned_severity(segv["signature"]) == "low"

    # A later finding with the same signature (new run, reset triage) gets the learned severity.
    mem.conn.execute("UPDATE findings SET triaged = 0, severity = 'high' WHERE id = ?", (segv["id"],))
    mem.conn.commit()
    triage_pending(mem, None, [mem.get_finding(segv["id"])])
    after = mem.get_finding(segv["id"])
    assert after["severity"] == "low"
    assert "+feedback" in after["detail"]


def test_feedback_is_replayed_into_llm_prompts(env, fake_llm):
    ws, mem = env
    (ws.corpus_dir / "near.bin").write_bytes(b"MAGIC\x00" + b"A" * 40)
    target = vuln_target()
    tid = mem.add_target(target.name, target.kind, target.spec())
    Fuzzer(target, ws.corpus_dir, ws.crashes_dir, memory=mem, target_id=tid, seed=3).run(120)
    findings = mem.list_findings()
    mem.add_feedback(findings[0]["id"], "wrong", severity="low", note="intentional demo bug XYZZY")
    server = fake_llm(triage_reply("medium"))
    pool = LLMPool([Backend("g", server.url, "m")], mode="failover")
    triage_pending(mem, pool, [mem.get_finding(findings[-1]["id"])])
    sent = "\n".join(server.prompts())
    assert "XYZZY" in sent and "what this project has already learned" in sent


def test_parallel_triage_uses_every_backend(env, fake_llm):
    ws, mem = env
    for i in range(6):
        mem.add_finding(run_id=None, target_id=None, severity="high", title=f"crash {i}",
                        detail="terminated by signal SIGSEGV", signal="SIGSEGV", signature=f"s{i}")
    servers = [fake_llm(triage_reply("high"), delay=0.05) for _ in range(3)]
    pool = LLMPool(
        [Backend(f"g{i}", s.url, "m", max_concurrency=2) for i, s in enumerate(servers)],
        mode="failover",
    )
    done = triage_pending(mem, pool, mem.list_findings())
    assert len(done) == 6
    assert all(len(s.requests) >= 1 for s in servers), "work spread across all GPUs"
    assert all(f["triaged"] for f in mem.list_findings())


def test_static_findings_are_not_triaged_as_crashes_and_review_is_idempotent(env):
    ws, mem = env
    target = SourceTarget(name="src", path=str(EXAMPLES / "demo_source"))
    tid = mem.add_target(target.name, target.kind, target.spec())
    hits = review_source(target)
    assert record_hits(mem, tid, hits) == len(hits) > 0
    assert record_hits(mem, tid, hits) == 0, "second review adds no duplicates"
    assert all(f["occurrences"] == 2 for f in mem.list_findings())
    triage_pending(mem, None, mem.list_findings())
    for f in mem.list_findings():
        assert "Flagged by a source-review" in f["detail"]
        assert "crash" not in f["detail"].lower().split("likely cause")[0]


def test_agent_adapts_and_does_not_spam_notes(env):
    ws, mem = env
    (ws.corpus_dir / "near.bin").write_bytes(b"MAGIC\x00" + b"A" * 40)
    target = vuln_target()
    tid = mem.add_target(target.name, target.kind, target.spec())
    agent = Agent(mem, ws, target, tid, llm=None, fuzz_batch=60, seed=11)
    results = agent.run(max_steps=3)
    assert len(results) == 3
    suggestions = [r["text"] for r in mem.conn.execute(
        "SELECT text FROM notes WHERE author = 'agent'")]
    assert len(suggestions) == len(set(suggestions)), "identical suggestions are stored once"
    assert all(f["triaged"] for f in mem.list_findings())


def test_old_database_is_migrated(tmp_path):
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE findings (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, target_id INTEGER,
            created_at REAL NOT NULL, severity TEXT NOT NULL DEFAULT 'unknown',
            title TEXT NOT NULL, detail TEXT, repro_path TEXT, signal TEXT,
            triaged INTEGER NOT NULL DEFAULT 0);
        INSERT INTO findings (created_at, severity, title) VALUES (1.0, 'high', 'legacy crash');
        """
    )
    conn.commit()
    conn.close()
    with Memory.open(db) as mem:
        row = mem.list_findings()[0]
        assert row["title"] == "legacy crash" and row["occurrences"] == 1 and row["signature"] is None
        assert mem.stats()["feedback"] == 0


def test_cli_end_to_end_with_two_gpus(tmp_path, fake_llm, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    home = ["--home", str(tmp_path / "ws")]
    big = fake_llm(triage_reply("critical", ["check bounds"], summary="big says critical"),
                   model="big-70b")
    small = fake_llm(triage_reply("high", ["check bounds", "run asan"]), model="small-7b")

    assert main([*home, "init"]) == 0
    assert main([*home, "backend", "add", "small", "--url", small.url, "--model", "small-7b"]) == 0
    assert main([*home, "backend", "add", "big", "--url", big.url, "--model", "big-70b",
                 "--weight", "3", "--tag", "gpu=A100"]) == 0
    capsys.readouterr()

    assert main([*home, "backend", "list"]) == 0
    listing = capsys.readouterr().out
    assert "big-70b" in listing and "ensemble" in listing and "gpu" in listing

    assert main([*home, "backend", "test"]) == 0
    tested = capsys.readouterr().out
    assert tested.count("ok") >= 2 and "model listed=yes" in tested

    assert main([*home, "target", "add", "vuln", "--kind", "command", "--argv",
                 f'["{sys.executable}", "{PARSER}"]', "--crash-exit", "139",
                 "--crash-exit", "134", "--timeout", "1"]) == 0
    (tmp_path / "ws" / "corpus" / "near.bin").write_bytes(b"MAGIC\x00" + b"A" * 40)
    capsys.readouterr()

    assert main([*home, "fuzz", "vuln", "-n", "120", "--seed", "4", "--triage"]) == 0
    out = capsys.readouterr().out
    assert "llm-ensemble(2)" in out and "agreement" in out
    assert len(big.requests) >= 1 and len(small.requests) >= 1

    assert main([*home, "findings", "-v"]) == 0
    verbose = capsys.readouterr().out
    assert "model agreement" in verbose and "big says critical" in verbose

    assert main([*home, "feedback", "1", "wrong", "--severity", "low", "--note", "known demo"]) == 0
    assert main([*home, "minimize", "1"]) == 0
    assert "minimal reproducer" in capsys.readouterr().out

    assert main([*home, "backend", "disable", "big"]) == 0
    assert main([*home, "backend", "remove", "small"]) == 0
    capsys.readouterr()
    assert main([*home, "backend", "list"]) == 0
    assert "[off] big" in capsys.readouterr().out


def test_cli_backend_errors(tmp_path, fake_llm):
    home = ["--home", str(tmp_path / "ws")]
    server = fake_llm("pong")
    assert main([*home, "init"]) == 0
    assert main([*home, "backend", "add", "a", "--url", server.url, "--model", "m"]) == 0
    with pytest.raises(SystemExit):
        main([*home, "backend", "add", "a", "--url", server.url, "--model", "m"])
    with pytest.raises(SystemExit):
        main([*home, "backend", "remove", "ghost"])
    with pytest.raises(SystemExit):
        main([*home, "backend", "add", "b", "--url", server.url, "--model", "m", "--tag", "bad"])


def test_cli_backend_test_reports_failure(tmp_path, fake_llm, capsys):
    home = ["--home", str(tmp_path / "ws")]
    dead = fake_llm(fail=True)
    assert main([*home, "init"]) == 0
    assert main([*home, "backend", "add", "dead", "--url", dead.url, "--model", "m"]) == 0
    capsys.readouterr()
    assert main([*home, "backend", "test"]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_backend_test_flags_wrong_model_name(tmp_path, fake_llm, capsys):
    home = ["--home", str(tmp_path / "ws")]
    server = fake_llm("pong", model="llama-70b")
    assert main([*home, "init"]) == 0
    assert main([*home, "backend", "add", "typo", "--url", server.url, "--model", "llama-7b"]) == 0
    capsys.readouterr()
    assert main([*home, "backend", "test"]) == 0
    assert "model listed=NO" in capsys.readouterr().out


def test_cli_warns_when_loopback_backend_may_be_a_tunnel(tmp_path, fake_llm, capsys):
    home = ["--home", str(tmp_path / "ws")]
    server = fake_llm("pong")
    assert main([*home, "init"]) == 0
    capsys.readouterr()
    assert main([*home, "backend", "add", "t", "--url", server.url, "--model", "m"]) == 0
    assert "SSH tunnel" in capsys.readouterr().out
    assert main([*home, "backend", "add", "t2", "--url", server.url, "--model", "m", "--redact"]) == 0
    assert "SSH tunnel" not in capsys.readouterr().out
    assert main([*home, "backend", "list"]) == 0
    assert "redact=yes" in capsys.readouterr().out
