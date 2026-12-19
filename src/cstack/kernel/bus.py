"""Single-SQLite transactional event bus, state store, approvals, and outbox."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import sqlite3
import uuid
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from cstack.kernel.contracts import EventEnvelope, canonical_json, utc_now_iso
from cstack.kernel.policy import Policy

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE,
    schema_version TEXT NOT NULL,
    kind TEXT NOT NULL,
    role TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    policy_scopes_json TEXT NOT NULL,
    response_json TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS state (
    entity_id TEXT PRIMARY KEY,
    content_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    receiver TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    requester TEXT NOT NULL,
    approver TEXT,
    status TEXT NOT NULL, -- pending | approved | rejected | expired | invalidated
    reason TEXT,
    policy_scopes_json TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS outbox (
    id TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    receiver TEXT NOT NULL,
    tier INTEGER NOT NULL,
    priority INTEGER NOT NULL DEFAULT 10,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL, -- ready | leased | done | dead | cancelled
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 8,
    approval_id TEXT,
    policy_scopes_json TEXT NOT NULL,
    available_at TEXT NOT NULL,
    override_until TEXT,
    lease_owner TEXT,
    lease_until TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_ref TEXT NOT NULL UNIQUE,
    entity_id TEXT NOT NULL,
    account_type TEXT NOT NULL, -- revenue | cogs | expense | refund
    amount_decimal TEXT NOT NULL,
    currency TEXT NOT NULL,
    evidence_ref TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_journal_no_update
BEFORE UPDATE ON journal
BEGIN
    SELECT RAISE(ABORT, 'journal is immutable: UPDATE forbidden');
END;

CREATE TRIGGER IF NOT EXISTS trg_journal_no_delete
BEFORE DELETE ON journal
BEGIN
    SELECT RAISE(ABORT, 'journal is immutable: DELETE forbidden');
END;

CREATE TABLE IF NOT EXISTS handoffs (
    handoff_id TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL,
    from_module TEXT NOT NULL,
    to_module TEXT NOT NULL,
    contract_schema TEXT NOT NULL,
    evidence_ref TEXT,
    status TEXT NOT NULL, -- pending | verified | breached | blocked
    reason TEXT,
    consent_checked INTEGER NOT NULL DEFAULT 0,
    sla_due_at TEXT NOT NULL,
    verified_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS consent_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    outcome TEXT NOT NULL, -- allowed | blocked | leaked
    missing_tags_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_outbox_status_available ON outbox(status, priority, available_at);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_handoffs_status ON handoffs(status, sla_due_at);
"""


def _parse_iso(ts: str) -> dt.datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return dt.datetime.fromisoformat(ts)


def _future_iso(hours: float = 0.0, seconds: float = 0.0, base: Optional[dt.datetime] = None) -> str:
    ref = base or dt.datetime.now(dt.timezone.utc)
    return (ref + dt.timedelta(hours=hours, seconds=seconds)).isoformat().replace("+00:00", "Z")


