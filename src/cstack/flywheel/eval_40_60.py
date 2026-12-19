"""L1 Company Flywheel Eval: exact round(Stage_Avg * 0.40 + Edge_Avg * 0.60) + eval-source hygiene."""

from __future__ import annotations

import pathlib
import subprocess
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Mapping, Optional, Sequence


def _avg_decimal(values: Sequence[Decimal]) -> Optional[Decimal]:
    if not values:
        return None
    return sum(values, Decimal("0")) / Decimal(len(values))


def evaluate_stage_edge_score(
    *,
    stages: Mapping[str, Optional[int | str | Decimal]],
    edges: Mapping[str, Optional[int | str | Decimal]],
    gates: Sequence[Mapping[str, Any]] = (),
    stage_weight: str = "0.40",
    edge_weight: str = "0.60",
) -> dict[str, Any]:
    """Compute weighted flywheel score favoring connections (Edges 60%) over standalone Stages (40%).

    Preserves 'actuals vs null': unmeasured axes remain None and lower measured coverage instead of
    being coerced to 0 or pass.
    """
    sw = Decimal(stage_weight)
    ew = Decimal(edge_weight)
    if sw + ew != Decimal("1.00"):
        raise ValueError(f"stage_weight + edge_weight must equal 1.00 (got {sw + ew})")

    stage_vals = [Decimal(str(v)) for v in stages.values() if v is not None]
    edge_vals = [Decimal(str(v)) for v in edges.values() if v is not None]
    stage_avg = _avg_decimal(stage_vals)
    edge_avg = _avg_decimal(edge_vals)

    composite: Optional[int] = None
    if stage_avg is not None and edge_avg is not None:
        raw = stage_avg * sw + edge_avg * ew
        composite = int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    # Identify weakest edge bottleneck (the primary steering signal).
    measured_edges = [(k, Decimal(str(v))) for k, v in edges.items() if v is not None]
    bottleneck = min(measured_edges, key=lambda kv: kv[1]) if measured_edges else None

    gate_counts = {"closed": 0, "ready": 0, "blocked": 0, "unmeasured": 0}
    for g in gates:
        st = str(g.get("status", "unmeasured"))
        if st in gate_counts:
            gate_counts[st] += 1
        else:
            gate_counts["unmeasured"] += 1

    return {
        "schema_version": "cstack.flywheel-eval/v1",
        "composite_score": composite,
        "weights": {"stage": str(sw), "edge": str(ew)},
        "stage_avg": float(stage_avg.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if stage_avg is not None else None,
        "edge_avg": float(edge_avg.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if edge_avg is not None else None,
        "measured_stages": f"{len(stage_vals)}/{len(stages)}",
        "measured_edges": f"{len(edge_vals)}/{len(edges)}",
        "bottleneck_edge": {"edge": bottleneck[0], "score": int(bottleneck[1])} if bottleneck else None,
        "gates": gate_counts,
    }


def check_eval_source_hygiene(repo_root: pathlib.Path | str) -> dict[str, Any]:
    """Detect local-disk vs origin/main drift so evaluators flag stale-disk false negatives explicitly."""
    root = pathlib.Path(repo_root).resolve()
    if not (root / ".git").exists():
        return {"ok": True, "source": "non_git", "behind_origin_main": 0, "warning": None}
    try:
        head = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        origin = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "origin/main"],
            capture_output=True,
            text=True,
            check=False,
        )
        if origin.returncode != 0:
            return {"ok": True, "source": "local_disk", "head": head[:12], "behind_origin_main": None, "warning": None}
        origin_sha = origin.stdout.strip()
        behind_proc = subprocess.run(
            ["git", "-C", str(root), "rev-list", "--count", "HEAD..origin/main"],
            capture_output=True,
            text=True,
            check=False,
        )
        behind = int(behind_proc.stdout.strip()) if behind_proc.returncode == 0 and behind_proc.stdout.strip().isdigit() else 0
        warning = (
            f"local disk HEAD is {behind} commit(s) behind origin/main; disk-only checks may report false negatives"
            if behind > 0
            else None
        )
        return {
            "ok": behind == 0,
            "source": "local_disk",
            "head": head[:12],
            "origin_main": origin_sha[:12],
            "behind_origin_main": behind,
            "warning": warning,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "source": "local_disk", "warning": f"git check failed: {exc}"}
