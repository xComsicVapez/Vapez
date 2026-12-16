"""Tests for compute backends: registry, failover, ensembles, redaction, parallelism."""

from __future__ import annotations

import json
import time

import pytest

from conftest import triage_reply
from osprobe.analyzer import consensus, llm_triage
from osprobe.backends import (
    Backend,
    BackendError,
    BackendStore,
    LLMPool,
    is_private_host,
    redact_text,
)
from osprobe.config import Workspace
from osprobe.targets import ExecResult


def backend(server, name="b", **kw) -> Backend:
    return Backend(name=name, base_url=server.url, model=server.model, **kw)


CRASH = ExecResult(status="crash", signal="SIGSEGV", detail="terminated by signal SIGSEGV")


def test_store_roundtrip_never_persists_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("GPU_KEY", "sk-super-secret")
    ws = Workspace(tmp_path / ".osprobe").ensure()
    store = BackendStore.for_workspace(ws)
    store.add(Backend(name="a100", base_url="http://10.0.0.5:8000/v1", model="big",
                      api_key_env="GPU_KEY", weight=3.0, tags={"gpu": "A100"}))
    raw = (ws.root / "backends.json").read_text()
    assert "sk-super-secret" not in raw
    assert "GPU_KEY" in raw
    loaded = store.get("a100")
    assert loaded.weight == 3.0 and loaded.tags == {"gpu": "A100"}
    assert loaded.api_key() == "sk-super-secret"
    with pytest.raises(ValueError):
        store.add(Backend(name="a100", base_url="x", model="y"))
    assert store.set_enabled("a100", False) and not store.get("a100").enabled
    assert store.remove("a100") and not store.list()


def test_private_host_detection():
    assert is_private_host("http://127.0.0.1:8000/v1")
    assert is_private_host("http://localhost:11434/v1")
    assert is_private_host("http://192.168.1.20/v1")
    assert is_private_host("http://10.1.2.3/v1")
    assert not is_private_host("http://203.0.113.9:8000/v1")
    assert not is_private_host("https://gpu.example.com/v1")


def test_redaction_strips_bytes_addresses_and_paths():
    text = "input_hex_prefix=" + "ab" * 32 + " rip=0xffffffff81234567 at /home/me/os/kernel/mm.c"
    out = redact_text(text)
    assert "abab" not in out and "ffffffff8123" not in out and "/home/me" not in out
    assert "<hex>" in out and "<addr>" in out and "<path>" in out


def test_failover_and_circuit_breaker(fake_llm):
    dead = fake_llm(fail=True)
    alive = fake_llm("hello from alive")
    pool = LLMPool(
        [backend(dead, "dead", priority=1), backend(alive, "alive", priority=2)],
        mode="failover",
        failure_threshold=2,
        cooldown=60,
    )
    assert pool.chat([{"role": "user", "content": "hi"}]) == "hello from alive"
    assert pool.chat([{"role": "user", "content": "hi"}]) == "hello from alive"
    assert len(dead.requests) == 2
    # Circuit is now open: the dead backend is no longer tried first.
    assert pool.chat([{"role": "user", "content": "hi"}]) == "hello from alive"
    assert len(dead.requests) == 2
    status = {s["name"]: s for s in pool.status()}
    assert status["dead"]["circuit_open"] and status["dead"]["failed"] == 2
    kinds = [k for k, _ in pool.drain_events()]
    assert kinds.count("llm.error") == 2


def test_all_backends_failing_raises(fake_llm):
    pool = LLMPool([backend(fake_llm(fail=True), "x")], mode="failover")
    with pytest.raises(BackendError):
        pool.chat([{"role": "user", "content": "hi"}])


def test_ensemble_weighted_vote_and_agreement(fake_llm):
    a = fake_llm(triage_reply("high", ["replay under gdb", "check length"]))
    b = fake_llm(triage_reply("high", ["replay under gdb", "enable asan"]))
    c = fake_llm(triage_reply("low", ["ignore"]))
    pool = LLMPool([backend(a, "a"), backend(b, "b"), backend(c, "c")])
    assert pool.use_ensemble
    t = llm_triage(pool, CRASH, b"AAAA")
    assert t.severity == "high"
    assert t.source == "llm-ensemble(3)"
    assert t.agreement == pytest.approx(2 / 3)
    assert t.next_steps[0] == "replay under gdb"  # proposed by two models
    assert {"check length", "enable asan", "ignore"} <= set(t.next_steps)
    assert sorted(t.models) == ["a", "b", "c"]


