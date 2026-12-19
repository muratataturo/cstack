"""End-to-end HTTP tests for live workbench worktree API, independent verify, and SSE logs (v0.15.0)."""

from __future__ import annotations

import json
import pathlib
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request

from cstack.dev import AutonomyController, SessionStore
from cstack.gateway import CstackGateway
from cstack.kernel import Bus, DecisionLedger, init_workspace


def _init_git(path: pathlib.Path) -> None:
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "t"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@example.test"], check=True, capture_output=True)
    (path / "app.py").write_text("X = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "init"], check=True, capture_output=True)


class TestWorkbenchAPI(unittest.TestCase):
    def test_worktree_run_logs_stop_and_independent_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp) / "repo"
            ws.mkdir()
            _init_git(ws)
            policy = init_workspace(ws, company_id="wb-test", name="WB Test")
            db = ws / ".runtime" / "company.sqlite"
            bus = Bus(db)
            sessions = SessionStore(db)
            ledger = DecisionLedger(ws / ".runtime" / "decisions.jsonl")
            autonomy = AutonomyController(ws / ".runtime")
            gw = CstackGateway(
                policy=policy,
                bus=bus,
                ledger=ledger,
                sessions=sessions,
                autonomy=autonomy,
                host="127.0.0.1",
                port=0,
                repo_root=ws,
                pairing_code="wb-pair",
                allow_live_agents=False,
            )
            port = gw.start_background()
            base = f"http://127.0.0.1:{port}"
            try:
                # Pair
                req = urllib.request.Request(
                    base + "/api/pair",
                    data=json.dumps({"code": "wb-pair"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as resp:
                    pd = json.loads(resp.read().decode())
                    cookie = resp.headers.get("Set-Cookie", "").split(";", 1)[0]
                hdr = {"Cookie": cookie, "X-Cstack-Session": pd["session_proof"], "Content-Type": "application/json"}

                def post(path: str, payload: dict[str, object]) -> dict[str, object]:
                    r = urllib.request.Request(base + path, data=json.dumps(payload).encode(), headers=hdr, method="POST")
                    with urllib.request.urlopen(r) as rp:
                        return json.loads(rp.read().decode())

                # 1. Create worktree, inspect diff, run mock task
                wt = post("/api/workbench/worktree/create", {"task_id": "wt-101"})
                self.assertTrue(wt["ok"])
                diff = post("/api/workbench/worktree/diff", {"task_id": "wt-101", "allowed_prefixes": ["app.py"], "max_lines": 50})
                self.assertTrue(diff["ok"])

                # 2. Live non-mock backend blocked without allow_live_agents
                with self.assertRaises(urllib.error.HTTPError) as ctx_live:
                    post("/api/workbench/run", {"backend": "pi", "prompt": "hi"})
                self.assertEqual(ctx_live.exception.code, 403)

                # 3. Mock run succeeds and emits SSE logs
                run = post("/api/workbench/run", {"backend": "mock", "prompt": "build feature", "session_id": "s-auth-1"})
                self.assertTrue(run["ok"])
                with urllib.request.urlopen(
                    urllib.request.Request(base + "/api/workbench/logs?session_id=s-auth-1", headers=hdr)
                ) as rp:
                    sse = rp.read().decode()
                self.assertIn("event: log", sse)
                self.assertIn("dispatch backend=mock", sse)

                # 4. Self-verification blocked; independent verifier succeeds
                with self.assertRaises(urllib.error.HTTPError) as ctx_self:
                    post("/api/workbench/verify", {"author_session": "s-auth-1", "verifier_session": "s-auth-1"})
                self.assertEqual(ctx_self.exception.code, 409)
                ver = post("/api/workbench/verify", {"author_session": "s-auth-1", "verifier_session": "s-ver-2"})
                self.assertTrue(ver["ok"])

                # 5. STOP latch blocks new run
                post("/api/autonomy/toggle", {"stop": True, "reason": "test"})
                with self.assertRaises(urllib.error.HTTPError) as ctx_stop:
                    post("/api/workbench/run", {"backend": "mock", "prompt": "blocked"})
                self.assertEqual(ctx_stop.exception.code, 409)

                # 6. Cleanup worktree
                rm = post("/api/workbench/worktree/remove", {"task_id": "wt-101"})
                self.assertTrue(rm["ok"])
            finally:
                gw.stop()
                sessions.close()
                bus.close()


if __name__ == "__main__":
    unittest.main()
