"""Strict stdlib contracts, role-bound event ingress, and AuditEnvelope."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

EVENT_SCHEMA_VERSION = "cstack.event/v1"
AUDIT_SCHEMA_VERSION = "cstack.audit-envelope/v1"

AUTHORITY_TIERS = {0, 1, 2}

# Least-privilege producer binding: each event kind belongs to exactly one role.
DEFAULT_EVENT_GROUPS: dict[str, str] = {
    "lead.captured": "demand",
    "lead.qualified": "demand",
    "deal.stage_changed": "demand",
    "deal.closed": "demand",
    "customer.feedback": "demand",
    "delivery.ticket_opened": "delivery",
    "delivery.spec_ready": "delivery",
    "delivery.build_completed": "delivery",
    "delivery.benchmark_recorded": "ci",
    "delivery.released": "release",
    "delivery.rolled_back": "monitor",
    "incident.detected": "monitor",
    "sensor.signal": "sensors",
    "l2l.target_set": "human",
    "l2l.plan_submitted": "sensors",
    "learning.outcome_recorded": "sensors",
    "learning.pr_merged": "github",
    "approval.requested": "human",
    "approval.decided": "human",
    "lock.toggled": "human",
    "payment.settled": "billing",
    "clock.tick": "clock",
    "policy.checked": "ci",
}

RAW_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("jp_phone", re.compile(r"(?<!\d)0\d{1,4}-\d{1,4}-\d{3,4}(?!\d)")),
    ("secret_token", re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,})")),
)


class ContractError(ValueError):
    """Raised when an event or envelope violates strict schema rules."""


class PermissionDeniedError(PermissionError):
    """Raised when a producer role attempts to emit an event it does not own."""


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def canonical_json(obj: Any) -> str:
    """Serialize canonically with strict rejection of NaN/Infinity."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _check_finite(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ContractError(f"{path}: non-finite float forbidden")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ContractError(f"{path}: dict keys must be strings")
            _check_finite(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_finite(item, f"{path}[{idx}]")
    elif isinstance(obj, (str, int, bool)) or obj is None:
        return
    else:
        raise ContractError(f"{path}: unsupported JSON type {type(obj).__name__}")


def check_no_raw_pii(obj: Any, path: str = "$") -> None:
    """Reject raw emails, phone numbers, or secret tokens inside audit payloads."""
    if isinstance(obj, str):
        for name, pattern in RAW_PII_PATTERNS:
            if pattern.search(obj):
                raise ContractError(f"{path}: raw {name} forbidden in audit payload")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            check_no_raw_pii(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            check_no_raw_pii(item, f"{path}[{idx}]")


@dataclass(frozen=True)
class EventEnvelope:
    kind: str
    role: str
    entity_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    idempotency_key: Optional[str] = None
    schema_version: str = EVENT_SCHEMA_VERSION
    occurred_at: str = field(default_factory=utc_now_iso)

    def fingerprint(self) -> str:
        raw = self.idempotency_key or canonical_json(
            {
                "schema_version": self.schema_version,
                "kind": self.kind,
                "role": self.role,
                "entity_id": self.entity_id,
                "payload": self.payload,
            }
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "kind": self.kind,
            "role": self.role,
            "entity_id": self.entity_id,
            "payload": self.payload,
            "idempotency_key": self.idempotency_key,
            "occurred_at": self.occurred_at,
        }


def validate_event(
    data: Mapping[str, Any],
    *,
    role: str,
    event_groups: Mapping[str, str] = DEFAULT_EVENT_GROUPS,
) -> EventEnvelope:
    """Validate strict event envelope and enforce role-bound ownership."""
    allowed_keys = {
        "schema_version",
        "kind",
        "role",
        "entity_id",
        "payload",
        "idempotency_key",
        "occurred_at",
    }
    extra = set(data.keys()) - allowed_keys
    if extra:
        raise ContractError(f"unknown event field(s): {sorted(extra)}")

    kind = data.get("kind")
    if not isinstance(kind, str) or not kind.strip():
        raise ContractError("event.kind must be a non-empty string")
    owner = event_groups.get(kind)
    if owner is None:
        raise ContractError(f"unknown event kind: {kind!r}")
    if role != owner:
        raise PermissionDeniedError(
            f"producer mismatch: role {role!r} cannot emit {kind!r} (owner: {owner!r})"
        )
    declared_role = data.get("role", role)
    if declared_role != role:
        raise PermissionDeniedError(
            f"declared role {declared_role!r} does not match authenticated role {role!r}"
        )

    entity_id = data.get("entity_id")
    if not isinstance(entity_id, str) or not entity_id.strip():
        raise ContractError("event.entity_id must be a non-empty string")

    payload = data.get("payload", {})
    if not isinstance(payload, dict):
        raise ContractError("event.payload must be a JSON object")
    _check_finite(payload)

    schema_version = data.get("schema_version", EVENT_SCHEMA_VERSION)
    if schema_version != EVENT_SCHEMA_VERSION:
        raise ContractError(f"unsupported schema_version: {schema_version!r}")

    idem = data.get("idempotency_key")
    if idem is not None and (not isinstance(idem, str) or not idem.strip()):
        raise ContractError("event.idempotency_key must be a non-empty string or null")

    occurred_at = data.get("occurred_at") or utc_now_iso()
    if not isinstance(occurred_at, str) or not occurred_at.strip():
        raise ContractError("event.occurred_at must be an ISO timestamp string")

    return EventEnvelope(
        kind=kind,
        role=role,
        entity_id=entity_id,
        payload=dict(payload),
        idempotency_key=idem,
        schema_version=schema_version,
        occurred_at=occurred_at,
    )


@dataclass(frozen=True)
class AuditEnvelope:
    source: str
    event_type: str
    actor: str
    summary: str
    evidence_refs: list[str]
    requester: Optional[str] = None
    approver: Optional[str] = None
    outcome: str = "recorded"
    policy_scopes: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    schema_version: str = AUDIT_SCHEMA_VERSION
    recorded_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "source": self.source,
            "event_type": self.event_type,
            "actor": self.actor,
            "summary": self.summary,
            "evidence_refs": list(self.evidence_refs),
            "requester": self.requester,
            "approver": self.approver,
            "outcome": self.outcome,
            "policy_scopes": dict(self.policy_scopes),
            "metadata": dict(self.metadata),
            "recorded_at": self.recorded_at,
        }


def build_audit_envelope(
    *,
    source: str,
    event_type: str,
    actor: str,
    summary: str,
    evidence_refs: Optional[list[str]] = None,
    requester: Optional[str] = None,
    approver: Optional[str] = None,
    outcome: str = "recorded",
    policy_scopes: Optional[dict[str, str]] = None,
    metadata: Optional[dict[str, Any]] = None,
    require_sod: bool = False,
) -> AuditEnvelope:
    """Build a normalized AuditEnvelope enforcing raw-PII ban and optional SoD."""
    if require_sod:
        if not requester or not approver:
            raise ContractError("SoD requires both requester and approver")
        if requester == approver:
            raise ContractError("SoD violation: requester and approver must differ")
    meta = dict(metadata or {})
    _check_finite(meta)
    check_no_raw_pii(summary, "$.summary")
    check_no_raw_pii(meta, "$.metadata")
    return AuditEnvelope(
        source=source,
        event_type=event_type,
        actor=actor,
        summary=summary,
        evidence_refs=list(evidence_refs or []),
        requester=requester,
        approver=approver,
        outcome=outcome,
        policy_scopes=dict(policy_scopes or {}),
        metadata=meta,
    )
