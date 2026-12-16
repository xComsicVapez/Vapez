"""Persistent memory for osprobe, backed by SQLite.

The memory store is append-friendly and durable: every command, agent decision,
test run, and finding is recorded so a project accumulates a complete history
across sessions. The design favors never losing context — the ``events`` table
is an append-only timeline, and structured tables (``targets``, ``runs``,
``findings``, ``notes``) give queryable detail on top of it.

Only the standard library is used, so the store works anywhere Python runs.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at REAL NOT NULL,
    label      TEXT,
    argv       TEXT
);

-- Append-only timeline. Nothing here is ever updated or deleted; this is the
-- "remembers everything" backbone that later tables reference.
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER,
    ts         REAL NOT NULL,
    kind       TEXT NOT NULL,
    actor      TEXT NOT NULL DEFAULT 'system',
    summary    TEXT NOT NULL,
    data       TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions (id)
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events (ts);
CREATE INDEX IF NOT EXISTS idx_events_kind ON events (kind);

CREATE TABLE IF NOT EXISTS targets (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    kind       TEXT NOT NULL,
    spec       TEXT NOT NULL,
    created_at REAL NOT NULL,
    notes      TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER,
    target_id    INTEGER,
    started_at   REAL NOT NULL,
    finished_at  REAL,
    strategy     TEXT NOT NULL,
    iterations   INTEGER NOT NULL DEFAULT 0,
    crashes      INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'running',
    data         TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions (id),
    FOREIGN KEY (target_id) REFERENCES targets (id)
);

CREATE TABLE IF NOT EXISTS findings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER,
    target_id    INTEGER,
    created_at   REAL NOT NULL,
    severity     TEXT NOT NULL DEFAULT 'unknown',
    title        TEXT NOT NULL,
    detail       TEXT,
    repro_path   TEXT,
    signal       TEXT,
    triaged      INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (run_id) REFERENCES runs (id),
    FOREIGN KEY (target_id) REFERENCES targets (id)
);

-- Freeform, durable context the user or agent wants to remember verbatim.
CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER,
    ts         REAL NOT NULL,
    author     TEXT NOT NULL DEFAULT 'user',
    text       TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id)
);

-- Developer corrections to triage. These are replayed into future LLM prompts
-- as examples and applied directly by the offline heuristics, which is how the
-- tool improves over time without any model training.
CREATE TABLE IF NOT EXISTS feedback (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id INTEGER NOT NULL,
    ts         REAL NOT NULL,
    verdict    TEXT NOT NULL,
    severity   TEXT,
    note       TEXT,
    FOREIGN KEY (finding_id) REFERENCES findings (id)
);
"""

# Columns added after the first release. Applied to existing databases on open.
_FINDING_MIGRATIONS = {
    "signature": "ALTER TABLE findings ADD COLUMN signature TEXT",
    "occurrences": "ALTER TABLE findings ADD COLUMN occurrences INTEGER NOT NULL DEFAULT 1",
}


def _now() -> float:
    return time.time()


