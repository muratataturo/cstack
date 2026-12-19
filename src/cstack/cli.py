"""Unified cstack CLI."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Any, Optional, Sequence

from cstack import __version__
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
    check_connections,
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
    workspace = pathlib.Path(args.dir).resolve()
    db_path = pathlib.Path(args.db) if args.db else _default_db(workspace)
    out_dir = pathlib.Path(args.out) if args.out else workspace / ".runtime" / "backups"
    result = backup_and_verify(db_path, out_dir)
    _dump(result)
    return 0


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
    p_bk.set_defaults(func=_cmd_backup)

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
