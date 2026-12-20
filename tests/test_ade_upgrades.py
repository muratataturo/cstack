"""Tests for ADE v0.18 workbench upgrades, batch SoD approvals, and hybrid verify (v0.26.0)."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

from cstack.dev import AutonomyController, SessionStore, evaluate_hybrid_verify
from cstack.gateway import CstackGateway
from cstack.kernel import Bus, DecisionLedger, KernelEngine, Policy

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestAdeUpgrades(unittest.TestCase):
    def test_hybrid_verify_rules_sod_and_decimal_costs(self) -> None:
        # Rule a: strict consensus requires both primary and verifier.
        ra_fail = evaluate_hybrid_verify(
            author_model="model-a",
            verifier_model="model-b",
            primary_passed=True,
            verifier_passed=False,
            primary_cost="0.1200",
            verifier_cost="0.0800",
            merge_rule="a",
        )
        self.assertFalse(ra_fail["verdict_passed"])
        self.assertEqual(ra_fail["costs"]["total"], "0.2000")

        ra_ok = evaluate_hybrid_verify(
            author_model="model-a",
            verifier_model="model-b",
            primary_passed=True,
            verifier_passed=True,
            merge_rule="a",
        )
        self.assertTrue(ra_ok["verdict_passed"])
        self.assertIsNone(ra_ok["costs"]["total"])

        # Rule b: verifier override trusts independent verifier.
        rb = evaluate_hybrid_verify(
            author_model="model-a",
            verifier_model="model-b",
            primary_passed=False,
            verifier_passed=True,
            primary_cost="0.05",
            verifier_cost="0.025",
            merge_rule="b",
        )
        self.assertTrue(rb["verdict_passed"])
        self.assertEqual(rb["costs"]["total"], "0.0750")

        # Same model violates SoD.
        sod_bad = evaluate_hybrid_verify(
            author_model="model-a",
            verifier_model="model-a",
            primary_passed=True,
            verifier_passed=True,
        )
        self.assertFalse(sod_bad["verdict_passed"])
        self.assertFalse(sod_bad["sod_ok"])

        # Missing verifier fails closed.
        missing = evaluate_hybrid_verify(
            author_model="model-a",
            verifier_model="model-b",
            primary_passed=True,
            verifier_passed=None,
        )
        self.assertFalse(missing["verdict_passed"])

        with self.assertRaises(ValueError):
            evaluate_hybrid_verify(
                author_model="model-a",
                verifier_model="model-b",
                primary_passed=True,
                verifier_passed=True,
                primary_cost=0.1,
            )

    def test_workbench_comments_tasks_and_batch_sod_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            policy = Policy.load(REPO_ROOT / "packs" / "minimal-saas")
            bus = Bus(tpath / "company.sqlite")
            engine = KernelEngine(bus, policy)
            ledger = DecisionLedger(tpath / "decisions.jsonl")
            sessions = SessionStore(tpath / "sessions.sqlite")
            autonomy = AutonomyController(tpath)

            sessions.create(session_id="s-rev", task_id="t-1", backend="mock", objective="Check review panel")
            r1 = engine.apply(
                {"kind": "approval.requested", "entity_id": "g-1", "payload": {"action": "close", "reason": "ok"}},
                role="human",
            )
            r2 = engine.apply(
                {"kind": "approval.requested", "entity_id": "g-2", "payload": {"action": "strategy", "reason": "self"}},
                role="human",
            )
            ap1 = bus.connection.execute("SELECT id FROM approvals WHERE entity_id = 'g-1'").fetchone()[0]
            ap2 = bus.connection.execute("SELECT id FROM approvals WHERE entity_id = 'g-2'").fetchone()[0]
            # Force second approval requester == approver ("operator") to verify per-item SoD.
            bus.connection.execute("UPDATE approvals SET requester = 'operator' WHERE id = ?", (ap2,))

            gw = CstackGateway(
                policy=policy,
                bus=bus,
                ledger=ledger,
                sessions=sessions,
                autonomy=autonomy,
                host="127.0.0.1",
                port=0,
                demo_mode=True,
                pairing_code="test-pair-code",
            )
            port = gw.start_background()
            try:
                cj = CookieJar()
                opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
                base = f"http://127.0.0.1:{port}"

                def call(method: str, path: str, payload: dict | None = None, proof: str = "") -> tuple[int, dict]:
                    data = json.dumps(payload).encode("utf-8") if payload is not None else None
                    headers = {"Content-Type": "application/json"}
                    if proof:
                        headers["X-Cstack-Session"] = proof
                    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
                    try:
                        with opener.open(req) as resp:
                            return resp.status, json.loads(resp.read().decode("utf-8"))
                    except urllib.error.HTTPError as exc:
                        return exc.code, json.loads(exc.read().decode("utf-8"))

                st, pair = call("POST", "/api/pair", {"code": "test-pair-code"})
                self.assertEqual(st, 200)
                proof = pair["session_proof"]

                # Batch decide: ap1 approved, ap2 blocked by SoD (requester == approver).
                st, batch = call(
                    "POST",
                    "/api/approvals/batch_decide",
                    {"approval_ids": [ap1, ap2], "decision": "approved", "approver": "operator"},
                    proof=proof,
                )
                self.assertEqual(st, 409)
                self.assertEqual(batch["succeeded"], 1)
                self.assertEqual(batch["total"], 2)

                # Inline diff comment add -> list -> resolve.
                st, c_add = call(
                    "POST",
                    "/api/workbench/comments/add",
                    {"session_id": "s-rev", "file_path": "src/app.py", "line_no": 42, "body": "Check null guard"},
                    proof=proof,
                )
                self.assertEqual(st, 200)
                cid = c_add["comment"]["id"]
                st, c_list = call("GET", "/api/workbench/comments?session_id=s-rev", proof=proof)
                self.assertEqual(len(c_list["comments"]), 1)
                st, c_res = call("POST", "/api/workbench/comments/resolve", {"comment_id": cid, "resolved": True}, proof=proof)
                self.assertTrue(c_res["comment"]["resolved"])

                # Task checklist add -> toggle -> snapshot counts.
                st, t_add = call("POST", "/api/workbench/tasks/add", {"session_id": "s-rev", "title": "Run guard"}, proof=proof)
                tid = t_add["task"]["id"]
                st, t_tog = call("POST", "/api/workbench/tasks/toggle", {"task_id": tid, "done": True}, proof=proof)
                self.assertTrue(t_tog["task"]["done"])

                st, snap = call("GET", "/api/snapshot", proof=proof)
                self.assertEqual(st, 200)
                s_item = next(s for s in snap["workbench"]["sessions"] if s["session_id"] == "s-rev")
                self.assertEqual(s_item["task_counts"], {"done": 1, "total": 1})
                self.assertEqual(s_item["open_comment_count"], 0)
            finally:
                gw.stop()
                sessions.close()
                bus.close()


if __name__ == "__main__":
    unittest.main()
