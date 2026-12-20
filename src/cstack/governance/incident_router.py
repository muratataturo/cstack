"""Closed-loop incident model telemetry, fallback routing, and lesson feedback.

Pure-stdlib, vendor-agnostic primitive distilled from empirical SEV1-SEV4 repair routing:
- Always defers to classify_incident() so restricted paths remain diagnose_only and
  auto_deploy_allowed stays permanently False.
- Tracks actual repair outcomes in append-only JSONL and shifts routing preference toward
  empirically reliable candidates while preserving fallback retry order.
- Distills repeated failures into structured self-improvement lessons.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Mapping, Optional, Sequence

from cstack.governance.incident import classify_incident
from cstack.kernel.contracts import canonical_json, utc_now_iso


@dataclass(frozen=True)
class ModelCandidate:
    model_id: str
    prior_weight: str = "0.50"
    cost_tier: int = 1  # 1=low, 2=medium, 3=high


def record_model_outcome(
    telemetry_path: pathlib.Path | str,
    *,
    incident_id: str,
    severity: str,
    model_id: str,
    succeeded: bool,
    latency_ms: int,
    error_class: Optional[str] = None,
    touched_paths: Sequence[str] = (),
) -> dict[str, Any]:
    """Append an empirical model repair outcome record to the JSONL telemetry ledger."""
    if not incident_id.strip() or not model_id.strip():
        raise ValueError("incident_id and model_id must be non-empty")
    if latency_ms < 0:
        raise ValueError("latency_ms must be non-negative")
    path = pathlib.Path(telemetry_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    classification = classify_incident(severity=severity, touched_paths=touched_paths)
    record = {
        "schema_version": "cstack.incident-model-outcome/v1",
        "recorded_at": utc_now_iso(),
        "incident_id": incident_id.strip(),
        "severity": classification["severity"],
        "mode": classification["mode"],
        "model_id": model_id.strip(),
        "succeeded": bool(succeeded),
        "latency_ms": int(latency_ms),
        "error_class": error_class.strip() if error_class else None,
        "auto_deploy_allowed": False,
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(canonical_json(record) + "\n")
    return record


def load_telemetry_records(telemetry_path: pathlib.Path | str) -> list[dict[str, Any]]:
    path = pathlib.Path(telemetry_path)
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line:
            out.append(json.loads(line))
    return out


def summarize_model_telemetry(telemetry_path: pathlib.Path | str) -> dict[str, Any]:
    """Aggregate empirical success rate and latency per model (null when zero attempts)."""
    records = load_telemetry_records(telemetry_path)
    buckets: dict[str, dict[str, Any]] = {}
    for rec in records:
        mid = str(rec["model_id"])
        b = buckets.setdefault(
            mid,
            {"attempts": 0, "successes": 0, "failures": 0, "total_latency_ms": 0, "errors": {}},
        )
        b["attempts"] += 1
        b["total_latency_ms"] += int(rec.get("latency_ms", 0))
        if rec.get("succeeded"):
            b["successes"] += 1
        else:
            b["failures"] += 1
            err = str(rec.get("error_class") or "unknown")
            b["errors"][err] = b["errors"].get(err, 0) + 1

    models: dict[str, dict[str, Any]] = {}
    for mid, b in sorted(buckets.items()):
        attempts = b["attempts"]
        rate = (
            str((Decimal(b["successes"]) / Decimal(attempts)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))
            if attempts > 0
            else None
        )
        avg_lat = int((Decimal(b["total_latency_ms"]) / Decimal(attempts)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        models[mid] = {
            "attempts": attempts,
            "successes": b["successes"],
            "failures": b["failures"],
            "success_rate": rate,
            "avg_latency_ms": avg_lat,
            "errors": dict(sorted(b["errors"].items())),
        }

    return {
        "schema_version": "cstack.incident-telemetry-summary/v1",
        "total_records": len(records),
        "models": models,
    }


def select_repair_model(
    *,
    severity: str,
    candidates: Sequence[ModelCandidate],
    telemetry_path: Optional[pathlib.Path | str] = None,
    attempted_models: Sequence[str] = (),
    touched_paths: Sequence[str] = (),
    empirical_weight: str = "0.70",
) -> dict[str, Any]:
    """Select primary and fallback repair models calibrated by empirical success rates."""
    classification = classify_incident(severity=severity, touched_paths=touched_paths)
    if classification["mode"] in ("diagnose_only", "rollback_approval_bundle", "log_and_observe"):
        return {
            "ok": True,
            "classification": classification,
            "selected_model": None,
            "fallback_chain": [],
            "auto_deploy_allowed": False,
            "reason": f"mode={classification['mode']}",
        }

    ew = Decimal(empirical_weight)
    pw = Decimal("1.00") - ew
    if ew < 0 or ew > 1:
        raise ValueError("empirical_weight must be between 0 and 1")

    summary = summarize_model_telemetry(telemetry_path) if telemetry_path else {"models": {}}
    model_stats: Mapping[str, Mapping[str, Any]] = summary["models"]
    excluded = set(attempted_models)

    scored: list[tuple[Decimal, int, str]] = []
    for c in candidates:
        if c.model_id in excluded:
            continue
        prior = Decimal(c.prior_weight)
        stats = model_stats.get(c.model_id)
        if stats and stats.get("success_rate") is not None:
            empirical = Decimal(str(stats["success_rate"]))
            score = (empirical * ew) + (prior * pw)
        else:
            score = prior
        scored.append((score.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP), -c.cost_tier, c.model_id))

    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    if not scored:
        return {
            "ok": False,
            "classification": classification,
            "selected_model": None,
            "fallback_chain": [],
            "auto_deploy_allowed": False,
            "reason": "all_candidates_exhausted",
        }

    ranked = [{"model_id": mid, "score": str(sc)} for sc, _ct, mid in scored]
    return {
        "ok": True,
        "classification": classification,
        "selected_model": ranked[0]["model_id"],
        "fallback_chain": [r["model_id"] for r in ranked[1:]],
        "ranked_candidates": ranked,
        "auto_deploy_allowed": False,
        "reason": "empirical_calibrated",
    }


def build_self_improvement_lessons(
    telemetry_path: pathlib.Path | str,
    *,
    min_failures: int = 2,
) -> list[dict[str, Any]]:
    """Distill recurring failure patterns into actionable routing/learning lessons."""
    records = load_telemetry_records(telemetry_path)
    counts: dict[tuple[str, str, str], int] = {}
    for rec in records:
        if rec.get("succeeded"):
            continue
        key = (str(rec.get("severity", "SEV1")), str(rec.get("model_id", "unknown")), str(rec.get("error_class") or "unknown"))
        counts[key] = counts.get(key, 0) + 1

    lessons: list[dict[str, Any]] = []
    for (sev, mid, err), cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if cnt < min_failures:
            continue
        lessons.append(
            {
                "severity": sev,
                "model_id": mid,
                "error_class": err,
                "failure_count": cnt,
                "recommendation": f"demote_or_fallback:{mid}:on:{sev}:{err}",
            }
        )
    return lessons
