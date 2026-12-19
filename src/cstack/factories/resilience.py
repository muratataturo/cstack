"""F3 Executive Resilience Factory: 4 blind-spot audits (dilution, statutory, GTM, BCP risks)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Mapping, Optional, Sequence

from cstack.kernel.math import safe_sum_decimal, to_decimal


def compute_dilution(
    *,
    pre_money_valuation: str,
    new_investment: str,
    option_pool_pct: str = "0",
) -> dict[str, Optional[str]]:
    """Compute post-money valuation and founder dilution strictly with Decimal math."""
    pre = to_decimal(pre_money_valuation, allow_none=True)
    inv = to_decimal(new_investment, allow_none=True)
    pool = to_decimal(option_pool_pct, allow_none=True)
    if pre is None or inv is None or pool is None or (pre + inv) <= 0:
        return {"post_money": None, "investor_ownership_pct": None, "founder_retained_pct": None}
    post = pre + inv
    inv_pct = (inv / post * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    retained = (Decimal("100") - inv_pct - pool).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "post_money": str(post),
        "investor_ownership_pct": str(inv_pct),
        "founder_retained_pct": str(retained),
    }


def audit_resilience(
    *,
    statutory_items: Sequence[Mapping[str, Any]] = (),
    gtm_pipeline_values: Optional[Sequence[Optional[str]]] = None,
    risks: Sequence[Mapping[str, Any]] = (),
    dilution_input: Optional[Mapping[str, str]] = None,
    today: Optional[dt.date] = None,
) -> dict[str, Any]:
    """Audit the 4 executive blind spots keeping missing GTM/dilution honestly null."""
    ref = today or dt.datetime.now(dt.timezone.utc).date()

    overdue = 0
    due_30d = 0
    due_90d = 0
    for item in statutory_items:
        due_s = item.get("due_date")
        if not due_s or item.get("done") is True:
            continue
        due_d = dt.date.fromisoformat(str(due_s))
        delta = (due_d - ref).days
        if delta < 0:
            overdue += 1
        elif delta <= 30:
            due_30d += 1
        elif delta <= 90:
            due_90d += 1

    risk_counts = {"high": 0, "medium": 0, "low": 0}
    for r in risks:
        sev = str(r.get("severity", "medium")).lower()
        if sev in risk_counts:
            risk_counts[sev] += 1

    gtm_total = safe_sum_decimal(gtm_pipeline_values) if gtm_pipeline_values else None
    dilution = (
        compute_dilution(
            pre_money_valuation=str(dilution_input.get("pre_money_valuation", "")),
            new_investment=str(dilution_input.get("new_investment", "")),
            option_pool_pct=str(dilution_input.get("option_pool_pct", "0")),
        )
        if dilution_input
        else None
    )

    return {
        "schema_version": "cstack.resilience/v1",
        "dilution": dilution,
        "statutory_calendar": {
            "total": len(statutory_items),
            "overdue": overdue,
            "due_30d": due_30d,
            "due_90d": due_90d,
        },
        "gtm_pipeline": {
            "total": str(gtm_total) if gtm_total is not None else None,
            "status": "measured" if gtm_total is not None else "unmeasured_null",
        },
        "bcp_risks": {
            "total": len(risks),
            **risk_counts,
        },
    }
