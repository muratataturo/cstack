"""Task sessions, checkpoints (objective/progress/unknowns/next), and step logs."""

from __future__ import annotations

import pathlib
import sqlite3
import threading
from typing import Any, Optional

from cstack.kernel.contracts import utc_now_iso

SESSION_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS dev_sessions (
    session_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    backend TEXT NOT NULL,
    worktree_path TEXT,
    status TEXT NOT NULL, -- queued | running | verifying | ready | stopped | failed
    objective TEXT NOT NULL,
    progress TEXT NOT NULL DEFAULT '',
    unknowns TEXT NOT NULL DEFAULT '',
    next_action TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dev_step_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES dev_sessions(session_id)
);
"""


class SessionStore:
    """SQLite-backed store for dev workbench sessions and handoff checkpoints."""

    def __init__(self, db_path: pathlib.Path | str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            pathlib.Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SESSION_SCHEMA_SQL)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create(
        self,
        *,
        session_id: str,
        task_id: str,
        backend: str,
        objective: str,
        worktree_path: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO dev_sessions (
                    session_id, task_id, backend, worktree_path, status,
                    objective, progress, unknowns, next_action, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'queued', ?, '', '', '', ?, ?)
                """,
                (session_id, task_id, backend, worktree_path, objective, now, now),
            )
            return self.get(session_id)

    def checkpoint(
        self,
        session_id: str,
        *,
        status: str,
        progress: str,
        unknowns: str,
        next_action: str,
    ) -> dict[str, Any]:
        allowed = {"queued", "running", "verifying", "ready", "stopped", "failed"}
        if status not in allowed:
            raise ValueError(f"invalid session status: {status!r}")
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE dev_sessions
                SET status = ?, progress = ?, unknowns = ?, next_action = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (status, progress, unknowns, next_action, now, session_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"session not found: {session_id!r}")
            return self.get(session_id)

    def append_log(self, session_id: str, message: str, *, level: str = "info") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO dev_step_logs (session_id, level, message, created_at) VALUES (?, ?, ?, ?)",
                (session_id, level, message[:8192], utc_now_iso()),
            )

    def get_logs_since(self, session_id: str, *, after_id: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, level, message, created_at FROM dev_step_logs WHERE session_id = ? AND id > ? ORDER BY id ASC",
                (session_id, after_id),
            ).fetchall()
            return [dict(r) for r in rows]

    def get(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM dev_sessions WHERE session_id = ?", (session_id,)).fetchone()
            if row is None:
                raise ValueError(f"session not found: {session_id!r}")
            logs = self._conn.execute(
                "SELECT level, message, created_at FROM dev_step_logs WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
            data = dict(row)
            data["logs"] = [dict(x) for x in logs]
            return data

    def list(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM dev_sessions ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
