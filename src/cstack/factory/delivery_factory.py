"""Generic Delivery / Software Factory (D1-D5) with release window and benchmark gates."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Mapping, Optional

from cstack.kernel.math import gross_margin, to_decimal

DELIVERY_STAGES: tuple[str, ...] = (
    "D1_ticket",
    "D2_spec_build",
    "D3_checks",
    "D4_benchmark",
    "D5_release",
)


def check_release_window(
    when: Optional[dt.datetime] = None,
    *,
    breaking: bool = False,
    frozen_weekdays: tuple[int, ...] = (4, 5, 6),  # Fri, Sat, Sun
    breaking_weekdays: tuple[int, ...] = (1, 2),  # Tue, Wed
) -> dict[str, Any]:
    """Enforce release calendar rules (weekend freeze + Tue/Wed breaking window)."""
    ref = when or dt.datetime.now(dt.timezone.utc)
    weekday = ref.weekday()  # Mon=0 .. Sun=6
    if weekday in frozen_weekdays:
        return {"allowed": False, "reason": "release_window_frozen", "weekday": weekday}
    if breaking and weekday not in breaking_weekdays:
        return {"allowed": False, "reason": "breaking_outside_window", "weekday": weekday}
    return {"allowed": True, "reason": "window_open", "weekday": weekday}


class DeliveryFactory:
    """Evaluates D1 economics/anti-pattern gates and D4 multi-axis benchmarks."""

    def __init__(
        self,
        *,
        min_gross_margin: str = "0.70",
        forbidden_actions: Optional[list[str]] = None,
        max_regression: str = "0.02",
    ) -> None:
        self.min_gross_margin = to_decimal(min_gross_margin) or Decimal("0.70")
        self.forbidden_actions = set(forbidden_actions or [])
        self.max_regression = to_decimal(max_regression) or Decimal("0.02")

    def gate_ticket(
        self,
        *,
        ticket_id: str,
        projected_revenue: object = None,
        projected_cogs: object = None,
        cost_saving: bool = False,
        requested_action: str = "build",
        active_locks: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        if requested_action in self.forbidden_actions:
            return {"ticket_id": ticket_id, "allowed": False, "tier": 2, "reason": "anti_pattern_forbidden"}

        locks = set(active_locks or [])
        if ("capacity" in locks or "margin" in locks) and not cost_saving:
            return {"ticket_id": ticket_id, "allowed": False, "tier": 2, "reason": "circuit_breaker_lock"}

        gm = gross_margin(projected_revenue, projected_cogs)
        if gm is not None and gm < self.min_gross_margin and not cost_saving:
            return {
                "ticket_id": ticket_id,
                "allowed": False,
                "tier": 2,
                "reason": "below_gross_margin_floor",
                "gross_margin": str(gm),
            }
        return {
            "ticket_id": ticket_id,
            "allowed": True,
            "tier": 1,
            "reason": "ticket_accepted",
            "gross_margin": str(gm) if gm is not None else None,
        }

    def evaluate_benchmark(
        self,
        *,
        regression_delta: object,
        coverage_passed: bool,
        accuracy_delta: object = "0",
        cost_within_cap: bool = True,
        low_risk: bool = False,
    ) -> dict[str, Any]:
        reg = to_decimal(regression_delta, allow_none=True)
        acc = to_decimal(accuracy_delta, allow_none=True)
        if reg is None or acc is None:
            return {"passed": False, "decision": "review_merge", "reason": "unmeasured_benchmark_axis"}
        if not coverage_passed:
            return {"passed": False, "decision": "block", "reason": "coverage_gate_failed"}
        if not cost_within_cap:
            return {"passed": False, "decision": "block", "reason": "cost_cap_exceeded"}
        if reg > self.max_regression:
            return {"passed": False, "decision": "block", "reason": "regression_exceeds_limit"}
        if acc < Decimal("0"):
            return {"passed": False, "decision": "review_merge", "reason": "accuracy_regressed"}
        return {
            "passed": True,
            "decision": "auto_canary" if low_risk else "review_merge",
            "reason": "benchmark_passed",
        }

    def stages(self) -> list[str]:
        return list(DELIVERY_STAGES)
