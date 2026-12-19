"""Tests for GitHub Draft PR adapter and dogfooded self-bootstrap files (v0.16.0)."""

from __future__ import annotations

import hashlib
import json
import pathlib
import unittest

from cstack.adapters import DryRunGitHubAdapter
from cstack.factory import LearningCompiler

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestGitHubAdapterAndDogfood(unittest.TestCase):
    def test_dry_run_draft_pr_and_merge_sha_reconciliation(self) -> None:
        compiler = LearningCompiler(min_occurrences=2)
        exp = compiler.compile_proposals(
            [
                {"outcome": "LOSS", "side": "demand", "pattern": "slow_followup", "annual_impact": "200000"},
                {"outcome": "LOSS", "side": "demand", "pattern": "slow_followup", "annual_impact": "200000"},
            ]
        )[0]
        adapter = DryRunGitHubAdapter()

        blocked = adapter.open_draft_pr(exp, safety_check_passed=False)
        self.assertFalse(blocked["ok"])
        self.assertEqual(len(adapter.created), 0)

        opened = adapter.open_draft_pr(exp, safety_check_passed=True)
        self.assertTrue(opened["ok"])
        self.assertTrue(opened["draft"])
        self.assertFalse(opened["auto_merge"])

        good_bytes = exp["pattern"].encode("utf-8")
        self.assertTrue(adapter.verify_merged_content(expected_sha256=exp["content_sha256"], merged_content=good_bytes)["ok"])
        self.assertFalse(
            adapter.verify_merged_content(expected_sha256=exp["content_sha256"], merged_content=b"tampered")["ok"]
        )

    def test_cstack_repo_is_self_bootstrapped(self) -> None:
        self.assertTrue((REPO_ROOT / "AGENTS.md").is_file())
        self.assertTrue((REPO_ROOT / "CLAUDE.md").is_file())
        mcp_cfg = json.loads((REPO_ROOT / ".mcp.json").read_text(encoding="utf-8"))
        self.assertIn("cstack", mcp_cfg["mcpServers"])
        skills_dir = REPO_ROOT / ".agents" / "skills"
        self.assertTrue(skills_dir.is_dir())
        self.assertGreaterEqual(len(list(skills_dir.glob("*/SKILL.md"))), 6)


if __name__ == "__main__":
    unittest.main()
