"""GitHub Draft PR adapter connecting LearningCompiler experiments to real PR review.

Invariants:
- Draft PRs only (auto-merge is permanently forbidden).
- Public-safety check must pass before opening any PR.
- Merge reconciliation verifies exact content SHA-256 on target branch before starting clocks.
"""

from __future__ import annotations

import hashlib
import pathlib
import subprocess
from dataclasses import dataclass
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class DraftPRPayload:
    experiment_id: str
    branch: str
    title: str
    body: str
    target_file: str
    content_sha256: str
    draft: bool = True
    auto_merge: bool = False


def build_draft_pr_payload(experiment: Mapping[str, Any]) -> DraftPRPayload:
    exp_id = str(experiment["experiment_id"])
    side = str(experiment.get("side", "delivery"))
    pattern = str(experiment.get("pattern", "unspecified"))
    target_file = str(experiment["target_file"])
    sha = str(experiment["content_sha256"])
    branch = f"cstack/exp-{exp_id}"
    title = f"chore(learning): experiment {exp_id} ({side}: {pattern})"
    body = (
        "## Automated Learning Experiment (Draft PR)\n\n"
        f"- Experiment ID: `{exp_id}`\n"
        f"- Side: `{side}`\n"
        f"- Target file: `{target_file}`\n"
        f"- Expected content SHA-256: `{sha}`\n"
        "- Auto-merge: **forbidden** (requires human review)\n"
        "- Measurement clock starts only after merged content hash matches.\n"
    )
    return DraftPRPayload(
        experiment_id=exp_id,
        branch=branch,
        title=title,
        body=body,
        target_file=target_file,
        content_sha256=sha,
        draft=True,
        auto_merge=False,
    )


class DryRunGitHubAdapter:
    """Offline adapter recording Draft PR proposals without touching GitHub."""

    def __init__(self) -> None:
        self.created: list[DraftPRPayload] = []

    def open_draft_pr(self, experiment: Mapping[str, Any], *, safety_check_passed: bool) -> dict[str, Any]:
        if not safety_check_passed:
            return {"ok": False, "reason": "public_safety_check_failed"}
        payload = build_draft_pr_payload(experiment)
        self.created.append(payload)
        return {
            "ok": True,
            "mode": "dry_run",
            "draft": True,
            "auto_merge": False,
            "branch": payload.branch,
            "title": payload.title,
            "content_sha256": payload.content_sha256,
        }

    def verify_merged_content(self, *, expected_sha256: str, merged_content: bytes) -> dict[str, Any]:
        actual = hashlib.sha256(merged_content).hexdigest()
        return {
            "ok": actual == expected_sha256,
            "expected_sha256": expected_sha256,
            "actual_sha256": actual,
        }


class GhCliGitHubAdapter:
    """Host-broker GitHub Draft PR adapter backed by authenticated `gh` CLI."""

    def __init__(self, repo_root: pathlib.Path | str) -> None:
        self.repo_root = pathlib.Path(repo_root).resolve()

    def open_draft_pr(self, experiment: Mapping[str, Any], *, safety_check_passed: bool) -> dict[str, Any]:
        if not safety_check_passed:
            return {"ok": False, "reason": "public_safety_check_failed"}
        payload = build_draft_pr_payload(experiment)
        proc = subprocess.run(
            [
                "gh",
                "pr",
                "create",
                "--draft",
                "--head",
                payload.branch,
                "--title",
                payload.title,
                "--body",
                payload.body,
            ],
            cwd=str(self.repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return {"ok": False, "reason": "gh_pr_create_failed", "stderr": proc.stderr.strip()[:500]}
        return {
            "ok": True,
            "mode": "gh_cli",
            "draft": True,
            "auto_merge": False,
            "branch": payload.branch,
            "pr_url": proc.stdout.strip(),
            "content_sha256": payload.content_sha256,
        }

    def verify_merged_file_sha(self, *, target_file: str, expected_sha256: str, ref: str = "origin/main") -> dict[str, Any]:
        proc = subprocess.run(
            ["git", "-C", str(self.repo_root), "show", f"{ref}:{target_file}"],
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            return {"ok": False, "reason": "target_file_missing_on_ref"}
        actual = hashlib.sha256(proc.stdout).hexdigest()
        return {
            "ok": actual == expected_sha256,
            "expected_sha256": expected_sha256,
            "actual_sha256": actual,
            "ref": ref,
        }
