"""SQLite online backup with SHA-256 checksum and immediate DR restore-drill verification."""

from __future__ import annotations

import hashlib
import os
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile
from typing import Any, Optional

from cstack.kernel.contracts import utc_now_iso


def backup_capabilities() -> dict[str, bool]:
    return {
        "openssl": shutil.which("openssl") is not None,
        "age": shutil.which("age") is not None,
    }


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


def encrypted_backup_and_verify(
    source_db: pathlib.Path | str,
    backup_dir: pathlib.Path | str,
    *,
    passphrase: str,
) -> dict[str, Any]:
    """Create an AES-256-CBC (PBKDF2) encrypted SQLite backup and run a decrypted DR restore drill.

    Passphrase is passed exclusively via environment variable (`env:CSTACK_ENC_PASS`) — never on argv.
    """
    if not passphrase or len(passphrase) < 12:
        raise ValueError("backup passphrase must be at least 12 characters")
    openssl_bin = shutil.which("openssl")
    if openssl_bin is None:
        raise FileNotFoundError("openssl binary not found on PATH")

    src_path = pathlib.Path(source_db).resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"source database not found: {src_path}")
    dest_dir = pathlib.Path(backup_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now_iso().replace(":", "").replace("-", "").replace(".", "")
    enc_path = dest_dir / f"company-{stamp}.sqlite.enc"
    checksum_path = enc_path.with_suffix(".enc.sha256")

    env = dict(os.environ)
    env["CSTACK_ENC_PASS"] = passphrase

    with tempfile.TemporaryDirectory(prefix="cstack-enc-") as tmp:
        raw_path = pathlib.Path(tmp) / "plain.sqlite"
        src = sqlite3.connect(str(src_path))
        dst = sqlite3.connect(str(raw_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        enc_proc = subprocess.run(
            [
                openssl_bin,
                "enc",
                "-aes-256-cbc",
                "-pbkdf2",
                "-iter",
                "200000",
                "-salt",
                "-in",
                str(raw_path),
                "-out",
                str(enc_path),
                "-pass",
                "env:CSTACK_ENC_PASS",
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        if enc_proc.returncode != 0:
            raise RuntimeError(f"openssl encryption failed: {enc_proc.stderr.strip()[:200]}")

        os.chmod(enc_path, 0o600)
        digest = _sha256_file(enc_path)
        checksum_path.write_text(f"{digest}  {enc_path.name}\n", encoding="utf-8")

        # Immediate decrypted DR restore drill inside the ephemeral temp dir.
        restored = pathlib.Path(tmp) / "restored.sqlite"
        dec_proc = subprocess.run(
            [
                openssl_bin,
                "enc",
                "-d",
                "-aes-256-cbc",
                "-pbkdf2",
                "-iter",
                "200000",
                "-in",
                str(enc_path),
                "-out",
                str(restored),
                "-pass",
                "env:CSTACK_ENC_PASS",
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        if dec_proc.returncode != 0:
            raise RuntimeError(f"openssl DR decryption failed: {dec_proc.stderr.strip()[:200]}")

        r_conn = sqlite3.connect(str(restored))
        try:
            integrity = r_conn.execute("PRAGMA integrity_check").fetchone()[0]
            tables = [
                row[0]
                for row in r_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
            ]
        finally:
            r_conn.close()

    if integrity != "ok":
        raise RuntimeError(f"encrypted DR restore drill failed integrity_check: {integrity}")

    return {
        "ok": True,
        "encrypted": True,
        "cipher": "aes-256-cbc-pbkdf2",
        "backup_path": str(enc_path),
        "checksum_path": str(checksum_path),
        "sha256": digest,
        "integrity_check": integrity,
        "tables": tables,
        "size_bytes": enc_path.stat().st_size,
    }


def decrypt_backup(
    encrypted_path: pathlib.Path | str,
    output_db: pathlib.Path | str,
    *,
    passphrase: str,
) -> dict[str, Any]:
    """Decrypt an encrypted backup file and verify SQLite integrity."""
    openssl_bin = shutil.which("openssl")
    if openssl_bin is None:
        raise FileNotFoundError("openssl binary not found on PATH")
    enc = pathlib.Path(encrypted_path).resolve()
    out = pathlib.Path(output_db).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["CSTACK_ENC_PASS"] = passphrase
    proc = subprocess.run(
        [
            openssl_bin,
            "enc",
            "-d",
            "-aes-256-cbc",
            "-pbkdf2",
            "-iter",
            "200000",
            "-in",
            str(enc),
            "-out",
            str(out),
            "-pass",
            "env:CSTACK_ENC_PASS",
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        out.unlink(missing_ok=True)
        return {"ok": False, "error": "decryption_failed"}
    conn = sqlite3.connect(str(out))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError:
        conn.close()
        out.unlink(missing_ok=True)
        return {"ok": False, "error": "invalid_sqlite"}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    return {"ok": integrity == "ok", "output_path": str(out), "integrity_check": integrity}
