"""Loopback-only (127.0.0.1) HTTP + SSE gateway serving the cognitive cockpit & dev workbench."""

from __future__ import annotations

import hmac
import json
import os
import pathlib
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Mapping, Optional
from urllib.parse import parse_qs, urlparse

from cstack import __version__
from cstack.backbone import PolicyHarness, SteeringLedger, UnifiedAuditBus
from cstack.dev import AgentRouter, AutonomyController, SessionStore, WorktreeManager
from cstack.factories import audit_corporate_ops, audit_resilience, build_trust_pack
from cstack.factory import (
    ImprovementStore,
    assess_handoff_health,
    build_dlq_cards,
    derive_metrics_from_db,
    evaluate_flywheel,
    propose_l2l_transition,
)
from cstack.flywheel import (
    build_cognitive_diagnosis,
    check_artifacts_3state,
    check_eval_source_hygiene,
    evaluate_stage_edge_score,
    run_executive_goal_loop,
)
from cstack.governance import (
    build_self_improvement_lessons,
    environment_policy,
    summarize_model_telemetry,
)
from cstack.factory.delivery_factory import DELIVERY_STAGES
from cstack.factory.demand import DEMAND_STAGES
from cstack.gateway.auth import COOKIE_NAME, PROOF_HEADER, PairingAuth
from cstack.kernel import (
    Bus,
    ContractError,
    DecisionLedger,
    KernelEngine,
    OutboxDispatcher,
    PermissionDeniedError,
    Policy,
)

UI_DIR = pathlib.Path(__file__).resolve().parent / "ui"

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


