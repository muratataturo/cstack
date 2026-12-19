# Changelog

All notable changes to `cstack` are documented in this file.
Format follows Keep a Changelog and Semantic Versioning.

## [0.1.0] - 2026-12-19

### Added
- Zero-dependency Python 3.12+ kernel (`cstack.kernel`):
  - Scoped SHA-256 policy loader (`governance`, `economics`, `factories`, `content`) so content edits do not invalidate pending approvals.
  - Strict role-bound event contracts and `AuditEnvelope` with raw-PII guards and SoD (`requester != approver`) checks.
  - Fail-closed `Decimal` financial/unit-economics math (`actuals vs null` integrity).
  - Tamper-evident SHA-256 hash-chained System-1 decision and audit ledger (JSONL + SQLite).
  - Single-SQLite transactional event bus and outbox (`events`, `state`, `outbox`) with Tier 0 / Tier 1 (24h override) / Tier 2 (TTL approval) enforcement.
  - Outbox leasing, exponential backoff, DLQ tracking, and pre-dispatch live invariant re-checks.
  - Checksummed SQLite online backup with immediate DR restore-drill verification.
  - Env-var status diagnostics (names only, never secret values).
- Unified `cstack` CLI: `version`, `init`, `check`, `status`, `event`, `decide`, `drain`, `ledger`, `backup`, `ci-check`.
- Public-safety leak/secret/PII/UI-emoji guard (`scripts/public_safety_check.py`) and GitHub Actions CI workflow.
- Architecture blueprint and PR-by-PR versioned roadmap (`docs/architecture.md`, `docs/roadmap.md`).
