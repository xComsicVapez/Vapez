"""Tests for the persistent memory store."""

from __future__ import annotations

from osprobe.memory import Memory


def test_session_events_and_search(tmp_path):
    db = tmp_path / "memory.db"
    with Memory.open(db) as mem:
        sid = mem.start_session(label="t", argv=["osprobe", "init"])
        assert sid == 1
        mem.log("init", "workspace ready")
        mem.add_note("remember the serial baud is 115200")
        tid = mem.add_target("demo", "command", {"argv": ["true"]})
        rid = mem.start_run(tid, "mutation")
        mem.finish_run(rid, iterations=10, crashes=1)
        fid = mem.add_finding(
            run_id=rid,
            target_id=tid,
            severity="high",
            title="crash in demo",
            detail="SIGSEGV near copy_from_user",
            signal="SIGSEGV",
        )
        assert fid == 1

        stats = mem.stats()
        assert stats["sessions"] == 1
        assert stats["events"] >= 3
        assert stats["targets"] == 1
        assert stats["findings"] == 1

        hits = mem.search("baud")
        assert any("115200" in h["summary"] for h in hits)
        hits2 = mem.search("SIGSEGV")
        assert any(h["kind"] == "finding" for h in hits2)


def test_recall_across_reopen(tmp_path):
    db = tmp_path / "memory.db"
    with Memory.open(db) as mem:
        mem.start_session(label="a")
        mem.add_note("QEMU uses -serial stdio for this board")
    with Memory.open(db) as mem:
        hits = mem.search("QEMU")
        assert len(hits) >= 1
