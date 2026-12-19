"""Bounded autonomous R&D loop with persistent STOP latch and independent verifier rule."""

from __future__ import annotations

import pathlib
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AutonomyConfig:
    max_concurrency: int = 2
    max_tasks_per_day: int = 30
    task_timeout_seconds: int = 600
    max_apply_files: int = 10


class AutonomyController:
    """Guards autonomous runs with a persistent STOP latch, budgets, and independent verification."""

    def __init__(self, runtime_dir: pathlib.Path | str, config: AutonomyConfig | None = None) -> None:
        self.runtime_dir = pathlib.Path(runtime_dir).resolve()
        self.config = config or AutonomyConfig()
        self.stop_file = self.runtime_dir / "STOP"

    def engage_stop(self, reason: str = "operator_stop") -> dict[str, Any]:
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.stop_file.write_text(reason + "\n", encoding="utf-8")
        return {"stopped": True, "reason": reason, "latch_path": str(self.stop_file)}

    def clear_stop(self) -> dict[str, Any]:
        if self.stop_file.exists():
            self.stop_file.unlink()
        return {"stopped": False, "latch_path": str(self.stop_file)}

    def is_stopped(self) -> bool:
        return self.stop_file.exists()

    def can_dispatch(self, *, active_count: int, tasks_today: int) -> dict[str, Any]:
        if self.is_stopped():
            return {"allowed": False, "reason": "stop_latch_engaged"}
        if active_count >= self.config.max_concurrency:
            return {"allowed": False, "reason": "max_concurrency_reached"}
        if tasks_today >= self.config.max_tasks_per_day:
            return {"allowed": False, "reason": "daily_budget_exhausted"}
        return {"allowed": True, "reason": "ready"}

    def verify_independence(self, *, author_session: str, verifier_session: str) -> dict[str, Any]:
        """Enforce author != verifier so completed runs are never self-accepted."""
        if not author_session or not verifier_session:
            return {"ok": False, "reason": "missing_session_id"}
        if author_session == verifier_session:
            return {"ok": False, "reason": "author_cannot_self_verify"}
        return {"ok": True, "reason": "independent_verifier_confirmed"}
