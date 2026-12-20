"""Tests for cstack.governance.legal_avoidance and MP-09 drift gate (v0.22.0)."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from cstack.backbone import PolicyHarness
from cstack.cli import main as cli_main
from cstack.governance import (
    assess_feature,
    bump_semver,
    check_avoidance_drift,
    sync_avoidance_report,
    verify_avoidance_chain,
)


class TestLegalAvoidance(unittest.TestCase):
    def test_assess_feature_triggers_blocking_rules(self) -> None:
        res = assess_feature(feature_name="ai_video_summary", tags=["ai", "video", "pii"])
        self.assertTrue(res["review_required"])
        ids = {r["rule_id"] for r in res["triggered_rules"]}
        self.assertIn("LA-01", ids)
        self.assertIn("LA-02", ids)
        self.assertIn("LA-03", ids)
        self.assertIn("LA-07", ids)

        low = assess_feature(feature_name="static_docs", tags=["docs"])
        self.assertFalse(low["review_required"])
        self.assertEqual(low["triggered_count"], 0)

    def test_sync_verify_drift_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "repo"
            reports = pathlib.Path(tmp) / "reports"
            (root / "app").mkdir(parents=True)
            svc = root / "app" / "service.py"
            svc.write_text("VALUE = 1\n", encoding="utf-8")

            a1 = assess_feature(feature_name="summary", tags=["llm"])
            s1 = sync_avoidance_report(
                reports_dir=reports,
                repo_root=root,
                tracked_files=["app/service.py"],
                assessments=[a1],
            )
            self.assertEqual(s1["version"], "1.0.0")
            self.assertTrue(verify_avoidance_chain(reports)["ok"])
            self.assertTrue(check_avoidance_drift(reports_dir=reports, repo_root=root)["ok"])

            # Mutate tracked file -> drift gate fails closed.
            svc.write_text("VALUE = 2\n", encoding="utf-8")
            drift = check_avoidance_drift(reports_dir=reports, repo_root=root)
            self.assertFalse(drift["ok"])
            self.assertEqual(drift["drifted_count"], 1)
            self.assertEqual(drift["drifted_files"][0]["path"], "app/service.py")

            # Re-sync bumps version and restores clean drift state.
            s2 = sync_avoidance_report(
                reports_dir=reports,
                repo_root=root,
                tracked_files=["app/service.py"],
                assessments=[a1],
                bump="minor",
            )
            self.assertEqual(s2["version"], "1.1.0")
            self.assertEqual(bump_semver("1.1.0", "major"), "2.0.0")
            self.assertTrue(check_avoidance_drift(reports_dir=reports, repo_root=root)["ok"])

            # Tamper with report JSON -> chain check detects digest mismatch.
            rpath = reports / "v1.0.0.json"
            data = json.loads(rpath.read_text(encoding="utf-8"))
            data["reason"] = "tampered"
            rpath.write_text(json.dumps(data) + "\n", encoding="utf-8")
            chk = verify_avoidance_chain(reports)
            self.assertFalse(chk["ok"])
            self.assertIn("report_digest_mismatch", chk["error"])

    def test_pii_rejected_and_path_escape_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "repo"
            reports = pathlib.Path(tmp) / "reports"
            root.mkdir()
            (root / "ok.txt").write_text("clean\n", encoding="utf-8")

            with self.assertRaises(ValueError):
                sync_avoidance_report(
                    reports_dir=reports,
                    repo_root=root,
                    tracked_files=["../outside.txt"],
                )

            bad_addr = "alice" + "@" + "example.org"
            with self.assertRaises(ValueError):
                sync_avoidance_report(
                    reports_dir=reports,
                    repo_root=root,
                    tracked_files=["ok.txt"],
                    assessments=[{"feature_name": f"bad {bad_addr}", "review_required": False, "triggered_rules": []}],
                )

    def test_mp09_blocks_drift_and_cli_works(self) -> None:
        harness = PolicyHarness()
        res_ok = harness.evaluate({})
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["rule_count"], 10)

        res_bad = harness.evaluate({"legal_avoidance_ok": False})
        self.assertFalse(res_bad["ok"])
        self.assertEqual(res_bad["blocked"], 1)
        mp09 = next(r for r in res_bad["results"] if r["rule_id"] == "MP-09")
        self.assertFalse(mp09["ok"])

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "repo"
            reports = pathlib.Path(tmp) / "reports"
            root.mkdir()
            (root / "svc.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(cli_main(["legal-avoidance", "assess", "--feature", "f1", "--tags", "ai"]), 0)
            self.assertEqual(
                cli_main(["legal-avoidance", "sync", "--reports-dir", str(reports), "--repo", str(root), "--track", "svc.py"]),
                0,
            )
            self.assertEqual(cli_main(["legal-avoidance", "verify", "--reports-dir", str(reports)]), 0)
            self.assertEqual(
                cli_main(["legal-avoidance", "drift", "--reports-dir", str(reports), "--repo", str(root)]),
                0,
            )


if __name__ == "__main__":
    unittest.main()
