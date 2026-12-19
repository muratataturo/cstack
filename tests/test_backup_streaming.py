"""Tests for encrypted SQLite backup DR drills and incremental live log streaming (v0.17.0)."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
import urllib.request

from cstack.dev import AgentRouter, AutonomyController, SessionStore
from cstack.gateway import CstackGateway
from cstack.kernel import Bus, DecisionLedger, decrypt_backup, encrypted_backup_and_verify, init_workspace


class TestBackupAndStreaming(unittest.TestCase):
    def test_encrypted_backup_dr_drill_and_wrong_passphrase_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            db = tpath / "company.sqlite"
            bus = Bus(db)
            bus.put_state("acct-1", {"stage": "s4_paid"})
            bus.close()

            pass_ok = "Correct-Horse-Battery-Staple-2026!"
            res = encrypted_backup_and_verify(db, tpath / "backups", passphrase=pass_ok)
            self.assertTrue(res["ok"])
            self.assertTrue(res["encrypted"])
            self.assertEqual(res["integrity_check"], "ok")
            enc_path = pathlib.Path(res["backup_path"])
            self.assertFalse(enc_path.read_bytes().startswith(b"SQLite format 3"))

            # Wrong passphrase fails closed.
            bad = decrypt_backup(enc_path, tpath / "bad.sqlite", passphrase="wrong-password-1234")
            self.assertFalse(bad["ok"])
            self.assertFalse((tpath / "bad.sqlite").exists())

            # Right passphrase decrypts and passes integrity check.
            good = decrypt_backup(enc_path, tpath / "good.sqlite", passphrase=pass_ok)
            self.assertTrue(good["ok"])
            self.assertEqual(good["integrity_check"], "ok")

    def test_stream_run_and_async_sse_follow(self) -> None:
        lines: list[tuple[str, str]] = []
        res = AgentRouter().stream_run(
            backend="mock",
            prompt="stream check",
            cwd=".",
            on_line=lambda lvl, line: lines.append((lvl, line)),
        )
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(len(lines), 3)

        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp) / "ws"
            policy = init_workspace(ws, company_id="stream-test", name="Stream Test")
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
                pairing_code="st-pair",
            )
            port = gw.start_background()
            base = f"http://127.0.0.1:{port}"
            try:
                pair_req = urllib.request.Request(
                    base + "/api/pair",
                    data=json.dumps({"code": "st-pair"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(pair_req) as rp:
                    pd = json.loads(rp.read().decode())
                    cookie = rp.headers.get("Set-Cookie", "").split(";", 1)[0]
                hdr = {"Cookie": cookie, "X-Cstack-Session": pd["session_proof"], "Content-Type": "application/json"}

                run_req = urllib.request.Request(
                    base + "/api/workbench/run",
                    data=json.dumps({"backend": "mock", "prompt": "async demo", "session_id": "s-async-1", "async_run": True}).encode(),
                    headers=hdr,
                    method="POST",
                )
                with urllib.request.urlopen(run_req) as rp:
                    self.assertEqual(rp.status, 202)
                    self.assertTrue(json.loads(rp.read().decode())["async"])

                with urllib.request.urlopen(
                    urllib.request.Request(base + "/api/workbench/logs?session_id=s-async-1&follow=1&after_id=0", headers=hdr)
                ) as rp:
                    sse = rp.read().decode()
                self.assertIn("id: ", sse)
                self.assertIn("event: log", sse)
                self.assertIn("event: status", sse)
                self.assertIn("event: end", sse)
                self.assertIn("completed dry-run verification", sse)
            finally:
                gw.stop()
                sessions.close()
                bus.close()


if __name__ == "__main__":
    unittest.main()
