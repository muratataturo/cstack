"""Unified Audit Evidence Bus: collectors -> audit-envelope/v1 -> hash chain -> Type II -> WORM -> PBC."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import stat
from typing import Any, Mapping, Optional, Sequence

from cstack.kernel.contracts import AuditEnvelope, build_audit_envelope, canonical_json, utc_now_iso
from cstack.kernel.ledger import DecisionLedger

VALID_CADENCES = ("daily", "weekly", "monthly")


class UnifiedAuditBus:
    """Normalizes evidence across factories into hash-chained WORM archives and PBC packs."""

    def __init__(self, root_dir: pathlib.Path | str) -> None:
        self.root = pathlib.Path(root_dir).resolve()
        self.ledger = DecisionLedger(self.root / "audit_bus.jsonl")
        self.worm_dir = self.root / "worm"
        self.pbc_dir = self.root / "pbc"
        self.schedule_file = self.root / "type2_runs.json"

    def collect(
        self,
        *,
        source: str,
        event_type: str,
        actor: str,
        summary: str,
        evidence_refs: Optional[Sequence[str]] = None,
        requester: Optional[str] = None,
        approver: Optional[str] = None,
        outcome: str = "recorded",
        policy_scopes: Optional[dict[str, str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        require_sod: bool = False,
    ) -> dict[str, Any]:
        """Validate (no raw PII, optional SoD) and append normalized AuditEnvelope."""
        env: AuditEnvelope = build_audit_envelope(
            source=source,
            event_type=event_type,
            actor=actor,
            summary=summary,
            evidence_refs=list(evidence_refs or []),
            requester=requester,
            approver=approver,
            outcome=outcome,
            policy_scopes=policy_scopes,
            metadata=metadata,
            require_sod=require_sod,
        )
        return self.ledger.record_audit(env)

    def record_type2_run(self, cadence: str, *, summary: str = "ok", when: Optional[dt.datetime] = None) -> dict[str, Any]:
        if cadence not in VALID_CADENCES:
            raise ValueError(f"cadence must be one of {VALID_CADENCES}")
        self.root.mkdir(parents=True, exist_ok=True)
        data = json.loads(self.schedule_file.read_text(encoding="utf-8")) if self.schedule_file.is_file() else {}
        ts = (when or dt.datetime.now(dt.timezone.utc)).isoformat().replace("+00:00", "Z")
        runs = list(data.get(cadence, []))
        runs.append({"at": ts, "summary": summary})
        data[cadence] = runs[-90:]
        self.schedule_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return {"ok": True, "cadence": cadence, "total_runs": len(data[cadence]), "last_at": ts}

    def type2_status(self) -> dict[str, Any]:
        data = json.loads(self.schedule_file.read_text(encoding="utf-8")) if self.schedule_file.is_file() else {}
        return {
            cad: {
                "count": len(data.get(cad, [])),
                "last_at": data[cad][-1]["at"] if data.get(cad) else None,
            }
            for cad in VALID_CADENCES
        }

    def seal_worm(self, *, label: str = "snapshot") -> dict[str, Any]:
        """Verify ledger chain and seal an immutable 0444 WORM archive with SHA-256 manifest."""
        ok, err, count = self.ledger.verify()
        if not ok:
            raise ValueError(f"cannot seal corrupted audit bus: {err}")
        self.worm_dir.mkdir(parents=True, exist_ok=True)
        stamp = utc_now_iso().replace(":", "").replace("-", "").replace(".", "")
        raw = self.ledger.path.read_bytes() if self.ledger.path.is_file() else b""
        archive_path = self.worm_dir / f"{label}-{stamp}.jsonl"
        manifest_path = self.worm_dir / f"{label}-{stamp}.manifest.json"
        if archive_path.exists():
            raise FileExistsError(f"WORM archive already exists: {archive_path}")
        archive_path.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        manifest = {
            "schema_version": "cstack.worm-manifest/v1",
            "label": label,
            "archive_file": archive_path.name,
            "sha256": digest,
            "entries": count,
            "sealed_at": utc_now_iso(),
            "mode": "0444",
        }
        manifest_path.write_text(canonical_json(manifest) + "\n", encoding="utf-8")
        os.chmod(archive_path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        os.chmod(manifest_path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        return {"ok": True, "archive_path": str(archive_path), "manifest_path": str(manifest_path), **manifest}

    def export_pbc_pack(self, *, period: str) -> dict[str, Any]:
        """Export an external-audit PBC (Provided By Client) evidence pack with chain proof."""
        ok, err, count = self.ledger.verify()
        if not ok:
            raise ValueError(f"cannot export PBC from corrupted ledger: {err}")
        out = self.pbc_dir / period
        out.mkdir(parents=True, exist_ok=True)
        entries = self.ledger.read_all()
        sources = sorted({str(e.get("record", {}).get("source", "unknown")) for e in entries})
        summary = {
            "schema_version": "cstack.pbc-pack/v1",
            "period": period,
            "ledger_valid": ok,
            "entries": count,
            "sources": sources,
            "type2_status": self.type2_status(),
            "exported_at": utc_now_iso(),
        }
        (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        (out / "evidence.jsonl").write_text(
            "\n".join(canonical_json(e) for e in entries) + ("\n" if entries else ""),
            encoding="utf-8",
        )
        return {"ok": True, "pack_dir": str(out), **summary}
