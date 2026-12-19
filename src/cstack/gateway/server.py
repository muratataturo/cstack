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
from urllib.parse import urlparse

from cstack import __version__
from cstack.dev import AgentRouter, AutonomyController, SessionStore, WorktreeManager
from cstack.factory import (
    ImprovementStore,
    assess_handoff_health,
    build_dlq_cards,
    derive_metrics_from_db,
    evaluate_flywheel,
    propose_l2l_transition,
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

    router = AgentRouter()
    worktrees: list[dict[str, str]] = []
    if repo_root and (repo_root / ".git").exists():
        try:
            worktrees = WorktreeManager(repo_root).list()
        except Exception:  # noqa: BLE001
            worktrees = []

    return {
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
    }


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

                    if route == "/api/workbench/run":
                        body = self._read_json_body()
                        backend = str(body.get("backend", "mock"))
                        prompt = str(body.get("prompt", "")).strip()
                        if not prompt:
                            raise ContractError("prompt is required")
                        if backend != "mock" and not gw.demo_mode:
                            raise PermissionDeniedError("live agent execution requires CLI invocation")
                        result = AgentRouter().run(
                            backend="mock",
                            prompt=prompt,
                            cwd=str(gw.policy.root),
                            timeout_seconds=30,
                        )
                        sid = f"ses-{int(time.time())}"
                        gw.sessions.create(
                            session_id=sid,
                            task_id=f"ui-{int(time.time())}",
                            backend=backend,
                            objective=prompt[:120],
                        )
                        gw.sessions.checkpoint(
                            sid,
                            status="ready",
                            progress=result["stdout"][:240],
                            unknowns="dry-run preview",
                            next_action="Run in isolated worktree via CLI",
                        )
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
