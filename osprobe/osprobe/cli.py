"""Command-line interface for osprobe.

Hands-on commands that do the work: init a workspace, register targets, fuzz,
review source, run the agent loop, ask about history, list findings, and
search the full memory. Every invocation starts a session so the timeline
stays complete.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Sequence

from . import __version__
from .agent import Agent
from .analyzer import apply_triage_to_finding, load_repro_bytes, suggest_next_inputs, triage
from .config import LLMConfig, Workspace
from .fuzzer import Fuzzer
from .llm import LLMClient
from .memory import Memory
from .review import record_hits, review_source
from .targets import CommandTarget, NetworkTarget, SourceTarget, Target, qemu_kernel_target


def _open_memory(ws: Workspace, argv: list[str], label: str) -> Memory:
    ws.ensure()
    mem = Memory.open(ws.db_path)
    mem.start_session(label=label, argv=argv)
    return mem


def _llm() -> LLMClient:
    return LLMClient(LLMConfig.from_env())


def _load_target(mem: Memory, name: str) -> tuple[Target, int]:
    row = mem.get_target(name)
    if row is None:
        raise SystemExit(f"unknown target '{name}'. Use `osprobe target list`.")
    spec = json.loads(row["spec"])
    target = Target.from_spec(row["name"], row["kind"], spec)
    return target, int(row["id"])


def cmd_init(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if ws.exists() and not args.force:
        print(f"workspace already exists at {ws.root}")
        print("pass --force to re-ensure directories without wiping the database")
        return 0
    ws.ensure()
    with Memory.open(ws.db_path) as mem:
        mem.start_session(label="init", argv=sys.argv)
        mem.log("init", f"workspace ready at {ws.root}")
        mem.add_note(
            "Workspace initialized. Register a target with "
            "`osprobe target add ...`, then fuzz or run the agent.",
            author="system",
        )
    print(f"initialized osprobe workspace at {ws.root}")
    print(f"  memory : {ws.db_path}")
    print(f"  corpus : {ws.corpus_dir}")
    print(f"  crashes: {ws.crashes_dir}")
    llm = LLMConfig.from_env()
    if llm.enabled:
        mode = "local/custom base URL" if llm.custom_base_url and not llm.api_key else "API key"
        print(f"  llm    : enabled ({mode}, model={llm.model})")
    else:
        print("  llm    : heuristic mode (set OSPROBE_LLM_API_KEY or OSPROBE_LLM_BASE_URL to enable)")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print(f"no workspace at {ws.root}. Run `osprobe init` first.")
        return 1
    with Memory.open(ws.db_path) as mem:
        stats = mem.stats()
        print(f"workspace: {ws.root}")
        for k, v in stats.items():
            print(f"  {k:10s}: {v}")
        llm = LLMConfig.from_env()
        print(f"  llm       : {'on' if llm.enabled else 'heuristic'}")
    return 0


def cmd_target_add(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "target.add")
    try:
        if args.kind == "command":
            if not args.argv:
                raise SystemExit("--argv is required for command targets (JSON list or space-separated)")
            argv = _parse_argv(args.argv)
            target = CommandTarget(
                name=args.name,
                argv=argv,
                timeout=args.timeout,
                crash_exit_codes=args.crash_exit or [],
            )
        elif args.kind == "network":
            if not args.port:
                raise SystemExit("--port is required for network targets")
            target = NetworkTarget(
                name=args.name,
                host=args.host,
                port=args.port,
                connect_timeout=args.timeout,
            )
        elif args.kind == "source":
            target = SourceTarget(name=args.name, path=args.path or ".")
        elif args.kind == "qemu":
            if not args.kernel:
                raise SystemExit("--kernel is required for qemu targets")
            target = qemu_kernel_target(
                name=args.name,
                kernel=args.kernel,
                qemu=args.qemu or "qemu-system-x86_64",
                timeout=args.timeout,
            )
        else:
            raise SystemExit(f"unknown kind {args.kind}")

        if mem.get_target(args.name):
            raise SystemExit(f"target '{args.name}' already exists")
        tid = mem.add_target(target.name, target.kind, target.spec(), notes=args.notes)
        print(f"registered target '{target.name}' (id={tid}, kind={target.kind})")
        print(json.dumps(target.spec(), indent=2))
        return 0
    finally:
        mem.close()


def cmd_target_list(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print("no workspace. Run `osprobe init` first.")
        return 1
    with Memory.open(ws.db_path) as mem:
        rows = mem.list_targets()
        if not rows:
            print("no targets registered")
            return 0
        for row in rows:
            print(f"  {row['id']:3d}  {row['name']:20s}  {row['kind']:10s}  {row['spec']}")
    return 0


def cmd_fuzz(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "fuzz")
    try:
        target, tid = _load_target(mem, args.target)
        if isinstance(target, SourceTarget):
            raise SystemExit("source targets are reviewed, not fuzzed. Use `osprobe review`.")
        fuzzer = Fuzzer(
            target=target,
            workspace_corpus=ws.corpus_dir,
            workspace_crashes=ws.crashes_dir,
            memory=mem,
            target_id=tid,
            seed=args.seed,
        )
        print(f"fuzzing {target.name} for {args.iterations} iterations...")
        stats = fuzzer.run(
            iterations=args.iterations,
            stop_on_first_crash=args.stop_on_crash,
        )
        print(
            f"done: {stats.iterations} iters, {stats.crashes} crashes, "
            f"{stats.hangs} hangs, {stats.errors} errors in {stats.elapsed:.1f}s"
        )
        if stats.crashes or stats.hangs:
            print(f"reproducers saved under {ws.crashes_dir}")
            if args.triage:
                _triage_all(mem, _llm())
        return 0
    finally:
        mem.close()


def cmd_review(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "review")
    try:
        target, tid = _load_target(mem, args.target)
        if not isinstance(target, SourceTarget):
            raise SystemExit("review only works on source targets")
        hits = review_source(target, max_hits=args.max_hits)
        recorded = record_hits(mem, tid, hits)
        print(f"recorded {recorded} findings from source review of {target.path}")
        for hit in hits[:20]:
            print(f"  [{hit.severity:8s}] {hit.path}:{hit.line}: {hit.title}")
            print(f"             {hit.snippet}")
        if recorded > 20:
            print(f"  ... and {recorded - 20} more (see `osprobe findings`)")
        return 0
    finally:
        mem.close()


def cmd_agent(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "agent")
    try:
        target, tid = _load_target(mem, args.target)
        agent = Agent(
            memory=mem,
            workspace=ws,
            target=target,
            target_id=tid,
            llm=_llm(),
            fuzz_batch=args.batch,
            seed=args.seed,
        )
        print(f"agent running on {target.name} for up to {args.steps} steps "
              f"(batch={args.batch})...")
        results = agent.run(max_steps=args.steps)
        for r in results:
            print(f"  step {r.step}: {r.action} — {r.summary}")
        print("suggestions recorded as notes; see `osprobe history` / `osprobe ask`")
        return 0
    finally:
        mem.close()


def cmd_findings(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print("no workspace")
        return 1
    with Memory.open(ws.db_path) as mem:
        rows = mem.list_findings(limit=args.limit, only_untriaged=args.untriaged)
        if not rows:
            print("no findings yet")
            return 0
        for row in rows:
            flag = " " if row["triaged"] else "*"
            print(
                f"{flag}#{row['id']:<4d} [{row['severity']:8s}] {row['title']}"
                f"  signal={row['signal'] or '-'}  repro={row['repro_path'] or '-'}"
            )
            if args.verbose and row["detail"]:
                for line in str(row["detail"]).splitlines()[:12]:
                    print(f"         {line}")
    return 0


def cmd_triage(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "triage")
    try:
        n = _triage_all(mem, _llm(), finding_id=args.id)
        print(f"triaged {n} finding(s)")
        return 0
    finally:
        mem.close()


def cmd_history(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print("no workspace")
        return 1
    with Memory.open(ws.db_path) as mem:
        rows = mem.events(limit=args.limit, kind=args.kind)
        for row in rows:
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["ts"]))
            print(f"{ts}  [{row['kind']:12s}] ({row['actor']}) {row['summary']}")
    return 0


def cmd_recall(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print("no workspace")
        return 1
    with Memory.open(ws.db_path) as mem:
        rows = mem.search(args.query, limit=args.limit)
        if not rows:
            print("nothing matched")
            return 0
        for row in rows:
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["ts"]))
            print(f"{ts}  [{row['kind']:10s}] ({row['actor']}) {row['summary']}")
    return 0


def cmd_note(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "note")
    try:
        mem.add_note(args.text, author="user")
        print("note saved")
        return 0
    finally:
        mem.close()


def cmd_ask(args: argparse.Namespace) -> int:
    """Answer a question from memory + optional LLM, so you don't lose context."""
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print("no workspace")
        return 1
    mem = _open_memory(ws, sys.argv, "ask")
    try:
        # Search by meaningful tokens as well as the full question so
        # "what crashes have we found?" still hits titles like "crash in vuln".
        stop = {
            "a", "an", "the", "what", "which", "who", "whom", "whose", "where",
            "when", "why", "how", "have", "has", "had", "do", "does", "did",
            "is", "are", "was", "were", "be", "been", "being", "we", "i", "you",
            "me", "my", "our", "your", "so", "far", "any", "all", "of", "to",
            "for", "in", "on", "at", "with", "about", "from",
        }
        tokens = [
            t.strip("?.!,;:\"'").lower()
            for t in args.question.split()
            if len(t.strip("?.!,;:\"'")) >= 3 and t.strip("?.!,;:\"'").lower() not in stop
        ]
        seen: set[tuple] = set()
        hits = []
        for query in [args.question, *tokens]:
            for row in mem.search(query, limit=15):
                key = (row["ts"], row["kind"], row["summary"])
                if key not in seen:
                    seen.add(key)
                    hits.append(row)
        hits = hits[:20]
        stats = mem.stats()
        suggestions = suggest_next_inputs(mem, _llm(), limit=5)

        print("## Memory hits")
        if not hits:
            print("  (nothing matched your question directly)")
        for row in hits:
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["ts"]))
            print(f"  {ts} [{row['kind']}] {row['summary']}")

        print("\n## Workspace stats")
        for k, v in stats.items():
            print(f"  {k}: {v}")

        print("\n## Suggested next steps")
        for s in suggestions:
            print(f"  - {s}")

        client = _llm()
        if client.available:
            context = "\n".join(f"- {h['kind']}: {h['summary']}" for h in hits)
            try:
                answer = client.chat(
                    [
                        {
                            "role": "system",
                            "content": (
                                "You help a developer remember and plan testing of "
                                "their own OS. Use the memory hits. Be concise."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Question: {args.question}\n\nMemory:\n{context}",
                        },
                    ]
                )
                print("\n## LLM answer")
                print(answer)
                mem.add_note(f"Q: {args.question}\nA: {answer}", author="assistant")
            except Exception as exc:  # noqa: BLE001
                print(f"\n(LLM unavailable: {exc})")
        else:
            print("\n(LLM off — showing memory + heuristics only. "
                  "Set OSPROBE_LLM_API_KEY or OSPROBE_LLM_BASE_URL to enable.)")
            mem.log("ask", f"asked: {args.question}", actor="user")
        return 0
    finally:
        mem.close()


def _triage_all(mem: Memory, client: LLMClient, finding_id: int | None = None) -> int:
    from .targets import ExecResult

    if finding_id is not None:
        row = mem.get_finding(finding_id)
        rows = [row] if row is not None else []
    else:
        rows = mem.list_findings(limit=100, only_untriaged=True)

    n = 0
    for row in rows:
        if row is None:
            continue
        data = load_repro_bytes(row["repro_path"])
        status = "hang" if (row["title"] or "").startswith("hang") else "crash"
        if row["signal"] == "static":
            result = ExecResult(status="ok", detail=row["detail"] or row["title"] or "")
            # Static findings: just mark with a short note.
            from .analyzer import Triage
            t = Triage(
                severity=row["severity"] or "medium",
                summary=row["title"] or "static finding",
                likely_cause="Flagged by source review pattern match.",
                next_steps=["Inspect the surrounding function for bounds checks.",
                            "Add a regression test once fixed."],
                source="heuristic",
            )
        else:
            meta = Path(row["repro_path"]).with_suffix(".txt") if row["repro_path"] else None
            output = meta.read_bytes() if meta and meta.is_file() else b""
            result = ExecResult(
                status=status,
                signal=row["signal"],
                detail=row["detail"] or "",
                output=output,
            )
            t = triage(result, data, client)
        apply_triage_to_finding(mem, int(row["id"]), t)
        print(f"#{row['id']}: {t.summary} ({t.source})")
        n += 1
    return n


def _parse_argv(raw: str) -> list[str]:
    raw = raw.strip()
    if raw.startswith("["):
        parsed = json.loads(raw)
        if not isinstance(parsed, list) or not all(isinstance(x, str) for x in parsed):
            raise SystemExit("--argv JSON must be a list of strings")
        return parsed
    return raw.split()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="osprobe",
        description=(
            "AI-assisted security testing harness for an OS you own. "
            "Fuzz, review, remember everything, optionally triage with an LLM."
        ),
    )
    p.add_argument("--version", action="version", version=f"osprobe {__version__}")
    p.add_argument("--home", default=None, help="workspace directory (default: ./.osprobe)")
    sub = p.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="create the workspace + memory database")
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=cmd_init)

    status = sub.add_parser("status", help="show workspace stats")
    status.set_defaults(func=cmd_status)

    tgt = sub.add_parser("target", help="manage test targets")
    tgt_sub = tgt.add_subparsers(dest="target_cmd", required=True)
    add = tgt_sub.add_parser("add", help="register a target")
    add.add_argument("name")
    add.add_argument("--kind", required=True, choices=["command", "network", "source", "qemu"])
    add.add_argument("--argv", help="command argv as JSON list or space-separated (@@ = input file)")
    add.add_argument("--host", default="127.0.0.1")
    add.add_argument("--port", type=int)
    add.add_argument("--path", help="source tree path")
    add.add_argument("--kernel", help="kernel image path for qemu targets")
    add.add_argument("--qemu", help="qemu binary (default qemu-system-x86_64)")
    add.add_argument("--timeout", type=float, default=5.0)
    add.add_argument("--crash-exit", type=int, action="append", dest="crash_exit")
    add.add_argument("--notes")
    add.set_defaults(func=cmd_target_add)
    lst = tgt_sub.add_parser("list", help="list targets")
    lst.set_defaults(func=cmd_target_list)

    fuzz = sub.add_parser("fuzz", help="mutation-fuzz a command/network/qemu target")
    fuzz.add_argument("target")
    fuzz.add_argument("-n", "--iterations", type=int, default=100)
    fuzz.add_argument("--seed", type=int, default=None)
    fuzz.add_argument("--stop-on-crash", action="store_true")
    fuzz.add_argument("--triage", action="store_true", help="triage new findings after the run")
    fuzz.set_defaults(func=cmd_fuzz)

    review = sub.add_parser("review", help="static-pattern review of a source target")
    review.add_argument("target")
    review.add_argument("--max-hits", type=int, default=200)
    review.set_defaults(func=cmd_review)

    agent = sub.add_parser("agent", help="run the fuzz/review + triage agent loop")
    agent.add_argument("target")
    agent.add_argument("--steps", type=int, default=3)
    agent.add_argument("--batch", type=int, default=50, help="fuzz iterations per step")
    agent.add_argument("--seed", type=int, default=0)
    agent.set_defaults(func=cmd_agent)

    findings = sub.add_parser("findings", help="list findings")
    findings.add_argument("-n", "--limit", type=int, default=50)
    findings.add_argument("--untriaged", action="store_true")
    findings.add_argument("-v", "--verbose", action="store_true")
    findings.set_defaults(func=cmd_findings)

    triage_p = sub.add_parser("triage", help="triage untriaged (or one) finding")
    triage_p.add_argument("--id", type=int, default=None)
    triage_p.set_defaults(func=cmd_triage)

    hist = sub.add_parser("history", help="show the append-only event timeline")
    hist.add_argument("-n", "--limit", type=int, default=40)
    hist.add_argument("--kind")
    hist.set_defaults(func=cmd_history)

    recall = sub.add_parser("recall", help="search everything ever recorded")
    recall.add_argument("query")
    recall.add_argument("-n", "--limit", type=int, default=30)
    recall.set_defaults(func=cmd_recall)

    note = sub.add_parser("note", help="save a freeform note into memory")
    note.add_argument("text")
    note.set_defaults(func=cmd_note)

    ask = sub.add_parser("ask", help="ask a question against full memory (+ optional LLM)")
    ask.add_argument("question")
    ask.set_defaults(func=cmd_ask)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    argv_list = list(argv) if argv is not None else sys.argv[1:]
    parser = build_parser()
    args = parser.parse_args(argv_list)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
