#!/usr/bin/env python3
"""Public-safety guard for cstack.

Blocks accidental commits of secrets, private emails, local home paths,
private runtime artifacts, and emojis in executive UI files.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

TEXT_EXTS = {
    ".py",
    ".md",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".html",
    ".css",
    ".js",
    ".svg",
    ".sh",
    ".txt",
}

UI_EXTS = {".html", ".css", ".js"}

SECRET_PATTERNS = [
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github_pat", re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer_literal", re.compile(r"(?i)authorization:\s*bearer\s+[a-f0-9]{32,}")),
    ("mac_home_path", re.compile(r"/Users/[A-Za-z0-9._-]+/")),
    ("linux_home_path", re.compile(r"/home/[A-Za-z0-9._-]+/")),
    (
        "email_address",
        re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    ),
]

ALLOWED_EMAIL_DOMAINS = (
    "example.com",
    "example.org",
    "example.test",
    "users.noreply.github.com",
)

EMOJI_PATTERN = re.compile(
    "["
    "\U0001f300-\U0001f5ff"
    "\U0001f600-\U0001f64f"
    "\U0001f680-\U0001f6ff"
    "\U0001f700-\U0001f77f"
    "\U0001f900-\U0001f9ff"
    "\U0001fa70-\U0001faff"
    "\u2600-\u26ff"
    "\u2700-\u27bf"
    "]"
)

FORBIDDEN_PATHS = (
    ".runtime/",
    "coevolve-local/",
    ".env",
)


def tracked_files(root: pathlib.Path) -> list[pathlib.Path]:
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    )
    files: list[pathlib.Path] = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        files.append(root / line.strip())
    return files


def scan_repo(root: pathlib.Path = ROOT) -> list[str]:
    findings: list[str] = []
    for path in tracked_files(root):
        rel = path.relative_to(root).as_posix()
        for bad in FORBIDDEN_PATHS:
            if rel.startswith(bad) or (bad == ".env" and path.name == ".env"):
                findings.append(f"{rel}: forbidden tracked path ({bad})")
        if path.suffix.lower() not in TEXT_EXTS or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for name, pattern in SECRET_PATTERNS:
                for match in pattern.finditer(line):
                    val = match.group(0)
                    if name == "email_address" and any(
                        val.lower().endswith("@" + d) for d in ALLOWED_EMAIL_DOMAINS
                    ):
                        continue
                    findings.append(f"{rel}:{lineno}: matched {name}")
            if path.suffix.lower() in UI_EXTS and "/ui/" in rel:
                if EMOJI_PATTERN.search(line):
                    findings.append(f"{rel}:{lineno}: emoji forbidden in UI assets")
    return findings


def main() -> int:
    findings = scan_repo(ROOT)
    if findings:
        for item in findings:
            print(f"BLOCKED: {item}", file=sys.stderr)
        print(f"public_safety_check: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print("public_safety_check: clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
