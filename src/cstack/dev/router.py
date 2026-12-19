"""Pluggable multi-agent backend router (pi, codex, claude, opencode, hermes, agy, mock)."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from cstack.dev.worktrees import scrub_env

MAX_LOG_BYTES = 1024 * 1024  # 1 MiB step log cap


@dataclass(frozen=True)
class AgentAdapter:
    name: str
    binary: str
    args_template: tuple[str, ...]
    description: str
    read_only_capable: bool = True


DEFAULT_ADAPTERS: dict[str, AgentAdapter] = {
    "pi": AgentAdapter("pi", "pi", ("--print",), "Minimal composable coding agent CLI"),
    "codex": AgentAdapter("codex", "codex", ("exec", "--json"), "Codex JSON execution backend"),
    "claude": AgentAdapter("claude", "claude", ("-p",), "Claude print/headless backend"),
    "opencode": AgentAdapter("opencode", "opencode", ("run",), "OpenCode runner backend"),
    "hermes": AgentAdapter("hermes", "hermes", ("run",), "Hermes self-improving agent backend"),
    "agy": AgentAdapter("agy", "agy", ("-p",), "Antigravity CLI backend"),
    "mock": AgentAdapter("mock", "__mock__", (), "Offline deterministic mock backend for CI & dry-runs"),
}


class AgentRouter:
    """Routes bounded tasks across pluggable coding-agent CLIs with scrubbed env & log caps."""

    def __init__(self, adapters: Optional[Mapping[str, AgentAdapter]] = None) -> None:
        self.adapters = dict(adapters or DEFAULT_ADAPTERS)

    def probe(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for name, adapter in sorted(self.adapters.items()):
            if adapter.binary == "__mock__":
                available = True
                resolved: Optional[str] = "builtin:mock"
            else:
                resolved = shutil.which(adapter.binary)
                available = resolved is not None
            results.append(
                {
                    "name": name,
                    "binary": adapter.binary,
                    "available": available,
                    "resolved": resolved is not None and (resolved if resolved.startswith("builtin:") else "found"),
                    "description": adapter.description,
                }
            )
        return results

    def run(
        self,
        *,
        backend: str,
        prompt: str,
        cwd: str,
        timeout_seconds: int = 300,
    ) -> dict[str, Any]:
        adapter = self.adapters.get(backend)
        if adapter is None:
            raise ValueError(f"unknown agent backend: {backend!r}")
        if adapter.binary == "__mock__":
            return {
                "ok": True,
                "backend": backend,
                "returncode": 0,
                "stdout": f"[mock:{backend}] accepted prompt ({len(prompt)} chars)",
                "stderr": "",
                "truncated": False,
            }
        binary_path = shutil.which(adapter.binary)
        if binary_path is None:
            raise FileNotFoundError(f"agent backend binary not found on PATH: {adapter.binary}")
        proc = subprocess.run(
            [binary_path, *adapter.args_template],
            input=prompt,
            cwd=cwd,
            capture_output=True,
            text=True,
            env=scrub_env(),
            timeout=timeout_seconds,
        )
        stdout = proc.stdout
        stderr = proc.stderr
        truncated = False
        if len(stdout.encode("utf-8")) > MAX_LOG_BYTES:
            stdout = stdout[:MAX_LOG_BYTES]
            truncated = True
        if len(stderr.encode("utf-8")) > MAX_LOG_BYTES:
            stderr = stderr[:MAX_LOG_BYTES]
            truncated = True
        return {
            "ok": proc.returncode == 0,
            "backend": backend,
            "returncode": proc.returncode,
            "stdout": stdout,
            "stderr": stderr,
            "truncated": truncated,
        }
