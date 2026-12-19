"""Tests for cstack.gateway auth, loopback HTTP/SSE API, and UI contracts (v0.4.0)."""

from __future__ import annotations

import json
import pathlib
import re
import unittest
import urllib.error
import urllib.request

from cstack.gateway import CstackGateway, build_demo_runtime

UI_DIR = pathlib.Path(__file__).resolve().parents[1] / "src" / "cstack" / "gateway" / "ui"

EMOJI_RE = re.compile(
    "["
    "\U0001f300-\U0001f5ff"
    "\U0001f600-\U0001f64f"
    "\U0001f680-\U0001f6ff"
    "\U0001f900-\U0001f9ff"
    "\U0001fa70-\U0001faff"
    "\u2600-\u26ff"
    "\u2700-\u27bf"
    "]"
)


class TestGatewayAndUI(unittest.TestCase):
    def test_refuses_non_loopback_bind(self) -> None:
        rt = build_demo_runtime()
        try:
            with self.assertRaises(ValueError):
                CstackGateway(
                    policy=rt.policy,
                    bus=rt.bus,
                    ledger=rt.ledger,
                    sessions=rt.sessions,
                    autonomy=rt.autonomy,
                    host="0.0.0.0",
                )
        finally:
            rt.close()

    def test_ui_assets_zero_emoji_and_no_inner_html(self) -> None:
        for fname in ("index.html", "styles.css", "app.js"):
            text = (UI_DIR / fname).read_text(encoding="utf-8")
            self.assertIsNone(EMOJI_RE.search(text), f"emoji found in {fname}")
            if fname == "app.js":
                self.assertNotIn("innerHTML", text)
                self.assertNotIn('style:', text)
                self.assertNotIn('style"', text)
            if fname == "index.html":
                self.assertNotIn('style="', text)

    def test_dual_factor_auth_snapshot_sse_and_mutations(self) -> None:
        rt = build_demo_runtime()
        demand_token = "t" * 40
        gw = CstackGateway(
            policy=rt.policy,
            bus=rt.bus,
            ledger=rt.ledger,
            sessions=rt.sessions,
            autonomy=rt.autonomy,
            host="127.0.0.1",
            port=0,
            metrics=rt.metrics,
            demo_mode=False,
            role_tokens={"demand": demand_token},
            pairing_code="pair-secret-1",
        )
        port = gw.start_background()
        base = f"http://127.0.0.1:{port}"
        try:
            # 1. Static UI serves strict CSP.
            with urllib.request.urlopen(base + "/") as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))
                self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

            # 2. Unauthenticated snapshot rejected.
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/api/snapshot")
            self.assertEqual(ctx.exception.code, 401)

            # 3. Pair once; code cannot be reused in non-demo mode.
            pair_req = urllib.request.Request(
                base + "/api/pair",
                data=json.dumps({"code": "pair-secret-1"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(pair_req) as resp:
                pair_data = json.loads(resp.read().decode("utf-8"))
                set_cookie = resp.headers.get("Set-Cookie", "")
            self.assertTrue(pair_data["ok"])
            self.assertIn("HttpOnly", set_cookie)
            self.assertIn("SameSite=Strict", set_cookie)
            cookie_kv = set_cookie.split(";", 1)[0]
            proof = pair_data["session_proof"]

            with self.assertRaises(urllib.error.HTTPError) as ctx_reuse:
                urllib.request.urlopen(pair_req)
            self.assertEqual(ctx_reuse.exception.code, 401)

            # 4. Cookie alone OR header alone rejected.
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(urllib.request.Request(base + "/api/snapshot", headers={"Cookie": cookie_kv}))
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(
                    urllib.request.Request(base + "/api/snapshot", headers={"X-Cstack-Session": proof})
                )

            # 5. Both factors succeed for snapshot and SSE stream.
            auth_headers = {"Cookie": cookie_kv, "X-Cstack-Session": proof, "Content-Type": "application/json"}
            with urllib.request.urlopen(urllib.request.Request(base + "/api/snapshot", headers=auth_headers)) as resp:
                snap = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(snap["flywheel"]["pickups"][0]["rank"], 1)
            self.assertTrue(snap["ledger"]["ok"])
            self.assertIn("goal_loop", snap)
            self.assertIn("backbone", snap)
            self.assertIn("corporate_ops", snap)
            self.assertIn("resilience", snap)
            self.assertIn("trust_pack", snap)
            self.assertIsNone(snap["resilience"]["gtm_pipeline"]["total"])
            self.assertEqual(snap["backbone"]["audit_bus"]["entries"], 1)
            self.assertEqual(snap["backbone"]["steering"]["topics_count"], 2)

            with urllib.request.urlopen(urllib.request.Request(base + "/api/stream", headers=auth_headers)) as resp:
                stream_body = resp.read().decode("utf-8")
            self.assertTrue(stream_body.startswith("event: snapshot\ndata: "))

            # 6. Toggle STOP latch (blocks workbench run), then resume and run mock prompt.
            stop_req = urllib.request.Request(
                base + "/api/autonomy/toggle",
                data=json.dumps({"stop": True, "reason": "test"}).encode("utf-8"),
                headers=auth_headers,
                method="POST",
            )
            with urllib.request.urlopen(stop_req) as resp:
                self.assertTrue(json.loads(resp.read().decode("utf-8"))["stopped"])

            blocked_req = urllib.request.Request(
                base + "/api/workbench/run",
                data=json.dumps({"backend": "mock", "prompt": "verify gate"}).encode("utf-8"),
                headers=auth_headers,
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_stop:
                urllib.request.urlopen(blocked_req)
            self.assertEqual(ctx_stop.exception.code, 409)

            resume_req = urllib.request.Request(
                base + "/api/autonomy/toggle",
                data=json.dumps({"stop": False}).encode("utf-8"),
                headers=auth_headers,
                method="POST",
            )
            with urllib.request.urlopen(resume_req) as resp:
                self.assertFalse(json.loads(resp.read().decode("utf-8"))["stopped"])

            run_req = urllib.request.Request(
                base + "/api/workbench/run",
                data=json.dumps({"backend": "mock", "prompt": "verify gate"}).encode("utf-8"),
                headers=auth_headers,
                method="POST",
            )
            with urllib.request.urlopen(run_req) as resp:
                self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

            # 7. Role-bound bearer ingress enforces role token ownership.
            ev_req = urllib.request.Request(
                base + "/api/events/demand",
                data=json.dumps({"kind": "lead.captured", "entity_id": "gw-lead-1"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {demand_token}"},
                method="POST",
            )
            with urllib.request.urlopen(ev_req) as resp:
                self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

            bad_ev_req = urllib.request.Request(
                base + "/api/events/delivery",
                data=json.dumps({"kind": "delivery.spec_ready", "entity_id": "gw-t-1"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {demand_token}"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_role:
                urllib.request.urlopen(bad_ev_req)
            self.assertEqual(ctx_role.exception.code, 403)
        finally:
            gw.stop()
            rt.close()


if __name__ == "__main__":
    unittest.main()
