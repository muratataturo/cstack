"""Fail-closed SEV1-SEV4 incident autonomy classifier. Auto-deploy is permanently forbidden."""

from __future__ import annotations

from typing import Any, Sequence

RESTRICTED_PATH_PREFIXES: tuple[str, ...] = (
    "auth/",
    "billing/",
    "governance/",
    "migrations/",
    "security/",
)


def classify_incident(
    *,
    severity: str,
    touched_paths: Sequence[str] = (),
    service_down: bool = False,
) -> dict[str, Any]:
    """Classify incident response mode safely.

    Invariants:
    - Unknown severity fails closed to SEV1.
    - Auto-deploy is permanently False.
    - Restricted paths downgrade automated patching to diagnose_only.
    """
    sev = severity.upper().strip()
    if sev not in ("SEV1", "SEV2", "SEV3", "SEV4"):
        sev = "SEV1"
        fail_closed = True
    else:
        fail_closed = False

    if service_down:
        sev = "SEV1"

    restricted = [
        p
        for p in touched_paths
        if any(p.lstrip("./").startswith(prefix) for prefix in RESTRICTED_PATH_PREFIXES)
    ]

    if sev == "SEV1":
        mode = "rollback_approval_bundle"
        approval_stages = 1
        lock_engaged = True
    elif restricted:
        mode = "diagnose_only"
        approval_stages = 2
        lock_engaged = False
    elif sev in ("SEV2", "SEV3"):
        mode = "isolated_draft_pr"
        approval_stages = 2
        lock_engaged = False
    else:
        mode = "log_and_observe"
        approval_stages = 0
        lock_engaged = False

    return {
        "severity": sev,
        "fail_closed": fail_closed,
        "mode": mode,
        "auto_deploy_allowed": False,
        "approval_stages_required": approval_stages,
        "lock_engaged": lock_engaged,
        "restricted_paths": restricted,
    }
