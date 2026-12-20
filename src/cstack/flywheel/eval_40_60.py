"""L1 Company Flywheel Eval: exact round(Stage_Avg * 0.40 + Edge_Avg * 0.60), 3-state eval, and GTM bridge."""

from __future__ import annotations

import hashlib
import pathlib
import subprocess
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Mapping, Optional, Sequence


def _validate_rel_path(rel_path: str) -> str:
    raw = pathlib.PurePosixPath(rel_path)
    if raw.is_absolute() or ".." in raw.parts or str(raw) in ("", "."):
        raise ValueError(f"invalid relative artifact path: {rel_path!r}")
    return raw.as_posix()


def _git_ref_exists(repo_root: pathlib.Path, git_ref: Optional[str]) -> bool:
    if not git_ref:
        return False
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "--quiet", f"{git_ref}^{{commit}}"],
        capture_output=True,
    )
    return proc.returncode == 0


def _git_show_bytes(repo_root: pathlib.Path, rel_path: str, git_ref: str) -> Optional[bytes]:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "show", f"{git_ref}:{rel_path}"],
        capture_output=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def resolve_file_3state(
    repo_root: pathlib.Path | str,
    rel_path: str,
    *,
    git_ref: Optional[str] = "origin/main",
) -> dict[str, Any]:
    """Resolve an artifact across 3 states: local disk, git_ref (e.g. origin/main), or missing."""
    clean = _validate_rel_path(rel_path)
    root = pathlib.Path(repo_root).resolve()
    local_path = (root / clean).resolve()
    if not local_path.is_relative_to(root):
        raise ValueError(f"artifact path escapes repo_root: {rel_path!r}")

    local_ok = local_path.is_file()
    ref_ok = False
    git_bytes: Optional[bytes] = None
    if git_ref and _git_ref_exists(root, git_ref):
        git_bytes = _git_show_bytes(root, clean, git_ref)
        ref_ok = git_bytes is not None

    if local_ok:
        digest = hashlib.sha256(local_path.read_bytes()).hexdigest()
        return {
            "path": clean,
            "state": "local",
            "local_present": True,
            "git_present": ref_ok,
            "ref": git_ref if ref_ok else None,
            "sha256": digest,
        }
    if ref_ok and git_bytes is not None:
        digest = hashlib.sha256(git_bytes).hexdigest()
        return {
            "path": clean,
            "state": "git_ref",
            "local_present": False,
            "git_present": True,
            "ref": git_ref,
            "sha256": digest,
        }
    return {
        "path": clean,
        "state": "missing",
        "local_present": False,
        "git_present": False,
        "ref": git_ref,
        "sha256": None,
    }


def read_text_3state(
    repo_root: pathlib.Path | str,
    rel_path: str,
    *,
    git_ref: Optional[str] = "origin/main",
) -> tuple[str, str]:
    """Read UTF-8 text from local disk first, falling back to git_ref without disk mutation."""
    clean = _validate_rel_path(rel_path)
    root = pathlib.Path(repo_root).resolve()
    local_path = (root / clean).resolve()
    if not local_path.is_relative_to(root):
        raise ValueError(f"artifact path escapes repo_root: {rel_path!r}")
    if local_path.is_file():
        return local_path.read_text(encoding="utf-8"), "local"
    if git_ref and _git_ref_exists(root, git_ref):
        raw = _git_show_bytes(root, clean, git_ref)
        if raw is not None:
            return raw.decode("utf-8", errors="replace"), git_ref
    return "", "missing"


def check_artifacts_3state(
    repo_root: pathlib.Path | str,
    rel_paths: Sequence[str],
    *,
    git_ref: Optional[str] = "origin/main",
) -> dict[str, Any]:
    """Evaluate a list of capability/evidence paths across local disk vs git_ref."""
    items = [resolve_file_3state(repo_root, p, git_ref=git_ref) for p in rel_paths]
    counts = {"local": 0, "git_ref": 0, "missing": 0}
    drift_items: list[str] = []
    for it in items:
        counts[it["state"]] += 1
        if it["state"] == "git_ref":
            drift_items.append(it["path"])
    warning = (
        f"{len(drift_items)} artifact(s) exist on {git_ref} but are missing on local disk"
        if drift_items
        else None
    )
    return {
        "schema_version": "cstack.artifact-3state/v1",
        "git_ref": git_ref,
        "total": len(items),
        "counts": counts,
        "drift_count": len(drift_items),
        "drift_items": drift_items,
        "warning": warning,
        "items": items,
    }


