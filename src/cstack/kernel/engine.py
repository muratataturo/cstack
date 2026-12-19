"""Core kernel engine: applies role-bound events, locks, overrides, and Tier 2 approvals."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any, Mapping, Optional

from cstack.kernel.bus import Bus, Flow, is_expired
from cstack.kernel.consent import check_contract_and_consent
from cstack.kernel.contracts import (
    DEFAULT_EVENT_GROUPS,
    ContractError,
    EventEnvelope,
    PermissionDeniedError,
    utc_now_iso,
    validate_event,
)
from cstack.kernel.math import to_decimal
from cstack.kernel.policy import Policy


class KernelEngine:
    """Deterministic Company-as-Code kernel executing events inside single-SQLite transactions."""

    def __init__(
        self,
        bus: Bus,
        policy: Policy,
        *,
        event_groups: Mapping[str, str] = DEFAULT_EVENT_GROUPS,
    ) -> None:
        self.bus = bus
        self.policy = policy
        self.event_groups = event_groups

    def apply(self, raw_event: Mapping[str, Any], *, role: str) -> dict[str, Any]:
        """Validate and idempotently apply an event under the caller's role."""
        env = validate_event(raw_event, role=role, event_groups=self.event_groups)
        fp = env.fingerprint()
        existing = self.bus.lookup_event(fp)
        if existing is not None:
            return {**existing, "duplicate": True}

        with self.bus.transaction() as conn:
            # Double-check idempotency inside the write lock.
            row = conn.execute("SELECT response_json FROM events WHERE fingerprint = ?", (fp,)).fetchone()
            if row is not None:
                return {**json.loads(row["response_json"]), "duplicate": True}

            state = self.bus.get_state(env.entity_id, conn=conn)
            counts = dict(state.get("counts", {}))
            counts[env.kind] = counts.get(env.kind, 0) + 1
            state["counts"] = counts
            state["last_event"] = env.kind
            state["last_event_at"] = env.occurred_at

            flow = Flow(conn, self.policy, env.entity_id, requester=role)
            gate_outcome = self._route_event(conn, env, state, flow)

            self.bus.put_state(env.entity_id, state, conn=conn)
            response = {
                "ok": True,
                "duplicate": False,
                "fingerprint": fp,
                "entity_id": env.entity_id,
                "kind": env.kind,
                "policy_version": self.policy.version,
                "queued": flow.queued,
                "requested": flow.requested,
                "locks": state.get("locks", []),
                "gate": gate_outcome,
            }
            self.bus.record_event(conn, env, self.policy, response)
            return response

    def _route_event(
        self,
        conn: Any,
        env: EventEnvelope,
        state: dict[str, Any],
        flow: Flow,
    ) -> dict[str, Any]:
        kind = env.kind
        p = env.payload
        currency = str(self.policy.company.get("currency", "JPY"))
        consent_tags = p.get("consent_tags", [])
        if not isinstance(consent_tags, list):
            consent_tags = []
        evidence_ref = str(p.get("evidence_ref") or f"ev:{env.fingerprint()[:12]}")

        if kind == "lead.captured":
            state["stage"] = "s1_lead"
            flow.send(action="qualify", receiver="demand", payload={"entity_id": env.entity_id, **p})
            return {"ok": True, "reason": "lead_captured"}

        if kind == "lead.qualified":
            state["stage"] = "s2_qualified"
            flow.send(action="outreach", receiver="demand", payload={"entity_id": env.entity_id, **p})
            self.bus.record_handoff(
                conn,
                entity_id=env.entity_id,
                from_module="demand",
                to_module="demand.outreach",
                contract_schema="cstack.handoff.qualified/v1",
                evidence_ref=evidence_ref,
                status="pending",
            )
            return {"ok": True, "reason": "lead_qualified"}

        if kind == "deal.closed":
            gate = check_contract_and_consent(
                self.policy,
                action="close",
                consent_tags=[str(t) for t in consent_tags],
                require_consent=True,
            )
            self.bus.record_consent_event(
                conn,
                entity_id=env.entity_id,
                action="close",
                outcome="allowed" if gate["ok"] else "blocked",
                missing_tags=gate["missing_consent_tags"],
            )
            if not gate["ok"]:
                state["stage"] = "s3_blocked_consent"
                self.bus.record_handoff(
                    conn,
                    entity_id=env.entity_id,
                    from_module="demand",
                    to_module="delivery",
                    contract_schema="cstack.handoff.order/v1",
                    evidence_ref=evidence_ref,
                    status="blocked",
                    reason=gate["reason"],
                    consent_checked=True,
                )
                return gate
            state["stage"] = "s3_closing_requested"
            self.bus.record_handoff(
                conn,
                entity_id=env.entity_id,
                from_module="demand",
                to_module="delivery",
                contract_schema="cstack.handoff.order/v1",
                evidence_ref=evidence_ref,
                status="pending",
                consent_checked=True,
            )
            flow.request(
                action="close",
                receiver="demand",
                payload={"entity_id": env.entity_id, **p},
                reason="Deal closure requires Tier 2 human approval",
            )
            return gate

        if kind == "payment.settled":
            rev = to_decimal(p.get("revenue"), allow_none=True)
            cogs = to_decimal(p.get("cogs"), allow_none=True)
            if rev is not None:
                self.bus.record_journal(
                    conn,
                    entry_ref=f"{env.fingerprint()[:16]}:rev",
                    entity_id=env.entity_id,
                    account_type="revenue",
                    amount_decimal=str(rev),
                    currency=currency,
                    evidence_ref=evidence_ref,
                )
            if cogs is not None:
                self.bus.record_journal(
                    conn,
                    entry_ref=f"{env.fingerprint()[:16]}:cogs",
                    entity_id=env.entity_id,
                    account_type="cogs",
                    amount_decimal=str(cogs),
                    currency=currency,
                    evidence_ref=evidence_ref,
                )
            self.bus.record_handoff(
                conn,
                entity_id=env.entity_id,
                from_module="billing",
                to_module="journal",
                contract_schema="cstack.handoff.settlement/v1",
                evidence_ref=evidence_ref,
                status="verified" if rev is not None else "pending",
            )
            state["stage"] = "s4_paid"
            return {"ok": True, "reason": "journal_posted"}

        if kind == "delivery.ticket_opened":
            state["stage"] = "d1_ticket"
            locks = set(state.get("locks", []))
            if "capacity" in locks and not p.get("cost_saving", False):
                flow.request(
                    action="exception",
                    receiver="delivery",
                    payload={"entity_id": env.entity_id, **p},
                    reason="Capacity lock active; non-cost-saving build requires Tier 2 exception",
                )
                return {"ok": False, "reason": "capacity_lock"}
            flow.send(action="spec", receiver="delivery", payload={"entity_id": env.entity_id, **p})
            return {"ok": True, "reason": "ticket_opened"}

        if kind == "delivery.spec_ready":
            state["stage"] = "d2_build"
            flow.send(action="build", receiver="delivery", payload={"entity_id": env.entity_id, **p})
            self.bus.record_handoff(
                conn,
                entity_id=env.entity_id,
                from_module="delivery.spec",
                to_module="delivery.build",
                contract_schema="cstack.handoff.spec/v1",
                evidence_ref=evidence_ref,
                status="pending",
            )
            return {"ok": True, "reason": "spec_ready"}

        if kind == "delivery.benchmark_recorded":
            passed = p.get("passed") is True
            state["benchmark_passed"] = passed
            if passed and p.get("low_risk") is True:
                state["stage"] = "d4_canary"
                flow.send(action="canary", receiver="release", payload={"entity_id": env.entity_id, **p})
                self.bus.record_handoff(
                    conn,
                    entity_id=env.entity_id,
                    from_module="ci",
                    to_module="release",
                    contract_schema="cstack.handoff.benchmark/v1",
                    evidence_ref=evidence_ref,
                    status="verified",
                )
                return {"ok": True, "reason": "auto_canary"}
            state["stage"] = "d4_review"
            flow.request(
                action="review_merge",
                receiver="release",
                payload={"entity_id": env.entity_id, **p},
                reason="Non-trivial or failing benchmark requires Tier 2 review",
            )
            self.bus.record_handoff(
                conn,
                entity_id=env.entity_id,
                from_module="ci",
                to_module="release",
                contract_schema="cstack.handoff.benchmark/v1",
                evidence_ref=evidence_ref,
                status="pending" if passed else "blocked",
                reason="" if passed else "benchmark_failed",
            )
            return {"ok": passed, "reason": "review_merge_requested"}

        if kind == "delivery.released":
            state["stage"] = "d5_released"
            self.bus.record_handoff(
                conn,
                entity_id=env.entity_id,
                from_module="release",
                to_module="monitor",
                contract_schema="cstack.handoff.release/v1",
                evidence_ref=evidence_ref,
                status="verified",
            )
            return {"ok": True, "reason": "released"}

        if kind == "delivery.rolled_back":
            state["stage"] = "rolled_back"
            flow.send(action="rollback", receiver="release", payload={"entity_id": env.entity_id, **p})
            flow.send(action="record_insight", receiver="learning", payload={"entity_id": env.entity_id, **p})
            self.bus.record_handoff(
                conn,
                entity_id=env.entity_id,
                from_module="monitor",
                to_module="learning",
                contract_schema="cstack.handoff.rollback/v1",
                evidence_ref=evidence_ref,
                status="pending",
            )
            return {"ok": True, "reason": "rollback_queued"}

        if kind == "lock.toggled":
            lock_name = p.get("lock")
            enabled = p.get("enabled")
            if not isinstance(lock_name, str) or not lock_name.strip() or not isinstance(enabled, bool):
                raise ContractError("lock.toggled requires string 'lock' and bool 'enabled'")
            locks = set(state.get("locks", []))
            if enabled:
                locks.add(lock_name)
            else:
                locks.discard(lock_name)
            state["locks"] = sorted(locks)
            return {"ok": True, "reason": "lock_updated"}

        if kind == "approval.requested":
            action = str(p.get("action", "strategy"))
            receiver = str(p.get("receiver", "operator"))
            reason = str(p.get("reason", "Manual Tier 2 request"))
            flow.request(action=action, receiver=receiver, payload=dict(p.get("details", {})), reason=reason)
            return {"ok": True, "reason": "approval_requested"}

        if kind == "incident.detected":
            severity = str(p.get("severity", "SEV3"))
            if severity == "SEV1":
                locks = set(state.get("locks", []))
                locks.add("freeze_all")
                state["locks"] = sorted(locks)
                flow.send(action="rollback", receiver="release", payload={"entity_id": env.entity_id, **p})
            flow.send(action="record_insight", receiver="learning", payload={"entity_id": env.entity_id, **p})
            return {"ok": True, "reason": f"incident_{severity.lower()}"}

        if kind == "learning.outcome_recorded":
            from cstack.factory.improvement_store import ImprovementStore

            store = ImprovementStore(self.bus)
            return store.record_outcome(
                entity_id=env.entity_id,
                side=str(p.get("side", "delivery")),
                pattern=str(p.get("pattern", "unspecified")),
                outcome=str(p.get("outcome", "LOSS")),
                annual_impact=str(p.get("annual_impact", "0")),
                evidence_ref=evidence_ref,
                conn=conn,
            )

        if kind == "learning.pr_merged":
            from cstack.factory.improvement_store import ImprovementStore

            store = ImprovementStore(self.bus)
            return store.reconcile_merged_experiment(
                experiment_id=str(p["experiment_id"]),
                merged_content_sha256=str(p["merged_content_sha256"]),
                baseline_metric=str(p["baseline_metric"]) if p.get("baseline_metric") is not None else None,
                conn=conn,
            )

        if kind == "l2l.target_set":
            from cstack.factory.improvement_store import ImprovementStore

            store = ImprovementStore(self.bus)
            return store.set_l2l_target(
                target_id=str(p.get("target_id", env.entity_id)),
                metric_key=str(p["metric_key"]),
                target_value=str(p["target_value"]),
                higher_is_better=bool(p.get("higher_is_better", True)),
                conn=conn,
            )

        if kind == "l2l.plan_submitted":
            from cstack.factory.improvement_store import ImprovementStore

            store = ImprovementStore(self.bus)
            return store.submit_l2l_plan(
                plan_id=str(p.get("plan_id", env.entity_id)),
                target_id=str(p["target_id"]),
                forecast_value=str(p["forecast_value"]),
                evidence_ref=evidence_ref,
                conn=conn,
            )

        if kind == "clock.tick":
            from cstack.factory.improvement_store import ImprovementStore

            store = ImprovementStore(self.bus)
            proposals = store.compile_and_persist_proposals(conn=conn)
            return {"ok": True, "reason": "tick_compiled", "proposals_created": len(proposals)}

        return {"ok": True, "reason": "recorded"}

    def decide_approval(
        self,
        *,
        approval_id: str,
        decision: str,
        approver: str,
        reason: str = "",
        now: Optional[dt.datetime] = None,
    ) -> dict[str, Any]:
        """Approve or reject a pending Tier 2 approval with SoD & scoped policy hash checks."""
        if decision not in ("approved", "rejected"):
            raise ContractError("decision must be 'approved' or 'rejected'")
        ref = now or dt.datetime.now(dt.timezone.utc)
        now_iso = ref.isoformat().replace("+00:00", "Z")

        with self.bus.transaction() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            if row is None:
                raise ContractError(f"approval not found: {approval_id!r}")
            if row["status"] != "pending":
                raise ContractError(f"approval {approval_id!r} already finalized as {row['status']!r}")
            if is_expired(row["expires_at"], ref):
                conn.execute(
                    "UPDATE approvals SET status = 'expired', decided_at = ?, reason = ? WHERE id = ?",
                    (now_iso, "ttl_expired", approval_id),
                )
                return {"ok": False, "status": "expired", "approval_id": approval_id}

            if row["requester"] == approver:
                raise PermissionDeniedError(
                    f"SoD violation: requester {row['requester']!r} cannot approve own request"
                )

            scopes = json.loads(row["policy_scopes_json"])
            if decision == "approved" and not self.policy.scopes_match(scopes):
                conn.execute(
                    "UPDATE approvals SET status = 'invalidated', decided_at = ?, reason = ? WHERE id = ?",
                    (now_iso, "policy_scope_changed", approval_id),
                )
                return {"ok": False, "status": "invalidated", "approval_id": approval_id}

            conn.execute(
                "UPDATE approvals SET status = ?, approver = ?, reason = ?, decided_at = ? WHERE id = ?",
                (decision, approver, reason or row["reason"], now_iso, approval_id),
            )
            outbox_id: Optional[str] = None
            if decision == "approved":
                outbox_id = f"obx-{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO outbox (
                        id, entity_id, action, receiver, tier, priority, payload_json,
                        status, attempts, max_attempts, approval_id, policy_scopes_json,
                        available_at, override_until, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 2, 5, ?, 'ready', 0, 8, ?, ?, ?, NULL, ?, ?)
                    """,
                    (
                        outbox_id,
                        row["entity_id"],
                        row["action"],
                        row["receiver"],
                        row["payload_json"],
                        approval_id,
                        row["policy_scopes_json"],
                        now_iso,
                        now_iso,
                        now_iso,
                    ),
                )
            return {
                "ok": True,
                "status": decision,
                "approval_id": approval_id,
                "approver": approver,
                "outbox_id": outbox_id,
            }

    def override_outbox(self, *, outbox_id: str, reason: str = "operator_override") -> dict[str, Any]:
        """Cancel a queued Tier 1 action during its override window."""
        with self.bus.transaction() as conn:
            row = conn.execute("SELECT status, tier FROM outbox WHERE id = ?", (outbox_id,)).fetchone()
            if row is None:
                raise ContractError(f"outbox item not found: {outbox_id!r}")
            if row["status"] != "ready":
                raise ContractError(f"cannot override item in status {row['status']!r}")
            if row["tier"] != 1:
                raise ContractError("only Tier 1 queued actions can be overridden")
            conn.execute(
                "UPDATE outbox SET status = 'cancelled', last_error = ?, updated_at = ? WHERE id = ?",
                (reason, utc_now_iso(), outbox_id),
            )
            return {"ok": True, "outbox_id": outbox_id, "status": "cancelled", "reason": reason}
