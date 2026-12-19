"""AI agent & human workforce seat governance (supervisor, DPA, training opt-out, 24h offboarding SLA)."""

from __future__ import annotations

import datetime as dt
from typing import Any, Mapping, Optional


def validate_agent_seat(seat: Mapping[str, Any]) -> dict[str, Any]:
    """Ensure every active AI agent seat is governed like an employee."""
    violations: list[str] = []
    seat_id = str(seat.get("seat_id", "")).strip()
    if not seat_id:
        violations.append("missing_seat_id")
    if not str(seat.get("human_supervisor_id", "")).strip():
        violations.append("missing_human_supervisor")
    if seat.get("dpa_verified") is not True:
        violations.append("dpa_not_verified")
    if seat.get("training_opt_out") is not True:
        violations.append("training_opt_out_missing")
    allowed = set(seat.get("allowed_scopes", []))
    forbidden = set(seat.get("forbidden_scopes", []))
    overlap = sorted(allowed & forbidden)
    if overlap:
        violations.append(f"scope_overlap:{','.join(overlap)}")
    return {
        "seat_id": seat_id,
        "ok": not violations,
        "violations": violations,
    }


def check_offboarding_sla(
    *,
    deactivated_at: dt.datetime,
    revoked_at: Optional[dt.datetime],
    sla_hours: int = 24,
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    """Enforce 24-hour credential/access revocation SLA on offboarding."""
    ref = revoked_at or now or dt.datetime.now(dt.timezone.utc)
    elapsed_hours = (ref - deactivated_at).total_seconds() / 3600.0
    breached = elapsed_hours > sla_hours
    return {
        "ok": (revoked_at is not None) and (not breached),
        "revoked": revoked_at is not None,
        "elapsed_hours": round(elapsed_hours, 2),
        "sla_hours": sla_hours,
        "breached": breached,
    }
