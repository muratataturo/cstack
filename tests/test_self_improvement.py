"""End-to-end tests for persistent self-improvement, L2L feedback, and intermediate handoff optimizer (v0.8.0)."""

from __future__ import annotations

import pathlib
import unittest

from cstack.factory import ImprovementStore, derive_metrics_from_db
from cstack.gateway import build_demo_runtime
from cstack.kernel import Bus, KernelEngine, Policy

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
MULTI_PACK = REPO_ROOT / "packs" / "multi-factory-ops"


class TestPersistentSelfImprovement(unittest.TestCase):
    def test_full_outcome_to_pr_merge_measure_adopt_loop(self) -> None:
        policy = Policy.load(MULTI_PACK)
        bus = Bus(":memory:")
        try:
            eng = KernelEngine(bus, policy)
            store = ImprovementStore(bus)

            # 1. Record recurring LOSS outcomes via role-bound event bus.
            eng.apply(
                {
                    "kind": "learning.outcome_recorded",
                    "entity_id": "d-1",
                    "payload": {"side": "demand", "pattern": "slow_followup", "outcome": "LOSS", "annual_impact": "200000"},
                },
                role="sensors",
            )
            eng.apply(
                {
                    "kind": "learning.outcome_recorded",
                    "entity_id": "d-2",
                    "payload": {"side": "demand", "pattern": "slow_followup", "outcome": "LOSS", "annual_impact": "150000"},
                },
                role="sensors",
            )

            # 2. Weekly clock tick compiles & persists experiment PR proposal.
            tick = eng.apply({"kind": "clock.tick", "entity_id": "tick-1"}, role="clock")
            self.assertEqual(tick["gate"]["proposals_created"], 1)
            exp = store.snapshot()["experiments"][0]
            self.assertEqual(exp["status"], "pr_proposed")

            # 3. Hash mismatch on PR merge refuses to start measurement clock.
            bad_merge = eng.apply(
                {
                    "kind": "learning.pr_merged",
                    "entity_id": exp["experiment_id"],
                    "payload": {"experiment_id": exp["experiment_id"], "merged_content_sha256": "wrong"},
                },
                role="github",
            )
            self.assertFalse(bad_merge["gate"]["clock_started"])

            # 4. Exact content hash starts measurement clock and reflects in DB-derived metrics.
            good_merge = eng.apply(
                {
                    "kind": "learning.pr_merged",
                    "entity_id": exp["experiment_id"],
                    "payload": {
                        "experiment_id": exp["experiment_id"],
                        "merged_content_sha256": exp["content_sha256"],
                        "baseline_metric": "0.25",
                    },
                },
                role="github",
            )
            self.assertTrue(good_merge["gate"]["clock_started"])
            self.assertEqual(derive_metrics_from_db(bus)["merged_experiments"], "1")

            # 5. Finalizing with improved metric marks adopted and emits improvement card.
            fin = store.finalize_experiment(experiment_id=exp["experiment_id"], observed_metric="0.38")
            self.assertEqual(fin["status"], "adopted")
            cards = store.snapshot()["improvement_cards"]
            self.assertTrue(any(c["category"] == "experiment_decision" for c in cards))
        finally:
            bus.close()

    def test_l2l_historical_error_changes_next_cycle_decision(self) -> None:
        policy = Policy.load(MULTI_PACK)
        bus = Bus(":memory:")
        try:
            eng = KernelEngine(bus, policy)
            store = ImprovementStore(bus)
            eng.apply(
                {"kind": "l2l.target_set", "entity_id": "t1", "payload": {"target_id": "t1", "metric_key": "mrr", "target_value": "100"}},
                role="human",
            )
            p1 = eng.apply(
                {"kind": "l2l.plan_submitted", "entity_id": "p1", "payload": {"plan_id": "p1", "target_id": "t1", "forecast_value": "105"}},
                role="sensors",
            )
            self.assertEqual(p1["gate"]["status"], "ready")
            # Real outcome missed forecast by -20.
            store.record_l2l_outcome(plan_id="p1", actual_value="85")

            # Next cycle with same optimistic forecast now gets flagged 'revise'.
            eng.apply(
                {"kind": "l2l.target_set", "entity_id": "t2", "payload": {"target_id": "t2", "metric_key": "mrr", "target_value": "100"}},
                role="human",
            )
            p2 = eng.apply(
                {"kind": "l2l.plan_submitted", "entity_id": "p2", "payload": {"plan_id": "p2", "target_id": "t2", "forecast_value": "105"}},
                role="sensors",
            )
            self.assertEqual(p2["gate"]["status"], "revise")
            self.assertEqual(p2["gate"]["adjusted_forecast"], "85")
        finally:
            bus.close()

    def test_intermediate_improvement_cards_and_adaptive_retry_budget(self) -> None:
        rt = build_demo_runtime()
        try:
            store = ImprovementStore(rt.bus)
            first = store.scan_intermediate_improvements()
            second = store.scan_intermediate_improvements()
            self.assertEqual(len(first), 0)  # already seeded idempotently in demo
            self.assertEqual(len(second), 0)
            cards = store.snapshot()["improvement_cards"]
            cats = {c["category"] for c in cards}
            self.assertTrue({"handoff_gap", "dlq", "consent_block"}.issubset(cats))
            budget = store.compute_retry_budget(module="delivery")
            self.assertTrue(budget["throttled"])
        finally:
            rt.close()


if __name__ == "__main__":
    unittest.main()
