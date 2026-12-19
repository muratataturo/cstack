"""Tests for cstack.flywheel 4-layer architecture (L0-L3, exact 40/60 eval) (v0.11.0)."""

from __future__ import annotations

import pathlib
import unittest

from cstack.flywheel import (
    check_eval_source_hygiene,
    evaluate_feedback_loop,
    evaluate_inner_qa,
    evaluate_stage_edge_score,
    run_executive_goal_loop,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestFlywheelLayers(unittest.TestCase):
    def test_exact_40_60_formula_and_bottleneck(self) -> None:
        res = evaluate_stage_edge_score(
            stages={"s1": 80, "s2": 70, "s3": 73},
            edges={"e1": 80, "e2": 42, "e3": 87},
            gates=[
                {"id": "g1", "status": "closed"},
                {"id": "g2", "status": "ready"},
                {"id": "g3", "status": "blocked"},
            ],
        )
        # Stage avg = 74.333, Edge avg = 69.667 -> 74.333*0.4 + 69.667*0.6 = 71.53 -> 72
        self.assertEqual(res["composite_score"], 72)
        self.assertEqual(res["bottleneck_edge"]["edge"], "e2")
        self.assertEqual(res["bottleneck_edge"]["score"], 42)
        self.assertEqual(res["gates"]["blocked"], 1)

    def test_null_stays_none_and_inner_qa_feedback(self) -> None:
        qa = evaluate_inner_qa(artifact_stages={"a": 90}, artifact_edges={"e": None})
        self.assertEqual(qa["decision"], "hold_unmeasured")
        self.assertIsNone(qa["composite_score"])

        qa_ok = evaluate_inner_qa(artifact_stages={"a": 85}, artifact_edges={"e": 85})
        self.assertEqual(qa_ok["decision"], "ship")

        fb = evaluate_feedback_loop(expected_signals=["ads_ctr", "deal_won"], telemetry={"ads_ctr": None, "deal_won": None})
        self.assertEqual(fb["status"], "awaiting_telemetry")
        self.assertFalse(fb["bridge_to_steering"])

    def test_l0_goal_loop_surfaces_unintegrated_factories(self) -> None:
        l1 = evaluate_stage_edge_score(stages={"s1": 74}, edges={"e1": 70})
        hygiene = check_eval_source_hygiene(REPO_ROOT)
        out = run_executive_goal_loop(
            goal={"horizon_years": 3, "target_revenue": "10000000000"},
            gaps=[
                {"id": "GAP-1", "domain": "security", "status": "closed"},
                {"id": "GAP-2", "domain": "ip", "status": "partial"},
                {"id": "GAP-3", "domain": "billing", "status": "open"},
            ],
            l1_eval=l1,
            backbone_status={"policy_ok": True, "unpromoted_decisions": 1},
            factories={"F1_delivery": "integrated", "F4_sales": "unintegrated", "F6_incident": "unintegrated"},
            eval_hygiene=hygiene,
        )
        self.assertEqual(out["gap_audit"]["readiness_pct"], 50)
        self.assertEqual(out["unintegrated_factories"], ["F4_sales", "F6_incident"])


if __name__ == "__main__":
    unittest.main()
