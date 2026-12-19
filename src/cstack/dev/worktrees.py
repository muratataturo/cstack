"""Tokenless disposable Git worktree manager with path-scope and line-cap enforcement."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
from typing import Any, Mapping, Optional, Sequence

SECRET_ENV_SUBSTRINGS = ("TOKEN", "SECRET", "KEY", "PASSWORD", "CREDENTIAL", "COOKIE", "AUTH")
ALLOWED_ENV_KEYS = frozenset({"PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "TERM", "USER"})
TASK_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}$")


class WorktreeError(RuntimeError):
    """Raised when a worktree operation violates isolation or diff policy."""


def scrub_env(env: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """Return a least-privilege environment stripped of tokens and cloud/GitHub credentials."""
    source = os.environ if env is None else env
    clean: dict[str, str] = {}
    for k, v in source.items():
        if k in ALLOWED_ENV_KEYS:
            clean[k] = v
            continue
        upper = k.upper()
        if any(s in upper for s in SECRET_ENV_SUBSTRINGS):
            continue
        if upper.startswith(("AWS_", "GCP_", "GOOGLE_", "AZURE_", "GH_", "GITHUB_", "CSTACK_", "STRIPE_", "OPENAI_", "ANTHROPIC_")):
            continue
        clean[k] = v
    return clean


def check_diff_policy(
    changed_files: Sequence[str],
    total_changed_lines: int,
    *,
    allowed_prefixes: Optional[Sequence[str]] = None,
    max_lines: int = 400,
) -> dict[str, Any]:
    """Enforce path-scope allowlist and line-cap limits on worker edits."""
    violations: list[str] = []
    if total_changed_lines > max_lines:
        violations.append(f"diff exceeds max_lines ({total_changed_lines} > {max_lines})")
    if allowed_prefixes:
        prefixes = tuple(p.lstrip("./") for p in allowed_prefixes)
        for rel in changed_files:
            norm = rel.lstrip("./")
            if ".." in pathlib.PurePosixPath(norm).parts:
                violations.append(f"path traversal forbidden: {rel}")
                continue
            if not any(norm == p or norm.startswith(p.rstrip("/") + "/") for p in prefixes):
                violations.append(f"out_of_scope_file:{norm}")
    return {
        "ok": not violations,
        "changed_files": list(changed_files),
        "total_changed_lines": total_changed_lines,
        "max_lines": max_lines,
        "violations": violations,
    }


def _git(cwd: pathlib.Path, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        env=scrub_env(),
        check=check,
    )


class WorktreeManager:
    """Manages disposable, tokenless Git worktrees for parallel agent tasks."""

    def __init__(self, repo_root: pathlib.Path | str, *, base_dir: Optional[pathlib.Path | str] = None) -> None:
        self.repo_root = pathlib.Path(repo_root).resolve()
        self.base_dir = (
            pathlib.Path(base_dir).resolve()
            if base_dir
            else (self.repo_root / ".runtime" / "worktrees").resolve()
        )

    def _validate_task_id(self, task_id: str) -> str:
        if not TASK_ID_RE.match(task_id):
            raise WorktreeError(f"invalid task_id: {task_id!r}")
        return task_id

    def create(self, task_id: str, *, ref: str = "HEAD", detached: bool = True) -> pathlib.Path:
        tid = self._validate_task_id(task_id)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        wt_path = self.base_dir / tid
        if wt_path.exists():
            raise WorktreeError(f"worktree already exists: {wt_path}")
        if detached:
            args = ["worktree", "add", "--detach", str(wt_path), ref]
        else:
            args = ["worktree", "add", "-b", f"task/{tid}", str(wt_path), ref]
        proc = _git(self.repo_root, args, check=False)
        if proc.returncode != 0:
            raise WorktreeError(f"git worktree add failed: {proc.stderr.strip()}")
        return wt_path

    def inspect_diff(
        self,
        task_id: str,
        *,
        allowed_prefixes: Optional[Sequence[str]] = None,
        max_lines: int = 400,
    ) -> dict[str, Any]:
        tid = self._validate_task_id(task_id)
        wt_path = self.base_dir / tid
        if not wt_path.is_dir():
            raise WorktreeError(f"worktree not found: {wt_path}")
        numstat = _git(wt_path, ["diff", "--numstat", "HEAD"]).stdout
        changed_files: list[str] = []
        total_lines = 0
        for line in numstat.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            add_s, del_s, fname = parts[0], parts[1], parts[2]
            changed_files.append(fname)
            if add_s.isdigit():
                total_lines += int(add_s)
            if del_s.isdigit():
                total_lines += int(del_s)
        untracked = _git(wt_path, ["ls-files", "--others", "--exclude-standard"]).stdout.splitlines()
        for u in untracked:
            if not u.strip():
                continue
            changed_files.append(u)
            fp = wt_path / u
            if fp.is_file():
                try:
                    total_lines += len(fp.read_text(encoding="utf-8", errors="ignore").splitlines())
                except OSError:
                    pass
        return check_diff_policy(
            sorted(set(changed_files)),
            total_lines,
            allowed_prefixes=allowed_prefixes,
            max_lines=max_lines,
        )

    def run_red_test_gate(self, task_id: str, command: Sequence[str], *, expect_red: bool = True) -> dict[str, Any]:
        """Run an acceptance test inside a tokenless worktree; verify red-before-build when required."""
        tid = self._validate_task_id(task_id)
        wt_path = self.base_dir / tid
        if not wt_path.is_dir():
            raise WorktreeError(f"worktree not found: {wt_path}")
        proc = subprocess.run(
            list(command),
            cwd=str(wt_path),
            capture_output=True,
            text=True,
            env=scrub_env(),
            timeout=120,
        )
        ok = (proc.returncode != 0) if expect_red else (proc.returncode == 0)
        return {
            "ok": ok,
            "expect_red": expect_red,
            "returncode": proc.returncode,
            "stdout_tail": proc.stdout[-1000:],
            "stderr_tail": proc.stderr[-1000:],
        }

    def list(self) -> list[dict[str, str]]:
        proc = _git(self.repo_root, ["worktree", "list", "--porcelain"])
        items: list[dict[str, str]] = []
        current: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            if not line.strip():
                if current:
                    items.append(current)
                    current = {}
                continue
            key, _, val = line.partition(" ")
            current[key] = val
        if current:
            items.append(current)
        return items

    def remove(self, task_id: str) -> None:
        tid = self._validate_task_id(task_id)
        wt_path = self.base_dir / tid
        _git(self.repo_root, ["worktree", "remove", "--force", str(wt_path)], check=False)
        if wt_path.exists():
            shutil.rmtree(wt_path, ignore_errors=True)
