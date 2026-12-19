"""L2 Domain Inner QA (same 40/60 rubric) and Telemetry Feedback Loop (explicit awaiting_telemetry)."""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from cstack.flywheel.eval_40_60 import evaluate_stage_edge_score


def evaluate_inner_qa(
    *,
    artifact_stages: Mapping[str, Optional[int]],
    artifact_edges: Mapping[str, Optional[int]],
    ship_threshold: int = 80,
) -> dict[str, Any]:
    """Score a deliverable/artifact before shipping using the identical Stage 40% + Edge 60% rubric."""
    score = evaluate_stage_edge_score(stages=artifact_stages, edges=artifact_edges)
    composite = score["composite_score"]
    if composite is None:
        decision = "hold_unmeasured"
    elif composite >= ship_threshold:
        decision = "ship"
    else:
        decision = "revise"
    return {
        "schema_version": "cstack.inner-qa/v1",
        "decision": decision,
        "ship_threshold": ship_threshold,
        **score,
    }


def evaluate_feedback_loop(
    *,
    expected_signals: Sequence[str],
    telemetry: Mapping[str, Any],
) -> dict[str, Any]:
    """Ingest external outcome telemetry without guessing missing signals (awaiting_telemetry)."""
    observed: dict[str, Any] = {}
    awaiting: list[str] = []
    for key in expected_signals:
        val = telemetry.get(key)
        if val is None:
            awaiting.append(key)
        else:
            observed[key] = val
    status = "ready" if not awaiting else ("partial" if observed else "awaiting_telemetry")
    return {
        "schema_version": "cstack.feedback-loop/v1",
        "status": status,
        "observed": observed,
        "awaiting_telemetry": awaiting,
        "bridge_to_steering": bool(observed),
    }
