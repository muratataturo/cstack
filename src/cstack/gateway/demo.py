"""Ephemeral offline demo runtime seeder for instant exploration."""

from __future__ import annotations

import json
import pathlib
import shutil
import tempfile
from dataclasses import dataclass
from typing import Any

from cstack.dev import AutonomyController, SessionStore
from cstack.kernel import Bus, DecisionLedger, KernelEngine, Policy

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]


@dataclass
class DemoRuntime:
    workspace: pathlib.Path
    policy: Policy
    bus: Bus
    ledger: DecisionLedger
    sessions: SessionStore
    autonomy: AutonomyController
    metrics: dict[str, Any]
    _tmp: tempfile.TemporaryDirectory[str]

    def close(self) -> None:
        self.sessions.close()
        self.bus.close()
        self._tmp.cleanup()


def build_demo_runtime(pack_name: str = "minimal-saas") -> DemoRuntime:
    """Create an isolated temporary demo workspace populated with realistic synthetic data."""
    tmp = tempfile.TemporaryDirectory(prefix="cstack-demo-")
    ws = pathlib.Path(tmp.name) / "workspace"
    pack_src = REPO_ROOT / "packs" / pack_name
    if not pack_src.is_dir():
        tmp.cleanup()
        raise FileNotFoundError(f"pack not found: {pack_src}")
    shutil.copytree(pack_src, ws)

    rt = ws / ".runtime"
    rt.mkdir(parents=True, exist_ok=True)
    db_path = rt / "company.sqlite"
    ledger_path = rt / "decisions.jsonl"

    policy = Policy.load(ws)
    bus = Bus(db_path)
    engine = KernelEngine(bus, policy)

    # Seed realistic flywheel events (demand, consent-checked close, immutable journal, delivery, DLQ).
    engine.apply(
        {"kind": "lead.captured", "entity_id": "acct-alpha", "payload": {"segment": "mid_market", "score": 84}},
        role="demand",
    )
    engine.apply(
        {"kind": "lead.captured", "entity_id": "acct-beta", "payload": {"segment": "smb", "score": 48}},
        role="demand",
    )
    engine.apply(
        {"kind": "lead.qualified", "entity_id": "acct-alpha", "payload": {"channel": "direct", "score": 84}},
        role="demand",
    )
    engine.apply(
        {
            "kind": "deal.closed",
            "entity_id": "deal-101",
            "payload": {"acv": "1200000", "term_months": 12, "consent_tags": ["tos_accepted"]},
        },
        role="demand",
    )
    engine.apply(
        {
            "kind": "payment.settled",
            "entity_id": "deal-101",
            "payload": {"revenue": "1200000", "cogs": "264000", "evidence_ref": "inv:2026-101"},
        },
        role="billing",
    )
    engine.apply(
        {"kind": "delivery.ticket_opened", "entity_id": "tkt-204", "payload": {"title": "Scoped hash cache"}},
        role="delivery",
    )
    engine.apply(
        {"kind": "delivery.benchmark_recorded", "entity_id": "tkt-203", "payload": {"passed": True, "low_risk": False}},
        role="ci",
    )
    engine.apply(
        {"kind": "delivery.released", "entity_id": "tkt-202", "payload": {"version": "demo-1"}},
        role="release",
    )
    engine.apply(
        {"kind": "approval.requested", "entity_id": "gov-01", "payload": {"action": "l3_promote", "receiver": "operator", "reason": "3 clean windows observed for L2->L3 gate"}},
        role="human",
    )
    engine.apply(
        {"kind": "delivery.spec_ready", "entity_id": "tkt-200", "payload": {"title": "Webhook retry test"}},
        role="delivery",
    )
    bus.connection.execute(
        "UPDATE outbox SET status = 'dead', attempts = 8, last_error = 'TimeoutError: upstream offline' WHERE entity_id = 'tkt-200'"
    )
    # Seed a consent-blocked close attempt, real learning outcomes -> PR proposal, L2L cycle, and handoff cards.
    engine.apply(
        {"kind": "deal.closed", "entity_id": "deal-102", "payload": {"acv": "600000"}},
        role="demand",
    )
    engine.apply(
        {"kind": "learning.outcome_recorded", "entity_id": "deal-091", "payload": {"side": "demand", "pattern": "slow_followup", "outcome": "LOSS", "annual_impact": "200000"}},
        role="sensors",
    )
    engine.apply(
        {"kind": "learning.outcome_recorded", "entity_id": "deal-092", "payload": {"side": "demand", "pattern": "slow_followup", "outcome": "LOSS", "annual_impact": "180000"}},
        role="sensors",
    )
    engine.apply(
        {"kind": "clock.tick", "entity_id": "weekly-compile", "payload": {}},
        role="clock",
    )
    engine.apply(
        {"kind": "l2l.target_set", "entity_id": "tgt-gm", "payload": {"target_id": "tgt-gm", "metric_key": "gross_margin", "target_value": "0.80", "higher_is_better": True}},
        role="human",
    )
    engine.apply(
        {"kind": "l2l.plan_submitted", "entity_id": "pln-gm-1", "payload": {"plan_id": "pln-gm-1", "target_id": "tgt-gm", "forecast_value": "0.78"}},
        role="sensors",
    )
    from cstack.backbone import SteeringLedger, UnifiedAuditBus
    from cstack.factory.improvement_store import ImprovementStore

    imp = ImprovementStore(bus)
    imp.scan_intermediate_improvements()
    imp.compute_retry_budget(module="delivery")

    # Seed Backbone (Audit Bus + Steering) and F2/F3 demo fixtures.
    ab = UnifiedAuditBus(rt / "audit_bus")
    ab.collect(
        source="ci",
        event_type="exact_head_verified",
        actor="runner",
        summary="Demo CI check verified",
        requester="author-1",
        approver="verifier-1",
        require_sod=True,
    )
    ab.record_type2_run("daily", summary="demo ok")

    st = SteeringLedger(ws / "steering")
    st.init_topic("demo-ux-loop", title="Cognitive UX check", objective="Validate Ranked Pick Ups")
    st.step("demo-ux-loop", event="start", summary="Running baseline check")
    st.step("demo-ux-loop", event="finish", summary="3 non-color-only Pick Ups verified")
    st.init_topic("demo-pricing-hold", title="Pricing tier review", objective="Reconsider SMB tier")
    st.step("demo-pricing-hold", event="hold", summary="Awaiting telemetry")

    (ws / "factories" / "corporate_ops.json").write_text(
        json.dumps(
            {
                "deliverables": [
                    {"id": "fin-pnl", "domain": "finance", "present": True},
                    {"id": "sec-soc", "domain": "security", "present": True},
                    {"id": "leg-tos", "domain": "legal", "present": False},
                ],
                "recurring_costs": [
                    {"id": "cloud-core", "monthly_amount": "12000", "owner": "infra", "idle": False},
                ],
                "monthly_cost_cap": "20000",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (ws / "factories" / "resilience.json").write_text(
        json.dumps(
            {
                "statutory_items": [
                    {"id": "tax-q4", "due_date": "2027-01-10"},
                    {"id": "board-q1", "due_date": "2027-02-20"},
                ],
                "gtm_pipeline_values": None,
                "risks": [
                    {"id": "r-key-person", "severity": "high"},
                    {"id": "r-vendor", "severity": "medium"},
                ],
                "dilution_input": {
                    "pre_money_valuation": "800000000",
                    "new_investment": "200000000",
                    "option_pool_pct": "10",
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    ledger = DecisionLedger(ledger_path)
    ledger.record_decision(
        decision_id="DEC-001",
        prompt="Policy hash scope granularity",
        options=["A: 4 scopes (governance/economics/factories/content)", "B: Single global hash", "C: Per-file hash"],
        chosen="A: 4 scopes (governance/economics/factories/content)",
        actor="operator",
        rationale="Prevent copy/research edits from invalidating pending Tier 2 approvals",
        policy_scopes=policy.scope_hashes,
    )
    ledger.record_decision(
        decision_id="DEC-002",
        prompt="Release calendar freeze",
        options=["A: Fri-Sun freeze + Tue/Wed breaking", "B: Unconstrained deploys"],
        chosen="A: Fri-Sun freeze + Tue/Wed breaking",
        actor="operator",
        rationale="Match downstream stability policy",
        policy_scopes=policy.scope_hashes,
    )

    sessions = SessionStore(db_path)
    sessions.create(
        session_id="ses-01",
        task_id="task-scoped-cache",
        backend="pi",
        objective="Add memoization for scoped policy hash calculation",
        worktree_path=".runtime/worktrees/task-scoped-cache",
    )
    sessions.checkpoint(
        "ses-01",
        status="verifying",
        progress="Core implementation and unit tests green",
        unknowns="None",
        next_action="Run independent verifier session",
    )
    sessions.create(
        session_id="ses-02",
        task_id="task-l2l-cards",
        backend="codex",
        objective="Verify payload-free DLQ escalation card rendering",
        worktree_path=".runtime/worktrees/task-l2l-cards",
    )
    sessions.checkpoint(
        "ses-02",
        status="running",
        progress="Inspecting card schema and empty states",
        unknowns="Confirm truncation length for long error classes",
        next_action="Submit checkpoint and red/green gate",
    )

    autonomy = AutonomyController(rt)
    # Empty metrics override: gateway derives real KPIs directly from SQLite.
    metrics: dict[str, Any] = {}

    return DemoRuntime(
        workspace=ws,
        policy=policy,
        bus=bus,
        ledger=ledger,
        sessions=sessions,
        autonomy=autonomy,
        metrics=metrics,
        _tmp=tmp,
    )
