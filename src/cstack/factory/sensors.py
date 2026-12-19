"""Generic Sensors & trigger router mapping internal/external signals to locks and actions."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

DEFAULT_ROUTES: dict[str, dict[str, Any]] = {
    "cost_overrun": {"action": "lock_toggle", "lock": "margin", "tier": 0, "receiver": "delivery"},
    "capacity_saturated": {"action": "lock_toggle", "lock": "capacity", "tier": 0, "receiver": "delivery"},
    "cash_runway_low": {"action": "strategy", "lock": "freeze_all", "tier": 2, "receiver": "operator"},
    "quality_drop": {"action": "rollback", "lock": None, "tier": 0, "receiver": "release"},
    "competitor_shift": {"action": "spec", "lock": None, "tier": 1, "receiver": "demand"},
    "rule_change": {"action": "legal", "lock": None, "tier": 2, "receiver": "operator"},
    "maturity_gain": {"action": "record_insight", "lock": None, "tier": 0, "receiver": "learning"},
}


def route_signals(
    signals: Sequence[Mapping[str, Any]],
    routes: Mapping[str, Mapping[str, Any]] = DEFAULT_ROUTES,
) -> list[dict[str, Any]]:
    """Deterministically route sensor signals to actions, authority tiers, and locks."""
    routed: list[dict[str, Any]] = []
    for sig in signals:
        sig_type = str(sig.get("type", "unknown"))
        rule = routes.get(sig_type)
        if rule is None:
            routed.append(
                {
                    "type": sig_type,
                    "action": "record_insight",
                    "lock": None,
                    "tier": 2,
                    "receiver": "operator",
                    "reason": "unknown_signal_fail_closed",
                }
            )
            continue
        routed.append(
            {
                "type": sig_type,
                "action": rule["action"],
                "lock": rule.get("lock"),
                "tier": int(rule.get("tier", 2)),
                "receiver": rule.get("receiver", "operator"),
                "severity": str(sig.get("severity", "info")),
                "summary": str(sig.get("summary", sig_type)),
            }
        )
    return routed
