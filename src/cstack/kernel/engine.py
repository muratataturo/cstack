"""Core kernel engine: applies role-bound events, locks, overrides, and Tier 2 approvals."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any, Mapping, Optional

from cstack.kernel.bus import Bus, Flow, is_expired
from cstack.kernel.contracts import (
    DEFAULT_EVENT_GROUPS,
    ContractError,
    EventEnvelope,
    PermissionDeniedError,
    utc_now_iso,
    validate_event,
)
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
            self._route_event(env, state, flow)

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
            }
            self.bus.record_event(conn, env, self.policy, response)
            return response

    def _route_event(self, env: EventEnvelope, state: dict[str, Any], flow: Flow) -> None:
        kind = env.kind
        p = env.payload
        if kind == "lead.captured":
            state["stage"] = "s1_lead"
            flow.send(action="qualify", receiver="demand", payload={"entity_id": env.entity_id, **p})
        elif kind == "lead.qualified":
            state["stage"] = "s2_qualified"
            flow.send(action="outreach", receiver="demand", payload={"entity_id": env.entity_id, **p})
        elif kind == "deal.closed":
            state["stage"] = "s3_closing_requested"
            flow.request(
                action="close",
                receiver="demand",
                payload={"entity_id": env.entity_id, **p},
                reason="Deal closure requires Tier 2 human approval",
            )
        elif kind == "delivery.ticket_opened":
            state["stage"] = "d1_ticket"
            locks = set(state.get("locks", []))
            if "capacity" in locks and not p.get("cost_saving", False):
                flow.request(
                    action="exception",
                    receiver="delivery",
                    payload={"entity_id": env.entity_id, **p},
                    reason="Capacity lock active; non-cost-saving build requires Tier 2 exception",
                )
            else:
                flow.send(action="spec", receiver="delivery", payload={"entity_id": env.entity_id, **p})
        elif kind == "delivery.spec_ready":
            state["stage"] = "d2_build"
            flow.send(action="build", receiver="delivery", payload={"entity_id": env.entity_id, **p})
        elif kind == "delivery.benchmark_recorded":
            if p.get("passed") is True and p.get("low_risk") is True:
                state["stage"] = "d4_canary"
                flow.send(action="canary", receiver="release", payload={"entity_id": env.entity_id, **p})
            else:
                state["stage"] = "d4_review"
                flow.request(
                    action="review_merge",
                    receiver="release",
                    payload={"entity_id": env.entity_id, **p},
                    reason="Non-trivial or failing benchmark requires Tier 2 review",
                )
        elif kind == "delivery.rolled_back":
            state["stage"] = "rolled_back"
            flow.send(action="rollback", receiver="release", payload={"entity_id": env.entity_id, **p})
            flow.send(action="record_insight", receiver="learning", payload={"entity_id": env.entity_id, **p})
        elif kind == "lock.toggled":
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
        elif kind == "approval.requested":
            action = str(p.get("action", "strategy"))
            receiver = str(p.get("receiver", "operator"))
            reason = str(p.get("reason", "Manual Tier 2 request"))
            flow.request(action=action, receiver=receiver, payload=dict(p.get("details", {})), reason=reason)
        elif kind == "incident.detected":
            severity = str(p.get("severity", "SEV3"))
            if severity == "SEV1":
                locks = set(state.get("locks", []))
                locks.add("freeze_all")
                state["locks"] = sorted(locks)
                flow.send(action="rollback", receiver="release", payload={"entity_id": env.entity_id, **p})
            flow.send(action="record_insight", receiver="learning", payload={"entity_id": env.entity_id, **p})
        else:
            # Generic audit/telemetry event: state counts recorded, no automatic side effects.
            pass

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