@dataclass
class Memory:
    """Handle to a project's SQLite memory store.

    Open with :meth:`open`, which creates the schema on first use. A memory
    instance also tracks the current session id so events and runs are linked
    to the invocation that produced them.
    """

    db_path: Path
    conn: sqlite3.Connection = field(repr=False)
    session_id: int | None = None

    @classmethod
    def open(cls, db_path: str | Path) -> "Memory":
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.executescript(_SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(findings)")}
        for column, ddl in _FINDING_MIGRATIONS.items():
            if column not in existing:
                conn.execute(ddl)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_findings_sig ON findings (signature)")
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
        return cls(db_path=db_path, conn=conn)

    def close(self) -> None:
        self.conn.commit()
        self.conn.close()

    def __enter__(self) -> "Memory":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- sessions -----------------------------------------------------------
    def start_session(self, label: str | None = None, argv: list[str] | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO sessions (started_at, label, argv) VALUES (?, ?, ?)",
            (_now(), label, json.dumps(argv or [])),
        )
        self.conn.commit()
        self.session_id = int(cur.lastrowid)
        return self.session_id

    # -- events (append-only timeline) -------------------------------------
    def log(
        self,
        kind: str,
        summary: str,
        *,
        actor: str = "system",
        data: Any = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO events (session_id, ts, kind, actor, summary, data) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                self.session_id,
                _now(),
                kind,
                actor,
                summary,
                json.dumps(data) if data is not None else None,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def events(self, limit: int = 50, kind: str | None = None) -> list[sqlite3.Row]:
        if kind:
            rows = self.conn.execute(
                "SELECT * FROM events WHERE kind = ? ORDER BY id DESC LIMIT ?",
                (kind, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return list(reversed(rows))

    def search(self, query: str, limit: int = 50) -> list[sqlite3.Row]:
        """Full-history recall across events, notes, and findings."""
        like = f"%{query}%"
        return self.conn.execute(
            """
            SELECT ts, kind, actor, summary FROM events
                WHERE summary LIKE ? OR data LIKE ?
            UNION ALL
            SELECT ts, 'note' AS kind, author AS actor, text AS summary FROM notes
                WHERE text LIKE ?
            UNION ALL
            SELECT created_at AS ts, 'finding' AS kind, severity AS actor, title AS summary
                FROM findings WHERE title LIKE ? OR detail LIKE ?
            UNION ALL
            SELECT ts, 'feedback' AS kind, verdict AS actor, COALESCE(note, '') AS summary
                FROM feedback WHERE note LIKE ?
            ORDER BY ts DESC LIMIT ?
            """,
            (like, like, like, like, like, like, limit),
        ).fetchall()

    # -- notes --------------------------------------------------------------
    def add_note(self, text: str, author: str = "user", *, dedupe: bool = False) -> int:
        """Store a note. With ``dedupe`` an identical earlier note is reused."""
        if dedupe:
            row = self.conn.execute(
                "SELECT id FROM notes WHERE author = ? AND text = ? LIMIT 1", (author, text)
            ).fetchone()
            if row is not None:
                return int(row["id"])
        cur = self.conn.execute(
            "INSERT INTO notes (session_id, ts, author, text) VALUES (?, ?, ?, ?)",
            (self.session_id, _now(), author, text),
        )
        self.conn.commit()
        self.log("note", f"note recorded: {text[:80]}", actor=author)
        return int(cur.lastrowid)

    # -- targets ------------------------------------------------------------
    def add_target(self, name: str, kind: str, spec: dict[str, Any], notes: str | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO targets (name, kind, spec, created_at, notes) VALUES (?, ?, ?, ?, ?)",
            (name, kind, json.dumps(spec), _now(), notes),
        )
        self.conn.commit()
        self.log("target.add", f"target '{name}' ({kind}) registered", data=spec)
        return int(cur.lastrowid)

    def get_target(self, name: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM targets WHERE name = ?", (name,)).fetchone()

    def get_target_by_id(self, target_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM targets WHERE id = ?", (target_id,)).fetchone()

    def list_targets(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM targets ORDER BY id").fetchall()

    # -- runs ---------------------------------------------------------------
    def start_run(self, target_id: int | None, strategy: str, data: Any = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO runs (session_id, target_id, started_at, strategy, data) "
            "VALUES (?, ?, ?, ?, ?)",
            (self.session_id, target_id, _now(), strategy, json.dumps(data) if data else None),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, iterations: int, crashes: int, status: str = "done") -> None:
        self.conn.execute(
            "UPDATE runs SET finished_at = ?, iterations = ?, crashes = ?, status = ? WHERE id = ?",
            (_now(), iterations, crashes, status, run_id),
        )
        self.conn.commit()

    def list_runs(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    # -- findings -----------------------------------------------------------
    def add_finding(
        self,
        *,
        run_id: int | None,
        target_id: int | None,
        severity: str,
        title: str,
        detail: str | None = None,
        repro_path: str | None = None,
        signal: str | None = None,
        signature: str | None = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO findings (run_id, target_id, created_at, severity, title, detail, "
            "repro_path, signal, signature) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, target_id, _now(), severity, title, detail, repro_path, signal, signature),
        )
        self.conn.commit()
        self.log("finding", f"[{severity}] {title}", data={"repro_path": repro_path, "signal": signal})
        return int(cur.lastrowid)

    def bump_finding(self, finding_id: int) -> None:
        """Count another occurrence of an already-known finding."""
        self.conn.execute(
            "UPDATE findings SET occurrences = occurrences + 1 WHERE id = ?", (finding_id,)
        )
        self.conn.commit()

    def update_finding_repro(self, finding_id: int, repro_path: str) -> None:
        self.conn.execute(
            "UPDATE findings SET repro_path = ? WHERE id = ?", (repro_path, finding_id)
        )
        self.conn.commit()

    def findings_by_signature(self, target_id: int | None) -> dict[str, sqlite3.Row]:
        """Known findings for a target keyed by crash signature (oldest wins)."""
        rows = self.conn.execute(
            "SELECT * FROM findings WHERE signature IS NOT NULL AND target_id IS ? ORDER BY id",
            (target_id,),
        ).fetchall()
        known: dict[str, sqlite3.Row] = {}
        for row in rows:
            known.setdefault(row["signature"], row)
        return known

    def similar_findings(
        self, finding_id: int, signature: str | None, signal: str | None, limit: int = 3
    ) -> list[sqlite3.Row]:
        """Previously triaged findings that look like this one."""
        return self.conn.execute(
            "SELECT * FROM findings WHERE triaged = 1 AND id != ? AND "
            "((signature IS NOT NULL AND signature = ?) OR (signal IS NOT NULL AND signal = ?)) "
            "ORDER BY id DESC LIMIT ?",
            (finding_id, signature, signal, limit),
        ).fetchall()

    # -- feedback (how the tool learns) -------------------------------------
    def add_feedback(
        self,
        finding_id: int,
        verdict: str,
        *,
        severity: str | None = None,
        note: str | None = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO feedback (finding_id, ts, verdict, severity, note) VALUES (?, ?, ?, ?, ?)",
            (finding_id, _now(), verdict, severity, note),
        )
        if severity:
            self.conn.execute(
                "UPDATE findings SET severity = ? WHERE id = ?", (severity, finding_id)
            )
        self.conn.commit()
        self.log(
            "feedback",
            f"finding #{finding_id} marked {verdict}"
            + (f", severity={severity}" if severity else ""),
            actor="user",
            data={"note": note},
        )
        return int(cur.lastrowid)

    def feedback_examples(self, limit: int = 5) -> list[sqlite3.Row]:
        """Most recent developer corrections, newest first, with finding context."""
        return self.conn.execute(
            "SELECT fb.verdict, fb.severity AS corrected_severity, fb.note, "
            "f.title, f.signal, f.signature, f.detail "
            "FROM feedback fb JOIN findings f ON f.id = fb.finding_id "
            "ORDER BY fb.id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def learned_severity(self, signature: str | None) -> str | None:
        """Severity the developer last assigned to findings with this signature."""
        if not signature:
            return None
        row = self.conn.execute(
            "SELECT fb.severity FROM feedback fb JOIN findings f ON f.id = fb.finding_id "
            "WHERE f.signature = ? AND fb.severity IS NOT NULL ORDER BY fb.id DESC LIMIT 1",
            (signature,),
        ).fetchone()
        return str(row["severity"]) if row is not None else None

    def mark_triaged(self, finding_id: int, detail: str | None = None) -> None:
        if detail is None:
            self.conn.execute("UPDATE findings SET triaged = 1 WHERE id = ?", (finding_id,))
        else:
            self.conn.execute(
                "UPDATE findings SET triaged = 1, detail = ? WHERE id = ?", (detail, finding_id)
            )
        self.conn.commit()

    def list_findings(self, limit: int = 100, only_untriaged: bool = False) -> list[sqlite3.Row]:
        q = "SELECT * FROM findings"
        if only_untriaged:
            q += " WHERE triaged = 0"
        q += " ORDER BY id DESC LIMIT ?"
        return self.conn.execute(q, (limit,)).fetchall()

    def get_finding(self, finding_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM findings WHERE id = ?", (finding_id,)).fetchone()

    # -- stats --------------------------------------------------------------
    def stats(self) -> dict[str, int]:
        def count(table: str) -> int:
            return int(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        return {
            "sessions": count("sessions"),
            "events": count("events"),
            "targets": count("targets"),
            "runs": count("runs"),
            "findings": count("findings"),
            "notes": count("notes"),
            "feedback": count("feedback"),
        }
