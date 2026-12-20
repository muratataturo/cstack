"""Hybrid verification merge engine (a|b) with strict Decimal per-stage cost tracking.

Distilled from dual-model verification workflows:
- merge_rule='a' (strict consensus): requires both primary and verifier checks to pass.
- merge_rule='b' (verifier override): trusts the independent verifier when present; fails
  closed to False if the verifier verdict is missing.
- Always preserves author_model != verifier_model separation (SoD) and forbids float costs.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional


def _to_decimal_or_none(val: Optional[int | str | Decimal], label: str) -> Optional[Decimal]:
    if val is None:
        return None
    if isinstance(val, bool) or isinstance(val, float):
        raise ValueError(f"{label} must be int, str, Decimal, or None (no float)")
    d = Decimal(str(val))
    if d < 0:
        raise ValueError(f"{label} must be non-negative")
    return d


def evaluate_hybrid_verify(
    *,
    author_model: str,
    verifier_model: str,
    primary_passed: bool,
    verifier_passed: Optional[bool],
    primary_cost: Optional[int | str | Decimal] = None,
    verifier_cost: Optional[int | str | Decimal] = None,
    merge_rule: str = "b",
) -> dict[str, Any]:
    """Combine primary and independent-verifier outcomes with Decimal per-stage cost accounting."""
    rule = merge_rule.strip().lower()
    if rule not in ("a", "b"):
        raise ValueError(f"merge_rule must be 'a' or 'b' (got {merge_rule!r})")

    a_model = author_model.strip()
    v_model = verifier_model.strip()
    sod_ok = bool(a_model and v_model and a_model != v_model)

    pc = _to_decimal_or_none(primary_cost, "primary_cost")
    vc = _to_decimal_or_none(verifier_cost, "verifier_cost")
    if pc is not None and vc is not None:
        total_cost: Optional[str] = str((pc + vc).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
    else:
        total_cost = None

    if not sod_ok:
        verdict = False
        reason = "sod_violation_same_model"
    elif verifier_passed is None:
        verdict = False
        reason = "verifier_missing_fail_closed"
    elif rule == "a":
        verdict = bool(primary_passed) and bool(verifier_passed)
        reason = "strict_consensus_pass" if verdict else "strict_consensus_rejected"
    else:
        verdict = bool(verifier_passed)
        reason = "verifier_override_pass" if verdict else "verifier_override_rejected"

    return {
        "schema_version": "cstack.hybrid-verify/v1",
        "merge_rule": rule,
        "author_model": a_model,
        "verifier_model": v_model,
        "sod_ok": sod_ok,
        "primary_passed": bool(primary_passed),
        "verifier_passed": verifier_passed,
        "verdict_passed": verdict,
        "reason": reason,
        "costs": {
            "primary": str(pc.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)) if pc is not None else None,
            "verifier": str(vc.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)) if vc is not None else None,
            "total": total_cost,
        },
    }
