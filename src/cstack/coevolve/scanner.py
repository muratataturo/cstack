"""Read-only structural capability fingerprinter for local downstream repositories.

Privacy guarantee: emits only opaque labels and boolean capability flags.
Never reads or outputs credentials, emails, customer names, or file contents.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
from typing import Any

SKIP_DIRS = frozenset(
    {
        ".git",
        ".runtime",
        ".venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".uv-cache",
        ".local",
        "dist",
        "build",
    }
)

# Each rule maps a generic Company-as-Code capability to abstract filename/path tokens.
CAPABILITY_RULES: dict[str, tuple[str, ...]] = {
    "policy_as_code": ("policy.py", "authority_tiers", "management-policy.json", "management_policy_harness.py"),
    "tiered_authority": ("authority_tiers.yaml", "authority_tiers.json", "approvals"),
    "transactional_outbox": ("outbox", "bus.py", "delivery.py"),
    "hash_chained_ledger": ("policy-decisions.jsonl", "audit_bus", "ledger.py", "decisions.jsonl"),
    "decimal_finance_math": ("finance_math.py", "unit_economics"),
    "flywheel_evaluator": ("evaluate_flywheel.py", "flywheel.html", "flywheel.json", "executive_goal_loop.py"),
    "demand_factory": ("sales_factory", "demand.py", "sales.py", "demand.json"),
    "delivery_factory": ("software_factory", "delivery_factory.py", "software.py"),
    "sensors_router": ("sensors", "external_triggers", "internal_triggers"),
    "learning_compiler": ("learning_compiler", "learning.py", "experiments.yaml"),
    "l2l_ladder": ("l2l.py", "l2l_evaluation", "loop2loop"),
    "dlq_recovery": ("recover_dead_outbox", "l2l.py", "delivery.py"),
    "worktree_isolation": ("worktrees.py", "worktree", "local_worker.py"),
    "multi_agent_router": ("harnessrouter", "router.py", "tactixcore_code"),
    "autonomy_stop_latch": ("autonomy.py", "autonomy.json"),
    "exact_head_ci": ("local_ci.py", "ci.py", "delivery-cycle.md"),
    "dual_factor_pairing": ("sessions.py", "auth.py"),
    "backup_dr_drill": ("backup.py",),
    "cognitive_ui": ("cognitive-ux", "ownteam-dashboard-ui-ux", "apps-ux-quality", "ui/index.html"),
    "security_audit_gate": ("security_audit_gate.py", "security/readme.md"),
    "incident_autonomy": ("incident-severity-policy", "prd-incident-autonomy"),
    "agent_workforce_governance": ("ai-agent-workforce.json", "skill-agent-profiles.json"),
}


def scan_repository_structure(source_path: pathlib.Path | str, *, label: str = "external-repo") -> dict[str, Any]:
    """Scan a local repository path for generic CaC capability presence without emitting paths/content."""
    root = pathlib.Path(source_path).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"source directory not found: {root}")

    rel_paths: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        base = pathlib.Path(dirpath)
        for name in filenames:
            try:
                rel = (base / name).relative_to(root).as_posix().lower()
            except ValueError:
                continue
            rel_paths.append(rel)
        for dname in dirnames:
            try:
                rel = (base / dname).relative_to(root).as_posix().lower()
            except ValueError:
                continue
            rel_paths.append(rel)

    detected: dict[str, bool] = {}
    for capability, markers in CAPABILITY_RULES.items():
        detected[capability] = any(
            marker.lower() in rel for rel in rel_paths for marker in markers
        )

    fingerprint = hashlib.sha256(
        ",".join(f"{k}={int(v)}" for k, v in sorted(detected.items())).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "schema_version": "cstack.structure-scan/v1",
        "label": label,
        "fingerprint": fingerprint,
        "scanned_entries": len(rel_paths),
        "capabilities": detected,
        "present_count": sum(1 for v in detected.values() if v),
        "total_rules": len(detected),
    }
