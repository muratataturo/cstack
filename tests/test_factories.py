"""Tests for cstack.factories F2-F5 (Corporate Ops, Resilience, Sales Core, Trust Pack) (v0.12.0)."""

from __future__ import annotations

import datetime as dt
import hashlib
import pathlib
import tempfile
import unittest

from cstack.backbone import SteeringLedger
from cstack.factories import (
    audit_corporate_ops,
    audit_resilience,
    bridge_losses_to_steering,
    build_trust_pack,
    compute_dilution,
    verify_proposal_bundle,
)


class TestFactoriesF2ToF5(unittest.TestCase):
    def test_corporate_ops_and_fixed_cost_hygiene(self) -> None:
        rep = audit_corporate_ops(
            deliverables=[
                {"id": "d1", "domain": "finance", "present": True},
                {"id": "d2", "domain": "legal", "present": False},
            ],
            recurring_costs=[
                {"id": "cloud-a", "monthly_amount": "12000", "owner": "infra", "idle": False},
            ],
            monthly_cost_cap="15000",
        )
        self.assertEqual(rep["deliverables"]["completion_pct"], 50)
        self.assertEqual(rep["fixed_cost_hygiene"]["status"], "GREEN")
        self.assertEqual(rep["fixed_cost_hygiene"]["monthly_run_rate"], "12000")

    def test_resilience_four_blind_spots(self) -> None:
        dil = compute_dilution(pre_money_valuation="800000000", new_investment="200000000", option_pool_pct="10")
        self.assertEqual(dil["post_money"], "1000000000")
        self.assertEqual(dil["investor_ownership_pct"], "20.00")
        self.assertEqual(dil["founder_retained_pct"], "70.00")

        res = audit_resilience(
            statutory_items=[
                {"id": "s1", "due_date": "2026-12-10"},
                {"id": "s2", "due_date": "2027-01-05"},
                {"id": "s3", "due_date": "2027-03-01"},
            ],
            gtm_pipeline_values=None,
            risks=[{"severity": "high"}, {"severity": "medium"}],
            today=dt.date(2026, 12, 19),
        )
        self.assertEqual(res["statutory_calendar"]["overdue"], 1)
        self.assertEqual(res["statutory_calendar"]["due_30d"], 1)
        self.assertEqual(res["statutory_calendar"]["due_90d"], 1)
        self.assertIsNone(res["gtm_pipeline"]["total"])
        self.assertEqual(res["bcp_risks"]["high"], 1)

    def test_sales_ssot_gate_and_steering_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            ssot = tpath / "pricing.json"
            ssot.write_text('{"plan":"pro","price":"100000"}\n', encoding="utf-8")
            sha = hashlib.sha256(ssot.read_bytes()).hexdigest()

            bad = verify_proposal_bundle(pricing_ssot_path=ssot, expected_pricing_sha256="deadbeef")
            self.assertFalse(bad["ok"])
            good = verify_proposal_bundle(pricing_ssot_path=ssot, expected_pricing_sha256=sha)
            self.assertTrue(good["ok"])

            st = SteeringLedger(tpath / "steering")
            bridged = bridge_losses_to_steering(
                losses=[{"loss_reason": "price_fit"}, {"loss_reason": "price_fit"}, {"loss_reason": "timing"}],
                steering=st,
                min_count=2,
            )
            self.assertEqual(len(bridged), 1)
            self.assertEqual(st.check_all()["topics_count"], 1)

    def test_trust_pack_multi_domain(self) -> None:
        tp = build_trust_pack(
            organization="DemoOrg",
            domains={
                "software": [{"id": "c1", "status": "pass"}],
                "hardware": [{"id": "h1", "status": "pass"}],
            },
            security_receipt_valid=True,
            ledger_valid=True,
        )
        self.assertTrue(tp["ready_for_external_share"])
        self.assertEqual(len(tp["manifest_sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
