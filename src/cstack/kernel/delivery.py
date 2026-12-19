"""Transactional outbox leasing, backoff, DLQ, pre-dispatch re-check, and HMAC verification."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import time
from typing import Callable, Optional

from cstack.kernel.bus import Bus, is_expired
from cstack.kernel.policy import Policy

SenderFn = Callable[[dict[str, object]], None]


def verify_hmac_webhook(
    *,
    payload_bytes: bytes,
    secret: str,
    timestamp: str,
    signature_hex: str,
    max_skew_seconds: int = 300,
    now_ts: Optional[float] = None,
) -> bool:
    """Verify timestamped HMAC-SHA256 webhook signature against replay & tampering."""
    if not secret or not timestamp or not signature_hex:
        return False
    try:
        ts_val = int(timestamp)
    except ValueError:
        return False
    ref = time.time() if now_ts is None else now_ts
    if abs(ref - ts_val) > max_skew_seconds:
        return False
    signed = f"{ts_val}.".encode("utf-8") + payload_bytes
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_hex.lower())


class OutboxDispatcher:
    """Leases ready outbox items, re-checks invariants, retries with backoff, and tracks DLQ."""

    def __init__(self, bus: Bus, policy: Policy, *, lease_seconds: int = 300) -> None:
        self.bus = bus
        self.policy = policy
        self.lease_seconds = lease_seconds

    def _check_available(self, item: dict[str, object], now: dt.datetime) -> Optional[str]:
        scopes = item["policy_scopes"]
        assert isinstance(scopes, dict)
        # Rollbacks bypass policy-change invalidation so safety recovery never stalls.
        if item["action"] != "rollback" and not self.policy.scopes_match(scopes):
            return "policy_scope_changed"

        approval_id = item.get("approval_id")
        if approval_id:
            row = self.bus.connection.execute(
                "SELECT status, expires_at, policy_scopes_json FROM approvals WHERE id = ?",
                (approval_id,),
            ).fetchone()
            if row is None:
                return "approval_missing"
            if row["status"] != "approved":
                return f"approval_{row['status']}"
            if is_expired(row["expires_at"], now):
                return "approval_expired"
            if not self.policy.scopes_match(json.loads(row["policy_scopes_json"])):
                return "approval_policy_scope_changed"

        state = self.bus.get_state(str(item["entity_id"]))
        locks = set(state.get("locks", []))
        if "freeze_all" in locks and item["action"] not in ("rollback", "record_insight"):
            return "locked_freeze_all"
        return None

    def lease_batch(self, *, worker_id: str, limit: int = 20, now: Optional[dt.datetime] = None) -> list[dict[str, object]]:
        ref = now or dt.datetime.now(dt.timezone.utc)
        now_iso = ref.isoformat().replace("+00:00", "Z")
        lease_until = (ref + dt.timedelta(seconds=self.lease_seconds)).isoformat().replace("+00:00", "Z")
        leased: list[dict[str, object]] = []
        with self.bus.transaction() as conn:
            rows = conn.execute(
                """
                SELECT * FROM outbox
                WHERE (status = 'ready' AND available_at <= ?)
                   OR (status = 'leased' AND lease_until <= ?)
                ORDER BY priority ASC, available_at ASC, created_at ASC
                LIMIT ?
                """,
                (now_iso, now_iso, limit),
            ).fetchall()
            for r in rows:
                conn.execute(
                    """
                    UPDATE outbox
                    SET status = 'leased', lease_owner = ?, lease_until = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (worker_id, lease_until, now_iso, r["id"]),
                )
                leased.append(
                    {
                        "id": r["id"],
                        "entity_id": r["entity_id"],
                        "action": r["action"],
                        "receiver": r["receiver"],
                        "tier": r["tier"],
                        "priority": r["priority"],
                        "payload": json.loads(r["payload_json"]),
                        "attempts": r["attempts"],
                        "max_attempts": r["max_attempts"],
                        "approval_id": r["approval_id"],
                        "policy_scopes": json.loads(r["policy_scopes_json"]),
                        "idempotency_key": r["id"],
                    }
                )
        return leased

    def drain(
        self,
        sender: SenderFn,
        *,
        worker_id: str = "local-dispatcher",
        limit: int = 20,
        now: Optional[dt.datetime] = None,
    ) -> dict[str, int]:
        ref = now or dt.datetime.now(dt.timezone.utc)
        now_iso = ref.isoformat().replace("+00:00", "Z")
        stats = {"done": 0, "retried": 0, "dead": 0, "cancelled": 0}
        batch = self.lease_batch(worker_id=worker_id, limit=limit, now=ref)

        for item in batch:
            blocked_reason = self._check_available(item, ref)
            if blocked_reason:
                with self.bus.transaction() as conn:
                    conn.execute(
                        """
                        UPDATE outbox
                        SET status = 'cancelled', last_error = ?, lease_owner = NULL, lease_until = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (blocked_reason, now_iso, item["id"]),
                    )
                stats["cancelled"] += 1
                continue

            try:
                sender(item)
            except Exception as exc:  # noqa: BLE001
                attempts = int(item["attempts"]) + 1
                max_attempts = int(item["max_attempts"])
                err_msg = f"{type(exc).__name__}: {exc}"[:300]
                if attempts >= max_attempts:
                    with self.bus.transaction() as conn:
                        conn.execute(
                            """
                            UPDATE outbox
                            SET status = 'dead', attempts = ?, last_error = ?,
                                lease_owner = NULL, lease_until = NULL, updated_at = ?
                            WHERE id = ?
                            """,
                            (attempts, err_msg, now_iso, item["id"]),
                        )
                    stats["dead"] += 1
                else:
                    delay_seconds = min(3600, 2 ** attempts)
                    retry_at = (ref + dt.timedelta(seconds=delay_seconds)).isoformat().replace("+00:00", "Z")
                    with self.bus.transaction() as conn:
                        conn.execute(
                            """
                            UPDATE outbox
                            SET status = 'ready', attempts = ?, last_error = ?,
                                available_at = ?, lease_owner = NULL, lease_until = NULL, updated_at = ?
                            WHERE id = ?
                            """,
                            (attempts, err_msg, retry_at, now_iso, item["id"]),
                        )
                    stats["retried"] += 1
            else:
                with self.bus.transaction() as conn:
                    conn.execute(
                        """
                        UPDATE outbox
                        SET status = 'done', attempts = attempts + 1, last_error = NULL,
                            lease_owner = NULL, lease_until = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (now_iso, item["id"]),
                    )
                stats["done"] += 1

        return stats
