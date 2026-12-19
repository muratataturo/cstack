"""Pluggable multi-agent backend router (pi, codex, claude, opencode, hermes, agy, mock)."""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional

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

    def stream_run(
        self,
        *,
        backend: str,
        prompt: str,
        cwd: str,
        on_line: Callable[[str, str], None],
        timeout_seconds: int = 300,
    ) -> dict[str, Any]:
        """Run an agent backend incrementally, emitting (level, line) callbacks in real time."""
        adapter = self.adapters.get(backend)
        if adapter is None:
            raise ValueError(f"unknown agent backend: {backend!r}")
        if adapter.binary == "__mock__":
            lines = [
                f"[mock:{backend}] initializing isolated context",
                f"[mock:{backend}] accepted prompt ({len(prompt)} chars)",
                f"[mock:{backend}] completed dry-run verification",
            ]
            for line in lines:
                on_line("info", line)
            return {
                "ok": True,
                "backend": backend,
                "returncode": 0,
                "stdout": "\n".join(lines),
                "stderr": "",
                "truncated": False,
            }

        binary_path = shutil.which(adapter.binary)
        if binary_path is None:
            raise FileNotFoundError(f"agent backend binary not found on PATH: {adapter.binary}")

        proc = subprocess.Popen(
            [binary_path, *adapter.args_template],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            text=True,
            env=scrub_env(),
            bufsize=1,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            proc.stdin.write(prompt)
            proc.stdin.close()
        except OSError:
            pass

        out_buf: list[str] = []
        err_buf: list[str] = []
        total_bytes = 0
        truncated = False
        lock = threading.Lock()

        def _drain(stream: Any, level: str, bucket: list[str]) -> None:
            nonlocal total_bytes, truncated
            for line in iter(stream.readline, ""):
                cleaned = line.rstrip("\n")
                with lock:
                    enc_len = len(cleaned.encode("utf-8"))
                    if total_bytes + enc_len > MAX_LOG_BYTES:
                        truncated = True
                        continue
                    total_bytes += enc_len
                    bucket.append(cleaned)
                on_line(level, cleaned)

        t_out = threading.Thread(target=_drain, args=(proc.stdout, "info", out_buf), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, "error", err_buf), daemon=True)
        t_out.start()
        t_err.start()

        deadline = time.monotonic() + timeout_seconds
        timed_out = False
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                timed_out = True
                proc.kill()
                break
            time.sleep(0.05)
        t_out.join(timeout=2)
        t_err.join(timeout=2)
        rc = -9 if timed_out else int(proc.returncode or 0)
        if timed_out:
            on_line("error", f"timeout exceeded ({timeout_seconds}s)")
        return {
            "ok": rc == 0 and not timed_out,
            "backend": backend,
            "returncode": rc,
            "stdout": "\n".join(out_buf),
            "stderr": "\n".join(err_buf),
            "truncated": truncated,
            "timed_out": timed_out,
        }
