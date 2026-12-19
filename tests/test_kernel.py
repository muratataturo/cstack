"""Unit and integration tests for cstack.kernel (v0.1.0)."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import pathlib
import tempfile
import unittest
from decimal import Decimal

from cstack.cli import main as cli_main
from cstack.kernel import (
    Bus,
    ContractError,
    DecisionLedger,
    KernelEngine,
    MathIntegrityError,
    OutboxDispatcher,
    PermissionDeniedError,
    Policy,
    backup_and_verify,
    build_audit_envelope,
    check_connections,
    gross_margin,
    init_workspace,
    ltv_cac_ratio,
    safe_sum_decimal,
    to_decimal,
    validate_event,
    verify_hmac_webhook,
)


class TestMathIntegrity(unittest.TestCase):
    def test_decimal_rejects_float_bool_nan_and_null(self) -> None:
        with self.assertRaises(MathIntegrityError):
            to_decimal(0.1)
        with self.assertRaises(MathIntegrityError):
            to_decimal(True)
        with self.assertRaises(MathIntegrityError):
            to_decimal("NaN")
        with self.assertRaises(MathIntegrityError):
            to_decimal(None)
        self.assertIsNone(to_decimal(None, allow_none=True))
        self.assertEqual(to_decimal("125.50"), Decimal("125.50"))

    def test_safe_sum_and_ratios_fail_closed(self) -> None:
        self.assertIsNone(safe_sum_decimal(["100", None, "50"]))
        self.assertEqual(safe_sum_decimal(["100", "50"]), Decimal("150"))
        self.assertEqual(gross_margin("1000", "250"), Decimal("0.7500"))
        self.assertIsNone(gross_margin("1000", None))
        self.assertIsNone(gross_margin("0", "0"))
        self.assertEqual(ltv_cac_ratio("3000", "1000"), Decimal("3.0000"))
        self.assertIsNone(ltv_cac_ratio("3000", "0"))


class TestContractsAndConnections(unittest.TestCase):
    def test_role_bound_event_ingress(self) -> None:
        env = validate_event(
            {"kind": "lead.captured", "entity_id": "ent-1", "payload": {"score": 82}},
            role="demand",
        )
        self.assertEqual(env.role, "demand")
        with self.assertRaises(PermissionDeniedError):
            validate_event({"kind": "lead.captured", "entity_id": "ent-1"}, role="delivery")
        with self.assertRaises(ContractError):
            validate_event({"kind": "lead.captured", "entity_id": "ent-1", "extra": 1}, role="demand")
        with self.assertRaises(ContractError):
            validate_event(
                {"kind": "lead.captured", "entity_id": "ent-1", "payload": {"x": float("nan")}},
                role="demand",
            )

    def test_audit_envelope_pii_and_sod(self) -> None:
        with self.assertRaises(ContractError):
            build_audit_envelope(
                source="ci",
                event_type="check",
                actor="bot",
                summary="contact user@example.test",
            )
        with self.assertRaises(ContractError):
            build_audit_envelope(
                source="human",
                event_type="approve",
                actor="alice",
                summary="ok",
                requester="alice",
                approver="alice",
                require_sod=True,
            )
        env = build_audit_envelope(
            source="human",
            event_type="approve",
            actor="bob",
            summary="approved release",
            requester="alice",
            approver="bob",
            require_sod=True,
        )
        self.assertEqual(env.approver, "bob")

    def test_connections_never_leak_values(self) -> None:
        secret_val = "s" * 40
        report = check_connections(env={"CSTACK_DEMAND_TOKEN": secret_val, "CSTACK_DELIVERY_TOKEN": secret_val})
        serialized = json.dumps(report)
        self.assertNotIn(secret_val, serialized)
        self.assertFalse(report["ok"])
        self.assertIn("CSTACK_DELIVERY_TOKEN", report["duplicate"])


class TestScopedPolicyAndEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = pathlib.Path(self._tmp.name)
        self.policy = init_workspace(self.ws, company_id="acme", name="Acme Inc")
        self.bus = Bus(self.ws / ".runtime" / "company.sqlite")
        self.engine = KernelEngine(self.bus, self.policy)

    def tearDown(self) -> None:
        self.bus.close()
        self._tmp.cleanup()

    def test_content_edit_does_not_invalidate_pending_tier2_approval(self) -> None:
        res = self.engine.apply(
            {"kind": "deal.closed", "entity_id": "deal-1", "payload": {"amount": "500000"}},
            role="demand",
        )
        self.assertTrue(res["ok"])
        approval_id = res["requested"][0]["approval_id"]

        # Mutate content scope only (e.g. notes / research docs).
        (self.ws / "content" / "notes.md").write_text("updated copy", encoding="utf-8")
        reloaded = Policy.load(self.ws)
        self.assertNotEqual(reloaded.scope_hashes["content"], self.policy.scope_hashes["content"])
        self.assertEqual(reloaded.scope_hashes["governance"], self.policy.scope_hashes["governance"])

        engine2 = KernelEngine(self.bus, reloaded)
        with self.assertRaises(PermissionDeniedError):
            engine2.decide_approval(approval_id=approval_id, decision="approved", approver="demand")

        decided = engine2.decide_approval(approval_id=approval_id, decision="approved", approver="operator")
        self.assertTrue(decided["ok"])
        self.assertEqual(decided["status"], "approved")

    def test_governance_edit_invalidates_pending_tier2_approval(self) -> None:
        res = self.engine.apply(
            {"kind": "deal.closed", "entity_id": "deal-2", "payload": {"amount": "500000"}},
            role="demand",
        )
        approval_id = res["requested"][0]["approval_id"]

        gov_path = self.ws / "governance" / "anti_patterns.json"
        data = json.loads(gov_path.read_text(encoding="utf-8"))
        data["max_exception_days"] = 14
        gov_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

        reloaded = Policy.load(self.ws)
        engine2 = KernelEngine(self.bus, reloaded)
        decided = engine2.decide_approval(approval_id=approval_id, decision="approved", approver="operator")
        self.assertFalse(decided["ok"])
        self.assertEqual(decided["status"], "invalidated")

    def test_idempotency_tier1_override_and_rollback_priority(self) -> None:
        first = self.engine.apply(
            {"kind": "lead.captured", "entity_id": "lead-1", "idempotency_key": "k1"},
            role="demand",
        )
        dup = self.engine.apply(
            {"kind": "lead.captured", "entity_id": "lead-1", "idempotency_key": "k1"},
            role="demand",
        )
        self.assertFalse(first["duplicate"])
        self.assertTrue(dup["duplicate"])

        t1 = self.engine.apply({"kind": "lead.qualified", "entity_id": "lead-1"}, role="demand")
        obx_id = t1["queued"][0]["outbox_id"]
        ov = self.engine.override_outbox(outbox_id=obx_id, reason="operator_stop")
        self.assertEqual(ov["status"], "cancelled")

        # SEV1 incident engages freeze_all lock, yet rollback still dispatches first.
        self.engine.apply(
            {"kind": "incident.detected", "entity_id": "lead-1", "payload": {"severity": "SEV1"}},
            role="monitor",
        )
        seen: list[str] = []
        dispatcher = OutboxDispatcher(self.bus, self.policy)
        stats = dispatcher.drain(lambda item: seen.append(str(item["action"])))
        self.assertIn("rollback", seen)
        self.assertEqual(seen[0], "rollback")
        self.assertGreaterEqual(stats["done"], 1)

    def test_dlq_after_max_attempts_and_hmac_webhook(self) -> None:
        self.engine.apply({"kind": "delivery.spec_ready", "entity_id": "t-1"}, role="delivery")
        self.bus.connection.execute("UPDATE outbox SET max_attempts = 2")
        dispatcher = OutboxDispatcher(self.bus, self.policy)

        def fail(_item: dict[str, object]) -> None:
            raise RuntimeError("downstream unavailable")

        s1 = dispatcher.drain(fail)
        self.assertEqual(s1["retried"], 1)
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)
        s2 = dispatcher.drain(fail, now=future)
        self.assertEqual(s2["dead"], 1)

        # HMAC webhook check
        payload = b'{"event":"paid"}'
        ts = "1700000000"
        secret = "test_secret_123456"
        sig = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
        self.assertTrue(
            verify_hmac_webhook(
                payload_bytes=payload,
                secret=secret,
                timestamp=ts,
                signature_hex=sig,
                now_ts=1700000010.0,
            )
        )
        self.assertFalse(
            verify_hmac_webhook(
                payload_bytes=payload,
                secret=secret,
                timestamp=ts,
                signature_hex=sig,
                now_ts=1700001000.0,
            )
        )

    def test_ledger_tamper_detection_and_backup_dr(self) -> None:
        ledger_path = self.ws / ".runtime" / "decisions.jsonl"
        ledger = DecisionLedger(ledger_path)
        ledger.record_decision(
            decision_id="D-1",
            prompt="Select storage mode",
            options=["A", "B", "C"],
            chosen="A",
            actor="operator",
            rationale="Single SQLite keeps zero deps",
        )
        ledger.record_audit(
            build_audit_envelope(
                source="ci",
                event_type="verify",
                actor="runner",
                summary="passed",
            )
        )
        ok, err, count = ledger.verify()
        self.assertTrue(ok, err)
        self.assertEqual(count, 2)

        # Tamper with first entry.
        lines = ledger_path.read_text(encoding="utf-8").splitlines()
        entry = json.loads(lines[0])
        entry["record"]["chosen"] = "B"
        lines[0] = json.dumps(entry)
        ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        ok2, _err2, _ = ledger.verify()
        self.assertFalse(ok2)

        # Backup + immediate restore drill.
        dr = backup_and_verify(self.ws / ".runtime" / "company.sqlite", self.ws / ".runtime" / "backups")
        self.assertTrue(dr["ok"])
        self.assertEqual(dr["integrity_check"], "ok")

    def test_cli_smoke(self) -> None:
        self.assertEqual(cli_main(["version"]), 0)
        self.assertEqual(cli_main(["check", "--dir", str(self.ws)]), 0)
        self.assertEqual(cli_main(["status"]), 0)


if __name__ == "__main__":
    unittest.main()
