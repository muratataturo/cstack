"""Generic Demand / Sales Factory (S1-S5) with ICP weight invariant."""

from __future__ import annotations

from typing import Any, Mapping

DEMAND_STAGES: tuple[str, ...] = (
    "S1_lead",
    "S2_qualify",
    "S3_close",
    "S4_onboard",
    "S5_expand_renew",
)


def score_icp(signals: Mapping[str, int], weights: Mapping[str, int]) -> dict[str, Any]:
    """Compute ICP score (0-100) enforcing that weights sum strictly to 100."""
    total_weight = sum(int(v) for v in weights.values())
    if total_weight != 100:
        raise ValueError(f"ICP weights must sum to 100 (got {total_weight})")
    score = 0
    breakdown: dict[str, int] = {}
    for key, weight in weights.items():
        raw = int(signals.get(key, 0))
        clamped = max(0, min(100, raw))
        contrib = round((clamped * int(weight)) / 100)
        breakdown[key] = contrib
        score += contrib
    return {
        "score": score,
        "qualified": score >= 60,
        "breakdown": breakdown,
    }


class DemandFactory:
    """Thin state-machine contract for S1-S5 demand lifecycle."""

    def __init__(self, spec: Mapping[str, Any]) -> None:
        self.spec = dict(spec)
        self.weights = {str(k): int(v) for k, v in spec.get("icp_weights", {"fit": 40, "urgency": 30, "budget": 30}).items()}
        self.qualify_threshold = int(spec.get("qualify_threshold", 60))
        if sum(self.weights.values()) != 100:
            raise ValueError("demand.icp_weights must sum to 100")

    def evaluate_lead(self, lead_id: str, signals: Mapping[str, int]) -> dict[str, Any]:
        result = score_icp(signals, self.weights)
        qualified = result["score"] >= self.qualify_threshold
        return {
            "lead_id": lead_id,
            "stage": "S2_qualify" if qualified else "S1_lead",
            "score": result["score"],
            "qualified": qualified,
            "next_event": "lead.qualified" if qualified else None,
            "next_action": "outreach" if qualified else "nurture_archive",
            "tier": 1 if qualified else 0,
            "breakdown": result["breakdown"],
        }

    def stages(self) -> list[str]:
        return list(DEMAND_STAGES)
