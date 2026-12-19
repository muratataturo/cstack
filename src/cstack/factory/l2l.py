"""Loop-to-Loop (L2L): top-down feedforward stress testing, L0-L3 ladder, and DLQ cards."""

from __future__ import annotations

import hashlib
from decimal import Decimal
from typing import Any, Mapping, Sequence

from cstack.kernel.bus import Bus
from cstack.kernel.math import to_decimal

L2L_LEVELS: tuple[str, ...] = ("L0_OBSERVE", "L1_ADVISORY", "L2_SOFT_GATE", "L3_HARD_GATE")


def evaluate_l2l_feedforward(
    *,
    target_value: object,
    forecast_value: object,
    prior_forecast_errors: Sequence[object] = (),
    higher_is_better: bool = True,
) -> dict[str, Any]:
    """Stress-test a field forecast against historical forecast error before locking targets."""
    target = to_decimal(target_value, allow_none=True)
    forecast = to_decimal(forecast_value, allow_none=True)
    if target is None or forecast is None:
        return {"status": "recheck", "reason": "missing_target_or_forecast", "adjusted_forecast": None}

    errs = [abs(to_decimal(e) or Decimal("0")) for e in prior_forecast_errors if e is not None]
    avg_error = (sum(errs, Decimal("0")) / Decimal(len(errs))) if errs else Decimal("0")
    adjusted = forecast - avg_error if higher_is_better else forecast + avg_error
    meets_target = adjusted >= target if higher_is_better else adjusted <= target
    raw_gap = (target - forecast) if higher_is_better else (forecast - target)
    adjusted_gap = (target - adjusted) if higher_is_better else (adjusted - target)

    return {
        "status": "ready" if meets_target else "revise",
        "target": str(target),
        "forecast": str(forecast),
        "avg_forecast_error": str(avg_error),
        "adjusted_forecast": str(adjusted),
        "raw_gap": str(raw_gap),
        "adjusted_gap": str(adjusted_gap),
    }


def assess_handoff_health(bus: Bus) -> dict[str, Any]:
    """Measure real SQLite handoff reliability metrics for the L0-L3 autonomy ladder."""
    conn = bus.connection
    total_outbox = conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    dead_outbox = conn.execute("SELECT COUNT(*) FROM outbox WHERE status = 'dead'").fetchone()[0]
    cancelled_policy = conn.execute(
        "SELECT COUNT(*) FROM outbox WHERE status = 'cancelled' AND last_error LIKE '%policy_scope%'"
    ).fetchone()[0]
    total_approvals = conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]
    invalidated_approvals = conn.execute(
        "SELECT COUNT(*) FROM approvals WHERE status = 'invalidated'"
    ).fetchone()[0]

    dead_rate = round(dead_outbox / total_outbox, 4) if total_outbox else 0.0
    policy_inv_rate = (
        round((cancelled_policy + invalidated_approvals) / (total_outbox + total_approvals), 4)
        if (total_outbox + total_approvals)
        else 0.0
    )
    breached: list[str] = []
    if dead_rate > 0.05:
        breached.append("outbox_dead_rate")
    if policy_inv_rate > 0.10:
        breached.append("policy_invalidation_rate")

    return {
        "total_outbox": total_outbox,
        "dead_outbox": dead_outbox,
        "total_approvals": total_approvals,
        "invalidated_approvals": invalidated_approvals,
        "outbox_dead_rate": dead_rate,
        "policy_invalidation_rate": policy_inv_rate,
        "breached_rules": breached,
        "healthy": not breached,
    }


def propose_l2l_transition(
    *,
    current_level: str,
    health: Mapping[str, Any],
    clean_windows: int = 0,
    min_windows_to_promote: int = 3,
) -> dict[str, Any]:
    """Safety-first L0-L3 transition proposal (never auto-applies; L3 requires Tier 2)."""
    if current_level not in L2L_LEVELS:
        raise ValueError(f"unknown L2L level: {current_level!r}")
    idx = L2L_LEVELS.index(current_level)
    if not health.get("healthy", False):
        target_idx = max(0, idx - 1)
        return {
            "action": "demote" if target_idx < idx else "hold",
            "from_level": current_level,
            "to_level": L2L_LEVELS[target_idx],
            "requires_tier2": False,
            "reason": f"breached_rules:{','.join(health.get('breached_rules', []))}",
        }
    if clean_windows >= min_windows_to_promote and idx < len(L2L_LEVELS) - 1:
        next_level = L2L_LEVELS[idx + 1]
        return {
            "action": "promote",
            "from_level": current_level,
            "to_level": next_level,
            "requires_tier2": next_level == "L3_HARD_GATE",
            "reason": "clean_windows_met",
        }
    return {
        "action": "hold",
        "from_level": current_level,
        "to_level": current_level,
        "requires_tier2": False,
        "reason": "awaiting_evidence",
    }


def build_dlq_cards(bus: Bus) -> list[dict[str, Any]]:
    """Convert dead outbox rows into idempotent operator cards without leaking raw payloads."""
    dead_rows = bus.list_outbox(status="dead", limit=100)
    cards: list[dict[str, Any]] = []
    for row in dead_rows:
        card_id = "dlq-" + hashlib.sha256(str(row["id"]).encode("utf-8")).hexdigest()[:12]
        cards.append(
            {
                "card_id": card_id,
                "outbox_id": row["id"],
                "entity_id": row["entity_id"],
                "action": row["action"],
                "receiver": row["receiver"],
                "attempts": row["attempts"],
                "error_class": str(row.get("last_error") or "unknown").split(":")[0],
                "tag": "DLQ",
            }
        )
    return cards
