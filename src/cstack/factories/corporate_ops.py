"""F2 Corporate Ops Factory: N-deliverable completeness audit + fixed-cost hygiene gates."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Optional, Sequence

from cstack.kernel.math import safe_sum_decimal, to_decimal


def audit_corporate_ops(
    *,
    deliverables: Sequence[Mapping[str, Any]],
    recurring_costs: Sequence[Mapping[str, Any]] = (),
    monthly_cost_cap: Optional[str] = None,
) -> dict[str, Any]:
    """Audit deliverable completeness across corporate domains and check fixed-cost hygiene."""
    by_domain: dict[str, dict[str, int]] = {}
    missing: list[dict[str, str]] = []
    done = 0
    for item in deliverables:
        dom = str(item.get("domain", "general"))
        ok = bool(item.get("present", False))
        bucket = by_domain.setdefault(dom, {"done": 0, "total": 0})
        bucket["total"] += 1
        if ok:
            bucket["done"] += 1
            done += 1
        else:
            missing.append({"id": str(item.get("id", "unknown")), "domain": dom})

    total = len(deliverables)
    pct = round((done / total) * 100) if total else None

    unowned_costs = [str(c.get("id", "unknown")) for c in recurring_costs if not str(c.get("owner", "")).strip()]
    idle_costs = [str(c.get("id", "unknown")) for c in recurring_costs if c.get("idle") is True]
    run_rate = safe_sum_decimal([c.get("monthly_amount") for c in recurring_costs]) if recurring_costs else Decimal("0")
    cap = to_decimal(monthly_cost_cap, allow_none=True)
    over_cap = bool(run_rate is not None and cap is not None and run_rate > cap)

    cost_status = "GREEN"
    if run_rate is None or over_cap or unowned_costs or idle_costs:
        cost_status = "REVIEW"

    return {
        "schema_version": "cstack.corporate-ops/v1",
        "deliverables": {
            "done": done,
            "total": total,
            "completion_pct": pct,
            "by_domain": by_domain,
            "missing": missing,
        },
        "fixed_cost_hygiene": {
            "status": cost_status,
            "monthly_run_rate": str(run_rate) if run_rate is not None else None,
            "monthly_cost_cap": str(cap) if cap is not None else None,
            "over_cap": over_cap,
            "unowned_costs": unowned_costs,
            "idle_costs": idle_costs,
        },
    }

