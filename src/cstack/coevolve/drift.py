"""Drift comparison & co-evolution PR checklist generator."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

# Capabilities natively supported and validated by cstack v0.5.0.
SUPPORTED_CAPABILITIES: dict[str, str] = {
    "policy_as_code": "cstack.kernel.policy (scoped SHA-256 hashes)",
    "tiered_authority": "cstack.kernel.bus.Flow (Tier 0 / Tier 1 override / Tier 2 TTL)",
    "transactional_outbox": "cstack.kernel.bus + cstack.kernel.delivery",
    "hash_chained_ledger": "cstack.kernel.ledger (SHA-256 JSONL chain)",
    "decimal_finance_math": "cstack.kernel.math (fail-closed Decimal)",
    "flywheel_evaluator": "cstack.factory.flywheel (stages/edges/gates + Pick Ups)",
    "demand_factory": "cstack.factory.demand (S1-S5 + ICP invariant)",
    "delivery_factory": "cstack.factory.delivery_factory (D1-D5 + release window)",
    "sensors_router": "cstack.factory.sensors (deterministic fail-closed routing)",
    "learning_compiler": "cstack.factory.learning (outcome -> PR -> merge verify)",
    "l2l_ladder": "cstack.factory.l2l (L0-L3 + feedforward stress test)",
    "dlq_recovery": "cstack.factory.l2l.build_dlq_cards",
    "worktree_isolation": "cstack.dev.worktrees (tokenless, scope/line cap, red-test gate)",
    "multi_agent_router": "cstack.dev.router (pi/codex/claude/opencode/hermes/agy/mock)",
    "autonomy_stop_latch": "cstack.dev.autonomy (STOP latch + author != verifier)",
    "exact_head_ci": "cstack.dev.ci (cstack.ci-receipt/v1)",
    "dual_factor_pairing": "cstack.gateway.auth (HttpOnly cookie + header proof)",
    "backup_dr_drill": "cstack.kernel.backup (online backup + restore drill)",
    "cognitive_ui": "cstack.gateway.ui (zero-emoji monochrome 100vh cockpit)",
    "security_audit_gate": "cstack.governance.security_audit (<=24h purpose-scoped immutable receipts)",
    "incident_autonomy": "cstack.governance.incident (SEV1-4 fail-closed, diagnose_only, no auto-deploy)",
    "agent_workforce_governance": "cstack.governance.workforce (supervisor, DPA, opt-out, 24h SLA)",
}


def compute_drift(
    scans: Sequence[Mapping[str, Any]],
    supported: Mapping[str, str] = SUPPORTED_CAPABILITIES,
) -> dict[str, Any]:
    """Compute covered capabilities, downstream gaps (co-evolution PRs), and unused cstack features."""
    observed: set[str] = set()
    by_label: dict[str, list[str]] = {}
    for scan in scans:
        label = str(scan.get("label", "unknown"))
        caps = scan.get("capabilities", {})
        for cap, present in caps.items():
            if present:
                observed.add(cap)
                by_label.setdefault(cap, []).append(label)

    supported_keys = set(supported.keys())
    covered = sorted(observed & supported_keys)
    gaps = sorted(observed - supported_keys)
    unused = sorted(supported_keys - observed)

    return {
        "schema_version": "cstack.drift-report/v1",
        "sources": [str(s.get("label", "unknown")) for s in scans],
        "covered_count": len(covered),
        "gap_count": len(gaps),
        "unused_count": len(unused),
        "coverage_ratio": round(len(covered) / len(observed), 4) if observed else 1.0,
        "covered": [{"capability": c, "module": supported[c], "seen_in": by_label[c]} for c in covered],
        "gaps": [{"capability": g, "seen_in": by_label[g], "suggested_action": "Evaluate generic extraction PR"} for g in gaps],
        "unused": [{"capability": u, "module": supported[u]} for u in unused],
    }


def render_pr_checklist(report: Mapping[str, Any]) -> str:
    """Render a sanitized Markdown co-evolution PR checklist."""
    lines = [
        "# cstack Co-Evolution Drift Report",
        "",
        f"- Sources: {', '.join(report.get('sources', []))}",
        f"- Coverage ratio: `{report.get('coverage_ratio')}` ({report.get('covered_count')} covered / {report.get('gap_count')} gap(s))",
        "",
        "## Co-Evolution PR Candidates (Gaps)",
    ]
    gaps = list(report.get("gaps", []))
    if not gaps:
        lines.append("- None — all detected generic capabilities are covered by cstack.")
    else:
        for item in gaps:
            seen = ", ".join(item.get("seen_in", []))
            lines.append(f"- [ ] `{item['capability']}` (seen in: {seen}) — design minimal generic primitive + conformance check")
    return "\n".join(lines) + "\n"
