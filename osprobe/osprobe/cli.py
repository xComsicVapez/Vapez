"""Command-line interface for osprobe.

Hands-on commands that do the work: init a workspace, register targets and
compute backends, fuzz, review source, run the agent loop, triage, give
feedback, minimize reproducers, and search the full memory. Every invocation
starts a session so the timeline stays complete.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path
from typing import Sequence
from urllib.parse import urlparse

from . import __version__
from .agent import Agent
from .analyzer import suggest_next_inputs, triage_pending
from .backends import Backend, BackendStore, LLMPool, is_private_host
from .config import LLMConfig, Workspace
from .fuzzer import Fuzzer
from .llm import LLMClient
from .memory import Memory
from .minimize import minimize
from .profiles import PROFILES, seed_corpus
from .review import record_hits, review_source
from .targets import CommandTarget, NetworkTarget, SourceTarget, Target, qemu_kernel_target


def _open_memory(ws: Workspace, argv: list[str], label: str) -> Memory:
    ws.ensure()
    mem = Memory.open(ws.db_path)
    mem.start_session(label=label, argv=argv)
    return mem


def _pool(ws: Workspace, args: argparse.Namespace) -> LLMPool:
    return LLMPool.from_workspace(ws, mode=getattr(args, "llm_mode", "auto"))


def _flush_pool_events(mem: Memory, pool: LLMPool) -> None:
    for kind, message in pool.drain_events():
        mem.log(kind, message)


def _load_target(mem: Memory, name: str) -> tuple[Target, int]:
    row = mem.get_target(name)
    if row is None:
        raise SystemExit(f"unknown target '{name}'. Use `osprobe target list`.")
    spec = json.loads(row["spec"])
    target = Target.from_spec(row["name"], row["kind"], spec)
    return target, int(row["id"])


def _describe_llm(pool: LLMPool) -> str:
    if not pool.available:
        return "heuristic mode (add a GPU/LLM with `osprobe backend add`)"
    mode = "ensemble" if pool.use_ensemble else "single"
    names = ", ".join(f"{b.name}[{b.model}]" for b in pool.backends)
    return f"{pool.size} backend(s), {mode}, capacity {pool.total_capacity}: {names}"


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
    print(f"  llm    : {_describe_llm(_pool(ws, args))}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print(f"no workspace at {ws.root}. Run `osprobe init` first.")
        return 1
    with Memory.open(ws.db_path) as mem:
        print(f"workspace: {ws.root}")
        for k, v in mem.stats().items():
            print(f"  {k:10s}: {v}")
    print(f"  llm       : {_describe_llm(_pool(ws, args))}")
    return 0


def cmd_target_add(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "target.add")
    try:
        if args.kind == "command":
            if not args.argv:
                raise SystemExit("--argv is required for command targets (JSON list or space-separated)")
            target = CommandTarget(
                name=args.name,
                argv=_parse_argv(args.argv),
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
            globs = {"name": args.name, "path": args.path or "."}
            if args.glob:
                globs["include_globs"] = args.glob
            target = SourceTarget(**globs)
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


# -- compute backends ---------------------------------------------------------
def _parse_tags(pairs: list[str] | None) -> dict[str, str]:
    tags: dict[str, str] = {}
    for pair in pairs or []:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise SystemExit(f"--tag must look like key=value, got '{pair}'")
        tags[key] = value
    return tags


def cmd_backend_add(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home).ensure()
    store = BackendStore.for_workspace(ws)
    backend = Backend(
        name=args.name,
        base_url=args.url.rstrip("/"),
        model=args.model,
        api_key_env=args.api_key_env or "",
        priority=args.priority,
        weight=args.weight,
        max_concurrency=args.concurrency,
        timeout=args.timeout,
        redact=args.redact,
        tags=_parse_tags(args.tag),
    )
    try:
        store.add(backend)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"added backend '{backend.name}' -> {backend.base_url} (model {backend.model})")
    if not is_private_host(backend.base_url):
        print(
            "  note: this is a remote host. Prompts sent to it are "
            f"{'redacted' if backend.should_redact() else 'NOT redacted'} "
            "(raw input bytes, addresses and file paths are stripped when redacted)."
        )
        if backend.base_url.startswith("http://"):
            print(
                "  warning: plain http:// over the internet is unencrypted. Prefer an SSH "
                "tunnel (ssh -L 8000:localhost:8000 user@host, then use http://127.0.0.1:8000/v1) "
                "or an https:// URL."
            )
    elif args.redact is None and urlparse(backend.base_url).hostname in {"127.0.0.1", "localhost", "::1"}:
        print(
            "  note: loopback address, so prompts are sent in full. If this is an SSH tunnel to a "
            "rented/shared machine, re-add it with --redact so crash data is stripped before it leaves."
        )
    if backend.api_key_env:
        print(f"  api key is read from ${backend.api_key_env} (never stored on disk)")
    print("run `osprobe backend test` to verify it responds")
    return 0


def cmd_backend_list(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    backends = BackendStore.for_workspace(ws).list()
    env_cfg = LLMConfig.from_env()
    if not backends and not env_cfg.enabled:
        print("no backends configured (heuristic mode). Add one with `osprobe backend add`.")
        return 0
    if env_cfg.enabled:
        print(f"  [env]  {env_cfg.base_url} model={env_cfg.model} (from OSPROBE_LLM_* environment)")
    for b in backends:
        state = "on " if b.enabled else "off"
        print(
            f"  [{state}] {b.name:16s} {b.base_url} model={b.model} prio={b.priority} "
            f"weight={b.weight} conc={b.max_concurrency} "
            f"redact={'yes' if b.should_redact() else 'no'}"
            + (f" tags={b.tags}" if b.tags else "")
        )
    pool = _pool(ws, args)
    print(f"\n{_describe_llm(pool)}")
    return 0


def cmd_backend_remove(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not BackendStore.for_workspace(ws).remove(args.name):
        raise SystemExit(f"no backend named '{args.name}'")
    print(f"removed backend '{args.name}'")
    return 0


def cmd_backend_toggle(args: argparse.Namespace, enabled: bool) -> int:
    ws = Workspace.resolve(args.home)
    if not BackendStore.for_workspace(ws).set_enabled(args.name, enabled):
        raise SystemExit(f"no backend named '{args.name}'")
    print(f"backend '{args.name}' {'enabled' if enabled else 'disabled'}")
    return 0


def cmd_backend_test(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    backends = BackendStore.for_workspace(ws).list()
    env_pool = LLMPool.from_workspace(ws, mode="failover")
    for b in env_pool.backends:
        if b.name == "env" and not any(x.name == "env" for x in backends):
            backends.insert(0, b)
    if args.name:
        backends = [b for b in backends if b.name == args.name]
        if not backends:
            raise SystemExit(f"no backend named '{args.name}'")
    if not backends:
        print("no backends to test")
        return 1

    failures = 0
    for b in backends:
        probe = LLMPool([dataclasses.replace(b, enabled=True)], mode="failover")
        models = LLMClient(b.to_config()).list_models()
        key_note = ""
        if b.api_key_env and not b.api_key():
            key_note = f" (warning: ${b.api_key_env} is not set)"
        try:
            latency, reply = probe.ping(probe.backends[0])
            listed = "yes" if (not models or b.model in models) else "NO (server does not list it)"
            print(
                f"  ok   {b.name:16s} {latency * 1000:7.0f} ms  reply={reply[:30]!r}  "
                f"model listed={listed}{key_note}"
            )
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"  FAIL {b.name:16s} {exc}{key_note}")
    return 1 if failures else 0


# -- core workflows -----------------------------------------------------------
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
            f"done: {stats.iterations} iters, {stats.crashes} crashes, {stats.hangs} hangs, "
            f"{stats.errors} errors in {stats.elapsed:.1f}s "
            f"-> {stats.unique_crashes} new unique crash(es)"
        )
        if stats.crashes or stats.hangs:
            print(f"reproducers saved under {ws.crashes_dir}")
            if args.triage:
                _triage_all(mem, _pool(ws, args))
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
        print(f"{len(hits)} hits in {target.path} ({recorded} new, {len(hits) - recorded} already known)")
        for hit in hits[:20]:
            print(f"  [{hit.severity:8s}] {hit.path}:{hit.line}: {hit.title}")
            print(f"             {hit.snippet}")
        if len(hits) > 20:
            print(f"  ... and {len(hits) - 20} more (see `osprobe findings`)")
        return 0
    finally:
        mem.close()


def cmd_agent(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "agent")
    try:
        target, tid = _load_target(mem, args.target)
        pool = _pool(ws, args)
        agent = Agent(
            memory=mem,
            workspace=ws,
            target=target,
            target_id=tid,
            llm=pool,
            fuzz_batch=args.batch,
            seed=args.seed,
        )
        print(f"agent running on {target.name} for up to {args.steps} steps "
              f"(batch={args.batch}); llm: {_describe_llm(pool)}")
        for r in agent.run(max_steps=args.steps):
            print(f"  step {r.step}: {r.action} — {r.summary}")
        _flush_pool_events(mem, pool)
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
            count = f" x{row['occurrences']}" if row["occurrences"] > 1 else ""
            print(
                f"{flag}#{row['id']:<4d} [{row['severity']:8s}] {row['title']}{count}"
                f"  signal={row['signal'] or '-'}  repro={row['repro_path'] or '-'}"
            )
            if args.verbose and row["detail"]:
                for line in str(row["detail"]).splitlines()[:14]:
                    print(f"         {line}")
    return 0


def _triage_all(mem: Memory, pool: LLMPool, finding_id: int | None = None) -> int:
    if finding_id is not None:
        row = mem.get_finding(finding_id)
        rows = [row] if row is not None else []
    else:
        rows = mem.list_findings(limit=200, only_untriaged=True)
    if not rows:
        return 0
    done = triage_pending(mem, pool, rows)
    _flush_pool_events(mem, pool)
    for fid, t in done:
        agree = f", agreement {t.agreement:.0%}" if t.agreement is not None else ""
        print(f"#{fid}: [{t.severity}] {t.summary} ({t.source}{agree})")
    return len(done)


def cmd_triage(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "triage")
    try:
        pool = _pool(ws, args)
        print(f"llm: {_describe_llm(pool)}")
        n = _triage_all(mem, pool, finding_id=args.id)
        print(f"triaged {n} finding(s)")
        return 0
    finally:
        mem.close()


def cmd_feedback(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "feedback")
    try:
        row = mem.get_finding(args.id)
        if row is None:
            raise SystemExit(f"no finding #{args.id}")
        mem.add_feedback(args.id, args.verdict, severity=args.severity, note=args.note)
        extra = f" and severity set to {args.severity}" if args.severity else ""
        print(f"recorded: finding #{args.id} is {args.verdict}{extra}")
        print("future triage will use this as an example and apply the severity to the same crash signature")
        return 0
    finally:
        mem.close()


def cmd_minimize(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "minimize")
    try:
        row = mem.get_finding(args.id)
        if row is None or not row["repro_path"]:
            raise SystemExit(f"finding #{args.id} has no reproducer to minimize")
        trow = mem.get_target_by_id(row["target_id"]) if row["target_id"] else None
        if trow is None:
            raise SystemExit("the finding's target no longer exists")
        target = Target.from_spec(trow["name"], trow["kind"], json.loads(trow["spec"]))
        repro = Path(row["repro_path"])
        result = minimize(target, repro.read_bytes(), max_execs=args.max_execs)
        if not result.reproducible:
            print(f"finding #{args.id} did not reproduce; nothing to minimize")
            return 1
        out = repro.with_name(repro.stem + ".min.bin")
        out.write_bytes(result.data)
        mem.update_finding_repro(args.id, str(out))
        mem.log(
            "minimize",
            f"finding #{args.id}: {result.original_size} -> {len(result.data)} bytes "
            f"in {result.executions} executions",
        )
        print(
            f"finding #{args.id}: {result.original_size} -> {len(result.data)} bytes "
            f"({result.executions} executions)"
        )
        print(f"minimal reproducer: {out}")
        print(f"hex: {result.data[:96].hex()}{'...' if len(result.data) > 96 else ''}")
        return 0
    finally:
        mem.close()


def cmd_corpus_seed(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    mem = _open_memory(ws, sys.argv, "corpus.seed")
    try:
        try:
            written = seed_corpus(args.profile, ws.corpus_dir, overwrite=args.overwrite)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        for path in written:
            print(f"  wrote {path.name} ({path.stat().st_size} bytes)")
        skipped = len(PROFILES[args.profile]()) - len(written)
        if skipped:
            print(f"  skipped {skipped} existing file(s) (use --overwrite to replace)")
        mem.log("corpus.seed", f"seeded corpus with profile '{args.profile}' ({len(written)} files)")
        print(f"corpus now has {sum(1 for p in ws.corpus_dir.iterdir() if p.is_file())} input(s)")
        return 0
    finally:
        mem.close()


def cmd_corpus_list(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.corpus_dir.is_dir():
        print("no corpus yet. Run `osprobe init`.")
        return 1
    files = sorted(p for p in ws.corpus_dir.iterdir() if p.is_file())
    for p in files:
        print(f"  {p.name:32s} {p.stat().st_size:8d} bytes")
    print(f"{len(files)} input(s)")
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print("no workspace")
        return 1
    with Memory.open(ws.db_path) as mem:
        for row in mem.events(limit=args.limit, kind=args.kind):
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


_STOPWORDS = {
    "a", "an", "the", "what", "which", "who", "whom", "whose", "where", "when", "why",
    "how", "have", "has", "had", "do", "does", "did", "is", "are", "was", "were", "be",
    "been", "being", "we", "i", "you", "me", "my", "our", "your", "so", "far", "any",
    "all", "of", "to", "for", "in", "on", "at", "with", "about", "from",
}


def cmd_ask(args: argparse.Namespace) -> int:
    """Answer a question from memory + optional LLM, so you don't lose context."""
    ws = Workspace.resolve(args.home)
    if not ws.exists():
        print("no workspace")
        return 1
    mem = _open_memory(ws, sys.argv, "ask")
    try:
        pool = _pool(ws, args)
        tokens = [
            t.strip("?.!,;:\"'").lower()
            for t in args.question.split()
            if len(t.strip("?.!,;:\"'")) >= 3 and t.strip("?.!,;:\"'").lower() not in _STOPWORDS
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
        suggestions = suggest_next_inputs(mem, pool, limit=5)

        print("## Memory hits")
        if not hits:
            print("  (nothing matched your question directly)")
        for row in hits:
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["ts"]))
            print(f"  {ts} [{row['kind']}] {row['summary']}")

        print("\n## Workspace stats")
        for k, v in mem.stats().items():
            print(f"  {k}: {v}")

        print("\n## Suggested next steps")
        for s in suggestions:
            print(f"  - {s}")

        if pool.available:
            context = "\n".join(f"- {h['kind']}: {h['summary']}" for h in hits)
            try:
                answer = pool.chat(
                    [
                        {
                            "role": "system",
                            "content": (
                                "You help a developer remember and plan testing of "
                                "their own OS. Use the memory hits. Be concise."
                            ),
                        },
                        {"role": "user", "content": f"Question: {args.question}\n\nMemory:\n{context}"},
                    ]
                )
                print("\n## LLM answer")
                print(answer)
                mem.add_note(f"Q: {args.question}\nA: {answer}", author="assistant")
            except Exception as exc:  # noqa: BLE001
                print(f"\n(LLM unavailable: {exc})")
            _flush_pool_events(mem, pool)
        else:
            print("\n(LLM off — showing memory + heuristics only. "
                  "Add a model with `osprobe backend add` to enable.)")
            mem.log("ask", f"asked: {args.question}", actor="user")
        return 0
    finally:
        mem.close()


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
            "Fuzz, review, remember everything, triage with one or many models."
        ),
    )
    p.add_argument("--version", action="version", version=f"osprobe {__version__}")
    p.add_argument("--home", default=None, help="workspace directory (default: ./.osprobe)")
    p.add_argument(
        "--llm-mode",
        choices=["auto", "failover", "ensemble"],
        default="auto",
        help="how multiple backends are used (auto = ensemble when 2+ backends)",
    )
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
    add.add_argument("--glob", action="append",
                     help="source file glob to review (repeatable; default covers C/C++/ObjC/Swift/Rust/asm)")
    add.add_argument("--kernel", help="kernel image path for qemu targets")
    add.add_argument("--qemu", help="qemu binary (default qemu-system-x86_64)")
    add.add_argument("--timeout", type=float, default=5.0)
    add.add_argument("--crash-exit", type=int, action="append", dest="crash_exit")
    add.add_argument("--notes")
    add.set_defaults(func=cmd_target_add)
    lst = tgt_sub.add_parser("list", help="list targets")
    lst.set_defaults(func=cmd_target_list)

    be = sub.add_parser("backend", help="add or manage GPUs / model servers the AI can use")
    be_sub = be.add_subparsers(dest="backend_cmd", required=True)
    be_add = be_sub.add_parser("add", help="register an OpenAI-compatible model server")
    be_add.add_argument("name")
    be_add.add_argument("--url", required=True, help="base URL, e.g. http://127.0.0.1:8000/v1")
    be_add.add_argument("--model", required=True, help="model name served there")
    be_add.add_argument("--api-key-env", help="name of the env var holding the API key (key is never stored)")
    be_add.add_argument("--priority", type=int, default=100, help="lower is tried first (default 100)")
    be_add.add_argument("--weight", type=float, default=1.0, help="vote weight in ensembles; use higher for bigger models")
    be_add.add_argument("--concurrency", type=int, default=4, help="parallel requests this server can take")
    be_add.add_argument("--timeout", type=float, default=60.0)
    be_add.add_argument("--redact", dest="redact", action="store_true", default=None,
                        help="always strip raw bytes/addresses/paths from prompts")
    be_add.add_argument("--no-redact", dest="redact", action="store_false",
                        help="send full prompts (default only for localhost/private hosts)")
    be_add.add_argument("--tag", action="append", help="free-form key=value label, e.g. gpu=A100")
    be_add.set_defaults(func=cmd_backend_add)
    be_list = be_sub.add_parser("list", help="show configured backends")
    be_list.set_defaults(func=cmd_backend_list)
    be_rm = be_sub.add_parser("remove", help="remove a backend")
    be_rm.add_argument("name")
    be_rm.set_defaults(func=cmd_backend_remove)
    be_on = be_sub.add_parser("enable", help="enable a backend")
    be_on.add_argument("name")
    be_on.set_defaults(func=lambda a: cmd_backend_toggle(a, True))
    be_off = be_sub.add_parser("disable", help="disable a backend without removing it")
    be_off.add_argument("name")
    be_off.set_defaults(func=lambda a: cmd_backend_toggle(a, False))
    be_test = be_sub.add_parser("test", help="check that backends respond and measure latency")
    be_test.add_argument("name", nargs="?")
    be_test.set_defaults(func=cmd_backend_test)

    corpus = sub.add_parser("corpus", help="manage the fuzzing input corpus")
    corpus_sub = corpus.add_subparsers(dest="corpus_cmd", required=True)
    seed_p = corpus_sub.add_parser(
        "seed", help="add valid structured inputs (e.g. Mach-O, plist) so fuzzing gets past magic checks"
    )
    seed_p.add_argument("--profile", default="apple", choices=sorted(PROFILES))
    seed_p.add_argument("--overwrite", action="store_true")
    seed_p.set_defaults(func=cmd_corpus_seed)
    corpus_list = corpus_sub.add_parser("list", help="list corpus inputs")
    corpus_list.set_defaults(func=cmd_corpus_list)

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

    fb = sub.add_parser("feedback", help="correct a triage so the tool learns from it")
    fb.add_argument("id", type=int, help="finding id")
    fb.add_argument("verdict", choices=["correct", "wrong", "false-positive"])
    fb.add_argument("--severity", choices=["low", "medium", "high", "critical"],
                    help="the severity this finding should have")
    fb.add_argument("--note", help="why (shown to the model in future prompts)")
    fb.set_defaults(func=cmd_feedback)

    mn = sub.add_parser("minimize", help="shrink a finding's reproducer to its minimal form")
    mn.add_argument("id", type=int, help="finding id")
    mn.add_argument("--max-execs", type=int, default=400)
    mn.set_defaults(func=cmd_minimize)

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
    args = build_parser().parse_args(argv_list)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
