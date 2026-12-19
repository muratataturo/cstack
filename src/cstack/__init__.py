"""cstack — Minimal, least-privilege generic Company-as-Code Management OS."""

from __future__ import annotations

import pathlib


def _read_version() -> str:
    version_file = pathlib.Path(__file__).resolve().parents[2] / "VERSION"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip()
    return "0.1.0"


__version__ = _read_version()
__all__ = ["__version__"]
