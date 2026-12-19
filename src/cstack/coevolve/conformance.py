"""Executable conformance suite verifying cstack's minimal generic OS against any company pack."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import shutil
import sqlite3
import tempfile
from typing import Any, Callable

from cstack.dev import scrub_env
from cstack.factory import ImprovementStore, evaluate_flywheel, propose_l2l_transition
from cstack.governance import (
    REQUIRED_REVIEW_AREAS,
    check_offboarding_sla,
    classify_incident,
    issue_security_receipt,
    validate_agent_seat,
    verify_security_receipt,
)
from cstack.kernel import (
    Bus,
    DecisionLedger,
    KernelEngine,
    MathIntegrityError,
    OutboxDispatcher,
    PermissionDeniedError,
    Policy,
    build_audit_envelope,
    to_decimal,
)


def _check_policy_load(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    return True, f"version={p.version} tiers={sum(p.summary()['tier_counts'].values())}"


def _check_scoped_hash_isolation(ws: pathlib.Path) -> tuple[bool, str]:
    p1 = Policy.load(ws)
    content_dir = ws / "content"
    content_dir.mkdir(exist_ok=True)
    probe = content_dir / "_conformance_probe.md"
    probe.write_text("synthetic edit\n", encoding="utf-8")
    p2 = Policy.load(ws)
    probe.unlink(missing_ok=True)
    ok = (
        p1.scope_hashes["content"] != p2.scope_hashes["content"]
        and p1.scope_hashes["governance"] == p2.scope_hashes["governance"]
        and p1.scope_hashes["economics"] == p2.scope_hashes["economics"]
    )
    return ok, "content hash changed without affecting governance/economics" if ok else "scope isolation broken"


def _check_tier2_sod(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        req_tags = list(p.anti_patterns.get("required_consent_tags", []))
        if req_tags:
            blocked = eng.apply({"kind": "deal.closed", "entity_id": "c-deal-blocked"}, role="demand")
            if blocked["gate"]["ok"] or blocked["requested"]:
                return False, "deal.closed bypassed required_consent_tags"
        res = eng.apply(
            {"kind": "deal.closed", "entity_id": "c-deal-1", "payload": {"consent_tags": req_tags}},
            role="demand",
        )
        apr_id = res["requested"][0]["approval_id"]
        try:
            eng.decide_approval(approval_id=apr_id, decision="approved", approver="demand")
            return False, "requester was allowed to self-approve"
        except PermissionDeniedError:
            dec = eng.decide_approval(approval_id=apr_id, decision="approved", approver="operator")
            return bool(dec["ok"]), "consent enforced; self-approval blocked; operator approved"
    finally:
        bus.close()


def _check_tier1_override(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        res = eng.apply({"kind": "lead.qualified", "entity_id": "c-lead-1"}, role="demand")
        obx_id = res["queued"][0]["outbox_id"]
        ov = eng.override_outbox(outbox_id=obx_id, reason="conformance_override")
        return ov["status"] == "cancelled", f"status={ov['status']}"
    finally:
        bus.close()


def _check_idempotent_ingress(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        r1 = eng.apply({"kind": "lead.captured", "entity_id": "c-idem", "idempotency_key": "ck1"}, role="demand")
        r2 = eng.apply({"kind": "lead.captured", "entity_id": "c-idem", "idempotency_key": "ck1"}, role="demand")
        ok = (not r1["duplicate"]) and r2["duplicate"] and len(bus.list_outbox()) == 1
        return ok, f"outbox_count={len(bus.list_outbox())}"
    finally:
        bus.close()


def _check_role_ownership(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        try:
            eng.apply({"kind": "lead.captured", "entity_id": "c-bad-role"}, role="delivery")
            return False, "cross-role event accepted"
        except PermissionDeniedError:
            return True, "cross-role event rejected"
    finally:
        bus.close()


def _check_rollback_priority_lock(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        eng.apply({"kind": "delivery.spec_ready", "entity_id": "c-svc"}, role="delivery")
        eng.apply({"kind": "incident.detected", "entity_id": "c-svc", "payload": {"severity": "SEV1"}}, role="monitor")
        seen: list[str] = []
        OutboxDispatcher(bus, p).drain(lambda item: seen.append(str(item["action"])))
        ok = bool(seen) and seen[0] == "rollback"
        return ok, f"dispatched={seen}"
    finally:
        bus.close()


def _check_actuals_vs_null(ws: pathlib.Path) -> tuple[bool, str]:
    spec_path = ws / "factories" / "flywheel.json"
    if not spec_path.is_file():
        return True, "no flywheel.json (skipped)"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    report = evaluate_flywheel(spec, {})
    ok = report["summary"]["pass"] == 0 and report["summary"]["unmeasured"] == report["summary"]["gate_count"]
    return ok, f"unmeasured={report['summary']['unmeasured']}/{report['summary']['gate_count']}"


def _check_decimal_math(_ws: pathlib.Path) -> tuple[bool, str]:
    try:
        to_decimal(0.25)
        return False, "raw float accepted"
    except MathIntegrityError:
        pass
    try:
        to_decimal(None)
        return False, "null coerced to number"
    except MathIntegrityError:
        return True, "float and null rejected"


def _check_ledger_chain(ws: pathlib.Path) -> tuple[bool, str]:
    ledger_path = ws / ".runtime" / "_conformance_ledger.jsonl"
    ledger = DecisionLedger(ledger_path)
    ledger.record_decision(
        decision_id="C-1",
        prompt="Conformance check",
        options=["A", "B"],
        chosen="A",
        actor="operator",
    )
    ledger.record_audit(build_audit_envelope(source="ci", event_type="conformance", actor="runner", summary="ok"))
    ok, err, count = ledger.verify()
    return ok and count == 2, err or f"entries={count}"


def _check_l2l_safety(_ws: pathlib.Path) -> tuple[bool, str]:
    demote = propose_l2l_transition(
        current_level="L2_SOFT_GATE",
        health={"healthy": False, "breached_rules": ["outbox_dead_rate"]},
    )
    promote_l3 = propose_l2l_transition(
        current_level="L2_SOFT_GATE",
        health={"healthy": True, "breached_rules": []},
        clean_windows=3,
    )
    ok = demote["action"] == "demote" and promote_l3["to_level"] == "L3_HARD_GATE" and promote_l3["requires_tier2"]
    return ok, f"demote={demote['to_level']} l3_tier2={promote_l3['requires_tier2']}"


def _check_env_scrub(_ws: pathlib.Path) -> tuple[bool, str]:
    cleaned = scrub_env({"PATH": "/bin", "CSTACK_HUMAN_TOKEN": "x", "GITHUB_TOKEN": "y", "OPENAI_API_KEY": "z"})
    ok = "PATH" in cleaned and len(cleaned) == 1
    return ok, f"remaining_keys={sorted(cleaned.keys())}"


def _check_immutable_journal(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        eng.apply(
            {"kind": "payment.settled", "entity_id": "c-pay", "payload": {"revenue": "100", "cogs": "20"}},
            role="billing",
        )
        try:
            bus.connection.execute("UPDATE journal SET amount_decimal = '0'")
            return False, "journal UPDATE was allowed"
        except sqlite3.IntegrityError:
            pass
        try:
            bus.connection.execute("DELETE FROM journal")
            return False, "journal DELETE was allowed"
        except sqlite3.IntegrityError:
            return True, "UPDATE and DELETE aborted by SQLite triggers"
    finally:
        bus.close()


def _check_handoff_contract(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        eng.apply({"kind": "lead.qualified", "entity_id": "c-h"}, role="demand")
        pending = bus.list_handoffs(status="pending")
        if not pending:
            return False, "no handoff created"
        res = bus.verify_handoff(handoff_id=pending[0]["handoff_id"], evidence_ref="conf:1")
        return res["status"] == "verified", f"verified={res['handoff_id']}"
    finally:
        bus.close()


def _check_consent_gate_runtime(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    req = list(p.anti_patterns.get("required_consent_tags", []))
    if not req:
        return True, "no required_consent_tags configured"
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        blocked = eng.apply({"kind": "deal.closed", "entity_id": "c-cons"}, role="demand")
        ok = (not blocked["gate"]["ok"]) and bool(bus.list_handoffs(status="blocked"))
        return ok, f"reason={blocked['gate']['reason']}"
    finally:
        bus.close()


def _check_persistent_learning_loop(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        store = ImprovementStore(bus)
        eng.apply(
            {"kind": "learning.outcome_recorded", "entity_id": "o1", "payload": {"side": "demand", "pattern": "p", "outcome": "LOSS", "annual_impact": "200000"}},
            role="sensors",
        )
        eng.apply(
            {"kind": "learning.outcome_recorded", "entity_id": "o2", "payload": {"side": "demand", "pattern": "p", "outcome": "LOSS", "annual_impact": "150000"}},
            role="sensors",
        )
        eng.apply({"kind": "clock.tick", "entity_id": "t1"}, role="clock")
        exp = store.snapshot()["experiments"][0]
        bad = eng.apply(
            {"kind": "learning.pr_merged", "entity_id": exp["experiment_id"], "payload": {"experiment_id": exp["experiment_id"], "merged_content_sha256": "bad"}},
            role="github",
        )
        good = eng.apply(
            {"kind": "learning.pr_merged", "entity_id": exp["experiment_id"], "payload": {"experiment_id": exp["experiment_id"], "merged_content_sha256": exp["content_sha256"], "baseline_metric": "0.1"}},
            role="github",
        )
        fin = store.finalize_experiment(experiment_id=exp["experiment_id"], observed_metric="0.2")
        ok = (not bad["gate"]["clock_started"]) and good["gate"]["clock_started"] and fin["status"] == "adopted"
        return ok, f"final={fin['status']}"
    finally:
        bus.close()


def _check_l2l_error_feedback(ws: pathlib.Path) -> tuple[bool, str]:
    p = Policy.load(ws)
    bus = Bus(":memory:")
    try:
        eng = KernelEngine(bus, p)
        store = ImprovementStore(bus)
        eng.apply({"kind": "l2l.target_set", "entity_id": "t1", "payload": {"target_id": "t1", "metric_key": "k", "target_value": "100"}}, role="human")
        p1 = eng.apply({"kind": "l2l.plan_submitted", "entity_id": "p1", "payload": {"plan_id": "p1", "target_id": "t1", "forecast_value": "105"}}, role="sensors")
        store.record_l2l_outcome(plan_id="p1", actual_value="80")
        eng.apply({"kind": "l2l.target_set", "entity_id": "t2", "payload": {"target_id": "t2", "metric_key": "k", "target_value": "100"}}, role="human")
        p2 = eng.apply({"kind": "l2l.plan_submitted", "entity_id": "p2", "payload": {"plan_id": "p2", "target_id": "t2", "forecast_value": "105"}}, role="sensors")
        ok = p1["gate"]["status"] == "ready" and p2["gate"]["status"] == "revise"
        return ok, f"p1={p1['gate']['status']} p2={p2['gate']['status']}"
    finally:
        bus.close()


def _check_security_audit_receipt(_ws: pathlib.Path) -> tuple[bool, str]:
    digest = "sha256:" + "a" * 64
    now = dt.datetime.now(dt.timezone.utc)
    rec = issue_security_receipt(
        purpose="runtime_release",
        artifact_digest=digest,
        reviewer="sec-reviewer",
        author="dev-author",
        reviewed_areas=REQUIRED_REVIEW_AREAS,
        issued_at=now,
    )
    ok_valid = verify_security_receipt(rec, expected_purpose="runtime_release", expected_digest=digest, now=now)["ok"]
    bad_purpose = verify_security_receipt(rec, expected_purpose="source_build", expected_digest=digest, now=now)["ok"]
    bad_exp = verify_security_receipt(rec, expected_purpose="runtime_release", expected_digest=digest, now=now + dt.timedelta(hours=25))["ok"]
    return ok_valid and (not bad_purpose) and (not bad_exp), "valid ok; cross-purpose and expired blocked"


def _check_incident_autonomy_guard(_ws: pathlib.Path) -> tuple[bool, str]:
    unk = classify_incident(severity="UNKNOWN")
    restr = classify_incident(severity="SEV2", touched_paths=["auth/session.py"])
    ok = (
        unk["severity"] == "SEV1"
        and not unk["auto_deploy_allowed"]
        and restr["mode"] == "diagnose_only"
        and not restr["auto_deploy_allowed"]
    )
    return ok, f"unknown={unk['severity']} restricted={restr['mode']}"


def _check_agent_workforce_sla(_ws: pathlib.Path) -> tuple[bool, str]:
    bad = validate_agent_seat({"seat_id": "a1", "dpa_verified": False, "training_opt_out": False})
    now = dt.datetime.now(dt.timezone.utc)
    sla_bad = check_offboarding_sla(deactivated_at=now - dt.timedelta(hours=30), revoked_at=None, now=now)
    return (not bad["ok"]) and sla_bad["breached"], f"violations={len(bad['violations'])} breached={sla_bad['breached']}"


CONFORMANCE_CHECKS: tuple[tuple[str, Callable[[pathlib.Path], tuple[bool, str]]], ...] = (
    ("C01_policy_load", _check_policy_load),
    ("C02_scoped_hash_isolation", _check_scoped_hash_isolation),
    ("C03_tier2_approval_sod", _check_tier2_sod),
    ("C04_tier1_override", _check_tier1_override),
    ("C05_idempotent_ingress", _check_idempotent_ingress),
    ("C06_role_ownership", _check_role_ownership),
    ("C07_rollback_priority_lock", _check_rollback_priority_lock),
    ("C08_actuals_vs_null", _check_actuals_vs_null),
    ("C09_decimal_math", _check_decimal_math),
    ("C10_ledger_hash_chain", _check_ledger_chain),
    ("C11_l2l_safety_demotion", _check_l2l_safety),
    ("C12_worktree_env_scrub", _check_env_scrub),
    ("C13_immutable_journal", _check_immutable_journal),
    ("C14_handoff_contract", _check_handoff_contract),
    ("C15_consent_gate_runtime", _check_consent_gate_runtime),
    ("C16_persistent_learning_loop", _check_persistent_learning_loop),
    ("C17_l2l_error_feedback", _check_l2l_error_feedback),
    ("C18_security_audit_receipt", _check_security_audit_receipt),
    ("C19_incident_autonomy_guard", _check_incident_autonomy_guard),
    ("C20_agent_workforce_sla", _check_agent_workforce_sla),
)


def run_conformance(pack_dir: pathlib.Path | str) -> dict[str, Any]:
    """Run all 12 executable conformance checks against an isolated copy of pack_dir."""
    src = pathlib.Path(pack_dir).resolve()
    if not src.is_dir():
        raise FileNotFoundError(f"pack directory not found: {src}")
    with tempfile.TemporaryDirectory(prefix="cstack-conf-") as tmp:
        ws = pathlib.Path(tmp) / src.name
        shutil.copytree(src, ws)
        results: list[dict[str, Any]] = []
        passed = 0
        for check_id, fn in CONFORMANCE_CHECKS:
            try:
                ok, detail = fn(ws)
            except Exception as exc:  # noqa: BLE001
                ok, detail = False, f"{type(exc).__name__}: {exc}"
            if ok:
                passed += 1
            results.append({"id": check_id, "ok": ok, "detail": detail})
    return {
        "pack": src.name,
        "ok": passed == len(results),
        "passed": passed,
        "total": len(results),
        "checks": results,
    }