def test_bigger_model_outvotes_smaller_ones(fake_llm):
    small1 = fake_llm(triage_reply("low"))
    small2 = fake_llm(triage_reply("low"))
    big = fake_llm(triage_reply("critical", summary="big model verdict"))
    pool = LLMPool(
        [backend(small1, "s1"), backend(small2, "s2"), backend(big, "big", weight=5.0)]
    )
    t = llm_triage(pool, CRASH, None)
    assert t.severity == "critical"
    assert t.summary == "big model verdict"


def test_consensus_tie_goes_to_higher_severity():
    t = consensus([("a", 1.0, {"severity": "low"}), ("b", 1.0, {"severity": "high"})])
    assert t.severity == "high"
    assert t.agreement == 0.5


def test_ensemble_survives_a_dead_backend(fake_llm):
    good = fake_llm(triage_reply("high"))
    bad = fake_llm(fail=True)
    t = llm_triage(LLMPool([backend(good, "good"), backend(bad, "bad")]), CRASH, None)
    assert t.source == "llm-ensemble(1)" and t.severity == "high"


def test_garbage_reply_falls_back_to_heuristics(fake_llm):
    pool = LLMPool([backend(fake_llm("this is not json"), "x")], mode="failover")
    t = llm_triage(pool, CRASH, b"A" * 40)
    assert t.source == "heuristic" and t.severity == "high"


def test_remote_backend_receives_redacted_prompt(fake_llm):
    server = fake_llm(triage_reply())
    pool = LLMPool([backend(server, "rented", redact=True)], mode="failover")
    result = ExecResult(
        status="crash", signal="SIGSEGV", detail="fault at 0xffffffff81234567",
        output=b"panic in /home/me/secretos/kernel/mm.c",
    )
    llm_triage(pool, result, bytes(range(64)))
    sent = "\n".join(server.prompts())
    assert "ffffffff81234567" not in sent
    assert "/home/me/secretos" not in sent
    assert bytes(range(64)).hex() not in sent


def test_trusted_local_backend_gets_full_prompt(fake_llm):
    server = fake_llm(triage_reply())
    pool = LLMPool([backend(server, "local")], mode="failover")  # 127.0.0.1 -> not redacted
    llm_triage(pool, ExecResult(status="crash", detail="fault at 0xffffffff81234567"), b"\x01\x02")
    assert "0xffffffff81234567" in "\n".join(server.prompts())


def test_api_key_sent_as_bearer_from_env(fake_llm, monkeypatch):
    monkeypatch.setenv("RENTED_KEY", "tok-123")
    server = fake_llm("pong")
    pool = LLMPool([backend(server, "r", api_key_env="RENTED_KEY")], mode="failover")
    pool.chat([{"role": "user", "content": "x"}])
    assert server.requests[0]["_auth"] == "Bearer tok-123"


def test_more_backends_means_parallel_throughput(fake_llm):
    """Four slow requests: one single-slot GPU is serial, two GPUs run in parallel."""
    def run(servers) -> float:
        pool = LLMPool(
            [backend(s, f"b{i}", max_concurrency=1) for i, s in enumerate(servers)],
            mode="failover",
        )
        from concurrent.futures import ThreadPoolExecutor

        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda _: pool.chat([{"role": "user", "content": "x"}]), range(4)))
        return time.monotonic() - start

    one = run([fake_llm("ok", delay=0.25)])
    two = run([fake_llm("ok", delay=0.25), fake_llm("ok", delay=0.25)])
    assert one >= 0.95
    assert two < one * 0.75


def test_concurrency_limit_is_respected(fake_llm):
    server = fake_llm("ok", delay=0.1)
    pool = LLMPool([backend(server, "b", max_concurrency=2)], mode="failover")
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(lambda _: pool.chat([{"role": "user", "content": "x"}]), range(6)))
    assert server.max_in_flight <= 2


def test_pool_from_workspace_includes_env_backend(tmp_path, fake_llm):
    ws = Workspace(tmp_path / ".osprobe").ensure()
    server = fake_llm("pong")
    BackendStore.for_workspace(ws).add(backend(server, "stored"))
    env = {"OSPROBE_LLM_BASE_URL": server.url, "OSPROBE_LLM_MODEL": "m"}
    pool = LLMPool.from_workspace(ws, env=env)
    assert [b.name for b in pool.backends] == ["env", "stored"]
    assert LLMPool.from_workspace(Workspace(tmp_path / "empty"), env={}).available is False


def test_ping_reports_latency(fake_llm):
    server = fake_llm("pong", delay=0.05)
    b = backend(server, "p")
    latency, reply = LLMPool([b], mode="failover").ping(b)
    assert reply == "pong" and latency >= 0.05
    assert json.loads(json.dumps(server.requests[0]["messages"]))
