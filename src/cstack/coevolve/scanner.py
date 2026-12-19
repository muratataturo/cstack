"""Read-only structural & schema/symbol capability fingerprinter for local downstream repos.

Privacy guarantee: emits only opaque labels, boolean capability flags, and
verification depth metadata. Never outputs credentials, emails, customer names,
file paths, or raw file contents.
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

CODE_AND_CONFIG_EXTS = frozenset({".py", ".json", ".yaml", ".yml", ".toml", ".sql", ".md", ".html"})
MAX_FILE_BYTES = 256 * 1024

# Each rule checks filename tokens AND (when inspecting code/config) abstract symbol tokens.
CAPABILITY_RULES: dict[str, dict[str, tuple[str, ...]]] = {
    "policy_as_code": {
        "paths": ("policy.py", "authority_tiers", "management-policy.json", "management_policy_harness.py"),
        "symbols": ("tier1_override_hours", "scope_hashes", "management-policy", "policy_version"),
    },
    "tiered_authority": {
        "paths": ("authority_tiers.yaml", "authority_tiers.json", "approvals"),
        "symbols": ("tier2", "tier1", "tier0", "approval_ttl"),
    },
    "transactional_outbox": {
        "paths": ("outbox", "bus.py", "delivery.py"),
        "symbols": ("CREATE TABLE IF NOT EXISTS outbox", "BEGIN IMMEDIATE", "idempotency_key"),
    },
    "hash_chained_ledger": {
        "paths": ("policy-decisions.jsonl", "audit_bus", "ledger.py", "decisions.jsonl"),
        "symbols": ("prev_hash", "GENESIS_HASH", "sha256", "BEFORE UPDATE"),
    },
    "decimal_finance_math": {
        "paths": ("finance_math.py", "unit_economics"),
        "symbols": ("from decimal import Decimal", "min_gross_margin", "min_ltv_cac"),
    },
    "flywheel_evaluator": {
        "paths": ("evaluate_flywheel.py", "flywheel.html", "flywheel.json", "executive_goal_loop.py"),
        "symbols": ("ranked_pickups", "evaluate_flywheel", "unmeasured"),
    },
    "demand_factory": {
        "paths": ("sales_factory", "demand.py", "sales.py", "demand.json"),
        "symbols": ("icp_weights", "S1_lead", "lead.qualified"),
    },
    "delivery_factory": {
        "paths": ("software_factory", "delivery_factory.py", "software.py"),
        "symbols": ("check_release_window", "D1_ticket", "benchmark_recorded"),
    },
    "sensors_router": {
        "paths": ("sensors", "external_triggers", "internal_triggers"),
        "symbols": ("route_signals", "external_triggers", "internal_triggers"),
    },
    "learning_compiler": {
        "paths": ("learning_compiler", "learning.py", "experiments.yaml"),
        "symbols": ("reconcile_merge", "experiment_ledger", "learning_outcomes"),
    },
    "l2l_ladder": {
        "paths": ("l2l.py", "l2l_evaluation", "loop2loop"),
        "symbols": ("L3_HARD_GATE", "L2_SOFT_GATE", "adjusted_forecast"),
    },
    "dlq_recovery": {
        "paths": ("recover_dead_outbox", "l2l.py", "delivery.py"),
        "symbols": ("build_dlq_cards", "recover_dead_outbox", "status = 'dead'"),
    },
    "worktree_isolation": {
        "paths": ("worktrees.py", "worktree", "local_worker.py"),
        "symbols": ("worktree add", "scrub_env", "allowed_prefixes"),
    },
    "multi_agent_router": {
        "paths": ("harnessrouter", "router.py", "tactixcore_code"),
        "symbols": ("AgentRouter", "opencode", "hermes"),
    },
    "autonomy_stop_latch": {
        "paths": ("autonomy.py", "autonomy.json"),
        "symbols": ("stop_latch", "engage_stop", "verify_independence"),
    },
    "exact_head_ci": {
        "paths": ("local_ci.py", "ci.py", "delivery-cycle.md"),
        "symbols": ("build_exact_head_receipt", "HEAD^{tree}", "runner_sha256"),
    },
    "dual_factor_pairing": {
        "paths": ("sessions.py", "auth.py"),
        "symbols": ("SameSite=Strict", "HttpOnly", "PairingAuth"),
    },
    "backup_dr_drill": {
        "paths": ("backup.py",),
        "symbols": ("integrity_check", "backup_and_verify", ".backup("),
    },
    "cognitive_ui": {
        "paths": ("cognitive-ux", "ownteam-dashboard-ui-ux", "apps-ux-quality", "ui/index.html"),
        "symbols": ("Content-Security-Policy", "tablist", "tabular-nums"),
    },
    "security_audit_gate": {
        "paths": ("security_audit_gate.py", "security/readme.md", "security_audit.py"),
        "symbols": ("artifact_publication", "runtime_auth_tenant", "verify_security_receipt"),
    },
    "incident_autonomy": {
        "paths": ("incident-severity-policy", "prd-incident-autonomy", "incident.py"),
        "symbols": ("diagnose_only", "auto_deploy_allowed", "SEV1"),
    },
    "agent_workforce_governance": {
        "paths": ("ai-agent-workforce.json", "skill-agent-profiles.json", "workforce.py"),
        "symbols": ("human_supervisor_id", "dpa_verified", "training_opt_out"),
    },
}


def scan_repository_structure(source_path: pathlib.Path | str, *, label: str = "external-repo") -> dict[str, Any]:
    """Scan a local repository path using both path markers and schema/symbol markers."""
    root = pathlib.Path(source_path).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"source directory not found: {root}")

    path_hits: set[str] = set()
    symbol_hits: set[str] = set()
    scanned = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        base = pathlib.Path(dirpath)
        for dname in dirnames:
            scanned += 1
            rel_d = (base / dname).relative_to(root).as_posix().lower()
            for cap, rule in CAPABILITY_RULES.items():
                if cap not in path_hits and any(m.lower() in rel_d for m in rule["paths"]):
                    path_hits.add(cap)
        for fname in filenames:
            scanned += 1
            fpath = base / fname
            rel_f = fpath.relative_to(root).as_posix().lower()
            for cap, rule in CAPABILITY_RULES.items():
                if cap not in path_hits and any(m.lower() in rel_f for m in rule["paths"]):
                    path_hits.add(cap)
            if fpath.suffix.lower() not in CODE_AND_CONFIG_EXTS:
                continue
            try:
                if fpath.stat().st_size > MAX_FILE_BYTES:
                    continue
                content = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for cap, rule in CAPABILITY_RULES.items():
                if cap in symbol_hits:
                    continue
                if any(sym in content for sym in rule["symbols"]):
                    symbol_hits.add(cap)

    detected = {cap: (cap in path_hits or cap in symbol_hits) for cap in CAPABILITY_RULES}
    evidence_level = {
        cap: (
            "path_and_symbol"
            if (cap in path_hits and cap in symbol_hits)
            else "symbol_only"
            if cap in symbol_hits
            else "path_only"
            if cap in path_hits
            else "absent"
        )
        for cap in CAPABILITY_RULES
    }
    fingerprint = hashlib.sha256(
        ",".join(f"{k}={int(v)}" for k, v in sorted(detected.items())).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "schema_version": "cstack.structure-scan/v2",
        "verification_depth": "schema_and_symbol",
        "label": label,
        "fingerprint": fingerprint,
        "scanned_entries": scanned,
        "capabilities": detected,
        "evidence_level": evidence_level,
        "present_count": sum(1 for v in detected.values() if v),
        "verified_symbol_count": len(symbol_hits),
        "total_rules": len(detected),
    }
