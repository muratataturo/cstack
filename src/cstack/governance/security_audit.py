"""Purpose-scoped, expiring, immutable-digest security audit receipts."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from typing import Any, Mapping, Optional, Sequence

VALID_PURPOSES = frozenset(
    {
        "artifact_publication",
        "source_build",
        "candidate_validation_build",
        "runtime_release",
    }
)

REQUIRED_REVIEW_AREAS: tuple[str, ...] = (
    "runtime_auth_tenant",
    "production_state_contract",
    "browser_media",
    "cloud_iam_config",
    "async_provider_sso",
    "artifact_source_provenance",
    "parallel_feature_diff",
)

DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def issue_security_receipt(
    *,
    purpose: str,
    artifact_digest: str,
    reviewer: str,
    author: str,
    reviewed_areas: Sequence[str],
    ttl_hours: int = 24,
    issued_at: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    """Issue a purpose-scoped security audit receipt (<=24h TTL, immutable digest, author != reviewer)."""
    if purpose not in VALID_PURPOSES:
        raise ValueError(f"unsupported security receipt purpose: {purpose!r}")
    if not DIGEST_RE.match(artifact_digest):
        raise ValueError("artifact_digest must be an immutable sha256:<64-hex> digest")
    if not reviewer or not author or reviewer == author:
        raise ValueError("independent reviewer required (author != reviewer)")
    if ttl_hours <= 0 or ttl_hours > 24:
        raise ValueError("security receipt TTL must be within (0, 24] hours")
    areas = sorted(set(reviewed_areas))
    missing = sorted(set(REQUIRED_REVIEW_AREAS) - set(areas))
    if missing:
        raise ValueError(f"missing required review areas: {missing}")

    now = issued_at or dt.datetime.now(dt.timezone.utc)
    exp = now + dt.timedelta(hours=ttl_hours)
    rid = "sec-" + hashlib.sha256(f"{purpose}:{artifact_digest}:{reviewer}:{now.isoformat()}".encode()).hexdigest()[:12]
    return {
        "schema_version": "cstack.security-receipt/v1",
        "receipt_id": rid,
        "purpose": purpose,
        "artifact_digest": artifact_digest,
        "author": author,
        "reviewer": reviewer,
        "reviewed_areas": areas,
        "issued_at": now.isoformat().replace("+00:00", "Z"),
        "expires_at": exp.isoformat().replace("+00:00", "Z"),
    }


def verify_security_receipt(
    receipt: Mapping[str, Any],
    *,
    expected_purpose: str,
    expected_digest: str,
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    """Fail-closed verification preventing cross-purpose reuse, expiry, or digest drift."""
    ref = now or dt.datetime.now(dt.timezone.utc)
    if receipt.get("purpose") != expected_purpose:
        return {"ok": False, "reason": "purpose_mismatch"}
    if not DIGEST_RE.match(expected_digest) or receipt.get("artifact_digest") != expected_digest:
        return {"ok": False, "reason": "digest_mismatch"}
    if not receipt.get("reviewer") or receipt.get("reviewer") == receipt.get("author"):
        return {"ok": False, "reason": "reviewer_not_independent"}
    missing = sorted(set(REQUIRED_REVIEW_AREAS) - set(receipt.get("reviewed_areas", [])))
    if missing:
        return {"ok": False, "reason": "missing_review_areas", "missing": missing}
    exp_raw = str(receipt.get("expires_at", ""))
    if not exp_raw:
        return {"ok": False, "reason": "missing_expiry"}
    exp_dt = dt.datetime.fromisoformat(exp_raw[:-1] + "+00:00" if exp_raw.endswith("Z") else exp_raw)
    if exp_dt <= ref:
        return {"ok": False, "reason": "receipt_expired"}
    return {"ok": True, "reason": "receipt_valid", "receipt_id": receipt.get("receipt_id")}