class Flow:
    """Scoped transaction helper enforcing Tier 0 / Tier 1 / Tier 2 rules."""

    def __init__(self, conn: sqlite3.Connection, policy: Policy, entity_id: str, requester: str) -> None:
        self._conn = conn
        self.policy = policy
        self.entity_id = entity_id
        self.requester = requester
        self.queued: list[dict[str, Any]] = []
        self.requested: list[dict[str, Any]] = []

    def send(
        self,
        *,
        action: str,
        receiver: str,
        payload: dict[str, Any],
        priority: int = 10,
        max_attempts: int = 8,
    ) -> dict[str, Any]:
        """Queue a Tier 0 or Tier 1 action. Tier 2 actions are strictly forbidden here."""
        tier = self.policy.tier_for(action)
        if tier == 2:
            raise PermissionError(
                f"action {action!r} is Tier 2 and requires Flow.request() for human approval"
            )
        now = dt.datetime.now(dt.timezone.utc)
        now_iso = now.isoformat().replace("+00:00", "Z")
        override_until: Optional[str] = None
        available_at = now_iso
        if tier == 1:
            override_until = _future_iso(hours=self.policy.tier1_override_hours, base=now)
            available_at = override_until
        if action == "rollback":
            priority = 0

        item_id = f"obx-{uuid.uuid4().hex[:12]}"
        scopes = self.policy.approval_binding_scopes(("governance", "economics"))
        self._conn.execute(
            """
            INSERT INTO outbox (
                id, entity_id, action, receiver, tier, priority, payload_json,
                status, attempts, max_attempts, approval_id, policy_scopes_json,
                available_at, override_until, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'ready', 0, ?, NULL, ?, ?, ?, ?, ?)
            """,
            (
                item_id,
                self.entity_id,
                action,
                receiver,
                tier,
                priority,
                canonical_json(payload),
                max_attempts,
                canonical_json(scopes),
                available_at,
                override_until,
                now_iso,
                now_iso,
            ),
        )
        summary = {
            "outbox_id": item_id,
            "action": action,
            "receiver": receiver,
            "tier": tier,
            "override_until": override_until,
        }
        self.queued.append(summary)
        return summary

    def request(
        self,
        *,
        action: str,
        receiver: str,
        payload: dict[str, Any],
        reason: str = "",
        scope_keys: tuple[str, ...] = ("governance", "economics"),
    ) -> dict[str, Any]:
        """Create a Tier 2 human approval request bound to scoped policy hashes."""
        now = dt.datetime.now(dt.timezone.utc)
        now_iso = now.isoformat().replace("+00:00", "Z")
        expires_at = _future_iso(hours=self.policy.tier2_approval_ttl_hours, base=now)
        approval_id = f"apr-{uuid.uuid4().hex[:12]}"
        scopes = self.policy.approval_binding_scopes(scope_keys)
        self._conn.execute(
            """
            INSERT INTO approvals (
                id, entity_id, action, receiver, payload_json, requester,
                approver, status, reason, policy_scopes_json, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, 'pending', ?, ?, ?, ?)
            """,
            (
                approval_id,
                self.entity_id,
                action,
                receiver,
                canonical_json(payload),
                self.requester,
                reason,
                canonical_json(scopes),
                expires_at,
                now_iso,
            ),
        )
        summary = {
            "approval_id": approval_id,
            "action": action,
            "receiver": receiver,
            "status": "pending",
            "policy_scopes": scopes,
            "expires_at": expires_at,
        }
        self.requested.append(summary)
        return summary


