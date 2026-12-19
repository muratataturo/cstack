"""Tests for cstack.factory (v0.2.0)."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import tempfile
import unittest

from cstack.cli import main as cli_main
from cstack.factory import (
    DeliveryFactory,
    DemandFactory,
    LearningCompiler,
    assess_handoff_health,
    build_dlq_cards,
    check_release_window,
    evaluate_flywheel,
    evaluate_l2l_feedforward,
    propose_l2l_transition,
    route_signals,
    score_icp,
)
from cstack.kernel import Bus, KernelEngine, Policy

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
MINIMAL_PACK = REPO_ROOT / "packs" / "minimal-saas"


class TestFlywheelAndFactories(unittest.TestCase):
    def test_minimal_saas_pack_flywheel_actuals_vs_null(self) -> None:
        policy = Policy.load(MINIMAL_PACK)
        self.assertEqual(policy.company["id"], "minimal-saas")
        spec = json.loads((MINIMAL_PACK / "factories" / "flywheel.json").read_text(encoding="utf-8"))
        report = evaluate_flywheel(
            spec,
            {
                "gross_margin": "0.68",  # fails >= 0.75 (critical)
                "ltv_cac": "3.4",  # pass
                "ci_pass_rate": "0.98",  # pass
                "outbox_dead_rate": "0.00",  # pass
                # lead_qual_rate and merged_experiments intentionally omitted (null/unmeasured)
            },
        )
        self.assertEqual(report["overall"], "attention")
        self.assertEqual(report["summary"]["pass"], 3)
        self.assertEqual(report["summary"]["fail"], 1)
        self.assertEqual(report["summary"]["unmeasured"], 2)
        self.assertEqual(len(report["pickups"]), 3)
        self.assertEqual(report["pickups"][0]["rank"], 1)
        self.assertEqual(report["pickups"][0]["id"], "g_gm")
        self.assertEqual(report["pickups"][0]["tag"], "BLOCKED")

    def test_demand_icp_and_delivery_gates(self) -> None:
        with self.assertRaises(ValueError):
            score_icp({"a": 50}, {"a": 50, "b": 40})
        demand = DemandFactory({"icp_weights": {"fit": 40, "urgency": 30, "budget": 30}, "qualify_threshold": 60})
        qualified = demand.evaluate_lead("lead-1", {"fit": 80, "urgency": 60, "budget": 70})
        self.assertTrue(qualified["qualified"])
        self.assertEqual(qualified["tier"], 1)

        delivery = DeliveryFactory(min_gross_margin="0.70", forbidden_actions=["auto_deploy_without_gate"])
        self.assertFalse(delivery.gate_ticket(ticket_id="t1", requested_action="auto_deploy_without_gate")["allowed"])
        self.assertFalse(delivery.gate_ticket(ticket_id="t2", active_locks=["capacity"], cost_saving=False)["allowed"])
        self.assertTrue(delivery.gate_ticket(ticket_id="t3", active_locks=["capacity"], cost_saving=True)["allowed"])
        self.assertFalse(
            delivery.gate_ticket(ticket_id="t4", projected_revenue="100", projected_cogs="50")["allowed"]
        )

        # Release window: Tue allowed for breaking, Mon disallowed for breaking, Fri frozen.
        self.assertTrue(check_release_window(dt.datetime(2026, 12, 15, tzinfo=dt.timezone.utc), breaking=True)["allowed"])
        self.assertFalse(check_release_window(dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc), breaking=True)["allowed"])
        self.assertFalse(check_release_window(dt.datetime(2026, 12, 18, tzinfo=dt.timezone.utc), breaking=False)["allowed"])

        # Benchmark gate fails closed on unmeasured axes.
        bm = delivery.evaluate_benchmark(regression_delta=None, coverage_passed=True)
        self.assertFalse(bm["passed"])
        self.assertEqual(bm["decision"], "review_merge")

    def test_sensors_router_fail_closed(self) -> None:
        routed = route_signals(
            [
                {"type": "cost_overrun", "severity": "high"},
                {"type": "novel_unknown_signal"},
            ]
        )
        self.assertEqual(routed[0]["lock"], "margin")
        self.assertEqual(routed[1]["tier"], 2)

    def test_learning_compiler_and_merge_reconcile(self) -> None:
        compiler = LearningCompiler(min_occurrences=2, annual_impact_threshold="300000", max_proposals_per_side=2)
        outcomes = [
            {"outcome": "LOSS", "side": "demand", "pattern": "slow_followup", "annual_impact": "200000"},
            {"outcome": "LOSS", "side": "demand", "pattern": "slow_followup", "annual_impact": "150000"},
            {"outcome": "COST_OVERRUN", "side": "delivery", "pattern": "large_batch", "annual_impact": "500000"},
            {"outcome": "WIN", "side": "demand", "pattern": "one_off", "annual_impact": "1000"},
        ]
        proposals = compiler.compile_proposals(outcomes)
        self.assertEqual(len(proposals), 2)
        p = proposals[0]
        self.assertFalse(compiler.reconcile_merge(p, pr_merged=False, merged_content_sha256=p["content_sha256"])["clock_started"])
        self.assertFalse(compiler.reconcile_merge(p, pr_merged=True, merged_content_sha256="bad")["clock_started"])
        started = compiler.reconcile_merge(p, pr_merged=True, merged_content_sha256=p["content_sha256"])
        self.assertTrue(started["clock_started"])
        self.assertEqual(compiler.decide_experiment(experiment_id=p["experiment_id"], baseline_metric="0.2", observed_metric="0.3")["decision"], "adopt_pr")
        self.assertEqual(compiler.decide_experiment(experiment_id=p["experiment_id"], baseline_metric="0.3", observed_metric="0.2")["decision"], "revert_pr")

    def test_l2l_feedforward_ladder_and_dlq_cards(self) -> None:
        ff = evaluate_l2l_feedforward(target_value="100", forecast_value="110", prior_forecast_errors=["15", "25"])
        self.assertEqual(ff["status"], "revise")
        self.assertEqual(ff["adjusted_forecast"], "90")

        with tempfile.TemporaryDirectory() as tmp:
            policy = Policy.load(MINIMAL_PACK)
            bus = Bus(pathlib.Path(tmp) / "company.sqlite")
            try:
                engine = KernelEngine(bus, policy)
                engine.apply({"kind": "delivery.spec_ready", "entity_id": "t-1"}, role="delivery")
                bus.connection.execute("UPDATE outbox SET status = 'dead', last_error = 'TimeoutError: secret payload xyz'")
                health = assess_handoff_health(bus)
                self.assertFalse(health["healthy"])
                self.assertIn("outbox_dead_rate", health["breached_rules"])
                demote = propose_l2l_transition(current_level="L2_SOFT_GATE", health=health)
                self.assertEqual(demote["action"], "demote")
                self.assertEqual(demote["to_level"], "L1_ADVISORY")

                promote_l3 = propose_l2l_transition(
                    current_level="L2_SOFT_GATE",
                    health={"healthy": True, "breached_rules": []},
                    clean_windows=3,
                )
                self.assertEqual(promote_l3["to_level"], "L3_HARD_GATE")
                self.assertTrue(promote_l3["requires_tier2"])

                cards = build_dlq_cards(bus)
                self.assertEqual(len(cards), 1)
                self.assertEqual(cards[0]["error_class"], "TimeoutError")
                self.assertNotIn("secret payload xyz", json.dumps(cards))
            finally:
                bus.close()

    def test_factory_cli_smoke(self) -> None:
        self.assertEqual(cli_main(["pack", "list"]), 0)
        self.assertEqual(cli_main(["pack", "check", "minimal-saas"]), 0)
        self.assertEqual(cli_main(["flywheel", "--dir", str(MINIMAL_PACK), "--metrics", '{"gross_margin":"0.80"}']), 0)
        self.assertEqual(cli_main(["l2l", "feedforward", "--target", "100", "--forecast", "120", "--errors", '["5","10"]']), 0)


if __name__ == "__main__":
    unittest.main()
