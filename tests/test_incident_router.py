"""Tests for closed-loop incident model telemetry and routing (v0.24.0)."""

from __future__ import annotations

import pathlib
import tempfile
import unittest

from cstack.governance import (
    ModelCandidate,
    build_self_improvement_lessons,
    record_model_outcome,
    select_repair_model,
    summarize_model_telemetry,
)


class TestIncidentRouter(unittest.TestCase):
    def test_empirical_calibration_and_fallback_chain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tel = pathlib.Path(tmp) / "telemetry.jsonl"
            candidates = [
                ModelCandidate("model-a", prior_weight="0.80", cost_tier=2),
                ModelCandidate("model-b", prior_weight="0.50", cost_tier=1),
            ]
            # model-a fails repeatedly with timeout; model-b succeeds.
            for idx in range(3):
                record_model_outcome(
                    tel,
                    incident_id=f"INC-{idx}",
                    severity="SEV2",
                    model_id="model-a",
                    succeeded=False,
                    latency_ms=4200,
                    error_class="timeout",
                )
            for idx in range(3):
                record_model_outcome(
                    tel,
                    incident_id=f"INC-B-{idx}",
                    severity="SEV2",
                    model_id="model-b",
                    succeeded=True,
                    latency_ms=900,
                )

            summary = summarize_model_telemetry(tel)
            self.assertEqual(summary["total_records"], 6)
            self.assertEqual(summary["models"]["model-a"]["success_rate"], "0.000")
            self.assertEqual(summary["models"]["model-b"]["success_rate"], "1.000")

            pick = select_repair_model(severity="SEV2", candidates=candidates, telemetry_path=tel)
            self.assertTrue(pick["ok"])
            self.assertEqual(pick["selected_model"], "model-b")
            self.assertEqual(pick["fallback_chain"], ["model-a"])
            self.assertFalse(pick["auto_deploy_allowed"])

            # Fallback retry excludes already-attempted model.
            retry = select_repair_model(
                severity="SEV2",
                candidates=candidates,
                telemetry_path=tel,
                attempted_models=["model-b"],
            )
            self.assertEqual(retry["selected_model"], "model-a")

            lessons = build_self_improvement_lessons(tel, min_failures=2)
            self.assertEqual(len(lessons), 1)
            self.assertEqual(lessons[0]["model_id"], "model-a")
            self.assertEqual(lessons[0]["error_class"], "timeout")

    def test_restricted_paths_stay_diagnose_only(self) -> None:
        candidates = [ModelCandidate("model-a", prior_weight="0.90")]
        pick = select_repair_model(
            severity="SEV2",
            candidates=candidates,
            touched_paths=["billing/invoices.py"],
        )
        self.assertTrue(pick["ok"])
        self.assertEqual(pick["classification"]["mode"], "diagnose_only")
        self.assertIsNone(pick["selected_model"])
        self.assertFalse(pick["auto_deploy_allowed"])


if __name__ == "__main__":
    unittest.main()
