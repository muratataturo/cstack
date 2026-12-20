"""Cross-channel deliverable parity, adversarial validation log, version-pair diff, and publish hard-block gate.

Distilled generic governance primitives:
- Version-pair diff compares any two versioned governance snapshots (metrics, doc SHA-256/line deltas, items).
- Deliverable feedback parity verifies that downstream artifacts stay synced with upstream source digests
  and expected counts (fail-closed on drift, missing files, or path traversal).
- Adversarial/skeptical validation log enforces author != reviewer SoD and SHA-256 hash chaining.
- Publish hard-block gate fails closed when any required readiness proof is False or unverified (None).
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any, Mapping, Optional, Sequence

from cstack.kernel.contracts import ContractError, canonical_json, check_no_raw_pii, utc_now_iso


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_rel_path(root: pathlib.Path, rel: str) -> pathlib.Path:
    raw = pathlib.PurePosixPath(rel)
    if raw.is_absolute() or ".." in raw.parts or str(raw) in ("", "."):
        raise ValueError(f"invalid relative path: {rel!r}")
    candidate = (root / raw.as_posix()).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f"path escapes repo_root: {rel!r}")
    return candidate


def diff_versioned_snapshots(
    prev_snapshot: Mapping[str, Any],
    curr_snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    """Compute structured diff between two versioned governance/legal snapshots."""
    prev_metrics = prev_snapshot.get("metrics") or {}
    curr_metrics = curr_snapshot.get("metrics") or {}
    metrics_delta: dict[str, dict[str, Any]] = {}
    for k in sorted(set(prev_metrics) | set(curr_metrics)):
        v1 = prev_metrics.get(k)
        v2 = curr_metrics.get(k)
        if v1 != v2:
            delta = (v2 - v1) if isinstance(v1, (int, float)) and isinstance(v2, (int, float)) else None
            metrics_delta[k] = {"from": v1, "to": v2, "delta": delta}

    d_a = prev_snapshot.get("documents") or {}
    d_b = curr_snapshot.get("documents") or {}
    docs_added: list[dict[str, Any]] = []
    docs_removed: list[str] = []
    docs_modified: list[dict[str, Any]] = []
    for k in sorted(set(d_a) | set(d_b)):
        if k not in d_a:
            docs_added.append({"id": k, "sha256": str(d_b[k].get("sha256") or "")[:12]})
        elif k not in d_b:
            docs_removed.append(k)
        elif d_a[k].get("sha256") != d_b[k].get("sha256"):
            line_delta = None
            if isinstance(d_a[k].get("lines"), int) and isinstance(d_b[k].get("lines"), int):
                line_delta = d_b[k]["lines"] - d_a[k]["lines"]
            docs_modified.append(
                {
                    "id": k,
                    "from_sha256": str(d_a[k].get("sha256") or "")[:12],
                    "to_sha256": str(d_b[k].get("sha256") or "")[:12],
                    "line_delta": line_delta,
                }
            )

    def _diff_id_list(field: str) -> dict[str, list[str]]:
        a_ids = {str(x["id"] if isinstance(x, Mapping) else x) for x in (prev_snapshot.get(field) or [])}
        b_ids = {str(x["id"] if isinstance(x, Mapping) else x) for x in (curr_snapshot.get(field) or [])}
        return {"added": sorted(b_ids - a_ids), "removed": sorted(a_ids - b_ids)}

    return {
        "schema_version": "cstack.version-pair-diff/v1",
        "from_version": prev_snapshot.get("version"),
        "to_version": curr_snapshot.get("version"),
        "metrics_delta": metrics_delta,
        "docs_added": docs_added,
        "docs_removed": docs_removed,
        "docs_modified": docs_modified,
        "controls_delta": _diff_id_list("controls"),
        "review_items_delta": _diff_id_list("review_items"),
    }


def evaluate_deliverable_parity(
    repo_root: pathlib.Path | str,
    mappings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Verify cross-channel deliverables match live upstream source digests and expected counts."""
    root = pathlib.Path(repo_root).resolve()
    results: list[dict[str, Any]] = []
    drifted = 0

    for m in mappings:
        did = str(m.get("deliverable_id", "unnamed"))
        source_paths = sorted(set(str(p) for p in (m.get("source_paths") or [])))
        hashes: dict[str, Optional[str]] = {}
        missing: list[str] = []
        for rel in source_paths:
            path = _safe_rel_path(root, rel)
            if path.is_file():
                hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                hashes[rel] = None
                missing.append(rel)

        live_digest = _sha256_text(canonical_json(hashes))
        synced_digest = m.get("synced_source_digest")
        expected_count = m.get("expected_count")
        actual_count = m.get("actual_count")

        reasons: list[str] = []
        if missing:
            reasons.append(f"missing_sources:{','.join(missing)}")
        if synced_digest is None or synced_digest != live_digest:
            reasons.append("source_digest_drift")
        if expected_count is not None and expected_count != actual_count:
            reasons.append(f"count_mismatch:{actual_count}!={expected_count}")

        ok = len(reasons) == 0
        if not ok:
            drifted += 1
        results.append(
            {
                "deliverable_id": did,
                "ok": ok,
                "live_source_digest": live_digest,
                "synced_source_digest": synced_digest,
                "expected_count": expected_count,
                "actual_count": actual_count,
                "reasons": reasons,
            }
        )

    return {
        "schema_version": "cstack.deliverable-parity/v1",
        "ok": drifted == 0,
        "total": len(results),
        "drifted_count": drifted,
        "results": results,
    }


