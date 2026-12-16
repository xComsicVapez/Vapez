"""Shared fixtures: a mock OpenAI-compatible model server.

Stands in for a rented GPU running Ollama/vLLM so backend routing, failover,
ensembles, redaction, and parallelism can be tested without real hardware.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

import pytest


def triage_reply(severity: str = "high", steps: list[str] | None = None, summary: str = "mock") -> str:
    return json.dumps(
        {
            "severity": severity,
            "summary": summary,
            "likely_cause": "mock cause",
            "next_steps": steps or ["replay under gdb"],
        }
    )


class FakeLLM:
    """A tiny HTTP server speaking the OpenAI chat-completions dialect."""

    def __init__(
        self,
        reply: str | Callable[[dict], str] = "pong",
        *,
        model: str = "mock-model",
        delay: float = 0.0,
        fail: bool = False,
    ) -> None:
        self.reply = reply
        self.model = model
        self.delay = delay
        self.fail = fail
        self.requests: list[dict] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:  # silence
                pass

            def _send(self, status: int, payload: dict) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.endswith("/models"):
                    self._send(200, {"data": [{"id": outer.model}]})
                else:
                    self._send(404, {})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                body["_auth"] = self.headers.get("Authorization")
                with outer._lock:
                    outer.requests.append(body)
                    outer.in_flight += 1
                    outer.max_in_flight = max(outer.max_in_flight, outer.in_flight)
                try:
                    if outer.delay:
                        time.sleep(outer.delay)
                    if outer.fail:
                        self._send(500, {"error": "boom"})
                        return
                    text = outer.reply(body) if callable(outer.reply) else outer.reply
                    self._send(200, {"choices": [{"message": {"content": text}}]})
                finally:
                    with outer._lock:
                        outer.in_flight -= 1

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def start(self) -> "FakeLLM":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def prompts(self) -> list[str]:
        return [m["content"] for r in self.requests for m in r["messages"]]


@pytest.fixture
def fake_llm():
    """Factory fixture: ``fake_llm(reply, ...)`` starts a server, stopped on teardown."""
    started: list[FakeLLM] = []

    def make(*args, **kwargs) -> FakeLLM:
        server = FakeLLM(*args, **kwargs).start()
        started.append(server)
        return server

    yield make
    for server in started:
        server.stop()