class Bus:
    """Single-SQLite durable store for events, entity state, approvals, and outbox."""

    def __init__(self, db_path: pathlib.Path | str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            pathlib.Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA_SQL)

    def close(self) -> None:
        self._conn.close()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise

    def get_state(self, entity_id: str, conn: Optional[sqlite3.Connection] = None) -> dict[str, Any]:
        c = conn or self._conn
        row = c.execute("SELECT content_json FROM state WHERE entity_id = ?", (entity_id,)).fetchone()
        if row is None:
            return {"entity_id": entity_id, "locks": [], "counts": {}, "stage": "init"}
        return json.loads(row["content_json"])

    def put_state(self, entity_id: str, state: dict[str, Any], conn: Optional[sqlite3.Connection] = None) -> None:
        c = conn or self._conn
        c.execute(
            """
            INSERT INTO state (entity_id, content_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(entity_id) DO UPDATE SET
                content_json = excluded.content_json,
                updated_at = excluded.updated_at
            """,
            (entity_id, canonical_json(state), utc_now_iso()),
        )

    def lookup_event(self, fingerprint: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT response_json FROM events WHERE fingerprint = ?",
            (fingerprint,),
        ).fetchone()
        return json.loads(row["response_json"]) if row else None

    def list_events(self, *, entity_id: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        if entity_id:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE entity_id = ? ORDER BY id DESC LIMIT ?",
                (entity_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "fingerprint": r["fingerprint"],
                "kind": r["kind"],
                "role": r["role"],
                "entity_id": r["entity_id"],
                "payload": json.loads(r["payload_json"]),
                "policy_version": r["policy_version"],
                "policy_scopes": json.loads(r["policy_scopes_json"]),
                "response": json.loads(r["response_json"]),
                "occurred_at": r["occurred_at"],
            }
            for r in rows
        ]

    def list_approvals(self, *, status: Optional[str] = None) -> list[dict[str, Any]]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM approvals ORDER BY created_at DESC",
            ).fetchall()
        return [
            {
                "id": r["id"],
                "entity_id": r["entity_id"],
                "action": r["action"],
                "receiver": r["receiver"],
                "payload": json.loads(r["payload_json"]),
                "requester": r["requester"],
                "approver": r["approver"],
                "status": r["status"],
                "reason": r["reason"],
                "policy_scopes": json.loads(r["policy_scopes_json"]),
                "expires_at": r["expires_at"],
                "created_at": r["created_at"],
                "decided_at": r["decided_at"],
            }
            for r in rows
        ]

    def list_outbox(self, *, status: Optional[str] = None, limit: int = 200) -> list[dict[str, Any]]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM outbox WHERE status = ? ORDER BY priority ASC, created_at ASC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM outbox ORDER BY priority ASC, created_at ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "entity_id": r["entity_id"],
                "action": r["action"],
                "receiver": r["receiver"],
                "tier": r["tier"],
                "priority": r["priority"],
                "payload": json.loads(r["payload_json"]),
                "status": r["status"],
                "attempts": r["attempts"],
                "max_attempts": r["max_attempts"],
                "approval_id": r["approval_id"],
                "policy_scopes": json.loads(r["policy_scopes_json"]),
                "available_at": r["available_at"],
                "override_until": r["override_until"],
                "last_error": r["last_error"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def record_journal(
        self,
        conn: sqlite3.Connection,
        *,
        entry_ref: str,
        entity_id: str,
        account_type: str,
        amount_decimal: str,
        currency: str,
        evidence_ref: str,
    ) -> None:
        if account_type not in ("revenue", "cogs", "expense", "refund"):
            raise ValueError(f"invalid journal account_type: {account_type!r}")
        conn.execute(
            """
            INSERT INTO journal (
                entry_ref, entity_id, account_type, amount_decimal, currency, evidence_ref, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (entry_ref, entity_id, account_type, amount_decimal, currency, evidence_ref, utc_now_iso()),
        )

    def list_journal(self, *, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def record_handoff(
        self,
        conn: sqlite3.Connection,
        *,
        entity_id: str,
        from_module: str,
        to_module: str,
        contract_schema: str,
        evidence_ref: Optional[str],
        status: str = "pending",
        reason: str = "",
        consent_checked: bool = False,
        sla_hours: int = 24,
    ) -> str:
        hid = f"hnd-{uuid.uuid4().hex[:12]}"
        now = dt.datetime.now(dt.timezone.utc)
        now_iso = now.isoformat().replace("+00:00", "Z")
        due_iso = _future_iso(hours=sla_hours, base=now)
        verified_at = now_iso if status == "verified" else None
        conn.execute(
            """
            INSERT INTO handoffs (
                handoff_id, entity_id, from_module, to_module, contract_schema,
                evidence_ref, status, reason, consent_checked, sla_due_at, verified_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hid,
                entity_id,
                from_module,
                to_module,
                contract_schema,
                evidence_ref,
                status,
                reason,
                int(consent_checked),
                due_iso,
                verified_at,
                now_iso,
            ),
        )
        return hid

    def verify_handoff(self, *, handoff_id: str, evidence_ref: str) -> dict[str, Any]:
        if not evidence_ref.strip():
            raise ValueError("evidence_ref required to verify handoff")
        now_iso = utc_now_iso()
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE handoffs
                SET status = 'verified', evidence_ref = ?, verified_at = ?, reason = 'verified'
                WHERE handoff_id = ? AND status = 'pending'
                """,
                (evidence_ref, now_iso, handoff_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"pending handoff not found: {handoff_id!r}")
        return {"ok": True, "handoff_id": handoff_id, "status": "verified", "verified_at": now_iso}

    def list_handoffs(self, *, status: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM handoffs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM handoffs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_consent_event(
        self,
        conn: sqlite3.Connection,
        *,
        entity_id: str,
        action: str,
        outcome: str,
        missing_tags: list[str],
    ) -> None:
        conn.execute(
            """
            INSERT INTO consent_events (entity_id, action, outcome, missing_tags_json, recorded_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (entity_id, action, outcome, canonical_json(missing_tags), utc_now_iso()),
        )

    def record_event(
        self,
        conn: sqlite3.Connection,
        env: EventEnvelope,
        policy: Policy,
        response: dict[str, Any],
    ) -> None:
        conn.execute(
            """
            INSERT INTO events (
                fingerprint, schema_version, kind, role, entity_id,
                payload_json, policy_version, policy_scopes_json,
                response_json, occurred_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                env.fingerprint(),
                env.schema_version,
                env.kind,
                env.role,
                env.entity_id,
                canonical_json(env.payload),
                policy.version,
                canonical_json(policy.scope_hashes),
                canonical_json(response),
                env.occurred_at,
                utc_now_iso(),
            ),
        )


def is_expired(iso_ts: str, now: Optional[dt.datetime] = None) -> bool:
    ref = now or dt.datetime.now(dt.timezone.utc)
    return _parse_iso(iso_ts) <= ref
