"""Tests for 3-state flywheel eval, GTM bridge, and Audit Bus collectors (v0.23.0)."""

from __future__ import annotations

import pathlib
import subprocess
import tempfile
import unittest

from cstack.backbone import UnifiedAuditBus
from cstack.cli import main as cli_main
from cstack.flywheel import (
    check_artifacts_3state,
    read_text_3state,
    resolve_file_3state,
    summarize_gtm_bridge,
)


def _git(repo: pathlib.Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


class TestFlywheel3State(unittest.TestCase):
    def test_3state_local_git_ref_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp) / "repo"
            repo.mkdir()
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.email", "ci@example.test")
            _git(repo, "config", "user.name", "CI Bot")

            (repo / "local.txt").write_text("on disk\n", encoding="utf-8")
            (repo / "remote_only.txt").write_text("committed on main\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")
            # Simulate origin/main ref holding remote_only.txt while local working tree deleted it.
            _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            (repo / "remote_only.txt").unlink()

            r_local = resolve_file_3state(repo, "local.txt", git_ref="origin/main")
            self.assertEqual(r_local["state"], "local")
            self.assertTrue(r_local["local_present"])
            self.assertTrue(r_local["git_present"])

            r_ref = resolve_file_3state(repo, "remote_only.txt", git_ref="origin/main")
            self.assertEqual(r_ref["state"], "git_ref")
            self.assertFalse(r_ref["local_present"])
            self.assertTrue(r_ref["git_present"])

            txt, src = read_text_3state(repo, "remote_only.txt", git_ref="origin/main")
            self.assertEqual(src, "origin/main")
            self.assertEqual(txt.strip(), "committed on main")

            r_miss = resolve_file_3state(repo, "nope.txt", git_ref="origin/main")
            self.assertEqual(r_miss["state"], "missing")

            summary = check_artifacts_3state(
                repo,
                ["local.txt", "remote_only.txt", "nope.txt"],
                git_ref="origin/main",
            )
            self.assertEqual(summary["counts"], {"local": 1, "git_ref": 1, "missing": 1})
            self.assertEqual(summary["drift_items"], ["remote_only.txt"])
            self.assertIsNotNone(summary["warning"])

            with self.assertRaises(ValueError):
                resolve_file_3state(repo, "../escape.txt")

            rc = cli_main(
                [
                    "eval-4060",
                    "--repo",
                    str(repo),
                    "--stages",
                    '{"s1":80}',
                    "--edges",
                    '{"e1":60}',
                    "--check-path",
                    "local.txt",
                    "--check-path",
                    "remote_only.txt",
                ]
            )
            self.assertEqual(rc, 0)

    def test_gtm_bridge_preserves_nulls(self) -> None:
        empty = summarize_gtm_bridge({})
        self.assertEqual(empty["status"], "awaiting_telemetry")
        self.assertIsNone(empty["pipeline_value"])
        self.assertEqual(empty["measured_fields"], "0/4")

        partial = summarize_gtm_bridge({"qualified_leads": 5, "pipeline_value": "125000"})
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["pipeline_value"], "125000.00")

        with self.assertRaises(ValueError):
            summarize_gtm_bridge({"pipeline_value": 12.34})

    def test_audit_bus_ingest_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bus = UnifiedAuditBus(pathlib.Path(tmp) / "audit")
            bus.ingest_report(
                source="legal_avoidance",
                event_type="drift_check",
                report={"schema_version": "v1", "ok": True, "drifted_count": 0},
            )
            bus.ingest_report(
                source="flywheel",
                event_type="eval_4060",
                report={"schema_version": "v1", "ok": False, "composite_score": 68},
            )
            summary = bus.export_snapshot_summary()
            self.assertTrue(summary["ledger_valid"])
            self.assertEqual(summary["entries"], 2)
            self.assertEqual(summary["sources"], {"flywheel": 1, "legal_avoidance": 1})


if __name__ == "__main__":
    unittest.main()
