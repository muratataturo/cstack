"""Tests for cstack.dev workbench engine (v0.3.0)."""

from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile
import unittest

from cstack.cli import main as cli_main
from cstack.dev import (
    AgentRouter,
    AutonomyController,
    SessionStore,
    WorktreeManager,
    build_exact_head_receipt,
    check_diff_policy,
    scrub_env,
)


def _init_temp_git_repo(path: pathlib.Path) -> None:
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "tester"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "tester@example.test"],
        check=True,
        capture_output=True,
    )
    (path / "app").mkdir()
    (path / "app" / "main.py").write_text("VALUE = 1\n", encoding="utf-8")
    (path / "README.md").write_text("# temp\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "init"], check=True, capture_output=True)


class TestDevWorkbench(unittest.TestCase):
    def test_scrub_env_strips_secrets_and_cloud_vars(self) -> None:
        cleaned = scrub_env(
            {
                "PATH": "/usr/bin",
                "GITHUB_TOKEN": "ghp_secret",
                "CSTACK_HUMAN_TOKEN": "abc",
                "OPENAI_API_KEY": "sk-test",
                "CUSTOM_PASSWORD": "pw",
                "SAFE_FLAG": "1",
            }
        )
        self.assertIn("PATH", cleaned)
        self.assertIn("SAFE_FLAG", cleaned)
        self.assertNotIn("GITHUB_TOKEN", cleaned)
        self.assertNotIn("CSTACK_HUMAN_TOKEN", cleaned)
        self.assertNotIn("OPENAI_API_KEY", cleaned)
        self.assertNotIn("CUSTOM_PASSWORD", cleaned)

    def test_diff_policy_scope_and_line_cap(self) -> None:
        bad = check_diff_policy(["app/main.py", "secrets/key.txt"], 500, allowed_prefixes=["app"], max_lines=100)
        self.assertFalse(bad["ok"])
        self.assertTrue(any("max_lines" in v for v in bad["violations"]))
        self.assertTrue(any("out_of_scope_file:secrets/key.txt" in v for v in bad["violations"]))

        good = check_diff_policy(["app/main.py"], 12, allowed_prefixes=["app"], max_lines=100)
        self.assertTrue(good["ok"])

    def test_worktree_lifecycle_diff_and_red_test_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp) / "repo"
            _init_temp_git_repo(repo)
            mgr = WorktreeManager(repo)
            wt = mgr.create("task-01", detached=True)
            self.assertTrue(wt.is_dir())

            # Red test fails before change.
            red = mgr.run_red_test_gate(
                "task-01",
                [sys.executable, "-B", "-c", "import app.main; assert app.main.VALUE == 2"],
                expect_red=True,
            )
            self.assertTrue(red["ok"])

            # Edit allowed file and verify green.
            (wt / "app" / "main.py").write_text("VALUE = 2\n", encoding="utf-8")
            diff_ok = mgr.inspect_diff("task-01", allowed_prefixes=["app"], max_lines=50)
            self.assertTrue(diff_ok["ok"])
            green = mgr.run_red_test_gate(
                "task-01",
                [sys.executable, "-B", "-c", "import app.main; assert app.main.VALUE == 2"],
                expect_red=False,
            )
            self.assertTrue(green["ok"])

            # Out-of-scope file blocked.
            (wt / "README.md").write_text("unauthorized\n", encoding="utf-8")
            diff_bad = mgr.inspect_diff("task-01", allowed_prefixes=["app"], max_lines=50)
            self.assertFalse(diff_bad["ok"])

            mgr.remove("task-01")
            self.assertFalse(wt.exists())

    def test_router_sessions_autonomy_and_exact_head_receipt(self) -> None:
        router = AgentRouter()
        probed = router.probe()
        names = {p["name"] for p in probed}
        self.assertTrue({"pi", "codex", "claude", "hermes", "opencode", "agy", "mock"}.issubset(names))
        run_res = router.run(backend="mock", prompt="implement check", cwd=".")
        self.assertTrue(run_res["ok"])

        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            store = SessionStore(tpath / "sessions.sqlite")
            try:
                store.create(session_id="s-author", task_id="task-1", backend="mock", objective="Build parser")
                store.append_log("s-author", "started task")
                updated = store.checkpoint(
                    "s-author",
                    status="ready",
                    progress="tests passing",
                    unknowns="none",
                    next_action="independent verify",
                )
                self.assertEqual(updated["status"], "ready")
                self.assertEqual(len(updated["logs"]), 1)
            finally:
                store.close()

            ctrl = AutonomyController(tpath / "rt")
            self.assertTrue(ctrl.can_dispatch(active_count=0, tasks_today=0)["allowed"])
            ctrl.engage_stop("manual_pause")
            self.assertFalse(ctrl.can_dispatch(active_count=0, tasks_today=0)["allowed"])
            ctrl.clear_stop()
            self.assertFalse(ctrl.verify_independence(author_session="s1", verifier_session="s1")["ok"])
            self.assertTrue(ctrl.verify_independence(author_session="s1", verifier_session="s2")["ok"])

            repo = tpath / "repo"
            _init_temp_git_repo(repo)
            receipt = build_exact_head_receipt(repo, commands=[[sys.executable, "-c", "print('ok')"]])
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["schema_version"], "cstack.ci-receipt/v1")
            self.assertEqual(len(receipt["head"]), 40)

    def test_dev_cli_smoke(self) -> None:
        self.assertEqual(cli_main(["agent", "probe"]), 0)
        self.assertEqual(cli_main(["agent", "run", "--backend", "mock", "--prompt", "hi"]), 0)


if __name__ == "__main__":
    unittest.main()
