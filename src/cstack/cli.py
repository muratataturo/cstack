"""Unified cstack CLI."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Any, Optional, Sequence

from cstack import __version__
from cstack.backbone import PolicyHarness, SteeringLedger
from cstack.coevolve import compute_drift, render_pr_checklist, run_conformance, scan_repository_structure
from cstack.dev import (
    AgentRouter,
    AutonomyController,
    SessionStore,
    WorktreeManager,
    build_exact_head_receipt,
)
from cstack.factory import (
    LearningCompiler,
    assess_handoff_health,
    build_dlq_cards,
    evaluate_flywheel,
    evaluate_l2l_feedforward,
    propose_l2l_transition,
    route_signals,
)
from cstack.flywheel import check_artifacts_3state, check_eval_source_hygiene, evaluate_stage_edge_score
from cstack.gateway import CstackGateway, build_demo_runtime
from cstack.governance import (
    assess_feature,
    check_avoidance_drift,
    publish_hard_block_gate,
    sync_avoidance_report,
    verify_avoidance_chain,
)
from cstack.integrations import bootstrap_agent_workspace, run_mcp_stdio
from cstack.kernel import (
    Bus,
    ContractError,
    DecisionLedger,
    KernelEngine,
    OutboxDispatcher,
    PermissionDeniedError,
    Policy,
    PolicyError,
    backup_and_verify,
    backup_capabilities,
    check_connections,
    encrypted_backup_and_verify,
    init_workspace,
)


def _dump(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _default_db(workspace: pathlib.Path) -> pathlib.Path:
    return workspace / ".runtime" / "company.sqlite"


def _default_ledger(workspace: pathlib.Path) -> pathlib.Path:
    return workspace / ".runtime" / "decisions.jsonl"


def _cmd_version(_args: argparse.Namespace) -> int:
    _dump({"name": "cstack", "version": __version__})
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    policy = init_workspace(args.dir, company_id=args.company_id, name=args.name)
    _dump({"ok": True, "root": str(policy.root), "policy": policy.summary()})
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    policy = Policy.load(args.dir)
    _dump({"ok": True, "policy": policy.summary()})
    return 0


def _cmd_doctor(_args: argparse.Namespace) -> int:
    import shutil
    import sqlite3

    py_ok = sys.version_info >= (3, 14)
    uv_ok = shutil.which("uv") is not None
    git_ok = shutil.which("git") is not None
    report = {
        "ok": py_ok and uv_ok and git_ok,
        "python": sys.version.split()[0],
        "python_min": "3.14",
        "python_ok": py_ok,
        "uv_available": uv_ok,
        "git_available": git_ok,
        "sqlite_version": sqlite3.sqlite_version,
        "version": __version__,
    }
    _dump(report)
    return 0 if report["ok"] else 1


def _cmd_status(_args: argparse.Namespace) -> int:
    _dump(check_connections())
    return 0


def _cmd_event(args: argparse.Namespace) -> int:
    workspace = pathlib.Path(args.dir).resolve()
    policy = Policy.load(workspace)
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    payload = json.loads(args.payload)
    bus = Bus(db_path)
    try:
        engine = KernelEngine(bus, policy)
        result = engine.apply(
            {
                "kind": args.kind,
                "entity_id": args.entity_id,
                "payload": payload,
                "idempotency_key": args.idempotency_key,
            },
            role=args.role,
        )
        _dump(result)
        return 0
    finally:
        bus.close()


def _cmd_decide(args: argparse.Namespace) -> int:
    workspace = pathlib.Path(args.dir).resolve()
    policy = Policy.load(workspace)
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    bus = Bus(db_path)
    try:
        engine = KernelEngine(bus, policy)
        result = engine.decide_approval(
            approval_id=args.approval_id,
            decision=args.decision,
            approver=args.approver,
            reason=args.reason,
        )
        _dump(result)
        return 0 if result.get("ok") else 1
    finally:
        bus.close()


def _cmd_drain(args: argparse.Namespace) -> int:
    workspace = pathlib.Path(args.dir).resolve()
    policy = Policy.load(workspace)
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    bus = Bus(db_path)
    try:
        dispatcher = OutboxDispatcher(bus, policy)
        delivered: list[dict[str, object]] = []

        def offline_sender(item: dict[str, object]) -> None:
            delivered.append({"id": item["id"], "action": item["action"], "receiver": item["receiver"]})

        stats = dispatcher.drain(offline_sender, limit=args.limit)
        _dump({"ok": True, "mode": "offline", "stats": stats, "delivered": delivered})
        return 0
    finally:
        bus.close()


def _cmd_ledger(args: argparse.Namespace) -> int:
    workspace = pathlib.Path(args.dir).resolve()
    ledger_path = pathlib.Path(args.file) if args.file else _default_ledger(workspace)
    ledger = DecisionLedger(ledger_path)
    if args.ledger_cmd == "verify":
        ok, err, count = ledger.verify()
        _dump({"ok": ok, "entries": count, "error": err, "path": str(ledger_path)})
        return 0 if ok else 1
    if args.ledger_cmd == "record":
        policy = Policy.load(workspace) if (workspace / "company.json").is_file() else None
        options = [opt.strip() for opt in args.options.split(",") if opt.strip()]
        entry = ledger.record_decision(
            decision_id=args.id,
            prompt=args.prompt,
            options=options,
            chosen=args.chosen,
            actor=args.actor,
            rationale=args.rationale,
            policy_scopes=policy.scope_hashes if policy else {},
        )
        _dump({"ok": True, "entry": entry})
        return 0
    raise SystemExit(2)


def _cmd_backup(args: argparse.Namespace) -> int:
    import os

    workspace = pathlib.Path(args.dir).resolve()
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    out_dir = pathlib.Path(args.out) if args.out else workspace / ".runtime" / "backups"
    if args.encrypt:
        passphrase = os.environ.get("CSTACK_BACKUP_PASSPHRASE", "")
        result = encrypted_backup_and_verify(db_path, out_dir, passphrase=passphrase)
    else:
        result = backup_and_verify(db_path, out_dir)
    result["capabilities"] = backup_capabilities()
    _dump(result)
    return 0


def _cmd_flywheel(args: argparse.Namespace) -> int:
    workspace = pathlib.Path(args.dir).resolve()
    spec_path = workspace / "factories" / "flywheel.json"
    if not spec_path.is_file():
        _dump({"ok": False, "error": "missing factories/flywheel.json"})
        return 1
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    metrics = json.loads(args.metrics)
    locks = [x.strip() for x in args.locks.split(",") if x.strip()] if args.locks else []
    _dump({"ok": True, "flywheel": evaluate_flywheel(spec, metrics, locks=locks)})
    return 0


def _cmd_sensors(args: argparse.Namespace) -> int:
    signals = json.loads(args.signals)
    if not isinstance(signals, list):
        raise ValueError("--signals must be a JSON array")
    _dump({"ok": True, "routes": route_signals(signals)})
    return 0


def _cmd_learn(args: argparse.Namespace) -> int:
    outcomes = json.loads(args.outcomes)
    if not isinstance(outcomes, list):
        raise ValueError("--outcomes must be a JSON array")
    compiler = LearningCompiler(min_occurrences=args.min_occurrences)
    _dump({"ok": True, "proposals": compiler.compile_proposals(outcomes)})
    return 0


def _cmd_l2l(args: argparse.Namespace) -> int:
    if args.l2l_cmd == "feedforward":
        errs = json.loads(args.errors)
        res = evaluate_l2l_feedforward(
            target_value=args.target,
            forecast_value=args.forecast,
            prior_forecast_errors=errs,
            higher_is_better=not args.lower_is_better,
        )
        _dump({"ok": True, "feedforward": res})
        return 0
    workspace = pathlib.Path(args.dir).resolve()
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    bus = Bus(db_path)
    try:
        health = assess_handoff_health(bus)
        transition = propose_l2l_transition(
            current_level=args.level,
            health=health,
            clean_windows=args.clean_windows,
        )
        _dump({"ok": True, "health": health, "transition": transition, "dlq_cards": build_dlq_cards(bus)})
        return 0
    finally:
        bus.close()


def _cmd_pack(args: argparse.Namespace) -> int:
    root = pathlib.Path(__file__).resolve().parents[2]
    packs_dir = root / "packs"
    if args.pack_cmd == "list":
        names = sorted(p.name for p in packs_dir.iterdir() if p.is_dir() and (p / "company.json").is_file()) if packs_dir.is_dir() else []
        _dump({"ok": True, "packs": names})
        return 0
    target = packs_dir / args.name
    policy = Policy.load(target)
    _dump({"ok": True, "policy": policy.summary()})
    return 0


def _cmd_worktree(args: argparse.Namespace) -> int:
    mgr = WorktreeManager(args.repo)
    if args.wt_cmd == "list":
        _dump({"ok": True, "worktrees": mgr.list()})
        return 0
    if args.wt_cmd == "create":
        path = mgr.create(args.task_id, ref=args.ref, detached=not args.branch)
        _dump({"ok": True, "task_id": args.task_id, "path": str(path)})
        return 0
    if args.wt_cmd == "diff":
        prefixes = [p.strip() for p in args.allow.split(",") if p.strip()] if args.allow else None
        res = mgr.inspect_diff(args.task_id, allowed_prefixes=prefixes, max_lines=args.max_lines)
        _dump(res)
        return 0 if res["ok"] else 1
    if args.wt_cmd == "remove":
        mgr.remove(args.task_id)
        _dump({"ok": True, "removed": args.task_id})
        return 0
    raise SystemExit(2)


def _cmd_agent(args: argparse.Namespace) -> int:
    router = AgentRouter()
    if args.agent_cmd == "probe":
        _dump({"ok": True, "backends": router.probe()})
        return 0
    res = router.run(backend=args.backend, prompt=args.prompt, cwd=args.cwd, timeout_seconds=args.timeout)
    _dump(res)
    return 0 if res["ok"] else 1


def _cmd_session(args: argparse.Namespace) -> int:
    workspace = pathlib.Path(args.dir).resolve()
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    store = SessionStore(db_path)
    try:
        if args.ses_cmd == "list":
            _dump({"ok": True, "sessions": store.list()})
            return 0
        if args.ses_cmd == "create":
            s = store.create(
                session_id=args.id,
                task_id=args.task_id,
                backend=args.backend,
                objective=args.objective,
            )
            _dump({"ok": True, "session": s})
            return 0
        if args.ses_cmd == "checkpoint":
            s = store.checkpoint(
                args.id,
                status=args.status,
                progress=args.progress,
                unknowns=args.unknowns,
                next_action=args.next_action,
            )
            _dump({"ok": True, "session": s})
            return 0
        raise SystemExit(2)
    finally:
        store.close()


def _cmd_autonomy(args: argparse.Namespace) -> int:
    ctrl = AutonomyController(pathlib.Path(args.dir).resolve() / ".runtime")
    if args.auto_cmd == "status":
        _dump({"ok": True, "stopped": ctrl.is_stopped(), "latch_path": str(ctrl.stop_file)})
        return 0
    if args.auto_cmd == "stop":
        _dump({"ok": True, **ctrl.engage_stop(args.reason)})
        return 0
    if args.auto_cmd == "resume":
        _dump({"ok": True, **ctrl.clear_stop()})
        return 0
    raise SystemExit(2)


def _cmd_demo(args: argparse.Namespace) -> int:
    rt = build_demo_runtime(pack_name=args.pack)
    gw = CstackGateway(
        policy=rt.policy,
        bus=rt.bus,
        ledger=rt.ledger,
        sessions=rt.sessions,
        autonomy=rt.autonomy,
        host="127.0.0.1",
        port=args.port,
        metrics=rt.metrics,
        repo_root=pathlib.Path.cwd(),
        demo_mode=True,
    )
    print(f"cstack demo v{__version__} listening on http://127.0.0.1:{args.port}/ (offline mode)")
    try:
        gw.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        rt.close()
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    workspace = pathlib.Path(args.dir).resolve()
    policy = Policy.load(workspace)
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    ledger_path = _default_ledger(workspace)
    metrics_path = pathlib.Path(args.metrics_file) if args.metrics_file else workspace / ".runtime" / "metrics.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.is_file() else {}
    bus = Bus(db_path)
    sessions = SessionStore(db_path)
    ledger = DecisionLedger(ledger_path)
    autonomy = AutonomyController(workspace / ".runtime")
    gw = CstackGateway(
        policy=policy,
        bus=bus,
        ledger=ledger,
        sessions=sessions,
        autonomy=autonomy,
        host=args.host,
        port=args.port,
        metrics=metrics,
        repo_root=workspace,
        demo_mode=False,
        allow_live_agents=bool(args.allow_live_agents),
    )
    print(f"cstack serve v{__version__} listening on http://{args.host}:{args.port}/")
    print(f"pairing_code: {gw.auth.pairing_code}")
    try:
        gw.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        sessions.close()
        bus.close()
    return 0


def _cmd_verify_head(args: argparse.Namespace) -> int:
    cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]
    guard = pathlib.Path(args.repo).resolve() / "scripts" / "public_safety_check.py"
    cmds: list[list[str]] = [cmd]
    if guard.is_file():
        cmds.append([sys.executable, str(guard)])
    receipt = build_exact_head_receipt(args.repo, commands=cmds)
    _dump(receipt)
    return 0 if receipt["ok"] else 1


def _cmd_conformance(args: argparse.Namespace) -> int:
    root = pathlib.Path(__file__).resolve().parents[2]
    target = pathlib.Path(args.dir).resolve() if args.dir else (root / "packs" / args.pack)
    report = run_conformance(target)
    _dump(report)
    return 0 if report["ok"] else 1


def _cmd_coevolve(args: argparse.Namespace) -> int:
    if args.ce_cmd == "scan":
        report = scan_repository_structure(args.source, label=args.label)
        _dump(report)
        return 0
    if args.ce_cmd == "drift":
        scans = []
        for entry in args.source:
            if ":" in entry and not pathlib.Path(entry).exists():
                path_s, label = entry.rsplit(":", 1)
            else:
                path_s, label = entry, pathlib.Path(entry).name
            scans.append(scan_repository_structure(path_s, label=label))
        drift = compute_drift(scans)
        if args.markdown:
            print(render_pr_checklist(drift), end="")
        else:
            _dump(drift)
        return 0
    raise SystemExit(2)


def _cmd_mcp(args: argparse.Namespace) -> int:
    ws = pathlib.Path(args.dir).resolve()
    return run_mcp_stdio(workspace=ws)


def _cmd_bootstrap(args: argparse.Namespace) -> int:
    _dump(bootstrap_agent_workspace(args.dir))
    return 0


def _cmd_eval_4060(args: argparse.Namespace) -> int:
    stages = json.loads(args.stages)
    edges = json.loads(args.edges)
    gates = json.loads(args.gates)
    res = evaluate_stage_edge_score(stages=stages, edges=edges, gates=gates)
    hygiene = check_eval_source_hygiene(args.repo)
    payload: dict[str, Any] = {"ok": True, "eval": res, "eval_hygiene": hygiene}
    if args.check_path:
        payload["artifacts_3state"] = check_artifacts_3state(args.repo, args.check_path, git_ref=args.git_ref)
    _dump(payload)
    return 0


def _cmd_policy_check(args: argparse.Namespace) -> int:
    ws = pathlib.Path(args.dir).resolve()
    ctx = json.loads(args.context)
    ledger = DecisionLedger(_default_ledger(ws))
    harness = PolicyHarness(ledger=ledger, promotions_path=ws / ".runtime" / "policy_promotions.json")
    ev = harness.evaluate(ctx)
    promo = harness.promotion_status()
    _dump({"ok": ev["ok"], "evaluation": ev, "promotions": promo})
    return 0 if ev["ok"] else 1


def _cmd_steering_check(args: argparse.Namespace) -> int:
    st_dir = pathlib.Path(args.dir).resolve()
    res = SteeringLedger(st_dir).check_all(require_terminal=args.require_terminal)
    _dump(res)
    return 0 if res["ok"] else 1


def _cmd_legal_avoidance(args: argparse.Namespace) -> int:
    if args.la_cmd == "assess":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]
        res = assess_feature(feature_name=args.feature, tags=tags)
        _dump(res)
        return 0
    if args.la_cmd == "sync":
        assessments = json.loads(args.assessments)
        res = sync_avoidance_report(
            reports_dir=args.reports_dir,
            repo_root=args.repo,
            tracked_files=args.track,
            assessments=assessments,
            bump=args.bump,
            reason=args.reason,
        )
        _dump(res)
        return 0
    if args.la_cmd == "verify":
        res = verify_avoidance_chain(args.reports_dir)
        _dump(res)
        return 0 if res["ok"] else 1
    if args.la_cmd == "drift":
        res = check_avoidance_drift(
            reports_dir=args.reports_dir,
            repo_root=args.repo,
            tracked_files=args.track or None,
        )
        _dump(res)
        return 0 if res["ok"] else 1
    raise SystemExit(2)


def _cmd_publish_gate(args: argparse.Namespace) -> int:
    ctx = json.loads(args.context)
    res = publish_hard_block_gate(
        legal_avoidance_ok=ctx.get("legal_avoidance_ok"),
        deliverable_parity_ok=ctx.get("deliverable_parity_ok"),
        adversarial_review_ok=ctx.get("adversarial_review_ok"),
        security_receipt_ok=ctx.get("security_receipt_ok"),
    )
    _dump(res)
    return 0 if res["ok"] else 1


def _cmd_ci_check(_args: argparse.Namespace) -> int:
    root = pathlib.Path(__file__).resolve().parents[2]
    guard = root / "scripts" / "public_safety_check.py"
    if not guard.is_file():
        _dump({"ok": False, "error": "public_safety_check.py not found"})
        return 1
    proc = subprocess.run([sys.executable, str(guard)], capture_output=True, text=True)
    _dump({"ok": proc.returncode == 0, "stdout": proc.stdout.strip(), "stderr": proc.stderr.strip()})
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cstack",
        description="Minimal, least-privilege generic Company-as-Code Management OS.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ver = sub.add_parser("version", help="Print cstack version")
    p_ver.set_defaults(func=_cmd_version)

    p_init = sub.add_parser("init", help="Scaffold a minimal cstack workspace")
    p_init.add_argument("--dir", default=".", help="Workspace directory")
    p_init.add_argument("--company-id", default="demo-company")
    p_init.add_argument("--name", default="Demo Company")
    p_init.set_defaults(func=_cmd_init)

    p_check = sub.add_parser("check", help="Validate scoped policies and invariants")
    p_check.add_argument("--dir", default=".", help="Workspace directory")
    p_check.set_defaults(func=_cmd_check)

    p_doc = sub.add_parser("doctor", help="Check Python >=3.14, uv, git, and sqlite3 readiness")
    p_doc.set_defaults(func=_cmd_doctor)

    p_status = sub.add_parser("status", help="Show connection env-var names and status (never values)")
    p_status.set_defaults(func=_cmd_status)

    p_ev = sub.add_parser("event", help="Submit a role-bound event into the transactional bus")
    p_ev.add_argument("--dir", default=".")
    p_ev.add_argument("--db", default=None)
    p_ev.add_argument("--role", required=True)
    p_ev.add_argument("--kind", required=True)
    p_ev.add_argument("--entity-id", required=True)
    p_ev.add_argument("--payload", default="{}")
    p_ev.add_argument("--idempotency-key", default=None)
    p_ev.set_defaults(func=_cmd_event)

    p_dec = sub.add_parser("decide", help="Approve or reject a pending Tier 2 approval")
    p_dec.add_argument("--dir", default=".")
    p_dec.add_argument("--db", default=None)
    p_dec.add_argument("--approval-id", required=True)
    p_dec.add_argument("--decision", choices=["approved", "rejected"], required=True)
    p_dec.add_argument("--approver", required=True)
    p_dec.add_argument("--reason", default="")
    p_dec.set_defaults(func=_cmd_decide)

    p_drain = sub.add_parser("drain", help="Drain ready outbox items in offline mode")
    p_drain.add_argument("--dir", default=".")
    p_drain.add_argument("--db", default=None)
    p_drain.add_argument("--limit", type=int, default=20)
    p_drain.set_defaults(func=_cmd_drain)

    p_led = sub.add_parser("ledger", help="Record or verify hash-chained System-1 decisions")
    led_sub = p_led.add_subparsers(dest="ledger_cmd", required=True)
    p_lv = led_sub.add_parser("verify", help="Verify SHA-256 hash chain")
    p_lv.add_argument("--dir", default=".")
    p_lv.add_argument("--file", default=None)
    p_lv.set_defaults(func=_cmd_ledger)
    p_lr = led_sub.add_parser("record", help="Append a System-1 decision")
    p_lr.add_argument("--dir", default=".")
    p_lr.add_argument("--file", default=None)
    p_lr.add_argument("--id", required=True)
    p_lr.add_argument("--prompt", required=True)
    p_lr.add_argument("--options", required=True, help="Comma-separated options")
    p_lr.add_argument("--chosen", required=True)
    p_lr.add_argument("--actor", required=True)
    p_lr.add_argument("--rationale", default="")
    p_lr.set_defaults(func=_cmd_ledger)

    p_bk = sub.add_parser("backup", help="Backup SQLite DB and verify via DR restore drill")
    p_bk.add_argument("--dir", default=".")
    p_bk.add_argument("--db", default=None)
    p_bk.add_argument("--out", default=None)
    p_bk.add_argument("--encrypt", action="store_true", help="Encrypt via AES-256-CBC (PBKDF2) using CSTACK_BACKUP_PASSPHRASE")
    p_bk.set_defaults(func=_cmd_backup)

    p_fw = sub.add_parser("flywheel", help="Evaluate flywheel stages, edges, gates, and Ranked Pick Ups")
    p_fw.add_argument("--dir", default=".")
    p_fw.add_argument("--metrics", default="{}")
    p_fw.add_argument("--locks", default="")
    p_fw.set_defaults(func=_cmd_flywheel)

    p_sen = sub.add_parser("sensors", help="Route sensor signals to locks and authority tiers")
    p_sen.add_argument("--signals", required=True)
    p_sen.set_defaults(func=_cmd_sensors)

    p_lrn = sub.add_parser("learn", help="Compile outcome records into experiment PR proposals")
    p_lrn.add_argument("--outcomes", required=True)
    p_lrn.add_argument("--min-occurrences", type=int, default=2)
    p_lrn.set_defaults(func=_cmd_learn)

    p_l2l = sub.add_parser("l2l", help="Loop-to-Loop feedforward and L0-L3 autonomy ladder")
    l2l_sub = p_l2l.add_subparsers(dest="l2l_cmd", required=True)
    p_l2l_ff = l2l_sub.add_parser("feedforward", help="Stress-test forecast against prior forecast error")
    p_l2l_ff.add_argument("--target", required=True)
    p_l2l_ff.add_argument("--forecast", required=True)
    p_l2l_ff.add_argument("--errors", default="[]")
    p_l2l_ff.add_argument("--lower-is-better", action="store_true")
    p_l2l_ff.set_defaults(func=_cmd_l2l)
    p_l2l_h = l2l_sub.add_parser("health", help="Assess SQLite handoff health and L0-L3 transition")
    p_l2l_h.add_argument("--dir", default=".")
    p_l2l_h.add_argument("--db", default=None)
    p_l2l_h.add_argument("--level", default="L0_OBSERVE")
    p_l2l_h.add_argument("--clean-windows", type=int, default=0)
    p_l2l_h.set_defaults(func=_cmd_l2l)

    p_pk = sub.add_parser("pack", help="List or inspect built-in synthetic company packs")
    pk_sub = p_pk.add_subparsers(dest="pack_cmd", required=True)
    p_pk_l = pk_sub.add_parser("list", help="List available packs")
    p_pk_l.set_defaults(func=_cmd_pack)
    p_pk_c = pk_sub.add_parser("check", help="Validate a built-in pack")
    p_pk_c.add_argument("name")
    p_pk_c.set_defaults(func=_cmd_pack)

    p_wt = sub.add_parser("worktree", help="Manage tokenless disposable Git worktrees")
    wt_sub = p_wt.add_subparsers(dest="wt_cmd", required=True)
    p_wt_l = wt_sub.add_parser("list", help="List active worktrees")
    p_wt_l.add_argument("--repo", default=".")
    p_wt_l.set_defaults(func=_cmd_worktree)
    p_wt_c = wt_sub.add_parser("create", help="Create a disposable task worktree")
    p_wt_c.add_argument("task_id")
    p_wt_c.add_argument("--repo", default=".")
    p_wt_c.add_argument("--ref", default="HEAD")
    p_wt_c.add_argument("--branch", action="store_true")
    p_wt_c.set_defaults(func=_cmd_worktree)
    p_wt_d = wt_sub.add_parser("diff", help="Inspect diff policy (path allowlist + line cap)")
    p_wt_d.add_argument("task_id")
    p_wt_d.add_argument("--repo", default=".")
    p_wt_d.add_argument("--allow", default="")
    p_wt_d.add_argument("--max-lines", type=int, default=400)
    p_wt_d.set_defaults(func=_cmd_worktree)
    p_wt_r = wt_sub.add_parser("remove", help="Remove a disposable task worktree")
    p_wt_r.add_argument("task_id")
    p_wt_r.add_argument("--repo", default=".")
    p_wt_r.set_defaults(func=_cmd_worktree)

    p_ag = sub.add_parser("agent", help="Probe or invoke pluggable coding-agent backends")
    ag_sub = p_ag.add_subparsers(dest="agent_cmd", required=True)
    p_ag_p = ag_sub.add_parser("probe", help="Probe installed agent CLIs")
    p_ag_p.set_defaults(func=_cmd_agent)
    p_ag_r = ag_sub.add_parser("run", help="Run a prompt against an agent backend")
    p_ag_r.add_argument("--backend", required=True)
    p_ag_r.add_argument("--prompt", required=True)
    p_ag_r.add_argument("--cwd", default=".")
    p_ag_r.add_argument("--timeout", type=int, default=300)
    p_ag_r.set_defaults(func=_cmd_agent)

    p_ses = sub.add_parser("session", help="Manage dev workbench sessions and checkpoints")
    ses_sub = p_ses.add_subparsers(dest="ses_cmd", required=True)
    p_sl = ses_sub.add_parser("list", help="List sessions")
    p_sl.add_argument("--dir", default=".")
    p_sl.add_argument("--db", default=None)
    p_sl.set_defaults(func=_cmd_session)
    p_sc = ses_sub.add_parser("create", help="Create a task session")
    p_sc.add_argument("--dir", default=".")
    p_sc.add_argument("--db", default=None)
    p_sc.add_argument("--id", required=True)
    p_sc.add_argument("--task-id", required=True)
    p_sc.add_argument("--backend", default="mock")
    p_sc.add_argument("--objective", required=True)
    p_sc.set_defaults(func=_cmd_session)
    p_sk = ses_sub.add_parser("checkpoint", help="Record session checkpoint")
    p_sk.add_argument("--dir", default=".")
    p_sk.add_argument("--db", default=None)
    p_sk.add_argument("--id", required=True)
    p_sk.add_argument("--status", required=True)
    p_sk.add_argument("--progress", default="")
    p_sk.add_argument("--unknowns", default="")
    p_sk.add_argument("--next-action", default="")
    p_sk.set_defaults(func=_cmd_session)

    p_auto = sub.add_parser("autonomy", help="Inspect or toggle persistent STOP latch")
    auto_sub = p_auto.add_subparsers(dest="auto_cmd", required=True)
    for cname in ("status", "stop", "resume"):
        p_ac = auto_sub.add_parser(cname)
        p_ac.add_argument("--dir", default=".")
        if cname == "stop":
            p_ac.add_argument("--reason", default="operator_stop")
        p_ac.set_defaults(func=_cmd_autonomy)

    p_demo = sub.add_parser("demo", help="Launch offline demo cockpit & workbench on 127.0.0.1")
    p_demo.add_argument("--pack", default="minimal-saas")
    p_demo.add_argument("--port", type=int, default=8769)
    p_demo.set_defaults(func=_cmd_demo)

    p_srv = sub.add_parser("serve", help="Serve local workspace cockpit & API on 127.0.0.1")
    p_srv.add_argument("--dir", default=".")
    p_srv.add_argument("--db", default=None)
    p_srv.add_argument("--metrics-file", default=None)
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8770)
    p_srv.add_argument("--allow-live-agents", action="store_true", help="Allow workbench UI to invoke local agent CLIs")
    p_srv.set_defaults(func=_cmd_serve)

    p_vh = sub.add_parser("verify-head", help="Build exact-head local CI verification receipt")
    p_vh.add_argument("--repo", default=".")
    p_vh.set_defaults(func=_cmd_verify_head)

    p_conf = sub.add_parser("conformance", help="Run 12 executable conformance checks against a pack or workspace")
    p_conf.add_argument("--pack", default="minimal-saas")
    p_conf.add_argument("--dir", default=None)
    p_conf.set_defaults(func=_cmd_conformance)

    p_ce = sub.add_parser("coevolve", help="Read-only structural scanner and drift reporter")
    ce_sub = p_ce.add_subparsers(dest="ce_cmd", required=True)
    p_ce_s = ce_sub.add_parser("scan", help="Fingerprint generic capabilities of a local repository")
    p_ce_s.add_argument("--source", required=True)
    p_ce_s.add_argument("--label", default="external-repo")
    p_ce_s.set_defaults(func=_cmd_coevolve)
    p_ce_d = ce_sub.add_parser("drift", help="Compare downstream capability scans against cstack")
    p_ce_d.add_argument("--source", action="append", required=True, help="PATH or PATH:LABEL")
    p_ce_d.add_argument("--markdown", action="store_true")
    p_ce_d.set_defaults(func=_cmd_coevolve)

    p_mcp = sub.add_parser("mcp", help="Run zero-dependency stdio MCP server for coding agents")
    p_mcp.add_argument("--dir", default=".")
    p_mcp.set_defaults(func=_cmd_mcp)

    p_bs = sub.add_parser("bootstrap", help="Install AGENTS.md, CLAUDE.md, .mcp.json, and .agents/skills/")
    p_bs.add_argument("--dir", default=".")
    p_bs.set_defaults(func=_cmd_bootstrap)

    p_e46 = sub.add_parser("eval-4060", help="Compute L1 flywheel score (Stage 40%% + Edge 60%%) with drift hygiene")
    p_e46.add_argument("--repo", default=".")
    p_e46.add_argument("--stages", required=True)
    p_e46.add_argument("--edges", required=True)
    p_e46.add_argument("--gates", default="[]")
    p_e46.add_argument("--check-path", action="append", default=[], help="Check artifact path across local/git_ref/missing")
    p_e46.add_argument("--git-ref", default="origin/main", help="Git ref used for 3-state artifact resolution")
    p_e46.set_defaults(func=_cmd_eval_4060)

    p_pc = sub.add_parser("policy-check", help="Evaluate MP-* policy rules and System-1 promotion status")
    p_pc.add_argument("--dir", default=".")
    p_pc.add_argument("--context", default="{}")
    p_pc.set_defaults(func=_cmd_policy_check)

    p_stc = sub.add_parser("steering-check", help="Audit hash-chained steering experiment topics")
    p_stc.add_argument("--dir", default="steering")
    p_stc.add_argument("--require-terminal", action="store_true")
    p_stc.set_defaults(func=_cmd_steering_check)

    p_la = sub.add_parser("legal-avoidance", help="LA-* legal avoidance-by-design assessment and report drift gate")
    la_sub = p_la.add_subparsers(dest="la_cmd", required=True)
    p_la_a = la_sub.add_parser("assess", help="Assess a feature against LA-* risk-avoidance rules")
    p_la_a.add_argument("--feature", required=True)
    p_la_a.add_argument("--tags", default="", help="Comma-separated risk tags")
    p_la_a.set_defaults(func=_cmd_legal_avoidance)
    p_la_s = la_sub.add_parser("sync", help="Snapshot tracked files into a versioned avoidance report")
    p_la_s.add_argument("--reports-dir", required=True)
    p_la_s.add_argument("--repo", default=".")
    p_la_s.add_argument("--track", action="append", required=True)
    p_la_s.add_argument("--assessments", default="[]")
    p_la_s.add_argument("--bump", choices=["major", "minor", "patch"], default="patch")
    p_la_s.add_argument("--reason", default="service_sync")
    p_la_s.set_defaults(func=_cmd_legal_avoidance)
    p_la_v = la_sub.add_parser("verify", help="Verify avoidance report hash chain and PII safety")
    p_la_v.add_argument("--reports-dir", required=True)
    p_la_v.set_defaults(func=_cmd_legal_avoidance)
    p_la_d = la_sub.add_parser("drift", help="Fail closed if tracked files drifted from latest report")
    p_la_d.add_argument("--reports-dir", required=True)
    p_la_d.add_argument("--repo", default=".")
    p_la_d.add_argument("--track", action="append", default=[])
    p_la_d.set_defaults(func=_cmd_legal_avoidance)

    p_pg = sub.add_parser("publish-gate", help="Evaluate fail-closed publish-time hard-block gate")
    p_pg.add_argument("--context", required=True, help="JSON object of gate booleans")
    p_pg.set_defaults(func=_cmd_publish_gate)

    p_ci = sub.add_parser("ci-check", help="Run public-safety guard")
    p_ci.set_defaults(func=_cmd_ci_check)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (PolicyError, ContractError, PermissionDeniedError, PermissionError, ValueError, FileNotFoundError) as exc:
        _dump({"ok": False, "error": type(exc).__name__, "message": str(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
