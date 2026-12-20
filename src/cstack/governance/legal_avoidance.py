"""Legal Avoidance-by-Design policy engine, versioned report sync, and SHA-256 drift gate.

Distilled generic governance primitive: assess proposed features against LA-* risk-avoidance
rules before shipping, snapshot tracked service/legal files into versioned reports with a
hash-chained changelog, and fail closed when live code drifts away from the latest report.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

from cstack.kernel.contracts import ContractError, canonical_json, check_no_raw_pii, utc_now_iso

SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
VALID_BUMPS = ("major", "minor", "patch")


@dataclass(frozen=True)
class LegalAvoidanceRule:
    rule_id: str
    title: str
    severity: str  # block | warn
    trigger_tags: tuple[str, ...]
    safeguards: tuple[str, ...]
    notice_clause: str


def default_legal_rules() -> list[LegalAvoidanceRule]:
    """Return minimal generic LA-01..LA-08 risk-avoidance rules."""
    return [
        LegalAvoidanceRule(
            "LA-01",
            "Consent before personal data processing",
            "block",
            ("pii", "audio", "video", "tracking", "recording"),
            ("explicit_opt_in_gate", "purpose_limitation", "withdrawal_path"),
            "Personal data processing requires verifiable prior consent and a clear withdrawal path.",
        ),
        LegalAvoidanceRule(
            "LA-02",
            "Cross-border AI provider disclosure",
            "block",
            ("llm", "ai", "cross_border", "subprocessor"),
            ("subprocessor_register", "region_disclosure", "no_training_contract"),
            "External AI processors and processing regions must be disclosed with contractual training restrictions.",
        ),
        LegalAvoidanceRule(
            "LA-03",
            "PII pseudonymization before model or log egress",
            "block",
            ("llm", "ai", "telemetry", "logging", "analytics"),
            ("redact_emails_and_tokens", "pseudonymize_identifiers", "raw_pii_guard"),
            "Raw identifiers and PII must be redacted or pseudonymized before external inference or logging.",
        ),
        LegalAvoidanceRule(
            "LA-04",
            "Minors and sensitive attribute protection",
            "block",
            ("minor", "biometric", "health", "sensitive"),
            ("guardian_consent", "strict_purpose_cap", "heightened_access_control"),
            "Sensitive or minor-related data requires heightened safeguards and guardian authorization.",
        ),
        LegalAvoidanceRule(
            "LA-05",
            "Third-party IP and scraping boundary",
            "block",
            ("scraping", "third_party_data", "dataset", "media"),
            ("license_verification", "robots_and_tos_check", "attribution_record"),
            "External data and media ingestion require verified licensing and ToS compliance.",
        ),
        LegalAvoidanceRule(
            "LA-06",
            "Transparent pricing and cancellation terms",
            "warn",
            ("billing", "pricing", "subscription", "checkout"),
            ("pricing_ssot_pin", "renewal_disclosure", "one_step_cancel"),
            "Paid plans must match the pinned pricing SSOT and expose clear renewal and cancellation terms.",
        ),
        LegalAvoidanceRule(
            "LA-07",
            "Retention cap and erasure SLA",
            "block",
            ("storage", "retention", "pii", "backup"),
            ("retention_schedule", "erasure_workflow", "versioned_purge"),
            "Stored personal data must carry an explicit retention cap and verifiable deletion workflow.",
        ),
        LegalAvoidanceRule(
            "LA-08",
            "Human-in-the-loop for high-impact automation",
            "block",
            ("auto_decision", "hiring", "credit", "pricing", "release"),
            ("human_approval_gate", "sod_enforcement", "appeal_explanation"),
            "High-impact automated actions require human approval with requester != approver separation.",
        ),
    ]


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: pathlib.Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_semver(version: str) -> tuple[int, int, int]:
    m = SEMVER_RE.match(version.strip())
    if not m:
        raise ValueError(f"invalid semver: {version!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def bump_semver(prev_version: Optional[str], bump: str = "patch") -> str:
    if bump not in VALID_BUMPS:
        raise ValueError(f"bump must be one of {VALID_BUMPS}")
    if not prev_version:
        return "1.0.0"
    maj, mn, pt = parse_semver(prev_version)
    if bump == "major":
        return f"{maj + 1}.0.0"
    if bump == "minor":
        return f"{maj}.{mn + 1}.0"
    return f"{maj}.{mn}.{pt + 1}"


def assess_feature(
    *,
    feature_name: str,
    tags: Sequence[str] = (),
    rules: Optional[Sequence[LegalAvoidanceRule]] = None,
) -> dict[str, Any]:
    """Evaluate a proposed feature against LA-* avoidance-by-design rules."""
    if not feature_name.strip():
        raise ValueError("feature_name must be non-empty")
    active = list(rules) if rules is not None else default_legal_rules()
    normalized = {str(t).strip().lower() for t in tags if str(t).strip()}

    triggered: list[dict[str, Any]] = []
    safeguards: list[str] = []
    clauses: list[str] = []
    blocking_count = 0

    for rule in active:
        matched = sorted(normalized.intersection(rule.trigger_tags))
        if not matched:
            continue
        if rule.severity == "block":
            blocking_count += 1
        triggered.append(
            {
                "rule_id": rule.rule_id,
                "title": rule.title,
                "severity": rule.severity,
                "matched_tags": matched,
                "safeguards": list(rule.safeguards),
                "notice_clause": rule.notice_clause,
            }
        )
        for sf in rule.safeguards:
            if sf not in safeguards:
                safeguards.append(sf)
        if rule.notice_clause not in clauses:
            clauses.append(rule.notice_clause)

    return {
        "schema_version": "cstack.legal-avoidance-assessment/v1",
        "feature_name": feature_name.strip(),
        "tags": sorted(normalized),
        "triggered_count": len(triggered),
        "blocking_count": blocking_count,
        "review_required": blocking_count > 0,
        "triggered_rules": triggered,
        "required_safeguards": safeguards,
        "mandatory_clauses": clauses,
    }


def scan_tracked_hashes(repo_root: pathlib.Path | str, tracked_files: Sequence[str]) -> dict[str, Optional[str]]:
    """Compute SHA-256 hashes of tracked service/legal files relative to repo_root."""
    root = pathlib.Path(repo_root).resolve()
    hashes: dict[str, Optional[str]] = {}
    for rel in sorted(set(tracked_files)):
        raw_rel = pathlib.PurePosixPath(rel)
        if raw_rel.is_absolute() or ".." in raw_rel.parts:
            raise ValueError(f"tracked path escapes repo_root: {rel}")
        clean = raw_rel.as_posix()
        candidate = (root / clean).resolve()
        if not candidate.is_relative_to(root):
            raise ValueError(f"tracked path escapes repo_root: {rel}")
        hashes[clean] = _sha256_file(candidate)
    return hashes


def _source_digest(source_hashes: Mapping[str, Optional[str]]) -> str:
    return _sha256_text(canonical_json(dict(sorted(source_hashes.items()))))


def _render_report_md(version: str, report: Mapping[str, Any]) -> str:
    lines = [
        f"# Legal Avoidance Report v{version}",
        "",
        f"- Generated: `{report['generated_at']}`",
        f"- Source digest: `{report['source_digest']}`",
        f"- Features assessed: `{len(report['assessments'])}`",
        f"- Blocking reviews required: `{sum(1 for a in report['assessments'] if a.get('review_required'))}`",
        "",
        "## Tracked Sources",
        "",
    ]
    for rel, digest in sorted(report["source_hashes"].items()):
        lines.append(f"- `{rel}`: `{digest or 'MISSING'}`")
    lines.extend(["", "## Feature Assessments", ""])
    if not report["assessments"]:
        lines.append("- None recorded.")
    for a in report["assessments"]:
        ids = ", ".join(r["rule_id"] for r in a.get("triggered_rules", [])) or "none"
        lines.append(
            f"- **{a['feature_name']}** (`review_required={a['review_required']}`, rules: {ids})"
        )
    lines.append("")
    return "\n".join(lines)


def _read_changelog(changelog_path: pathlib.Path) -> list[dict[str, Any]]:
    if not changelog_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for raw in changelog_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def sync_avoidance_report(
    *,
    reports_dir: pathlib.Path | str,
    repo_root: pathlib.Path | str,
    tracked_files: Sequence[str],
    assessments: Sequence[Mapping[str, Any]] = (),
    bump: str = "patch",
    reason: str = "service_sync",
) -> dict[str, Any]:
    """Snapshot live tracked file hashes into a versioned report and hash-chained changelog."""
    out_dir = pathlib.Path(reports_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    changelog_path = out_dir / "changelog.jsonl"

    existing = _read_changelog(changelog_path)
    prev_version = str(existing[-1]["version"]) if existing else None
    prev_hash = str(existing[-1]["entry_hash"]) if existing else "GENESIS"
    version = bump_semver(prev_version, bump)

    source_hashes = scan_tracked_hashes(repo_root, tracked_files)
    digest = _source_digest(source_hashes)
    report: dict[str, Any] = {
        "schema_version": "cstack.legal-avoidance-report/v1",
        "version": version,
        "generated_at": utc_now_iso(),
        "reason": reason,
        "source_digest": digest,
        "source_hashes": source_hashes,
        "assessments": [dict(a) for a in assessments],
    }
    md = _render_report_md(version, report)

    try:
        check_no_raw_pii(report, "report")
        check_no_raw_pii(md, "markdown")
    except ContractError as exc:
        raise ValueError(f"legal avoidance report contains forbidden PII/secret pattern: {exc}") from exc

    json_path = out_dir / f"v{version}.json"
    md_path = out_dir / f"v{version}.md"
    if json_path.exists():
        raise FileExistsError(f"versioned report already exists: {json_path}")
    json_path.write_text(canonical_json(report) + "\n", encoding="utf-8")
    md_path.write_text(md, encoding="utf-8")
    (out_dir / "LATEST.md").write_text(md, encoding="utf-8")

    entry_payload = {
        "version": version,
        "prev_hash": prev_hash,
        "recorded_at": report["generated_at"],
        "reason": reason,
        "source_digest": digest,
        "report_sha256": _sha256_text(json_path.read_text(encoding="utf-8")),
        "tracked_count": len(source_hashes),
        "assessment_count": len(report["assessments"]),
    }
    entry_hash = _sha256_text(canonical_json(entry_payload))
    entry = {**entry_payload, "entry_hash": entry_hash}
    with changelog_path.open("a", encoding="utf-8") as fh:
        fh.write(canonical_json(entry) + "\n")

    return {
        "ok": True,
        "version": version,
        "source_digest": digest,
        "report_path": str(json_path),
        "markdown_path": str(md_path),
        "changelog_path": str(changelog_path),
        "entry_hash": entry_hash,
    }


def verify_avoidance_chain(reports_dir: pathlib.Path | str) -> dict[str, Any]:
    """Verify hash-chain integrity, referenced report digests, and PII safety."""
    out_dir = pathlib.Path(reports_dir).resolve()
    changelog_path = out_dir / "changelog.jsonl"
    if not changelog_path.is_file():
        return {"ok": False, "error": "changelog_missing", "entries": 0}

    rows = _read_changelog(changelog_path)
    if not rows:
        return {"ok": False, "error": "changelog_empty", "entries": 0}

    expected_prev = "GENESIS"
    for idx, row in enumerate(rows, start=1):
        if row.get("prev_hash") != expected_prev:
            return {"ok": False, "error": f"prev_hash_mismatch_at_{idx}", "entries": len(rows)}
        recorded_hash = row.get("entry_hash")
        payload = {k: v for k, v in row.items() if k != "entry_hash"}
        recomputed = _sha256_text(canonical_json(payload))
        if recorded_hash != recomputed:
            return {"ok": False, "error": f"entry_hash_mismatch_at_{idx}", "entries": len(rows)}
        report_path = out_dir / f"v{row['version']}.json"
        if not report_path.is_file():
            return {"ok": False, "error": f"missing_report_v{row['version']}", "entries": len(rows)}
        raw = report_path.read_text(encoding="utf-8")
        if _sha256_text(raw) != row.get("report_sha256"):
            return {"ok": False, "error": f"report_digest_mismatch_v{row['version']}", "entries": len(rows)}
        try:
            check_no_raw_pii(raw, f"v{row['version']}.json")
        except ContractError as exc:
            return {"ok": False, "error": f"pii_in_report_v{row['version']}:{exc}", "entries": len(rows)}
        expected_prev = str(recorded_hash)

    return {
        "ok": True,
        "entries": len(rows),
        "latest_version": str(rows[-1]["version"]),
        "latest_source_digest": str(rows[-1]["source_digest"]),
    }


def check_avoidance_drift(
    *,
    reports_dir: pathlib.Path | str,
    repo_root: pathlib.Path | str,
    tracked_files: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    """Fail closed when tracked service/legal files differ from the latest synced report."""
    chain = verify_avoidance_chain(reports_dir)
    if not chain["ok"]:
        return {
            "ok": False,
            "reason": "chain_invalid",
            "chain": chain,
            "drifted_files": [],
        }
    out_dir = pathlib.Path(reports_dir).resolve()
    latest_path = out_dir / f"v{chain['latest_version']}.json"
    latest = json.loads(latest_path.read_text(encoding="utf-8"))
    recorded_hashes: dict[str, Optional[str]] = dict(latest.get("source_hashes", {}))
    files_to_check = list(tracked_files) if tracked_files is not None else list(recorded_hashes.keys())
    live_hashes = scan_tracked_hashes(repo_root, files_to_check)

    drifted: list[dict[str, Any]] = []
    for rel in sorted(set(recorded_hashes.keys()).union(live_hashes.keys())):
        old = recorded_hashes.get(rel)
        new = live_hashes.get(rel)
        if old != new:
            drifted.append({"path": rel, "recorded": old, "live": new})

    return {
        "ok": len(drifted) == 0,
        "latest_version": chain["latest_version"],
        "recorded_digest": latest.get("source_digest"),
        "live_digest": _source_digest(live_hashes),
        "drifted_count": len(drifted),
        "drifted_files": drifted,
    }