def summarize_gtm_bridge(signals: Mapping[str, Any]) -> dict[str, Any]:
    """Generic actuals-vs-null GTM/pipeline bridge. Never coerces missing telemetry to 0."""
    qualified_leads = signals.get("qualified_leads")
    active_opps = signals.get("active_opportunities")
    won_count = signals.get("closed_won_count")
    pipeline_value = signals.get("pipeline_value")

    if pipeline_value is not None:
        if isinstance(pipeline_value, bool) or isinstance(pipeline_value, float):
            raise ValueError("pipeline_value must be int, str, Decimal, or None (no float)")
        pv_str: Optional[str] = str(Decimal(str(pipeline_value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    else:
        pv_str = None

    fields = [qualified_leads, active_opps, won_count, pv_str]
    measured = sum(1 for v in fields if v is not None)
    status = "measured" if measured == len(fields) else ("partial" if measured > 0 else "awaiting_telemetry")

    return {
        "schema_version": "cstack.gtm-bridge/v1",
        "status": status,
        "measured_fields": f"{measured}/{len(fields)}",
        "qualified_leads": qualified_leads,
        "active_opportunities": active_opps,
        "closed_won_count": won_count,
        "pipeline_value": pv_str,
    }


def _avg_decimal(values: Sequence[Decimal]) -> Optional[Decimal]:
    if not values:
        return None
    return sum(values, Decimal("0")) / Decimal(len(values))


def evaluate_stage_edge_score(
    *,
    stages: Mapping[str, Optional[int | str | Decimal]],
    edges: Mapping[str, Optional[int | str | Decimal]],
    gates: Sequence[Mapping[str, Any]] = (),
    stage_weight: str = "0.40",
    edge_weight: str = "0.60",
) -> dict[str, Any]:
    """Compute weighted flywheel score favoring connections (Edges 60%) over standalone Stages (40%).

    Preserves 'actuals vs null': unmeasured axes remain None and lower measured coverage instead of
    being coerced to 0 or pass.
    """
    sw = Decimal(stage_weight)
    ew = Decimal(edge_weight)
    if sw + ew != Decimal("1.00"):
        raise ValueError(f"stage_weight + edge_weight must equal 1.00 (got {sw + ew})")

    stage_vals = [Decimal(str(v)) for v in stages.values() if v is not None]
    edge_vals = [Decimal(str(v)) for v in edges.values() if v is not None]
    stage_avg = _avg_decimal(stage_vals)
    edge_avg = _avg_decimal(edge_vals)

    composite: Optional[int] = None
    if stage_avg is not None and edge_avg is not None:
        raw = stage_avg * sw + edge_avg * ew
        composite = int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    # Identify weakest edge bottleneck (the primary steering signal).
    measured_edges = [(k, Decimal(str(v))) for k, v in edges.items() if v is not None]
    bottleneck = min(measured_edges, key=lambda kv: kv[1]) if measured_edges else None

    gate_counts = {"closed": 0, "ready": 0, "blocked": 0, "unmeasured": 0}
    for g in gates:
        st = str(g.get("status", "unmeasured"))
        if st in gate_counts:
            gate_counts[st] += 1
        else:
            gate_counts["unmeasured"] += 1

    return {
        "schema_version": "cstack.flywheel-eval/v1",
        "composite_score": composite,
        "weights": {"stage": str(sw), "edge": str(ew)},
        "stage_avg": float(stage_avg.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if stage_avg is not None else None,
        "edge_avg": float(edge_avg.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if edge_avg is not None else None,
        "measured_stages": f"{len(stage_vals)}/{len(stages)}",
        "measured_edges": f"{len(edge_vals)}/{len(edges)}",
        "bottleneck_edge": {"edge": bottleneck[0], "score": int(bottleneck[1])} if bottleneck else None,
        "gates": gate_counts,
    }


def check_eval_source_hygiene(repo_root: pathlib.Path | str) -> dict[str, Any]:
    """Detect local-disk vs origin/main drift so evaluators flag stale-disk false negatives explicitly."""
    root = pathlib.Path(repo_root).resolve()
    if not (root / ".git").exists():
        return {"ok": True, "source": "non_git", "behind_origin_main": 0, "warning": None}
    try:
        head = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        origin = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "origin/main"],
            capture_output=True,
            text=True,
            check=False,
        )
        if origin.returncode != 0:
            return {"ok": True, "source": "local_disk", "head": head[:12], "behind_origin_main": None, "warning": None}
        origin_sha = origin.stdout.strip()
        behind_proc = subprocess.run(
            ["git", "-C", str(root), "rev-list", "--count", "HEAD..origin/main"],
            capture_output=True,
            text=True,
            check=False,
        )
        behind = int(behind_proc.stdout.strip()) if behind_proc.returncode == 0 and behind_proc.stdout.strip().isdigit() else 0
        warning = (
            f"local disk HEAD is {behind} commit(s) behind origin/main; disk-only checks may report false negatives"
            if behind > 0
            else None
        )
        return {
            "ok": behind == 0,
            "source": "local_disk",
            "head": head[:12],
            "origin_main": origin_sha[:12],
            "behind_origin_main": behind,
            "warning": warning,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "source": "local_disk", "warning": f"git check failed: {exc}"}