def build_snapshot(
    *,
    policy: Policy,
    bus: Bus,
    ledger: DecisionLedger,
    sessions: SessionStore,
    autonomy: AutonomyController,
    metrics: Optional[Mapping[str, Any]] = None,
    repo_root: Optional[pathlib.Path] = None,
    demo_mode: bool = False,
) -> dict[str, Any]:
    """Assemble full cockpit + workbench JSON snapshot."""
    fw_spec_path = policy.root / "factories" / "flywheel.json"
    if fw_spec_path.is_file():
        fw_spec = json.loads(fw_spec_path.read_text(encoding="utf-8"))
    else:
        fw_spec = {"stages": [], "edges": [], "gates": []}

    events = bus.list_events(limit=40)
    approvals = bus.list_approvals()
    outbox = bus.list_outbox(limit=80)
    locks = sorted(
        {
            lk
            for ev in events
            for lk in ev.get("response", {}).get("locks", [])
        }
    )
    derived = derive_metrics_from_db(bus, ledger=ledger)
    effective_metrics: dict[str, Any] = dict(derived)
    if metrics:
        for k, v in metrics.items():
            if v is not None:
                effective_metrics[k] = v
    fw = evaluate_flywheel(fw_spec, effective_metrics, locks=locks)
    health = assess_handoff_health(bus)
    transition = propose_l2l_transition(current_level="L2_SOFT_GATE", health=health, clean_windows=2)
    dlq_cards = build_dlq_cards(bus)
    handoffs = bus.list_handoffs(limit=40)
    journal = bus.list_journal(limit=40)
    improvements = ImprovementStore(bus).snapshot()

    ledger_ok, ledger_err, ledger_count = ledger.verify()
    ledger_entries = list(reversed(ledger.read_all()[-20:]))

    # Backbone: Policy Harness + Unified Audit Bus + Steering Ledger.
    harness = PolicyHarness(
        ledger=ledger,
        promotions_path=policy.root / ".runtime" / "policy_promotions.json",
    )
    policy_eval = harness.evaluate(
        {
            "pii_findings": [],
            "forbidden_deps": [],
            "pricing_hash_match": True,
            "economics_ok": (
                effective_metrics.get("gross_margin") is None
                or float(effective_metrics["gross_margin"]) >= float(policy.unit_economics.get("min_gross_margin", "0.70"))
            ),
            "ui_emoji_found": False,
            "sod_ok": effective_metrics.get("sod_violations") in (None, "0"),
            "auto_deploy": False,
            "fixed_cost_hygiene_ok": True,
        }
    )
    policy_promotions = harness.promotion_status()
    audit_bus = UnifiedAuditBus(policy.root / ".runtime" / "audit_bus")
    audit_ok, audit_err, audit_count = audit_bus.ledger.verify()
    steering_dir = policy.root / "steering"
    steering_status = SteeringLedger(steering_dir).check_all()

    # F2 Corporate Ops, F3 Executive Resilience, F5 Trust Pack (loaded from optional workspace files).
    def _load_opt_json(rel: str) -> dict[str, Any]:
        p = policy.root / rel
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    ops_cfg = _load_opt_json("factories/corporate_ops.json")
    corp_ops = audit_corporate_ops(
        deliverables=ops_cfg.get("deliverables", []),
        recurring_costs=ops_cfg.get("recurring_costs", []),
        monthly_cost_cap=ops_cfg.get("monthly_cost_cap"),
    )
    res_cfg = _load_opt_json("factories/resilience.json")
    resilience = audit_resilience(
        statutory_items=res_cfg.get("statutory_items", []),
        gtm_pipeline_values=res_cfg.get("gtm_pipeline_values"),
        risks=res_cfg.get("risks", []),
        dilution_input=res_cfg.get("dilution_input"),
    )
    tp_cfg = _load_opt_json("governance/trust_controls.json")
    trust_pack = build_trust_pack(
        organization=str(policy.company.get("name") or policy.company.get("id")),
        domains=tp_cfg.get("domains", {"software": [{"id": "sod", "status": "pass" if policy_eval["ok"] else "fail"}]}),
        security_receipt_valid=bool(tp_cfg.get("security_receipt_valid", True)),
        ledger_valid=ledger_ok,
    )

    # L1 40/60 evaluation derived strictly from measured flywheel stage/gate ratios.
    stage_scores: dict[str, int | None] = {}
    for st in fw["stages"]:
        g_cnt = int(st["gate_count"])
        stage_scores[st["id"]] = round((int(st["passed"]) / g_cnt) * 100) if g_cnt > 0 else None
    edge_scores: dict[str, int | None] = {}
    for ed in fw["edges"]:
        ek = f"{ed['from']}->{ed['to']}"
        src_s = stage_scores.get(ed["from"])
        dst_s = stage_scores.get(ed["to"])
        edge_scores[ek] = round((src_s + dst_s) / 2) if (src_s is not None and dst_s is not None) else None
    l1_40_60 = evaluate_stage_edge_score(
        stages=stage_scores,
        edges=edge_scores,
        gates=[
            {"status": "closed" if g["status"] == "pass" else "blocked" if g["status"] == "fail" else "unmeasured"}
            for g in fw["gates"]
        ],
    )
    eval_hygiene = check_eval_source_hygiene(repo_root or policy.root)

    goal_cfg = _load_opt_json("factories/goal.json")
    goal_loop = run_executive_goal_loop(
        goal=goal_cfg.get("goal", {"company_id": policy.company.get("id"), "horizon_years": 3}),
        gaps=goal_cfg.get(
            "gaps",
            [
                {"id": p["id"], "domain": p["stage"], "status": "open" if p["status"] == "fail" else "partial", "summary": p["action"]}
                for p in fw["pickups"]
            ],
        ),
        l1_eval=l1_40_60,
        backbone_status={
            "policy_ok": policy_eval["ok"],
            "unpromoted_decisions": policy_promotions.get("unpromoted_count", 0),
            "audit_bus_ok": audit_ok,
            "audit_bus_entries": audit_count,
            "steering_stall_rate": steering_status["stall_rate"],
        },
        factories={
            "F1_delivery": "integrated",
            "F2_corporate_ops": "integrated" if ops_cfg else "unintegrated",
            "F3_resilience": "integrated" if res_cfg else "unintegrated",
            "F4_sales": "integrated",
            "F5_trust_pack": "integrated",
            "F6_incident": "integrated",
            "F7_audit_bus": "integrated" if audit_count > 0 else "unintegrated",
        },
        eval_hygiene=eval_hygiene,
    )

    router = AgentRouter()
    worktrees: list[dict[str, str]] = []
    artifacts_3state: Optional[dict[str, Any]] = None
    if repo_root and (repo_root / ".git").exists():
        try:
            worktrees = WorktreeManager(repo_root).list()
        except Exception:  # noqa: BLE001
            worktrees = []
        try:
            artifacts_3state = check_artifacts_3state(
                repo_root,
                [
                    "src/cstack/governance/legal_avoidance.py",
                    "src/cstack/governance/incident_router.py",
                    "src/cstack/governance/retention.py",
                ],
                git_ref="origin/main",
            )
        except Exception:  # noqa: BLE001
            artifacts_3state = None

    telemetry_path = ledger.path.parent / "incident_telemetry.jsonl"
    inc_telemetry = summarize_model_telemetry(telemetry_path)
    inc_lessons = build_self_improvement_lessons(telemetry_path)
    env_name = "dev" if demo_mode else os.environ.get("CSTACK_ENV", "dev")
    ret_policy = environment_policy(env_name)
    mp09 = next((r for r in policy_eval.get("results", []) if r.get("rule_id") == "MP-09"), None)

    snapshot = {
        "version": __version__,
        "demo_mode": demo_mode,
        "policy": policy.summary(),
        "flywheel": fw,
        "approvals": approvals,
        "outbox": outbox,
        "events": events,
        "factories": {
            "demand_stages": list(DEMAND_STAGES),
            "delivery_stages": list(DELIVERY_STAGES),
            "locks": locks,
            "dlq_cards": dlq_cards,
            "handoffs": handoffs,
            "journal": journal,
        },
        "l2l": {
            "current_level": "L2_SOFT_GATE",
            "health": health,
            "transition": transition,
            "improvements": improvements,
        },
        "workbench": {
            "stopped": autonomy.is_stopped(),
            "backends": router.probe(),
            "sessions": sessions.list(limit=30),
            "worktrees": worktrees,
        },
        "ledger": {
            "ok": ledger_ok,
            "error": ledger_err,
            "count": ledger_count,
            "entries": ledger_entries,
        },
        "goal_loop": goal_loop,
        "backbone": {
            "policy_harness": policy_eval,
            "promotions": policy_promotions,
            "audit_bus": {
                "ok": audit_ok,
                "error": audit_err,
                "entries": audit_count,
                "type2": audit_bus.type2_status(),
            },
            "steering": steering_status,
        },
        "corporate_ops": corp_ops,
        "resilience": resilience,
        "trust_pack": trust_pack,
        "governance_runtime": {
            "mp_rule_count": policy_eval.get("rule_count", 0),
            "legal_avoidance_gate": {
                "rule_id": "MP-09",
                "ok": bool(mp09.get("ok")) if mp09 else True,
                "detail": str(mp09.get("detail", "manual_rule")) if mp09 else "not_evaluated",
            },
            "artifacts_3state": artifacts_3state,
            "retention_policy": ret_policy,
            "incident_telemetry": {
                **inc_telemetry,
                "lesson_count": len(inc_lessons),
                "lessons": inc_lessons,
            },
        },
    }
    snapshot["diagnosis"] = build_cognitive_diagnosis(snapshot)
    return snapshot


