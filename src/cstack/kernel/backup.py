"""SQLite online backup with SHA-256 checksum and immediate DR restore-drill verification."""

from __future__ import annotations

import hashlib
import pathlib
import sqlite3
import tempfile
from typing import Any

from cstack.kernel.contracts import utc_now_iso


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def backup_and_verify(source_db: pathlib.Path | str, backup_dir: pathlib.Path | str) -> dict[str, Any]:
    """Create a consistent SQLite backup and immediately run an isolated restore drill."""
    src_path = pathlib.Path(source_db).resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"source database not found: {src_path}")
    dest_dir = pathlib.Path(backup_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now_iso().replace(":", "").replace("-", "").replace(".", "")
    backup_path = dest_dir / f"company-{stamp}.sqlite"

    src = sqlite3.connect(str(src_path))
    dst = sqlite3.connect(str(backup_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    digest = _sha256_file(backup_path)
    checksum_path = backup_path.with_suffix(".sqlite.sha256")
    checksum_path.write_text(f"{digest}  {backup_path.name}\n", encoding="utf-8")

    # Immediate DR restore drill into an isolated temp directory.
    with tempfile.TemporaryDirectory(prefix="cstack-dr-") as tmp:
        restored = pathlib.Path(tmp) / "restored.sqlite"
        b_conn = sqlite3.connect(str(backup_path))
        r_conn = sqlite3.connect(str(restored))
        try:
            b_conn.backup(r_conn)
            integrity = r_conn.execute("PRAGMA integrity_check").fetchone()[0]
            tables = [
                row[0]
                for row in r_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
            ]
        finally:
            r_conn.close()
            b_conn.close()

    if integrity != "ok":
        raise RuntimeError(f"DR restore drill failed integrity_check: {integrity}")

    return {
        "ok": True,
        "backup_path": str(backup_path),
        "checksum_path": str(checksum_path),
        "sha256": digest,
        "integrity_check": integrity,
        "tables": tables,
        "size_bytes": backup_path.stat().st_size,
    }
