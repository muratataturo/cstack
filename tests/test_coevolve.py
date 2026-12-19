"""Tests for cstack.coevolve conformance suite, scanner, and drift reporter (v0.5.0)."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from cstack.cli import main as cli_main
from cstack.coevolve import compute_drift, render_pr_checklist, run_conformance, scan_repository_structure

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestCoevolve(unittest.TestCase):
    def test_conformance_passes_all_builtin_packs(self) -> None:
        for pack in ("minimal-saas", "multi-factory-ops"):
            report = run_conformance(REPO_ROOT / "packs" / pack)
            self.assertTrue(report["ok"], f"{pack} failed: {report}")
            self.assertEqual(report["passed"], 12)
            self.assertEqual(report["total"], 12)

    def test_scanner_emits_no_paths_or_secrets_and_computes_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ext = pathlib.Path(tmp) / "private-repo-name"
            (ext / "policies").mkdir(parents=True)
            synthetic_secret = "ghp_" + "0" * 20
            (ext / "policies" / "authority_tiers.yaml").write_text(f"secret_value: {synthetic_secret}\n", encoding="utf-8")
            (ext / "security_audit_gate.py").write_text("# security gate\n", encoding="utf-8")

            scan = scan_repository_structure(ext, label="repo-alpha")
            serialized = json.dumps(scan)
            self.assertNotIn("private-repo-name", serialized)
            self.assertNotIn(synthetic_secret, serialized)
            self.assertTrue(scan["capabilities"]["tiered_authority"])
            self.assertTrue(scan["capabilities"]["security_audit_gate"])

            drift = compute_drift([scan])
            gap_names = {g["capability"] for g in drift["gaps"]}
            covered_names = {c["capability"] for c in drift["covered"]}
            self.assertIn("tiered_authority", covered_names)
            self.assertIn("security_audit_gate", gap_names)

            md = render_pr_checklist(drift)
            self.assertIn("security_audit_gate", md)
            self.assertIn("Co-Evolution Drift Report", md)

    def test_cli_conformance_smoke(self) -> None:
        self.assertEqual(cli_main(["conformance", "--pack", "multi-factory-ops"]), 0)


if __name__ == "__main__":
    unittest.main()