def _content_type_for(path: pathlib.Path) -> str:
    return {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".svg": "image/svg+xml",
        ".json": "application/json; charset=utf-8",
    }.get(path.suffix.lower(), "application/octet-stream")


class CstackGateway:
    """Loopback-only HTTP + SSE control plane server."""

    def __init__(
        self,
        *,
        policy: Policy,
        bus: Bus,
        ledger: DecisionLedger,
        sessions: SessionStore,
        autonomy: AutonomyController,
        host: str = "127.0.0.1",
        port: int = 8770,
        metrics: Optional[Mapping[str, Any]] = None,
        repo_root: Optional[pathlib.Path] = None,
        demo_mode: bool = False,
        allow_live_agents: bool = False,
        role_tokens: Optional[Mapping[str, str]] = None,
        pairing_code: Optional[str] = None,
    ) -> None:
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(f"gateway must bind to loopback only (refused host={host!r})")
        self.policy = policy
        self.bus = bus
        self.engine = KernelEngine(bus, policy)
        self.ledger = ledger
        self.sessions = sessions
        self.autonomy = autonomy
        self.metrics = dict(metrics or {})
        self.repo_root = repo_root
        self.demo_mode = demo_mode
        self.allow_live_agents = allow_live_agents
        self.auth = PairingAuth(pairing_code=pairing_code)
        self.role_tokens = dict(role_tokens or self._load_env_role_tokens())
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def _load_env_role_tokens() -> dict[str, str]:
        tokens: dict[str, str] = {}
        for key, val in os.environ.items():
            if key.startswith("CSTACK_") and key.endswith("_TOKEN") and len(val) >= 32:
                role = key[len("CSTACK_") : -len("_TOKEN")].lower()
                tokens[role] = val
        return tokens

    def snapshot(self) -> dict[str, Any]:
        return build_snapshot(
            policy=self.policy,
            bus=self.bus,
            ledger=self.ledger,
            sessions=self.sessions,
            autonomy=self.autonomy,
            metrics=self.metrics,
            repo_root=self.repo_root,
            demo_mode=self.demo_mode,
        )

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        gw = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_security_headers(self) -> None:
                self.send_header("Content-Security-Policy", CSP_HEADER)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")

            def _send_json(self, status: int, data: Any, *, extra_headers: Optional[list[tuple[str, str]]] = None) -> None:
                raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self._send_security_headers()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                for hk, hv in extra_headers or []:
                    self.send_header(hk, hv)
                self.end_headers()
                self.wfile.write(raw)

            def _read_json_body(self) -> dict[str, Any]:
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype != "application/json":
                    raise ContractError("Content-Type must be application/json")
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0 or length > 256 * 1024:
                    raise ContractError("invalid request body size")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ContractError("request body must be a JSON object")
                return data

            def _require_operator(self) -> bool:
                ok = gw.auth.verify(self.headers.get("Cookie"), self.headers.get(PROOF_HEADER))
                if not ok:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "pairing_required"})
                    return False
                return True

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                route = parsed.path

                if route == "/health":
                    self._send_json(HTTPStatus.OK, {"ok": True, "version": __version__, "demo_mode": gw.demo_mode})
                    return

                if route == "/api/mode":
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "version": __version__,
                            "demo_mode": gw.demo_mode,
                            "demo_pairing_code": gw.auth.pairing_code if gw.demo_mode else None,
                        },
                    )
                    return

                if route == "/api/snapshot":
                    if not self._require_operator():
                        return
                    self._send_json(HTTPStatus.OK, gw.snapshot())
                    return

                if route == "/api/workbench/comments":
                    if not self._require_operator():
                        return
                    qs = parse_qs(parsed.query)
                    sid = (qs.get("session_id") or [""])[0].strip()
                    if not sid:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing_session_id"})
                        return
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "comments": gw.sessions.list_diff_comments(sid)})
                    return

                if route == "/api/workbench/tasks":
                    if not self._require_operator():
                        return
                    qs = parse_qs(parsed.query)
                    sid = (qs.get("session_id") or [""])[0].strip()
                    if not sid:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing_session_id"})
                        return
                    self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "tasks": gw.sessions.list_tasks(sid)})
                    return

                if route == "/api/workbench/logs":
                    if not self._require_operator():
                        return
                    qs = parse_qs(parsed.query)
                    sid = (qs.get("session_id") or [""])[0].strip()
                    follow = (qs.get("follow") or ["0"])[0] in ("1", "true")
                    try:
                        after_id = int((qs.get("after_id") or ["0"])[0])
                    except ValueError:
                        after_id = 0
                    if not sid:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "session_id required"})
                        return
                    try:
                        session_data = gw.sessions.get(sid)
                    except ValueError as exc:
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
                        return

                    if not follow:
                        chunks: list[bytes] = []
                        for log_entry in gw.sessions.get_logs_since(sid, after_id=after_id):
                            ev_bytes = json.dumps(log_entry, ensure_ascii=False).encode("utf-8")
                            chunks.append(f"id: {log_entry['id']}\n".encode("ascii") + b"event: log\ndata: " + ev_bytes + b"\n\n")
                        st_bytes = json.dumps({"status": session_data["status"]}, ensure_ascii=False).encode("utf-8")
                        chunks.append(b"event: status\ndata: " + st_bytes + b"\n\n")
                        chunks.append(b"event: end\ndata: {\"ok\":true}\n\n")
                        body = b"".join(chunks)
                        self.send_response(HTTPStatus.OK)
                        self._send_security_headers()
                        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return

                    # Streaming cursor-based SSE tail until terminal state or timeout.
                    self.send_response(HTTPStatus.OK)
                    self._send_security_headers()
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    cursor = after_id
                    deadline = time.monotonic() + 15.0
                    terminal = {"ready", "verifying", "failed", "stopped"}
                    try:
                        while True:
                            new_logs = gw.sessions.get_logs_since(sid, after_id=cursor)
                            for entry in new_logs:
                                cursor = int(entry["id"])
                                ev_bytes = json.dumps(entry, ensure_ascii=False).encode("utf-8")
                                self.wfile.write(
                                    f"id: {cursor}\n".encode("ascii") + b"event: log\ndata: " + ev_bytes + b"\n\n"
                                )
                            cur_status = gw.sessions.get(sid)["status"]
                            if new_logs:
                                self.wfile.flush()
                            if cur_status in terminal or time.monotonic() >= deadline:
                                st_bytes = json.dumps({"status": cur_status}, ensure_ascii=False).encode("utf-8")
                                self.wfile.write(b"event: status\ndata: " + st_bytes + b"\n\n")
                                self.wfile.write(b"event: end\ndata: {\"ok\":true}\n\n")
                                self.wfile.flush()
                                break
                            time.sleep(0.1)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return

                if route == "/api/stream":
                    if not self._require_operator():
                        return
                    payload = json.dumps(gw.snapshot(), ensure_ascii=False).encode("utf-8")
                    body = b"event: snapshot\ndata: " + payload + b"\n\n"
                    self.send_response(HTTPStatus.OK)
                    self._send_security_headers()
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                # Serve static UI files from UI_DIR safely.
                rel = "index.html" if route == "/" else route.lstrip("/")
                if ".." in pathlib.PurePosixPath(rel).parts:
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden"})
                    return
                target = (UI_DIR / rel).resolve()
                if not str(target).startswith(str(UI_DIR.resolve())) or not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found"})
                    return
                raw = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self._send_security_headers()
                self.send_header("Content-Type", _content_type_for(target))
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                route = parsed.path

                try:
                    if route == "/api/pair":
                        body = self._read_json_body()
                        code = str(body.get("code", ""))
                        paired = gw.auth.pair(code, allow_reuse=gw.demo_mode)
                        if paired is None:
                            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "invalid_pairing_code"})
                            return
                        cookie_id, proof_token = paired
                        cookie_hdr = f"{COOKIE_NAME}={cookie_id}; HttpOnly; SameSite=Strict; Path=/"
                        self._send_json(
                            HTTPStatus.OK,
                            {"ok": True, "session_proof": proof_token},
                            extra_headers=[("Set-Cookie", cookie_hdr)],
                        )
                        return

                    if route.startswith("/api/events/"):
                        role = route[len("/api/events/") :].strip().lower()
                        auth_hdr = self.headers.get("Authorization") or ""
                        if not auth_hdr.startswith("Bearer "):
                            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "missing_bearer"})
                            return
                        supplied = auth_hdr[len("Bearer ") :].strip()
                        expected = gw.role_tokens.get(role)
                        if not expected or not hmac.compare_digest(supplied, expected):
                            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid_role_token"})
                            return
                        body = self._read_json_body()
                        res = gw.engine.apply(body, role=role)
                        self._send_json(HTTPStatus.OK, res)
                        return

                    if not self._require_operator():
                        return

                    if route == "/api/approvals/decide":
                        body = self._read_json_body()
                        res = gw.engine.decide_approval(
                            approval_id=str(body["approval_id"]),
                            decision=str(body["decision"]),
                            approver=str(body.get("approver", "operator")),
                            reason=str(body.get("reason", "")),
                        )
                        self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.CONFLICT, res)
                        return

                    if route == "/api/approvals/batch_decide":
                        body = self._read_json_body()
                        ids = list(body.get("approval_ids") or [])
                        decision = str(body.get("decision", ""))
                        approver = str(body.get("approver", "operator"))
                        reason = str(body.get("reason", "batch_decision"))
                        if not ids:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "empty_approval_ids"})
                            return
                        results: list[dict[str, Any]] = []
                        ok_count = 0
                        for aid in ids:
                            try:
                                r = gw.engine.decide_approval(
                                    approval_id=str(aid),
                                    decision=decision,
                                    approver=approver,
                                    reason=reason,
                                )
                                if r.get("ok"):
                                    ok_count += 1
                                results.append({"approval_id": str(aid), **r})
                            except (PermissionDeniedError, ContractError, ValueError) as exc:
                                results.append({"approval_id": str(aid), "ok": False, "error": type(exc).__name__, "message": str(exc)})
                        self._send_json(
                            HTTPStatus.OK if ok_count == len(ids) else HTTPStatus.CONFLICT,
                            {"ok": ok_count == len(ids), "succeeded": ok_count, "total": len(ids), "results": results},
                        )
                        return

                    if route == "/api/workbench/comments/add":
                        body = self._read_json_body()
                        c = gw.sessions.add_diff_comment(
                            str(body["session_id"]),
                            file_path=str(body.get("file_path", ".")),
                            line_no=int(body.get("line_no", 1)),
                            body=str(body["body"]),
                            author=str(body.get("author", "operator")),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "comment": c})
                        return

                    if route == "/api/workbench/comments/resolve":
                        body = self._read_json_body()
                        c = gw.sessions.resolve_diff_comment(int(body["comment_id"]), resolved=bool(body.get("resolved", True)))
                        self._send_json(HTTPStatus.OK, {"ok": True, "comment": c})
                        return

                    if route == "/api/workbench/tasks/add":
                        body = self._read_json_body()
                        t = gw.sessions.add_task(str(body["session_id"]), title=str(body["title"]))
                        self._send_json(HTTPStatus.OK, {"ok": True, "task": t})
                        return

                    if route == "/api/workbench/tasks/toggle":
                        body = self._read_json_body()
                        t = gw.sessions.toggle_task(int(body["task_id"]), done=bool(body.get("done", True)))
                        self._send_json(HTTPStatus.OK, {"ok": True, "task": t})
                        return

                    if route == "/api/outbox/override":
                        body = self._read_json_body()
                        res = gw.engine.override_outbox(
                            outbox_id=str(body["outbox_id"]),
                            reason=str(body.get("reason", "operator_override")),
                        )
                        self._send_json(HTTPStatus.OK, res)
                        return

                    if route == "/api/outbox/drain":
                        _ = self._read_json_body()
                        dispatcher = OutboxDispatcher(gw.bus, gw.policy)
                        stats = dispatcher.drain(lambda _item: None, limit=50)
                        self._send_json(HTTPStatus.OK, {"ok": True, "stats": stats})
                        return

                    if route == "/api/autonomy/toggle":
                        body = self._read_json_body()
                        if bool(body.get("stop")):
                            res = gw.autonomy.engage_stop(str(body.get("reason", "ui_stop")))
                        else:
                            res = gw.autonomy.clear_stop()
                        self._send_json(HTTPStatus.OK, {"ok": True, **res})
                        return

                    if route == "/api/workbench/worktree/create":
                        body = self._read_json_body()
                        if not gw.repo_root:
                            raise ContractError("repo_root not configured for worktree operations")
                        task_id = str(body["task_id"])
                        wt_path = WorktreeManager(gw.repo_root).create(task_id, detached=not bool(body.get("branch", False)))
                        self._send_json(HTTPStatus.OK, {"ok": True, "task_id": task_id, "path": str(wt_path)})
                        return

                    if route == "/api/workbench/worktree/diff":
                        body = self._read_json_body()
                        if not gw.repo_root:
                            raise ContractError("repo_root not configured for worktree operations")
                        task_id = str(body["task_id"])
                        allow = body.get("allowed_prefixes") or None
                        max_lines = int(body.get("max_lines", 400))
                        res = WorktreeManager(gw.repo_root).inspect_diff(task_id, allowed_prefixes=allow, max_lines=max_lines)
                        self._send_json(HTTPStatus.OK, res)
                        return

                    if route == "/api/workbench/worktree/remove":
                        body = self._read_json_body()
                        if not gw.repo_root:
                            raise ContractError("repo_root not configured for worktree operations")
                        task_id = str(body["task_id"])
                        WorktreeManager(gw.repo_root).remove(task_id)
                        self._send_json(HTTPStatus.OK, {"ok": True, "removed": task_id})
                        return

                    if route == "/api/workbench/verify":
                        body = self._read_json_body()
                        author_s = str(body["author_session"])
                        verifier_s = str(body["verifier_session"])
                        check = gw.autonomy.verify_independence(author_session=author_s, verifier_session=verifier_s)
                        if not check["ok"]:
                            self._send_json(HTTPStatus.CONFLICT, check)
                            return
                        gw.sessions.append_log(author_s, f"independently verified by {verifier_s}")
                        gw.sessions.checkpoint(
                            author_s,
                            status="ready",
                            progress="independent verification passed",
                            unknowns="none",
                            next_action="ready for PR review",
                        )
                        self._send_json(HTTPStatus.OK, {**check, "author_session": author_s, "verifier_session": verifier_s})
                        return

                    if route == "/api/workbench/run":
                        body = self._read_json_body()
                        if gw.autonomy.is_stopped():
                            self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": "stop_latch_engaged"})
                            return
                        backend = str(body.get("backend", "mock"))
                        prompt = str(body.get("prompt", "")).strip()
                        if not prompt:
                            raise ContractError("prompt is required")
                        if backend != "mock" and not gw.allow_live_agents:
                            raise PermissionDeniedError("live agent execution requires --allow-live-agents")
                        exec_backend = backend if (backend == "mock" or gw.allow_live_agents) else "mock"
                        cwd = str(body.get("cwd") or gw.repo_root or gw.policy.root)
                        sid = str(body.get("session_id") or f"ses-{int(time.time() * 1000)}")
                        task_id = str(body.get("task_id") or f"ui-{int(time.time())}")
                        wt_path = str(body.get("worktree_path") or "")
                        timeout_s = int(body.get("timeout_seconds", 60))
                        async_run = bool(body.get("async_run", False))

                        gw.sessions.create(
                            session_id=sid,
                            task_id=task_id,
                            backend=exec_backend,
                            objective=prompt[:120],
                            worktree_path=wt_path,
                        )
                        gw.sessions.checkpoint(
                            sid,
                            status="running",
                            progress="started",
                            unknowns="",
                            next_action="streaming logs",
                        )
                        gw.sessions.append_log(sid, f"dispatch backend={exec_backend}")

                        def _execute() -> dict[str, Any]:
                            res = AgentRouter().stream_run(
                                backend=exec_backend,
                                prompt=prompt,
                                cwd=cwd,
                                on_line=lambda lvl, line: gw.sessions.append_log(sid, line, level=lvl),
                                timeout_seconds=timeout_s,
                            )
                            gw.sessions.checkpoint(
                                sid,
                                status="verifying" if res["ok"] else "failed",
                                progress=(res["stdout"] or res["stderr"])[:240],
                                unknowns="awaiting independent verifier",
                                next_action="Run /api/workbench/verify with distinct session",
                            )
                            return res

                        if async_run:
                            threading.Thread(target=_execute, daemon=True).start()
                            self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "session_id": sid, "async": True})
                            return

                        result = _execute()
                        self._send_json(HTTPStatus.OK, {"ok": True, "session_id": sid, "result": result})
                        return

                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found"})
                except PermissionDeniedError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": str(exc)})
                except (ContractError, KeyError, ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})

        return Handler

    def start_background(self) -> int:
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        actual_port = int(self._httpd.server_address[1])
        self.port = actual_port
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return actual_port

    def serve_forever(self) -> None:
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self.port = int(self._httpd.server_address[1])
        try:
            self._httpd.serve_forever()
        finally:
            self._httpd.server_close()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
