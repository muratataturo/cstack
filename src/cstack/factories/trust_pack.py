"""F5 Governance / Compliance Hubs: multi-domain separation and Trust Pack manifest builder."""

from __future__ import annotations

import hashlib
from typing import Any, Mapping, Sequence

from cstack.kernel.contracts import canonical_json, utc_now_iso


def build_trust_pack(
    *,
    organization: str,
    domains: Mapping[str, Sequence[Mapping[str, Any]]],
    security_receipt_valid: bool,
    ledger_valid: bool,
) -> dict[str, Any]:
    """Generate a separated multi-domain (e.g. software / hardware) Trust Pack manifest."""
    domain_summaries: dict[str, dict[str, Any]] = {}
    all_controls_ok = True
    for domain, controls in sorted(domains.items()):
        total = len(controls)
        passing = sum(1 for c in controls if c.get("status") == "pass")
        if total and passing < total:
            all_controls_ok = False
        domain_summaries[domain] = {
            "total_controls": total,
            "passing_controls": passing,
            "coverage_pct": round((passing / total) * 100) if total else None,
        }
    ready = bool(security_receipt_valid and ledger_valid and all_controls_ok and domain_summaries)
    body = {
        "schema_version": "cstack.trust-pack/v1",
        "organization": organization,
        "security_receipt_valid": security_receipt_valid,
        "ledger_valid": ledger_valid,
        "domains": domain_summaries,
        "ready_for_external_share": ready,
        "generated_at": utc_now_iso(),
    }
    body["manifest_sha256"] = hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()
    return body
