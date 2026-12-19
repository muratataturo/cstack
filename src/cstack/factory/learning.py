"""Hermes-style bottom-up Learning Compiler: outcome -> PR -> merge-verified measure -> adopt/revert."""

from __future__ import annotations

import datetime as dt
import hashlib
from decimal import Decimal
from typing import Any, Mapping, Sequence

from cstack.kernel.math import to_decimal

VALID_OUTCOMES = frozenset({"WIN", "LOSS", "CHURN", "COST_OVERRUN", "EFFICIENCY_GAIN"})


class LearningCompiler:
    """Aggregates outcomes into PR-gated experiments with merge-content reconciliation."""

    def __init__(
        self,
        *,
        min_occurrences: int = 2,
        annual_impact_threshold: str = "300000",
        max_proposals_per_side: int = 2,
        measurement_days: int = 21,
    ) -> None:
        self.min_occurrences = min_occurrences
        self.annual_impact_threshold = to_decimal(annual_impact_threshold) or Decimal("300000")
        self.max_proposals_per_side = max_proposals_per_side
        self.measurement_days = measurement_days

    def compile_proposals(self, outcomes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        buckets: dict[tuple[str, str], dict[str, Any]] = {}
        for item in outcomes:
            otype = str(item.get("outcome", "")).upper()
            if otype not in VALID_OUTCOMES:
                raise ValueError(f"unsupported learning outcome: {otype!r}")
            side = str(item.get("side", "delivery"))
            pattern = str(item.get("pattern", "unspecified"))
            impact = to_decimal(item.get("annual_impact", "0")) or Decimal("0")
            key = (side, pattern)
            b = buckets.setdefault(
                key,
                {"side": side, "pattern": pattern, "count": 0, "total_impact": Decimal("0"), "outcomes": []},
            )
            b["count"] += 1
            b["total_impact"] += impact
            b["outcomes"].append(otype)

        by_side: dict[str, list[dict[str, Any]]] = {}
        for b in buckets.values():
            if b["count"] >= self.min_occurrences or b["total_impact"] >= self.annual_impact_threshold:
                spec_hash = hashlib.sha256(
                    f"{b['side']}:{b['pattern']}:{b['count']}".encode("utf-8")
                ).hexdigest()[:12]
                proposal = {
                    "experiment_id": f"exp-{spec_hash}",
                    "side": b["side"],
                    "pattern": b["pattern"],
                    "count": b["count"],
                    "annual_impact": str(b["total_impact"]),
                    "target_file": f"factories/{b['side']}_experiments.json",
                    "status": "pr_proposed",
                    "measurement_days": self.measurement_days,
                    "content_sha256": hashlib.sha256(b["pattern"].encode("utf-8")).hexdigest(),
                }
                by_side.setdefault(b["side"], []).append(proposal)

        proposals: list[dict[str, Any]] = []
        for side in sorted(by_side):
            ordered = sorted(
                by_side[side],
                key=lambda p: (-Decimal(p["annual_impact"]), -p["count"], p["experiment_id"]),
            )
            proposals.extend(ordered[: self.max_proposals_per_side])
        return proposals

    def reconcile_merge(
        self,
        proposal: Mapping[str, Any],
        *,
        pr_merged: bool,
        merged_content_sha256: str,
        merged_at: dt.datetime | None = None,
    ) -> dict[str, Any]:
        """Start measurement clock ONLY after merge and exact content hash match."""
        if not pr_merged:
            return {"experiment_id": proposal["experiment_id"], "status": "awaiting_merge", "clock_started": False}
        if merged_content_sha256 != proposal["content_sha256"]:
            return {"experiment_id": proposal["experiment_id"], "status": "content_mismatch", "clock_started": False}
        start = merged_at or dt.datetime.now(dt.timezone.utc)
        end = start + dt.timedelta(days=int(proposal.get("measurement_days", self.measurement_days)))
        return {
            "experiment_id": proposal["experiment_id"],
            "status": "measuring",
            "clock_started": True,
            "measure_started_at": start.isoformat().replace("+00:00", "Z"),
            "measure_ends_at": end.isoformat().replace("+00:00", "Z"),
        }

    def decide_experiment(
        self,
        *,
        experiment_id: str,
        baseline_metric: object,
        observed_metric: object,
        higher_is_better: bool = True,
    ) -> dict[str, Any]:
        base = to_decimal(baseline_metric, allow_none=True)
        obs = to_decimal(observed_metric, allow_none=True)
        if base is None or obs is None:
            return {"experiment_id": experiment_id, "decision": "hold_unmeasured"}
        improved = obs > base if higher_is_better else obs < base
        return {
            "experiment_id": experiment_id,
            "decision": "adopt_pr" if improved else "revert_pr",
            "baseline": str(base),
            "observed": str(obs),
        }
