"""Pluggable LLM client for crash triage and next-step suggestions.

Talks to any OpenAI-compatible Chat Completions endpoint over HTTP using only
the standard library. Works with:

* Hosted providers (set ``OSPROBE_LLM_API_KEY``).
* Local servers such as Ollama / LM Studio / llama.cpp (set
  ``OSPROBE_LLM_BASE_URL``, no key required).

When neither is configured the caller should use the heuristic analyzer in
:mod:`osprobe.analyzer` instead — this module never invents answers.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from . import __version__
from .config import LLMConfig


@dataclass
class LLMClient:
    """Thin OpenAI-compatible chat client."""

    config: LLMConfig

    @property
    def available(self) -> bool:
        return self.config.enabled

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 800,
    ) -> str:
        if not self.config.enabled:
            raise RuntimeError(
                "LLM is not configured. Set OSPROBE_LLM_API_KEY for a hosted "
                "provider, or OSPROBE_LLM_BASE_URL for a local OpenAI-compatible "
                "server (e.g. Ollama). Heuristic mode works without either."
            )

        url = f"{self.config.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": f"osprobe/{__version__}",
        }
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise RuntimeError(f"LLM HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM unreachable at {url}: {exc.reason}") from exc

        try:
            data = json.loads(raw)
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, json.JSONDecodeError, TypeError) as exc:
            raise RuntimeError(f"unexpected LLM response: {raw[:400]}") from exc

    def list_models(self) -> list[str]:
        """Model ids the server advertises (``GET /models``); best effort."""
        headers = {"User-Agent": f"osprobe/{__version__}"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        req = urllib.request.Request(f"{self.config.base_url}/models", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return [str(m["id"]) for m in data.get("data", []) if "id" in m]
        except (urllib.error.URLError, json.JSONDecodeError, KeyError, TypeError, OSError):
            return []