def record_adversarial_review(
    log_path: pathlib.Path | str,
    *,
    target: str,
    author: str,
    reviewer: str,
    verdict: str,
    findings: Sequence[str] = (),
    evidence_ref: str = "",
) -> dict[str, Any]:
    """Append an independent skeptical-validation record into a SHA-256 hash-chained JSONL log."""
    if not author.strip() or not reviewer.strip():
        raise ValueError("author and reviewer must be non-empty")
    if author.strip() == reviewer.strip():
        raise PermissionError("SoD violation: adversarial reviewer must differ from author")
    norm_verdict = verdict.strip().lower()
    if norm_verdict not in ("pass", "fail", "conditional"):
        raise ValueError(f"invalid verdict: {verdict!r}")

    path = pathlib.Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    prev_hash = "GENESIS"
    if path.is_file():
        lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            prev_hash = str(json.loads(lines[-1])["entry_hash"])

    payload: dict[str, Any] = {
        "schema_version": "cstack.adversarial-review/v1",
        "recorded_at": utc_now_iso(),
        "prev_hash": prev_hash,
        "target": target.strip(),
        "author": author.strip(),
        "reviewer": reviewer.strip(),
        "verdict": norm_verdict,
        "findings": [str(f) for f in findings],
        "evidence_ref": evidence_ref.strip(),
    }
    try:
        check_no_raw_pii(payload, "adversarial_review")
    except ContractError as exc:
        raise ValueError(f"adversarial review contains raw PII/secret: {exc}") from exc

    entry_hash = _sha256_text(canonical_json(payload))
    entry = {**payload, "entry_hash": entry_hash}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(canonical_json(entry) + "\n")
    return entry


def verify_adversarial_log(log_path: pathlib.Path | str) -> dict[str, Any]:
    """Verify hash-chain integrity, SoD separation, and PII cleanliness of adversarial reviews."""
    path = pathlib.Path(log_path)
    if not path.is_file():
        return {"ok": False, "error": "log_missing", "entries": 0}
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return {"ok": False, "error": "log_empty", "entries": 0}

    expected_prev = "GENESIS"
    last_verdict = "fail"
    for idx, line in enumerate(lines, start=1):
        row = json.loads(line)
        if row.get("prev_hash") != expected_prev:
            return {"ok": False, "error": f"prev_hash_mismatch_at_{idx}", "entries": len(lines)}
        if row.get("author") == row.get("reviewer"):
            return {"ok": False, "error": f"sod_violation_at_{idx}", "entries": len(lines)}
        rec_hash = row.get("entry_hash")
        payload = {k: v for k, v in row.items() if k != "entry_hash"}
        if rec_hash != _sha256_text(canonical_json(payload)):
            return {"ok": False, "error": f"entry_hash_mismatch_at_{idx}", "entries": len(lines)}
        try:
            check_no_raw_pii(payload, f"entry_{idx}")
        except ContractError as exc:
            return {"ok": False, "error": f"pii_at_{idx}:{exc}", "entries": len(lines)}
        expected_prev = str(rec_hash)
        last_verdict = str(row.get("verdict", "fail"))

    return {"ok": True, "entries": len(lines), "latest_verdict": last_verdict}


def publish_hard_block_gate(
    *,
    legal_avoidance_ok: Optional[bool],
    deliverable_parity_ok: Optional[bool],
    adversarial_review_ok: Optional[bool],
    security_receipt_ok: Optional[bool],
) -> dict[str, Any]:
    """Fail-closed publish-time hard-block gate. Every required signal must be strictly True."""
    checks = {
        "legal_avoidance": legal_avoidance_ok,
        "deliverable_parity": deliverable_parity_ok,
        "adversarial_review": adversarial_review_ok,
        "security_receipt": security_receipt_ok,
    }
    blockers: list[str] = []
    for name, val in checks.items():
        if val is not True:
            state = "unverified" if val is None else "failed"
            blockers.append(f"{name}:{state}")
    return {
        "schema_version": "cstack.publish-hard-block-gate/v1",
        "ok": len(blockers) == 0,
        "publish_allowed": len(blockers) == 0,
        "auto_deploy_allowed": False,
        "checks": checks,
        "blockers": blockers,
    }
