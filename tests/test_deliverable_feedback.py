"""Tests for deliverable parity, adversarial validation log, pair diff, and publish gate (v0.27.0)."""

from __future__ import annotations

import hashlib
import json
import pathlib
import tempfile
import unittest

from cstack.backbone import PolicyHarness
from cstack.cli import main as cli_main
from cstack.governance import (
    diff_versioned_snapshots,
    evaluate_deliverable_parity,
    publish_hard_block_gate,
    record_adversarial_review,
    verify_adversarial_log,
)
from cstack.kernel.contracts import canonical_json


class TestDeliverableFeedback(unittest.TestCase):
    def test_version_pair_diff(self) -> None:
        a = {
            "version": "1.0.0",
            "metrics": {"rules": 9, "docs": 2},
            "documents": {
                "tos": {"sha256": "aaa111", "lines": 100},
                "old": {"sha256": "bbb222", "lines": 20},
            },
            "controls": ["C1"],
            "review_items": ["R1"],
        }
        b = {
            "version": "1.1.0",
            "metrics": {"rules": 10, "docs": 2},
            "documents": {
                "tos": {"sha256": "aaa999", "lines": 115},
                "privacy": {"sha256": "ccc333", "lines": 80},
            },
            "controls": ["C1", "C2"],
            "review_items": ["R1", "R2"],
        }
        diff = diff_versioned_snapshots(a, b)
        self.assertEqual(diff["metrics_delta"]["rules"]["delta"], 1)
        self.assertEqual(diff["docs_added"][0]["id"], "privacy")
        self.assertEqual(diff["docs_removed"], ["old"])
        self.assertEqual(diff["docs_modified"][0]["line_delta"], 15)
        self.assertEqual(diff["controls_delta"], {"added": ["C2"], "removed": []})
        self.assertEqual(diff["review_items_delta"], {"added": ["R2"], "removed": []})

    def test_deliverable_parity_and_path_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "policy.json"
            src.write_text('{"rules":1}\n', encoding="utf-8")
            digest = hashlib.sha256(canonical_json({"policy.json": hashlib.sha256(src.read_bytes()).hexdigest()}).encode()).hexdigest()

            ok_res = evaluate_deliverable_parity(
                root,
                [{"deliverable_id": "brief-deck", "source_paths": ["policy.json"], "synced_source_digest": digest, "expected_count": 3, "actual_count": 3}],
            )
            self.assertTrue(ok_res["ok"])

            src.write_text('{"rules":2}\n', encoding="utf-8")
            bad_res = evaluate_deliverable_parity(
                root,
                [{"deliverable_id": "brief-deck", "source_paths": ["policy.json"], "synced_source_digest": digest, "expected_count": 3, "actual_count": 2}],
            )
            self.assertFalse(bad_res["ok"])
            self.assertIn("source_digest_drift", bad_res["results"][0]["reasons"])
            self.assertIn("count_mismatch:2!=3", bad_res["results"][0]["reasons"])

            with self.assertRaises(ValueError):
                evaluate_deliverable_parity(root, [{"deliverable_id": "esc", "source_paths": ["../escape.txt"]}])

    def test_adversarial_log_sod_and_tamper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = pathlib.Path(tmp) / "adv.jsonl"
            with self.assertRaises(PermissionError):
                record_adversarial_review(log, target="rel-1", author="alice", reviewer="alice", verdict="pass")

            record_adversarial_review(
                log,
                target="rel-1",
                author="alice",
                reviewer="bob",
                verdict="pass",
                findings=["checked edge cases"],
                evidence_ref="ci:101",
            )
            self.assertTrue(verify_adversarial_log(log)["ok"])
            self.assertEqual(verify_adversarial_log(log)["latest_verdict"], "pass")

            bad_addr = "leak" + "@" + "example.org"
            with self.assertRaises(ValueError):
                record_adversarial_review(log, target=f"bad {bad_addr}", author="alice", reviewer="bob", verdict="pass")

            # Tamper last line hash check.
            data = json.loads(log.read_text(encoding="utf-8").strip())
            data["verdict"] = "fail"
            log.write_text(json.dumps(data) + "\n", encoding="utf-8")
            self.assertFalse(verify_adversarial_log(log)["ok"])

    def test_publish_hard_block_gate_mp10_and_cli(self) -> None:
        blocked = publish_hard_block_gate(
            legal_avoidance_ok=True,
            deliverable_parity_ok=False,
            adversarial_review_ok=None,
            security_receipt_ok=True,
        )
        self.assertFalse(blocked["ok"])
        self.assertFalse(blocked["auto_deploy_allowed"])
        self.assertEqual(blocked["blockers"], ["deliverable_parity:failed", "adversarial_review:unverified"])

        allowed = publish_hard_block_gate(
            legal_avoidance_ok=True,
            deliverable_parity_ok=True,
            adversarial_review_ok=True,
            security_receipt_ok=True,
        )
        self.assertTrue(allowed["ok"])

        harness = PolicyHarness()
        res = harness.evaluate({"deliverable_feedback_ok": False})
        self.assertFalse(res["ok"])
        self.assertEqual(res["rule_count"], 10)
        mp10 = next(r for r in res["results"] if r["rule_id"] == "MP-10")
        self.assertFalse(mp10["ok"])

        self.assertEqual(
            cli_main(["publish-gate", "--context", '{"legal_avoidance_ok":true,"deliverable_parity_ok":true,"adversarial_review_ok":true,"security_receipt_ok":true}']),
            0,
        )
        self.assertEqual(
            cli_main(["publish-gate", "--context", '{"legal_avoidance_ok":true}']),
            1,
        )


if __name__ == "__main__":
    unittest.main()
