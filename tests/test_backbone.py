"""Tests for cstack.backbone (Policy Harness, Unified Audit Bus, Steering Ledger) (v0.10.0)."""

from __future__ import annotations

import pathlib
import stat
import tempfile
import unittest

from cstack.backbone import PolicyHarness, SteeringLedger, UnifiedAuditBus
from cstack.kernel import ContractError, DecisionLedger


class TestBackbone(unittest.TestCase):
    def test_policy_harness_and_promotion_circuit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            ledger = DecisionLedger(tpath / "decisions.jsonl")
            ledger.record_decision(
                decision_id="MPD-001",
                prompt="Block raw PII?",
                options=["A: block", "B: warn"],
                chosen="A: block",
                actor="operator",
            )
            harness = PolicyHarness(ledger=ledger, promotions_path=tpath / "promotions.json")
            res_bad = harness.evaluate({"pii_findings": ["x"], "auto_deploy": True, "ui_emoji_found": True})
            self.assertFalse(res_bad["ok"])
            self.assertEqual(res_bad["blocked"], 2)
            self.assertEqual(res_bad["warned"], 1)

            st_before = harness.promotion_status()
            self.assertEqual(st_before["unpromoted_count"], 1)
            harness.promote_decision(decision_id="MPD-001", rule_id="MP-01")
            st_after = harness.promotion_status()
            self.assertEqual(st_after["unpromoted_count"], 0)
            self.assertEqual(st_after["promoted_count"], 1)

    def test_unified_audit_bus_worm_type2_and_pbc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bus = UnifiedAuditBus(pathlib.Path(tmp) / "audit")
            with self.assertRaises(ContractError):
                bus.collect(source="sales", event_type="quote", actor="bot", summary="mail user@example.test")
            with self.assertRaises(ContractError):
                bus.collect(
                    source="ci",
                    event_type="release",
                    actor="bot",
                    summary="ok",
                    requester="alice",
                    approver="alice",
                    require_sod=True,
                )
            bus.collect(
                source="ci",
                event_type="release",
                actor="runner",
                summary="verified exact-head",
                requester="alice",
                approver="bob",
                require_sod=True,
            )
            bus.record_type2_run("daily")
            worm = bus.seal_worm(label="daily")
            mode = stat.S_IMODE(pathlib.Path(worm["archive_path"]).stat().st_mode)
            self.assertEqual(mode, 0o444)

            pbc = bus.export_pbc_pack(period="2026-Q4")
            self.assertTrue(pbc["ledger_valid"])
            self.assertEqual(pbc["entries"], 1)
            self.assertEqual(pbc["type2_status"]["daily"]["count"], 1)

    def test_steering_ledger_terminal_and_reconsideration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = SteeringLedger(pathlib.Path(tmp) / "steering")
            st.init_topic("t-done", title="Done", objective="Ship check")
            st.step("t-done", event="start", summary="started")
            st.step("t-done", event="finish", summary="green", evidence_ref="ci:1")

            st.init_topic("t-hold", title="Hold", objective="Retry later", parent_experiment_id="t-done")
            st.step("t-hold", event="hold", summary="awaiting telemetry")

            st.init_topic("t-open", title="Open", objective="In flight")
            st.step("t-open", event="start", summary="running")

            audit_strict = st.check_all(require_terminal=True)
            self.assertFalse(audit_strict["ok"])
            self.assertEqual(audit_strict["pending_count"], 1)
            self.assertIn("t-hold", audit_strict["reconsideration_candidates"])
            self.assertAlmostEqual(audit_strict["stall_rate"], round(1 / 3, 4))


if __name__ == "__main__":
    unittest.main()
