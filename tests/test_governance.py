"""Unit tests for cstack.governance (security audit receipts, incident autonomy, workforce SLA) (v0.9.0)."""

from __future__ import annotations

import datetime as dt
import unittest

from cstack.governance import (
    REQUIRED_REVIEW_AREAS,
    check_offboarding_sla,
    classify_incident,
    issue_security_receipt,
    validate_agent_seat,
    verify_security_receipt,
)


class TestGovernanceModules(unittest.TestCase):
    def test_security_audit_receipts_strict_fail_closed(self) -> None:
        digest = "sha256:" + "b" * 64
        now = dt.datetime.now(dt.timezone.utc)
        with self.assertRaises(ValueError):
            issue_security_receipt(
                purpose="runtime_release",
                artifact_digest="app:latest",
                reviewer="r1",
                author="a1",
                reviewed_areas=REQUIRED_REVIEW_AREAS,
            )
        with self.assertRaises(ValueError):
            issue_security_receipt(
                purpose="runtime_release",
                artifact_digest=digest,
                reviewer="same",
                author="same",
                reviewed_areas=REQUIRED_REVIEW_AREAS,
            )
        rec = issue_security_receipt(
            purpose="runtime_release",
            artifact_digest=digest,
            reviewer="r1",
            author="a1",
            reviewed_areas=REQUIRED_REVIEW_AREAS,
            ttl_hours=24,
            issued_at=now,
        )
        self.assertTrue(verify_security_receipt(rec, expected_purpose="runtime_release", expected_digest=digest, now=now)["ok"])
        self.assertFalse(verify_security_receipt(rec, expected_purpose="source_build", expected_digest=digest, now=now)["ok"])
        self.assertFalse(
            verify_security_receipt(rec, expected_purpose="runtime_release", expected_digest=digest, now=now + dt.timedelta(hours=25))["ok"]
        )

    def test_incident_autonomy_boundaries(self) -> None:
        sev1 = classify_incident(severity="SEV1")
        self.assertTrue(sev1["lock_engaged"])
        self.assertEqual(sev1["mode"], "rollback_approval_bundle")
        self.assertFalse(sev1["auto_deploy_allowed"])

        unknown = classify_incident(severity="WEIRD")
        self.assertEqual(unknown["severity"], "SEV1")
        self.assertTrue(unknown["fail_closed"])

        restr = classify_incident(severity="SEV3", touched_paths=["billing/invoice.py"])
        self.assertEqual(restr["mode"], "diagnose_only")
        self.assertFalse(restr["auto_deploy_allowed"])

    def test_agent_workforce_seat_and_24h_sla(self) -> None:
        ok_seat = validate_agent_seat(
            {
                "seat_id": "agent-codex-1",
                "human_supervisor_id": "owner-1",
                "dpa_verified": True,
                "training_opt_out": True,
                "allowed_scopes": ["repo:read"],
                "forbidden_scopes": ["prod:deploy"],
            }
        )
        self.assertTrue(ok_seat["ok"])
        bad_seat = validate_agent_seat(
            {
                "seat_id": "agent-bad",
                "human_supervisor_id": "",
                "dpa_verified": False,
                "training_opt_out": False,
                "allowed_scopes": ["prod:deploy"],
                "forbidden_scopes": ["prod:deploy"],
            }
        )
        self.assertFalse(bad_seat["ok"])
        self.assertGreaterEqual(len(bad_seat["violations"]), 4)

        now = dt.datetime.now(dt.timezone.utc)
        self.assertTrue(check_offboarding_sla(deactivated_at=now - dt.timedelta(hours=12), revoked_at=now)["ok"])
        self.assertTrue(check_offboarding_sla(deactivated_at=now - dt.timedelta(hours=30), revoked_at=None, now=now)["breached"])


if __name__ == "__main__":
    unittest.main()
