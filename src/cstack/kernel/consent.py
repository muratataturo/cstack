"""Runtime contract & consent gate enforcing anti_patterns, required_consent_tags, and expiring exceptions."""

from __future__ import annotations

import datetime as dt
from typing import Any, Mapping, Optional, Sequence

from cstack.kernel.bus import is_expired
from cstack.kernel.policy import Policy


def check_contract_and_consent(
    policy: Policy,
    *,
    action: str,
    consent_tags: Sequence[str] = (),
    require_consent: bool = False,
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    """Enforce forbidden actions, expiring exceptions, and required consent tags at runtime."""
    ref = now or dt.datetime.now(dt.timezone.utc)
    anti = policy.anti_patterns
    forbidden = set(anti.get("forbidden_actions", []))
    exceptions = list(anti.get("exceptions", []))

    active_exception_actions: set[str] = set()
    for exc_item in exceptions:
        if not isinstance(exc_item, dict):
            continue
        exp = exc_item.get("expires_at")
        if exp and not is_expired(str(exp), ref):
            act = exc_item.get("action")
            if isinstance(act, str) and act:
                active_exception_actions.add(act)

    if action in forbidden and action not in active_exception_actions:
        return {
            "ok": False,
            "reason": "forbidden_action",
            "action": action,
            "missing_consent_tags": [],
        }

    required_tags = [str(t) for t in anti.get("required_consent_tags", []) if str(t).strip()]
    if require_consent and required_tags:
        provided = {str(t).strip() for t in consent_tags if str(t).strip()}
        missing = sorted(t for t in required_tags if t not in provided)
        if missing:
            return {
                "ok": False,
                "reason": "missing_required_consent_tags",
                "action": action,
                "missing_consent_tags": missing,
            }

    return {
        "ok": True,
        "reason": "contract_ok",
        "action": action,
        "missing_consent_tags": [],
        "exception_used": action in active_exception_actions,
    }


def validate_handoff_contract(
    *,
    from_module: str,
    to_module: str,
    contract_schema: str,
    evidence_ref: Optional[str],
    require_evidence: bool = True,
) -> dict[str, Any]:
    """Validate an inter-module handoff envelope before persisting."""
    if not from_module or not to_module:
        return {"ok": False, "reason": "missing_module_endpoint"}
    if not contract_schema or "/" not in contract_schema:
        return {"ok": False, "reason": "invalid_contract_schema"}
    if require_evidence and not (evidence_ref and evidence_ref.strip()):
        return {"ok": False, "reason": "missing_evidence_ref"}
    return {"ok": True, "reason": "handoff_contract_valid"}
