"""Compute backends: add more GPUs (yours or rented) and osprobe uses them.

A *backend* is any OpenAI-compatible inference server — Ollama, vLLM,
llama.cpp, LM Studio, a rented RunPod/Vast.ai/Lambda box running one of those,
or a hosted API. Registering more backends makes osprobe more capable in three
concrete ways:

* **Bigger models.** Point a backend at a larger model running on a bigger GPU
  and give it a higher ``weight``.
* **Ensembles.** With two or more backends, each crash is triaged by several
  models in parallel and the answers are combined by weighted vote; the
  disagreement is reported rather than hidden.
* **Throughput.** Triage runs in parallel across backends, so a campaign that
  produces many findings finishes sooner with more hardware.

The :class:`LLMPool` also provides failover and a circuit breaker so a rented
machine that disappears mid-campaign does not stall anything.

Secrets are never written to disk: a backend stores the *name* of the
environment variable that holds its API key. Backends on non-private hosts have
their prompts redacted by default (see :func:`redact_text`), because crash
output can describe your OS internals and a rented host is someone else's
machine.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .config import LLMConfig, Workspace
from .llm import LLMClient

BACKENDS_FILENAME = "backends.json"
STORE_VERSION = 1


class BackendError(RuntimeError):
    """Raised when no backend could answer a request."""


_PRIVATE_NETWORKS = [
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
]


def is_private_host(url: str) -> bool:
    """True for localhost and LAN/loopback addresses (no DNS lookups).

    Deliberately an explicit allow-list rather than ``ipaddress.is_private``,
    which also covers documentation and reserved ranges. Anything else —
    including carrier-grade NAT / Tailscale ``100.64.0.0/10`` and every
    hostname — is treated as remote, so its prompts are redacted unless you
    opt out with ``--no-redact``.
    """
    host = urlparse(url).hostname or ""
    if host in {"localhost", ""}:
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(addr in net for net in _PRIVATE_NETWORKS if net.version == addr.version)


_HEX_RUN = re.compile(r"\b[0-9a-fA-F]{16,}\b")
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{6,}")
_PATH = re.compile(r"(?<![\w.])/(?:[\w.\-]+/)+[\w.\-]*")


def redact_text(text: str, max_len: int = 1500) -> str:
    """Strip raw bytes, addresses, and filesystem paths from a prompt."""
    text = _HEX_RUN.sub("<hex>", text)
    text = _ADDRESS.sub("<addr>", text)
    text = _PATH.sub("<path>", text)
    if len(text) > max_len:
        text = text[:max_len] + "\n<truncated>"
    return text


def redact_messages(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {**m, "content": redact_text(m["content"]) if m.get("role") != "system" else m["content"]}
        for m in messages
    ]


@dataclass
class Backend:
    """One inference server osprobe may use."""

    name: str
    base_url: str
    model: str
    api_key_env: str = ""
    priority: int = 100
    weight: float = 1.0
    max_concurrency: int = 4
    timeout: float = 60.0
    redact: bool | None = None
    enabled: bool = True
    tags: dict[str, str] = field(default_factory=dict)
    api_key_literal: str = field(default="", repr=False, compare=False)

    def api_key(self) -> str:
        if self.api_key_literal:
            return self.api_key_literal
        return os.environ.get(self.api_key_env, "").strip() if self.api_key_env else ""

    def should_redact(self) -> bool:
        if self.redact is not None:
            return self.redact
        return not is_private_host(self.base_url)

    def to_config(self) -> LLMConfig:
        return LLMConfig(
            api_key=self.api_key(),
            base_url=self.base_url.rstrip("/"),
            model=self.model,
            timeout=self.timeout,
            custom_base_url=True,
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("api_key_literal", None)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Backend":
        known = {f for f in cls.__dataclass_fields__ if f != "api_key_literal"}
        return cls(**{k: v for k, v in data.items() if k in known})


class BackendStore:
    """Backends persisted in ``<workspace>/backends.json`` (no secrets)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @classmethod
    def for_workspace(cls, ws: Workspace) -> "BackendStore":
        return cls(ws.root / BACKENDS_FILENAME)

    def list(self) -> list[Backend]:
        if not self.path.is_file():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return [Backend.from_dict(b) for b in data.get("backends", [])]

    def _save(self, backends: list[Backend]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": STORE_VERSION, "backends": [b.to_dict() for b in backends]}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, name: str) -> Backend | None:
        return next((b for b in self.list() if b.name == name), None)

    def add(self, backend: Backend) -> None:
        backends = self.list()
        if any(b.name == backend.name for b in backends):
            raise ValueError(f"backend '{backend.name}' already exists")
        backends.append(backend)
        self._save(backends)

    def remove(self, name: str) -> bool:
        backends = self.list()
        kept = [b for b in backends if b.name != name]
        if len(kept) == len(backends):
            return False
        self._save(kept)
        return True

    def set_enabled(self, name: str, enabled: bool) -> bool:
        backends = self.list()
        found = False
        for b in backends:
            if b.name == name:
                b.enabled = enabled
                found = True
        if found:
            self._save(backends)
        return found


@dataclass
class BackendReply:
    backend: Backend
    text: str
    latency: float


@dataclass
class _Health:
    consecutive_failures: int = 0
    open_until: float = 0.0
    last_latency: float | None = None
    ok: int = 0
    failed: int = 0
    last_error: str = ""


ClientFactory = Callable[[LLMConfig], LLMClient]


class LLMPool:
    """Routes chat requests across backends with failover and ensembling.

    Presents the same ``available`` / ``chat`` surface as :class:`LLMClient`
    so the analyzer can use either. Modes: ``failover`` (one answer, first
    healthy backend by priority), ``ensemble`` (ask several, combine), and
    ``auto`` (ensemble when two or more backends are enabled).
    """

    def __init__(
        self,
        backends: list[Backend],
        *,
        mode: str = "auto",
        failure_threshold: int = 2,
        cooldown: float = 30.0,
        client_factory: ClientFactory | None = None,
    ) -> None:
        if mode not in {"auto", "failover", "ensemble"}:
            raise ValueError(f"unknown llm mode: {mode}")
        self.backends = [b for b in backends if b.enabled]
        self.mode = mode
        self.failure_threshold = failure_threshold
        self.cooldown = cooldown
        self._factory: ClientFactory = client_factory or (lambda cfg: LLMClient(cfg))
        self._lock = threading.Lock()
        self._slot_freed = threading.Condition(self._lock)
        self._health = {b.name: _Health() for b in self.backends}
        self._inflight = {b.name: 0 for b in self.backends}
        self._events: list[tuple[str, str]] = []

    # -- construction -------------------------------------------------------
    @classmethod
    def from_workspace(
        cls, ws: Workspace, *, mode: str = "auto", env: dict[str, str] | None = None
    ) -> "LLMPool":
        backends = BackendStore.for_workspace(ws).list()
        env_cfg = LLMConfig.from_env(env)
        if env_cfg.enabled and not any(b.name == "env" for b in backends):
            backends.insert(
                0,
                Backend(
                    name="env",
                    base_url=env_cfg.base_url,
                    model=env_cfg.model,
                    timeout=env_cfg.timeout,
                    priority=50,
                    api_key_literal=env_cfg.api_key,
                ),
            )
        return cls(backends, mode=mode)

    # -- introspection ------------------------------------------------------
    @property
    def available(self) -> bool:
        return bool(self.backends)

    @property
    def size(self) -> int:
        return len(self.backends)

    @property
    def total_capacity(self) -> int:
        return sum(max(1, b.max_concurrency) for b in self.backends)

    @property
    def use_ensemble(self) -> bool:
        if self.mode == "failover":
            return False
        return self.size >= 2

    def drain_events(self) -> list[tuple[str, str]]:
        """Pop recorded (kind, message) events so the caller can persist them."""
        with self._lock:
            events, self._events = self._events, []
        return events

    def status(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            return [
                {
                    "name": b.name,
                    "model": b.model,
                    "ok": h.ok,
                    "failed": h.failed,
                    "circuit_open": h.open_until > now,
                    "last_latency": h.last_latency,
                    "last_error": h.last_error,
                }
                for b in self.backends
                for h in [self._health[b.name]]
            ]

    # -- routing ------------------------------------------------------------
    def _ordered(self) -> list[Backend]:
        now = time.monotonic()
        with self._lock:
            def key(b: Backend) -> tuple:
                h = self._health[b.name]
                return (h.open_until > now, b.priority, h.last_latency or 0.0)

            return sorted(self.backends, key=key)

    def _record_ok(self, backend: Backend, latency: float) -> None:
        with self._lock:
            h = self._health[backend.name]
            h.consecutive_failures = 0
            h.open_until = 0.0
            h.last_latency = latency
            h.ok += 1

    def _record_failure(self, backend: Backend, error: Exception) -> None:
        with self._lock:
            h = self._health[backend.name]
            h.consecutive_failures += 1
            h.failed += 1
            h.last_error = str(error)[:300]
            tripped = h.consecutive_failures >= self.failure_threshold
            if tripped:
                h.open_until = time.monotonic() + self.cooldown
            self._events.append(
                (
                    "llm.error",
                    f"backend '{backend.name}' failed: {h.last_error}"
                    + (f" (circuit open {self.cooldown:.0f}s)" if tripped else ""),
                )
            )

    def _call(self, backend: Backend, messages: list[dict[str, str]], **kwargs: Any) -> BackendReply:
        payload = redact_messages(messages) if backend.should_redact() else messages
        client = self._factory(backend.to_config())
        start = time.monotonic()
        try:
            text = client.chat(payload, **kwargs)
        except Exception as exc:
            self._record_failure(backend, exc)
            raise
        latency = time.monotonic() - start
        self._record_ok(backend, latency)
        return BackendReply(backend=backend, text=text, latency=latency)

    def _acquire(self, candidates: list[Backend]) -> Backend:
        """Take a slot on the best candidate with spare capacity.

        When every candidate is full, wait until *any* of them frees a slot, so
        a busy first choice never leaves an idle second GPU unused.
        """
        with self._slot_freed:
            while True:
                for backend in candidates:
                    if self._inflight[backend.name] < max(1, backend.max_concurrency):
                        self._inflight[backend.name] += 1
                        return backend
                self._slot_freed.wait()

    def _release(self, backend: Backend) -> None:
        with self._slot_freed:
            self._inflight[backend.name] -= 1
            self._slot_freed.notify_all()

    # -- public API ---------------------------------------------------------
    def chat(self, messages: list[dict[str, str]], **kwargs: Any) -> str:
        """One answer from the best healthy backend, failing over on errors."""
        if not self.backends:
            raise BackendError("no LLM backends configured")
        errors: list[str] = []
        remaining = self._ordered()
        while remaining:
            backend = self._acquire(remaining)
            remaining = [b for b in remaining if b.name != backend.name]
            try:
                return self._call(backend, messages, **kwargs).text
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{backend.name}: {exc}")
            finally:
                self._release(backend)
        raise BackendError("all backends failed: " + "; ".join(errors))

    def chat_many(
        self, messages: list[dict[str, str]], k: int | None = None, **kwargs: Any
    ) -> list[BackendReply]:
        """Ask up to ``k`` backends in parallel and return every answer received."""
        if not self.backends:
            raise BackendError("no LLM backends configured")
        ordered = self._ordered()
        chosen = ordered[: k or len(ordered)]
        replies: list[BackendReply] = []
        errors: list[str] = []

        def run(backend: Backend) -> BackendReply:
            self._acquire([backend])
            try:
                return self._call(backend, messages, **kwargs)
            finally:
                self._release(backend)

        with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
            futures = [(b, pool.submit(run, b)) for b in chosen]
            for backend, fut in futures:
                try:
                    replies.append(fut.result())
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{backend.name}: {exc}")
        if not replies:
            raise BackendError("all backends failed: " + "; ".join(errors))
        return replies

    def ping(self, backend: Backend) -> tuple[float, str]:
        """Round-trip a tiny prompt; returns (latency seconds, reply text)."""
        reply = self._call(
            backend,
            [{"role": "user", "content": "Reply with the single word: pong"}],
            max_tokens=8,
            temperature=0.0,
        )
        return reply.latency, reply.text
