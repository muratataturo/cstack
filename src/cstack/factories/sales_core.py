"""F4 Sales Factory Core: pricing SSOT SHA-256 pinning, proposal QA gate, and loss-taxonomy bridge."""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any, Mapping, Sequence

from cstack.backbone.steering import SteeringLedger
from cstack.flywheel.inner_feedback import evaluate_inner_qa


def verify_proposal_bundle(
    *,
    pricing_ssot_path: pathlib.Path | str,
    expected_pricing_sha256: str,
    has_pii: bool = False,
    has_emoji: bool = False,
    artifact_stages: Mapping[str, int | None] | None = None,
    artifact_edges: Mapping[str, int | None] | None = None,
    ship_threshold: int = 80,
) -> dict[str, Any]:
    """Gate outgoing sales proposals on exact pricing SSOT hash, PII/emoji bans, and L2 40/60 QA."""
    ssot = pathlib.Path(pricing_ssot_path)
    if not ssot.is_file():
        return {"ok": False, "reason": "pricing_ssot_missing"}
    actual_sha = hashlib.sha256(ssot.read_bytes()).hexdigest()
    if actual_sha != expected_pricing_sha256:
        return {"ok": False, "reason": "pricing_ssot_hash_mismatch", "actual_sha256": actual_sha}
    if has_pii:
        return {"ok": False, "reason": "raw_pii_detected"}
    if has_emoji:
        return {"ok": False, "reason": "emoji_forbidden"}

    qa = evaluate_inner_qa(
        artifact_stages=artifact_stages or {"content": 85},
        artifact_edges=artifact_edges or {"pricing_link": 90},
        ship_threshold=ship_threshold,
    )
    return {
        "ok": qa["decision"] == "ship",
        "reason": qa["decision"],
        "pricing_sha256": actual_sha,
        "inner_qa": qa,
    }


def bridge_losses_to_steering(
    *,
    losses: Sequence[Mapping[str, Any]],
    steering: SteeringLedger,
    min_count: int = 2,
) -> list[dict[str, Any]]:
    """Convert recurring sales loss taxonomy reasons into SteeringLedger reconsideration topics."""
    counts: dict[str, int] = {}
    for item in losses:
        reason = str(item.get("loss_reason", "unspecified")).strip()
        counts[reason] = counts.get(reason, 0) + 1
    created: list[dict[str, Any]] = []
    for reason, cnt in sorted(counts.items()):
        if cnt < min_count:
            continue
        slug = hashlib.sha256(reason.encode("utf-8")).hexdigest()[:8]
        tid = f"sales-loss-{slug}"
        steering.init_topic(tid, title=f"Loss pattern: {reason}", objective=f"Address {cnt} occurrences of {reason}")
        steering.step(tid, event="hold", summary=f"Queued from sales feedback loop ({cnt} losses)")
        created.append({"topic_id": tid, "loss_reason": reason, "count": cnt})
    return created
