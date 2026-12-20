"""Tests for 4-axis cognitive executive diagnosis engine (v0.20.0)."""

from __future__ import annotations

import unittest

from cstack.flywheel import build_cognitive_diagnosis


class TestCognitiveDiagnosis(unittest.TestCase):
    def test_diagnosis_surfaces_legal_cost_system_and_customer_in_plain_japanese(self) -> None:
        snap = {
            "flywheel": {
                "gates": [
                    {"metric": "gross_margin", "label": "粗利率", "status": "pass", "actual": "0.805", "target": "0.80"},
                    {"metric": "stripe_live_enabled", "label": "本番課金開通", "status": "fail", "actual": "0", "target": "1"},
                    {"metric": "runway_months", "label": "ランウェイ月数", "status": "unmeasured", "actual": None, "target": "6"},
                ]
            },
            "goal_loop": {
                "flywheel_l1": {"bottleneck_edge": {"edge": "sell->usage", "score": 42}},
                "gap_audit": {"open_items": [{"id": "GAP-P0", "domain": "billing_legal", "status": "open", "summary": "弁護士P0・本番課金"}]},
                "eval_hygiene": {"warning": "stale", "behind_origin_main": 3},
            },
            "factories": {
                "handoffs": [{"status": "blocked", "reason": "missing_required_consent_tags"}],
                "dlq_cards": [{"error_class": "TimeoutError"}],
            },
            "l2l": {
                "health": {"outbox_dead_rate": 0.25},
                "transition": {"action": "demote", "from_level": "L2_SOFT_GATE", "to_level": "L1_ADVISORY", "reason": "outbox_dead_rate"},
                "improvements": {"improvement_cards": [{"category": "consent_block"}], "experiments": [{"status": "pr_proposed", "pattern": "billing_gap", "count": 2}]},
            },
            "backbone": {
                "policy_harness": {"ok": True, "blocked": 0},
                "promotions": {"unpromoted_count": 1},
                "steering": {"pending_count": 1, "stall_rate": 0.026},
            },
            "corporate_ops": {"fixed_cost_hygiene": {"status": "GREEN", "monthly_run_rate": "12880"}},
            "resilience": {"statutory_calendar": {"overdue": 0, "due_30d": 1}, "gtm_pipeline": {"total": None}, "bcp_risks": {"high": 2}},
            "trust_pack": {"ready_for_external_share": True},
            "approvals": [{"status": "pending"}],
        }
        diag = build_cognitive_diagnosis(snap)
        self.assertEqual(diag["blocked_axis_count"], 3)
        by_axis = {a["axis"]: a for a in diag["axes"]}
        self.assertEqual(by_axis["legal"]["status"], "blocked")
        self.assertIn("同意", by_axis["legal"]["headline"])
        self.assertEqual(by_axis["cost"]["status"], "attention")
        self.assertIn("未計測", by_axis["cost"]["headline"])
        self.assertEqual(by_axis["system"]["status"], "blocked")
        self.assertIn("DLQ", by_axis["system"]["headline"])
        self.assertEqual(by_axis["customer"]["status"], "blocked")
        self.assertIn("sell->usage", by_axis["customer"]["headline"])
        self.assertIn("法務", diag["executive_summary"])
        self.assertIn("approvals", diag["tabs"])
        self.assertIn("factories", diag["tabs"])
        self.assertIn("learning", diag["tabs"])
        self.assertIn("workbench", diag["tabs"])
        self.assertIn("ledger", diag["tabs"])
        self.assertIn("下げる", diag["tabs"]["learning"]["transition_text"])

    def test_workbench_and_ledger_narratives_cover_governance_runtime(self) -> None:
        snap = {
            "workbench": {"stopped": True, "backends": [{"available": True}], "sessions": [{"session_id": "s1"}]},
            "backbone": {"policy_harness": {"ok": False, "blocked": 1, "rule_count": 9}, "promotions": {"unpromoted_count": 2}},
            "ledger": {"ok": True},
            "governance_runtime": {
                "mp_rule_count": 9,
                "legal_avoidance_gate": {"ok": False, "detail": "drift"},
                "artifacts_3state": {"drift_count": 2},
                "retention_policy": {"auto_expiry_enabled": True, "retention_days": 90},
            },
        }
        diag = build_cognitive_diagnosis(snap)
        self.assertIn("STOP", diag["tabs"]["workbench"]["summary"])
        ld_sum = diag["tabs"]["ledger"]["summary"]
        self.assertIn("MP-09", ld_sum)
        self.assertIn("2 件", ld_sum)
        self.assertIn("90日", ld_sum)

    def test_diagnosis_reports_healthy_when_no_issues(self) -> None:
        diag = build_cognitive_diagnosis({"flywheel": {"gates": []}, "approvals": []})
        self.assertEqual(diag["blocked_axis_count"], 0)
        self.assertTrue(all(a["status"] == "healthy" for a in diag["axes"]))


if __name__ == "__main__":
    unittest.main()
