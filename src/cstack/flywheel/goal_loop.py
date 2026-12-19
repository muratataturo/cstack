"""L0 Executive Goal Loop: unifies multi-year goal, N-domain gap audit, L1 eval, backbone, and factory status."""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence


def run_executive_goal_loop(
    *,
    goal: Mapping[str, Any],
    gaps: Sequence[Mapping[str, Any]],
    l1_eval: Mapping[str, Any],
    backbone_status: Mapping[str, Any],
    factories: Mapping[str, str],
    eval_hygiene: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Assemble the L0 executive audit unifying Flywheel, Factories, and Backbone.

    Explicitly surfaces unintegrated factories (status='unintegrated') rather than
    silently omitting them from executive visibility.
    """
    counts = {"closed": 0, "partial": 0, "open": 0}
    open_items: list[dict[str, Any]] = []
    for g in gaps:
        st = str(g.get("status", "open"))
        if st not in counts:
            st = "open"
        counts[st] += 1
        if st != "closed":
            open_items.append(
                {
                    "id": str(g.get("id", "unknown")),
                    "domain": str(g.get("domain", "general")),
                    "status": st,
                    "summary": str(g.get("summary", "")),
                }
            )
    total_gaps = len(gaps)
    readiness = round(((counts["closed"] + counts["partial"] * 0.5) / total_gaps) * 100) if total_gaps else None

    unintegrated = sorted(k for k, v in factories.items() if v == "unintegrated")
    return {
        "schema_version": "cstack.goal-loop/v1",
        "goal": dict(goal),
        "gap_audit": {
            "total": total_gaps,
            **counts,
            "readiness_pct": readiness,
            "open_items": open_items,
        },
        "flywheel_l1": dict(l1_eval),
        "backbone": dict(backbone_status),
        "factories": dict(factories),
        "unintegrated_factories": unintegrated,
        "eval_hygiene": dict(eval_hygiene or {}),
        "tabs": ["overview", "gaps", "flywheel", "policy", "finance_ops"],
    }
