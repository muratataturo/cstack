"""Exact-head local CI verifier producing verifiable receipts (no skip-ci overrides)."""

from __future__ import annotations

import hashlib
import pathlib
import subprocess
from typing import Any, Optional, Sequence

from cstack.kernel.contracts import utc_now_iso


def _git_out(repo_root: pathlib.Path, args: list[str]) -> str:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def build_exact_head_receipt(
    repo_root: pathlib.Path | str,
    *,
    commands: Sequence[Sequence[str]],
    env: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Bind Git HEAD/tree/dirty state, runner SHA-256, and command logs into a receipt."""
    root = pathlib.Path(repo_root).resolve()
    head = _git_out(root, ["rev-parse", "HEAD"])
    tree = _git_out(root, ["rev-parse", "HEAD^{tree}"])
    branch = _git_out(root, ["rev-parse", "--abbrev-ref", "HEAD"])
    dirty = bool(_git_out(root, ["status", "--porcelain"]))
    runner_sha = hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()

    steps: list[dict[str, Any]] = []
    all_ok = True
    for cmd in commands:
        proc = subprocess.run(
            list(cmd),
            cwd=str(root),
            capture_output=True,
            text=True,
            env=env,
        )
        log_blob = (proc.stdout + "\n" + proc.stderr).encode("utf-8")
        ok = proc.returncode == 0
        if not ok:
            all_ok = False
        steps.append(
            {
                "command": list(cmd),
                "returncode": proc.returncode,
                "ok": ok,
                "log_sha256": hashlib.sha256(log_blob).hexdigest(),
            }
        )

    return {
        "schema_version": "cstack.ci-receipt/v1",
        "ok": all_ok and not dirty,
        "head": head,
        "tree": tree,
        "branch": branch,
        "dirty": dirty,
        "runner_sha256": runner_sha,
        "steps": steps,
        "verified_at": utc_now_iso(),
    }
