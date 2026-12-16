"""Configuration and workspace path resolution for osprobe.

The workspace is a directory (default ``.osprobe`` under the current working
directory) that holds the SQLite memory database, the input corpus, and saved
crash reproducers. All of osprobe's persistent state lives there so a project
can be committed, moved, or inspected as a unit.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WORKSPACE_DIRNAME = ".osprobe"
DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"


@dataclass(frozen=True)
class LLMConfig:
    """Settings for the optional LLM-in-the-loop analyzer.

    All values come from the environment so no secret is ever written to disk.
    The LLM is used when either an API key is set (hosted provider) or a custom
    base URL is set (a local OpenAI-compatible server such as Ollama, which
    needs no key). Otherwise the analyzer falls back to local heuristics, which
    keeps osprobe fully functional offline and free.
    """

    api_key: str
    base_url: str
    model: str
    timeout: float
    custom_base_url: bool = False

    @property
    def enabled(self) -> bool:
        return bool(self.api_key) or self.custom_base_url

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "LLMConfig":
        env = os.environ if env is None else env
        raw_base = env.get("OSPROBE_LLM_BASE_URL", "").strip()
        custom = bool(raw_base)
        base_url = (raw_base or DEFAULT_LLM_BASE_URL).rstrip("/")
        return cls(
            api_key=env.get("OSPROBE_LLM_API_KEY", "").strip(),
            base_url=base_url,
            model=env.get("OSPROBE_LLM_MODEL", "gpt-4o-mini"),
            timeout=float(env.get("OSPROBE_LLM_TIMEOUT", "60")),
            custom_base_url=custom,
        )


@dataclass(frozen=True)
class Workspace:
    """Resolved on-disk locations for a single osprobe project."""

    root: Path

    @property
    def db_path(self) -> Path:
        return self.root / "memory.db"

    @property
    def corpus_dir(self) -> Path:
        return self.root / "corpus"

    @property
    def crashes_dir(self) -> Path:
        return self.root / "crashes"

    def ensure(self) -> "Workspace":
        """Create the workspace directory tree if it does not already exist."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.corpus_dir.mkdir(parents=True, exist_ok=True)
        self.crashes_dir.mkdir(parents=True, exist_ok=True)
        return self

    def exists(self) -> bool:
        return self.db_path.exists()

    @classmethod
    def resolve(cls, explicit: str | os.PathLike[str] | None = None) -> "Workspace":
        """Locate the workspace.

        Resolution order: an explicit path, then the ``OSPROBE_HOME`` env var,
        then a ``.osprobe`` directory found by walking up from the current
        directory, and finally ``./.osprobe``.
        """
        if explicit is not None:
            return cls(Path(explicit).expanduser().resolve())

        env_home = os.environ.get("OSPROBE_HOME")
        if env_home:
            return cls(Path(env_home).expanduser().resolve())

        cwd = Path.cwd().resolve()
        for directory in (cwd, *cwd.parents):
            candidate = directory / DEFAULT_WORKSPACE_DIRNAME
            if candidate.is_dir():
                return cls(candidate)

        return cls(cwd / DEFAULT_WORKSPACE_DIRNAME)
