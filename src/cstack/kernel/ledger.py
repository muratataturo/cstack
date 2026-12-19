"""Tamper-evident SHA-256 hash-chained System-1 decision and audit ledger."""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any, Optional

from cstack.kernel.contracts import AuditEnvelope, canonical_json, utc_now_iso

GENESIS_HASH = "0" * 64


def _entry_hash(prev_hash: str, record: dict[str, Any]) -> str:
    payload = canonical_json({"prev_hash": prev_hash, "record": record})
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_hash_chain(entries: list[dict[str, Any]]) -> tuple[bool, Optional[str]]:
    """Verify sequential SHA-256 hash chaining across ledger entries."""
    expected_prev = GENESIS_HASH
    for idx, entry in enumerate(entries):
        if entry.get("prev_hash") != expected_prev:
            return False, f"entry {idx}: prev_hash mismatch"
        record = entry.get("record")
        if not isinstance(record, dict):
            return False, f"entry {idx}: missing record object"
        computed = _entry_hash(expected_prev, record)
        if entry.get("hash") != computed:
            return False, f"entry {idx}: hash mismatch"
        expected_prev = computed
    return True, None


class DecisionLedger:
    """Append-only SHA-256 hash-chained JSONL ledger for System-1 choices & audits."""

    def __init__(self, path: pathlib.Path | str) -> None:
        self.path = pathlib.Path(path)

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        entries: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entries.append(json.loads(line))
        return entries

    def verify(self) -> tuple[bool, Optional[str], int]:
        entries = self.read_all()
        ok, err = verify_hash_chain(entries)
        return ok, err, len(entries)

    def _append(self, record: dict[str, Any]) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = self.read_all()
        ok, err = verify_hash_chain(existing)
        if not ok:
            raise ValueError(f"cannot append to corrupted ledger: {err}")
        prev_hash = existing[-1]["hash"] if existing else GENESIS_HASH
        seq = len(existing) + 1
        envelope = {
            "seq": seq,
            "prev_hash": prev_hash,
            "record": record,
            "hash": _entry_hash(prev_hash, record),
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(canonical_json(envelope) + "\n")
        return envelope

    def record_decision(
        self,
        *,
        decision_id: str,
        prompt: str,
        options: list[str],
        chosen: str,
        actor: str,
        rationale: str = "",
        policy_scopes: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        if chosen not in options:
            raise ValueError(f"chosen option {chosen!r} must be one of {options!r}")
        record = {
            "kind": "system1_decision",
            "decision_id": decision_id,
            "prompt": prompt,
            "options": list(options),
            "chosen": chosen,
            "actor": actor,
            "rationale": rationale,
            "policy_scopes": dict(policy_scopes or {}),
            "recorded_at": utc_now_iso(),
        }
        return self._append(record)

    def record_audit(self, envelope: AuditEnvelope) -> dict[str, Any]:
        record = {
            "kind": "audit_envelope",
            **envelope.to_dict(),
        }
        return self._append(record)
