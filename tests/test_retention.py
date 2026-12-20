"""Tests for environment-aware data retention, CAS erasure queue, and log PII redaction (v0.24.0)."""

from __future__ import annotations

import unittest

from cstack.governance import (
    assert_dev_scope,
    build_data_status_summary,
    clear_erasure_pending,
    environment_policy,
    evaluate_retention,
    mark_erasure_pending,
    redact_log_pii,
    should_queue_parent_erasure,
)


class TestRetention(unittest.TestCase):
    def test_env_policy_and_scope_guard(self) -> None:
        dev = environment_policy("dev")
        self.assertTrue(dev["auto_expiry_enabled"])
        self.assertEqual(dev["retention_days"], 90)

        prd = environment_policy("prd")
        self.assertFalse(prd["auto_expiry_enabled"])
        self.assertIsNone(prd["retention_days"])

        unknown = environment_policy("mystery")
        self.assertTrue(unknown["fail_closed"])
        self.assertTrue(unknown["auto_expiry_enabled"])

        self.assertEqual(assert_dev_scope("dev-bucket-a", ["dev-bucket-a"]), "dev-bucket-a")
        with self.assertRaises(PermissionError):
            assert_dev_scope("prd-bucket-x", ["dev-bucket-a"])

    def test_retention_states_and_data_status_summary(self) -> None:
        day = 86400
        now = 200 * day
        records = [
            {"id": "fresh", "created_at_epoch": now - 10 * day},
            {"id": "soon", "created_at_epoch": now - 82 * day},
            {"id": "old", "created_at_epoch": now - 95 * day},
            {"id": "demo", "created_at_epoch": now - 120 * day},
            {"id": "missing_ts"},
            {"id": "pending", "created_at_epoch": now - 5 * day, "erasure_pending": True},
        ]
        summary = build_data_status_summary(records, environment="dev", now_epoch=now, exempt_ids=["demo"])
        self.assertEqual(
            summary["counts"],
            {
                "active": 1,
                "expiring_soon": 1,
                "expired": 1,
                "erasure_pending": 1,
                "exempt": 1,
                "no_expiry": 0,
                "unmeasured": 1,
            },
        )

        prd_ev = evaluate_retention({"id": "old", "created_at_epoch": now - 400 * day}, environment="prd", now_epoch=now)
        self.assertEqual(prd_ev["status"], "no_expiry")

    def test_cas_erasure_queue_parent_rule_and_pii_redaction(self) -> None:
        rec = {"id": "t-1", "version": 1, "erasure_pending": False}
        with self.assertRaises(ValueError):
            mark_erasure_pending(rec, expected_version=9, reason="suspend", now_epoch=100)

        queued = mark_erasure_pending(rec, expected_version=1, reason="suspend", now_epoch=100, purge_versions=True)
        self.assertEqual(queued["version"], 2)
        self.assertTrue(queued["erasure_pending"])
        self.assertTrue(queued["purge_versions"])

        cleared = clear_erasure_pending(queued, expected_version=2, now_epoch=200)
        self.assertEqual(cleared["version"], 3)
        self.assertFalse(cleared["erasure_pending"])

        members = [
            {"parent_id": "team-a", "disabled": True},
            {"parent_id": "team-a", "disabled": True},
            {"parent_id": "team-b", "disabled": False},
        ]
        self.assertTrue(should_queue_parent_erasure(members, "team-a"))
        self.assertFalse(should_queue_parent_erasure(members, "team-b"))
        self.assertFalse(should_queue_parent_erasure(members, "team-missing"))

        email_sample = "user" + "@" + "example.org"
        tok_sample = "ghp_" + "0" * 24
        redacted = redact_log_pii(f"failed for {email_sample} tok={tok_sample}")
        self.assertNotIn(email_sample, redacted)
        self.assertNotIn(tok_sample, redacted)
        self.assertIn("[REDACTED_EMAIL]", redacted)
        self.assertIn("[REDACTED_TOKEN]", redacted)


if __name__ == "__main__":
    unittest.main()
