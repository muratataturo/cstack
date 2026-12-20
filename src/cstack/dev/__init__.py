"""cstack dev workbench engine: worktrees, agent router, sessions, autonomy, exact-head CI."""

from cstack.dev.autonomy import AutonomyController, AutonomyConfig
from cstack.dev.ci import build_exact_head_receipt
from cstack.dev.hybrid_verify import evaluate_hybrid_verify
from cstack.dev.router import DEFAULT_ADAPTERS, AgentAdapter, AgentRouter
from cstack.dev.sessions import SessionStore
from cstack.dev.worktrees import (
    WorktreeError,
    WorktreeManager,
    check_diff_policy,
    scrub_env,
)

__all__ = [
    "AgentAdapter",
    "AgentRouter",
    "AutonomyConfig",
    "AutonomyController",
    "DEFAULT_ADAPTERS",
    "SessionStore",
    "WorktreeError",
    "WorktreeManager",
    "build_exact_head_receipt",
    "check_diff_policy",
    "evaluate_hybrid_verify",
    "scrub_env",
]
