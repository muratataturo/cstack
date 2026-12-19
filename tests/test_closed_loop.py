"""End-to-end tests for closed-loop DB flywheel, consent gate, immutable journal, and handoffs (v0.7.0)."""

from __future__ import annotations

import pathlib
import sqlite3
import unittest

from cstack.factory import derive_metrics_from_db
from cstack.gateway import build_demo_runtime
from cstack.kernel import Bus, KernelEngine, Policy, check_contract_and_consent

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
MULTI_PACK = REPO_ROOT / "packs" / "multi-factory-ops"


class TestClosedLoopRuntime(unittest.TestCase):
    def test_consent_gate_blocks_missing_tags_and_enforces_forbidden_actions(self) -> None:
        policy = Policy.load(MULTI_PACK)
        bus = Bus(":memory:")
        try:
            eng = KernelEngine(bus, policy)
            # Missing required consent tags blocks deal closure and records blocked handoff.
            blocked = eng.apply({"kind": "deal.closed", "entity_id": "d-1", "payload": {}}, role="demand")
            self.assertFalse(blocked["gate"]["ok"])
            self.assertEqual(blocked["gate"]["reason"], "missing_required_consent_tags")
            self.assertEqual(len(blocked["requested"]), 0)
            handoffs = bus.list_handoffs(status="blocked")
            self.assertEqual(len(handoffs), 1)
            self.assertEqual(handoffs[0]["from_module"], "demand")
            self.assertEqual(handoffs[0]["to_module"], "delivery")

            # Complete consent tags passes gate and opens Tier 2 approval.
            allowed = eng.apply(
                {
                    "kind": "deal.closed",
                    "entity_id": "d-2",
                    "payload": {"consent_tags": ["data_consent", "privacy_notice"]},
                },
                role="demand",
            )
            self.assertTrue(allowed["gate"]["ok"])
            self.assertEqual(len(allowed["requested"]), 1)

            # Forbidden action rejected without active exception.
            forb = check_contract_and_consent(policy, action="bypass_ci")
            self.assertFalse(forb["ok"])
            self.assertEqual(forb["reason"], "forbidden_action")
        finally:
            bus.close()

    def test_immutable_journal_and_db_derived_flywheel_metrics(self) -> None:
        policy = Policy.load(MULTI_PACK)
        bus = Bus(":memory:")
        try:
            eng = KernelEngine(bus, policy)
            eng.apply({"kind": "lead.captured", "entity_id": "l-1"}, role="demand")
            eng.apply({"kind": "lead.captured", "entity_id": "l-2"}, role="demand")
            eng.apply({"kind": "lead.qualified", "entity_id": "l-1"}, role="demand")
            eng.apply(
                {
                    "kind": "payment.settled",
                    "entity_id": "d-1",
                    "payload": {"revenue": "1000000", "cogs": "180000", "evidence_ref": "inv-1"},
                },
                role="billing",
            )
            eng.apply(
                {"kind": "delivery.benchmark_recorded", "entity_id": "t-1", "payload": {"passed": True, "low_risk": True}},
                role="ci",
            )

            # Immutable journal triggers reject UPDATE and DELETE.
            with self.assertRaises(sqlite3.IntegrityError):
                bus.connection.execute("UPDATE journal SET amount_decimal = '0'")
            with self.assertRaises(sqlite3.IntegrityError):
                bus.connection.execute("DELETE FROM journal")

            # Live derived metrics reflect exact SQLite rows; unobserved stay None.
            m = derive_metrics_from_db(bus)
            self.assertEqual(m["gross_margin"], "0.8200")
            self.assertEqual(m["lead_qual_rate"], "0.5000")
            self.assertEqual(m["ci_pass_rate"], "1.0000")
            self.assertIsNone(m["ltv_cac"])
            self.assertIsNone(m["runway_months"])

            # Verify pending handoff transition.
            pending = bus.list_handoffs(status="pending")
            self.assertGreaterEqual(len(pending), 1)
            ver = bus.verify_handoff(handoff_id=pending[0]["handoff_id"], evidence_ref="proof:1")
            self.assertEqual(ver["status"], "verified")
        finally:
            bus.close()

    def test_demo_runtime_derives_real_metrics_without_static_dict(self) -> None:
        rt = build_demo_runtime()
        try:
            self.assertEqual(rt.metrics, {})
            derived = derive_metrics_from_db(rt.bus, ledger=rt.ledger)
            self.assertEqual(derived["gross_margin"], "0.7800")
            self.assertEqual(derived["lead_qual_rate"], "0.5000")
            self.assertEqual(derived["ci_pass_rate"], "1.0000")
            self.assertEqual(derived["ledger_valid"], "1")
            self.assertGreaterEqual(len(rt.bus.list_journal()), 2)
            self.assertGreaterEqual(len(rt.bus.list_handoffs()), 3)
        finally:
            rt.close()


if __name__ == "__main__":
    unittest.main()
