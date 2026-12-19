"""Steering Experiment Ledger: hash-chained topics, terminal checks, reconsideration lineage, stall rate."""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any, Mapping, Optional

from cstack.kernel.contracts import canonical_json, utc_now_iso

GENESIS = "0" * 64
TERMINAL_STATUSES = frozenset({"finished", "checkpointed", "hold", "unmet", "abandoned"})


def _event_hash(prev_hash: str, payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json({"prev_hash": prev_hash, "payload": payload}).encode("utf-8")).hexdigest()


class SteeringLedger:
    """Append-only hash-chained experiment timeline across topics."""

    def __init__(self, root_dir: pathlib.Path | str) -> None:
        self.root = pathlib.Path(root_dir).resolve()

    def _topic_file(self, topic_id: str) -> pathlib.Path:
        return self.root / topic_id / "timeline.jsonl"

    def _read_topic(self, topic_id: str) -> list[dict[str, Any]]:
        path = self._topic_file(topic_id)
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _append(self, topic_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._topic_file(topic_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = self._read_topic(topic_id)
        ok, err = self.verify_topic(topic_id)
        if not ok:
            raise ValueError(f"corrupted steering topic {topic_id}: {err}")
        prev = existing[-1]["hash"] if existing else GENESIS
        entry = {
            "seq": len(existing) + 1,
            "prev_hash": prev,
            "payload": payload,
            "hash": _event_hash(prev, payload),
        }
        with path.open("a", encoding="utf-8") as fh:
            fh.write(canonical_json(entry) + "\n")
        return entry

    def init_topic(
        self,
        topic_id: str,
        *,
        title: str,
        objective: str,
        parent_experiment_id: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._append(
            topic_id,
            {
                "event": "init",
                "title": title,
                "objective": objective,
                "parent_experiment_id": parent_experiment_id,
                "status": "initialized",
                "at": utc_now_iso(),
            },
        )

    def step(
        self,
        topic_id: str,
        *,
        event: str,
        summary: str,
        evidence_ref: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict[str, Any]:
        allowed_events = {"start", "run", "capture", "finish", "checkpoint", "hold", "unmet", "abandon"}
        if event not in allowed_events:
            raise ValueError(f"unsupported steering event: {event!r}")
        derived_status = status or {
            "start": "running",
            "run": "running",
            "capture": "capturing",
            "finish": "finished",
            "checkpoint": "checkpointed",
            "hold": "hold",
            "unmet": "unmet",
            "abandon": "abandoned",
        }[event]
        return self._append(
            topic_id,
            {
                "event": event,
                "summary": summary,
                "evidence_ref": evidence_ref,
                "status": derived_status,
                "at": utc_now_iso(),
            },
        )

    def verify_topic(self, topic_id: str) -> tuple[bool, Optional[str]]:
        entries = self._read_topic(topic_id)
        expected = GENESIS
        for idx, e in enumerate(entries):
            if e.get("prev_hash") != expected:
                return False, f"entry {idx}: prev_hash mismatch"
            if e.get("hash") != _event_hash(expected, e.get("payload", {})):
                return False, f"entry {idx}: hash mismatch"
            expected = e["hash"]
        return True, None

    def check_all(self, *, require_terminal: bool = False) -> dict[str, Any]:
        """Audit all steering topics: hash integrity, terminal status, pending/stall rate, reconsiderations."""
        if not self.root.is_dir():
            return {
                "ok": True,
                "topics_count": 0,
                "pending_count": 0,
                "stall_rate": 0.0,
                "reconsideration_candidates": [],
                "topics": [],
            }
        topics: list[dict[str, Any]] = []
        pending = 0
        reconsider: list[str] = []
        all_ok = True
        for d in sorted(p for p in self.root.iterdir() if p.is_dir() and (p / "timeline.jsonl").is_file()):
            tid = d.name
            ok, err = self.verify_topic(tid)
            entries = self._read_topic(tid)
            last_status = entries[-1]["payload"].get("status", "unknown") if entries else "empty"
            is_terminal = last_status in TERMINAL_STATUSES
            if not is_terminal:
                pending += 1
                if require_terminal:
                    all_ok = False
            if not ok:
                all_ok = False
            if last_status in ("hold", "unmet"):
                reconsider.append(tid)
            topics.append(
                {
                    "topic_id": tid,
                    "ok": ok,
                    "error": err,
                    "events": len(entries),
                    "status": last_status,
                    "terminal": is_terminal,
                }
            )
        stall_rate = round(pending / len(topics), 4) if topics else 0.0
        return {
            "ok": all_ok,
            "topics_count": len(topics),
            "pending_count": pending,
            "stall_rate": stall_rate,
            "reconsideration_candidates": reconsider,
            "topics": topics,
        }
