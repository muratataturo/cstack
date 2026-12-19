"""Generic Flywheel evaluator (stages, edges, gates, actuals-vs-null, Ranked Pick Ups)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Optional

from cstack.kernel.math import MathIntegrityError, to_decimal


def _evaluate_gate(gate: Mapping[str, Any], metrics: Mapping[str, Any]) -> dict[str, Any]:
    gate_id = str(gate["id"])
    metric_key = str(gate["metric"])
    op = str(gate.get("op", ">="))
    target_raw = gate.get("target")
    actual_raw = metrics.get(metric_key)

    if actual_raw is None:
        return {
            "id": gate_id,
            "label": gate.get("label", gate_id),
            "stage": gate.get("stage", "unknown"),
            "metric": metric_key,
            "op": op,
            "target": str(target_raw) if target_raw is not None else None,
            "actual": None,
            "status": "unmeasured",
            "priority_score": int(gate.get("weight", 50)),
            "tag": "UNMEASURED",
            "action": gate.get("remediation", f"「{gate.get('label', metric_key)}」の実績データが未計測のため、仮値で埋めずに計測元を接続してください。"),
        }

    try:
        actual = to_decimal(actual_raw)
        target = to_decimal(target_raw)
    except MathIntegrityError:
        return {
            "id": gate_id,
            "label": gate.get("label", gate_id),
            "stage": gate.get("stage", "unknown"),
            "metric": metric_key,
            "op": op,
            "target": str(target_raw),
            "actual": str(actual_raw),
            "status": "invalid",
            "priority_score": int(gate.get("weight", 80)) + 20,
            "tag": "INVALID",
            "action": f"Fix non-exact metric input for {metric_key}",
        }

    assert actual is not None and target is not None
    if op == ">=":
        passed = actual >= target
        gap = (target - actual) / abs(target) if target != 0 else Decimal("0")
    elif op == "<=":
        passed = actual <= target
        gap = (actual - target) / abs(target) if target != 0 else Decimal("0")
    elif op == "==":
        passed = actual == target
        gap = Decimal("1") if not passed else Decimal("0")
    else:
        raise ValueError(f"unsupported gate operator: {op!r}")

    if passed:
        return {
            "id": gate_id,
            "label": gate.get("label", gate_id),
            "stage": gate.get("stage", "unknown"),
            "metric": metric_key,
            "op": op,
            "target": str(target),
            "actual": str(actual),
            "status": "pass",
            "priority_score": 0,
            "tag": "PASS",
            "action": "",
        }

    base_weight = int(gate.get("weight", 70))
    severity_boost = min(50, int(max(Decimal("0"), gap) * Decimal("100")))
    return {
        "id": gate_id,
        "label": gate.get("label", gate_id),
        "stage": gate.get("stage", "unknown"),
        "metric": metric_key,
        "op": op,
        "target": str(target),
        "actual": str(actual),
        "status": "fail",
        "priority_score": base_weight + severity_boost,
        "tag": "BLOCKED" if bool(gate.get("critical", False)) else "GAP",
        "action": gate.get(
            "remediation",
            f"「{gate.get('label', metric_key)}」が目標（{op} {target}）未達です（現在 {actual}）。原因を特定して改善策を実行してください。",
        ),
    }


def ranked_pickups(items: list[dict[str, Any]], *, limit: int = 3) -> list[dict[str, Any]]:
    """Return top-N actionable items sorted descending by priority score (non-color-only tags)."""
    actionable = [i for i in items if i.get("status") != "pass"]
    ordered = sorted(
        actionable,
        key=lambda i: (-int(i.get("priority_score", 0)), str(i.get("id", ""))),
    )
    result: list[dict[str, Any]] = []
    for rank, item in enumerate(ordered[:limit], start=1):
        result.append(
            {
                "rank": rank,
                "id": item["id"],
                "tag": item["tag"],
                "stage": item["stage"],
                "label": item["label"],
                "status": item["status"],
                "priority_score": item["priority_score"],
                "action": item["action"],
                "actual": item["actual"],
                "target": item["target"],
            }
        )
    return result


def evaluate_flywheel(
    spec: Mapping[str, Any],
    metrics: Mapping[str, Any],
    *,
    locks: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Evaluate stages, edges, and closed-loop gates with actuals-vs-null semantics."""
    stages = list(spec.get("stages", []))
    edges = list(spec.get("edges", []))
    gate_specs = list(spec.get("gates", []))

    gates = [_evaluate_gate(g, metrics) for g in gate_specs]
    counts = {"pass": 0, "fail": 0, "unmeasured": 0, "invalid": 0}
    for g in gates:
        counts[g["status"]] = counts.get(g["status"], 0) + 1

    stage_status: list[dict[str, Any]] = []
    for st in stages:
        sid = str(st["id"])
        st_gates = [g for g in gates if g["stage"] == sid]
        if not st_gates:
            status = "unmeasured"
        elif any(g["status"] in ("fail", "invalid") for g in st_gates):
            status = "gap"
        elif all(g["status"] == "pass" for g in st_gates):
            status = "healthy"
        else:
            status = "partial"
        stage_status.append(
            {
                "id": sid,
                "label": st.get("label", sid),
                "status": status,
                "gate_count": len(st_gates),
                "passed": sum(1 for g in st_gates if g["status"] == "pass"),
            }
        )

    active_locks = sorted(set(locks or []))
    if active_locks:
        overall = "locked"
    elif counts["invalid"] > 0 or counts["fail"] > 0:
        overall = "attention"
    elif counts["unmeasured"] > 0:
        overall = "partial"
    else:
        overall = "healthy"

    return {
        "overall": overall,
        "locks": active_locks,
        "summary": {
            "stage_count": len(stages),
            "edge_count": len(edges),
            "gate_count": len(gates),
            **counts,
        },
        "stages": stage_status,
        "edges": edges,
        "gates": gates,
        "pickups": ranked_pickups(gates, limit=3),
    }
