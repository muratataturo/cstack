"""Environment-aware data retention, versioned erasure queue (CAS), and PII log redaction.

Generic compliance primitive:
- Separates dev/staging retention caps (default 90 days) from production measurement mode
  (no date-based auto-expiry unless explicitly governed).
- Enforces allowlisted dev scopes before destructive purge operations.
- Masks emails, JP phone numbers, and secret tokens before emitting logs/alerts.
- Uses optimistic CAS version checks when queueing or clearing erasure requests.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional, Sequence

from cstack.kernel.contracts import RAW_PII_PATTERNS

DEV_ENVS = frozenset({"dev", "development", "local", "test", "staging"})
PRD_ENVS = frozenset({"prd", "prod", "production"})
DEFAULT_DEV_RETENTION_DAYS = 90
EXPIRING_SOON_DAYS = 14
SECONDS_PER_DAY = 86400

_REDACTED_LABELS: dict[str, str] = {
    "email": "[REDACTED_EMAIL]",
    "jp_phone": "[REDACTED_PHONE]",
    "secret_token": "[REDACTED_TOKEN]",
}


def environment_policy(environment: Optional[str]) -> dict[str, Any]:
    """Return retention policy for an environment (unknown fails closed to strict dev mode)."""
    env = (environment or "").strip().lower()
    if env in PRD_ENVS:
        return {
            "environment": env,
            "mode": "prd_measurement",
            "retention_days": None,
            "auto_expiry_enabled": False,
            "fail_closed": False,
        }
    if env in DEV_ENVS:
        return {
            "environment": env,
            "mode": "dev_retention",
            "retention_days": DEFAULT_DEV_RETENTION_DAYS,
            "auto_expiry_enabled": True,
            "fail_closed": False,
        }
    return {
        "environment": env or "unknown",
        "mode": "dev_retention",
        "retention_days": DEFAULT_DEV_RETENTION_DAYS,
        "auto_expiry_enabled": True,
        "fail_closed": True,
    }


def assert_dev_scope(target: str, allowlist: Sequence[str], *, label: str = "bucket") -> str:
    """Fail closed unless target is explicitly listed in the dev allowlist."""
    cleaned = target.strip()
    allowed = {a.strip() for a in allowlist if a.strip()}
    if not cleaned or cleaned not in allowed:
        raise PermissionError(f"{label} {cleaned!r} is not in the allowed dev scope")
    return cleaned


def redact_log_pii(text: str) -> str:
    """Mask raw emails, phone numbers, and secret tokens in operational logs and alerts."""
    out = text
    for name, pattern in RAW_PII_PATTERNS:
        replacement = _REDACTED_LABELS.get(name, "[REDACTED]")
        out = re.sub(pattern.pattern, replacement, out)
    return out


def evaluate_retention(
    record: Mapping[str, Any],
    *,
    environment: Optional[str],
    now_epoch: int,
    exempt_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Classify a stored record without coercing missing timestamps to 0."""
    policy = environment_policy(environment)
    rec_id = str(record.get("id", ""))
    if rec_id and rec_id in set(exempt_ids):
        return {"id": rec_id, "status": "exempt", "days_remaining": None, "policy_mode": policy["mode"]}
    if record.get("erasure_pending"):
        return {"id": rec_id, "status": "erasure_pending", "days_remaining": 0, "policy_mode": policy["mode"]}
    if not policy["auto_expiry_enabled"]:
        return {"id": rec_id, "status": "no_expiry", "days_remaining": None, "policy_mode": policy["mode"]}

    created_at = record.get("created_at_epoch")
    if created_at is None:
        return {"id": rec_id, "status": "unmeasured", "days_remaining": None, "policy_mode": policy["mode"]}

    age_days = (int(now_epoch) - int(created_at)) // SECONDS_PER_DAY
    remaining = int(policy["retention_days"]) - age_days
    if remaining <= 0:
        status = "expired"
    elif remaining <= EXPIRING_SOON_DAYS:
        status = "expiring_soon"
    else:
        status = "active"
    return {
        "id": rec_id,
        "status": status,
        "age_days": age_days,
        "days_remaining": max(0, remaining),
        "policy_mode": policy["mode"],
    }


def should_queue_parent_erasure(members: Sequence[Mapping[str, Any]], parent_id: str) -> bool:
    """Return True when every member belonging to parent_id is disabled."""
    scoped = [m for m in members if str(m.get("parent_id", "")) == parent_id]
    if not scoped:
        return False
    return all(bool(m.get("disabled")) for m in scoped)


def mark_erasure_pending(
    record: Mapping[str, Any],
    *,
    expected_version: int,
    reason: str,
    now_epoch: int,
    purge_versions: bool = True,
) -> dict[str, Any]:
    """Queue a record for erasure using optimistic CAS version verification."""
    current = int(record.get("version", 0))
    if current != expected_version:
        raise ValueError(f"CAS version conflict: expected {expected_version}, got {current}")
    updated = dict(record)
    updated["version"] = current + 1
    updated["erasure_pending"] = True
    updated["erasure_reason"] = reason
    updated["erasure_queued_at_epoch"] = int(now_epoch)
    updated["purge_versions"] = bool(purge_versions)
    return updated


def clear_erasure_pending(
    record: Mapping[str, Any],
    *,
    expected_version: int,
    now_epoch: int,
) -> dict[str, Any]:
    """Clear pending erasure flag after verified versioned purge (CAS checked)."""
    current = int(record.get("version", 0))
    if current != expected_version:
        raise ValueError(f"CAS version conflict: expected {expected_version}, got {current}")
    updated = dict(record)
    updated["version"] = current + 1
    updated["erasure_pending"] = False
    updated["erasure_completed_at_epoch"] = int(now_epoch)
    return updated


def build_data_status_summary(
    records: Sequence[Mapping[str, Any]],
    *,
    environment: Optional[str],
    now_epoch: int,
    exempt_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Summarize data lifecycle status suitable for /admin/data-status views."""
    policy = environment_policy(environment)
    counts = {
        "active": 0,
        "expiring_soon": 0,
        "expired": 0,
        "erasure_pending": 0,
        "exempt": 0,
        "no_expiry": 0,
        "unmeasured": 0,
    }
    evaluated: list[dict[str, Any]] = []
    for rec in records:
        ev = evaluate_retention(rec, environment=environment, now_epoch=now_epoch, exempt_ids=exempt_ids)
        counts[ev["status"]] += 1
        evaluated.append(ev)
    return {
        "schema_version": "cstack.data-status/v1",
        "policy": policy,
        "total": len(records),
        "counts": counts,
        "items": evaluated,
    }
