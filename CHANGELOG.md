# Changelog

All notable changes to `cstack` are documented in this file.
Format follows Keep a Changelog and Semantic Versioning.

## [0.21.0] - 2026-12-19

### Added
- **Tab-level cognitive narratives** across **Approvals (`承認`)**, **Factories (`ファクトリー`)**, and **Learning / L2L (`学習 / L2L`)**:
  - Top summary banner on each tab explaining what is blocked, why it matters, and what happens next in plain Japanese.
  - Humanized per-row guides on Tier 2 approvals, Tier 1 overrides, handoff contract reasons, and intermediate improvement cards (CSP-safe, zero inline styles, zero emoji).

## [0.20.0] - 2026-12-19

### Added
- **4-Axis Cognitive Diagnosis Engine** (`cstack.flywheel.narrative.build_cognitive_diagnosis`):
  - Synthesizes plain-language Japanese executive reasoning across **法務・契約・同意 (`legal`)**, **コスト・収益・財務 (`cost`)**, **システム・信頼性 (`system`)**, and **顧客ニーズ・接続 (`customer`)**.
  - Every detected issue articulates **問題（何がダメか）**, **影響（何が止まるか）**, **次手（何をすべきか）**, and **根拠（検証可能コード）**.
- Rendered executive summary banner and 4-axis cognitive diagnosis grid at the top of the **Overview** tab (above raw KPIs/SVG/tables), strictly CSP-safe with zero inline styles and zero emoji.
- Humanized default remediation text in `cstack.factory.flywheel` (replacing cryptic English code strings).

## [0.19.0] - 2026-12-19

### Fixed
- **CSP-safe UI layout polish** (found via real headless Chrome screenshot review):
  - Removed all inline `style` attributes from `app.js` (previously blocked by strict `style-src 'self'` CSP), replacing them with clean classes in `styles.css`.
  - Fixed responsive mobile (`390×844`) topbar truncation, scrollable single-row tab strip, and statusbar wrapping.
  - Preserved lowercase session IDs in the SSE log panel header.
  - Added regression test in `tests/test_gateway.py` forbidding inline `style` attributes in `app.js` and `index.html`.

## [0.18.0] - 2026-12-19

### Added
- **Cognitive UI/UX Polish (`src/cstack/gateway/ui/`)**:
  - Inline monospace **SSE log drawer** inside the Workbench tab (toggle/clear via button or `Esc`).
  - **Keyboard navigation**: `1`–`6` tab switching, `R` refresh, `Esc` close log panel.
  - **Overview upgrades**: L1 `Stage` / `Edge` breakdown, bottleneck Edge KPI card, `origin/main` drift warning banner, and `F1`–`F7` Factory integration matrix.
- **Clean Isolated Verification Plan** (`docs/isolated-verification-plan.md`) for testing `cstack` against real downstream repositories inside a separate sandbox folder with zero branches or mutations in source repos.

## [0.17.0] - 2026-12-19

### Added
- **Encrypted SQLite backup & decrypted DR restore drill** (`cstack.kernel.backup`):
  - `encrypted_backup_and_verify()` using OpenSSL AES-256-CBC + PBKDF2 (200,000 iterations), passphrase passed exclusively via env var (`env:CSTACK_ENC_PASS`, never on argv), `0600` file mode, SHA-256 checksum, and immediate decrypted `PRAGMA integrity_check` drill.
  - `decrypt_backup()` failing closed on wrong passphrases or corrupt SQLite files.
  - `cstack backup --encrypt` reading `CSTACK_BACKUP_PASSPHRASE` from environment.
- **Incremental live agent streaming & cursor-based SSE tailing**:
  - `AgentRouter.stream_run()` streams stdout/stderr line-by-line via `Popen` with scrubbed env, timeout enforcement, and `MAX_LOG_BYTES` cap.
  - `POST /api/workbench/run` supports `async_run: true` (`202 Accepted`) streaming live lines into `dev_step_logs`.
  - `GET /api/workbench/logs?session_id=...&follow=1&after_id=0` supports cursor-based SSE live tailing.

## [0.16.0] - 2026-12-19

### Added
- **GitHub Draft PR Adapter** (`cstack.adapters.github_pr`):
  - `DryRunGitHubAdapter` and `GhCliGitHubAdapter` enforcing Draft PR only (`auto_merge=False`), mandatory `public_safety_check` gate before PR creation, and exact target-branch SHA-256 verification before starting measurement clocks.
- **Self-Bootstrapped `cstack` (Dogfooding)**:
  - Applied `uv run --locked cstack bootstrap --dir .` to `cstack` itself (`AGENTS.md`, `CLAUDE.md`, `.mcp.json`, and 6 `.agents/skills/*/SKILL.md` templates) so Antigravity, Claude Code, Codex, OpenCode, Pi, and Hermes inherit `cstack` automatically when opening this repository.

## [0.15.0] - 2026-12-19

### Added
- **Live Worktree Workbench & SSE Logs API** (`cstack.gateway.server`):
  - `POST /api/workbench/worktree/{create,diff,remove}` backed by tokenless `WorktreeManager`.
  - `POST /api/workbench/verify` enforcing independent verification (`author_session != verifier_session`).
  - `GET /api/workbench/logs?session_id=...` SSE step-log stream.
  - `POST /api/workbench/run` now enforces the persistent `STOP` latch (`409`), appends step logs, and gates live agent CLI execution behind explicit `--allow-live-agents`.
- Added E2E HTTP tests over a real temporary Git repository (`tests/test_workbench_api.py`).

## [0.14.0] - 2026-12-19

### Added
- **Unified Cockpit UI snapshot binding**:
  - `cstack.gateway.server.build_snapshot()` now computes live `goal_loop` (L0 + L1 40/60 + eval hygiene + factory integration matrix), `backbone` (PolicyHarness `MP-*`, promotion circuit, Unified Audit Bus Type II, Steering stall rate), `corporate_ops` (F2), `resilience` (F3), and `trust_pack` (F5).
  - Demo runtime seeds real Audit Bus, Steering topics, F2 Corporate Ops, and F3 Resilience data (keeping GTM honestly `null`).
  - Overview and Ledger/Policy tabs in `src/cstack/gateway/ui/app.js` render every layer in zero-emoji monochrome editorial layout.

## [0.13.0] - 2026-12-19

### Added
- **Multi-agent drop-in integration (`cstack.integrations`)** for Antigravity (`agy`), Claude Code (`claude`), Codex (`codex`), OpenCode (`opencode`), Pi (`pi`), and Hermes (`hermes`):
  - Zero-dependency stdio MCP server (`cstack mcp`) exposing 10 tools (`cstack_policy_check`, `cstack_decision_record`, `cstack_flywheel_eval`, `cstack_goal_audit`, `cstack_corporate_ops_audit`, `cstack_resilience_audit`, `cstack_steering_check`, `cstack_audit_bus_export`, `cstack_incident_classify`, `cstack_conformance`).
  - Portable workspace bootstrap kit (`cstack bootstrap --dir <path>`) generating `AGENTS.md`, `CLAUDE.md`, `.mcp.json`, and 6 `.agents/skills/*/SKILL.md` templates.
- CLI commands: `mcp`, `bootstrap`, `eval-4060`, `policy-check`, `steering-check`.

## [0.12.0] - 2026-12-19

### Added
- **Factories F2–F5 (`cstack.factories`)** completing the 7-factory architecture alongside F1 (Delivery), F6 (Incident Autonomy), and F7 (Unified Audit Bus):
  - `corporate_ops.py` (F2): N-deliverable completeness audit + fixed-cost hygiene gates.
  - `resilience.py` (F3): 4 blind-spot audits — Pre-A `Decimal` dilution calculator, statutory calendar (`overdue`/`due_30d`/`due_90d`), GTM pipeline (*actuals vs null*), BCP risk register.
  - `sales_core.py` (F4): pricing SSOT SHA-256 pinning, proposal QA gate (PII/emoji/L2 40/60), loss-taxonomy → SteeringLedger bridge.
  - `trust_pack.py` (F5): multi-domain (e.g. `software` / `hardware`) Governance Trust Pack manifest generator.

## [0.11.0] - 2026-12-19

### Added
- **4-Layer Flywheel (`cstack.flywheel`)**:
  - `eval_40_60.py`: exact `round(Stage_Avg * 0.40 + Edge_Avg * 0.60)` formula weighting connections (Edges) above standalone capabilities (Stages), bottleneck edge extraction, *actuals vs null* fidelity, and `check_eval_source_hygiene()` warning on stale local-disk vs `origin/main` drift.
  - `inner_feedback.py`: `evaluate_inner_qa()` reusing the exact 40/60 rubric for artifact shipping gates + `evaluate_feedback_loop()` emitting explicit `awaiting_telemetry` rather than guessing missing metrics.
  - `goal_loop.py`: L0 Executive Goal Loop unifying multi-year target, N-domain gap audit readiness score, L1 eval, backbone status, and explicit reporting of `unintegrated_factories`.

## [0.10.0] - 2026-12-19

### Added
- **Backbone layer (`cstack.backbone`)** unifying the constitutional/evidence spine:
  - `PolicyHarness` (`MP-01`–`MP-08` `block`/`warn` rules + System-1 → System-2 `confirm -> promoted` decision circuit).
  - `UnifiedAuditBus` (`collect` with raw-PII ban & SoD, Type II `daily`/`weekly`/`monthly` cadence tracking, immutable `0444` WORM archival with SHA-256 manifest, and PBC external audit pack export).
  - `SteeringLedger` (append-only hash-chained experiment timelines, `check_all --require-terminal`, `parent_experiment_id` reconsideration lineage, and stall-rate calculation).

## [0.9.0] - 2026-12-19

### Added
- **Governance modules (`cstack.governance`)** closing all 3 real drift gaps identified against downstream repositories:
  - `security_audit.py`: purpose-scoped, `<=24h` expiring, immutable `sha256:` digest audit receipts across all 7 review areas with independent reviewer check.
  - `incident.py`: fail-closed `SEV1`–`SEV4` incident classifier (unknown -> `SEV1`, restricted paths -> `diagnose_only`, auto-deploy permanently forbidden).
  - `workforce.py`: AI agent seat governance (human supervisor, DPA verified, training opt-out, scope overlap guard, 24h offboarding revocation SLA).
- **Schema & symbol-level co-evolution scanner** (`cstack.coevolve.scanner`, `v2`): inspects code/config symbol tokens in addition to path markers while preserving strict zero-leak guarantees.
- **20-check end-to-end conformance suite** (`C01`–`C20`) verifying immutable journal triggers, handoff contracts, consent runtime gate, persistent learning loop, L2L error feedback, security receipts, incident autonomy, and AI workforce SLA.

## [0.8.0] - 2026-12-19

### Added
- **Persistent per-module self-improvement & intermediate handoff optimizer** (`cstack.factory.improvement_store`):
  - SQLite tables: `learning_outcomes`, `learning_experiments` (`pr_proposed -> measuring -> adopted | reverted`), `l2l_targets`, `l2l_plans`, `improvement_cards`, `retry_budget`.
  - Wired `learning.outcome_recorded`, `learning.pr_merged`, `l2l.target_set`, `l2l.plan_submitted`, and `clock.tick` directly inside `KernelEngine._route_event()`.
  - Real historical forecast-error feedback feeding each new L2L stress test.
  - Idempotent intermediate improvement card generation across blocked handoffs, DLQ items, and consent gate blocks.
  - Adaptive retry budget throttling per module based on live failure rates.
- Cockpit UI wired to live SQLite `handoffs`, immutable `journal`, `learning_experiments`, `l2l_plans`, and `improvement_cards`.

## [0.7.0] - 2026-12-19

### Added
- **True closed-loop runtime wiring**:
  - Immutable SQLite `journal` table with `BEFORE UPDATE` / `BEFORE DELETE` abort triggers recording exact `Decimal` postings on `payment.settled`.
  - Inter-module `handoffs` contract table (`pending` / `verified` / `breached` / `blocked`) wired across `demand`, `delivery`, `ci`, `release`, `billing->journal`, and `monitor->learning`.
  - Runtime contract & consent gate (`cstack.kernel.consent`) enforcing `forbidden_actions`, expiring `exceptions`, and `required_consent_tags` on `deal.closed` (records `consent_events` and blocks handoff when missing).
  - Live SQLite-derived flywheel metrics (`cstack.factory.metrics_store.derive_metrics_from_db`) replacing static demo dicts in `cstack.gateway.demo` and `cstack.gateway.server`. Unobserved metrics strictly remain `None`.

## [0.6.0] - 2026-12-19

### Changed
- Migrated project toolchain to **`uv` + Python `>=3.14`** (`.python-version`, `pyproject.toml`, committed `uv.lock`).
- GitHub Actions CI now installs Python `3.14` via `astral-sh/setup-uv@v5` and executes all checks through `uv run --locked`.
- Updated `cstack doctor` command to verify Python `>=3.14`, `uv`, `sqlite3`, and `git` runtime readiness.
- Updated `README.md` and `docs/roadmap.md` with honest maturity status and `v0.7.0`–`v0.9.0` closed-loop wiring plan.

## [0.5.0] - 2026-12-19

### Added
- Co-evolution & conformance engine (`cstack.coevolve`):
  - Executable 12-check conformance suite (`cstack.coevolve.conformance` / `cstack conformance`) validating policy scoping, Tier 2 SoD, Tier 1 override, idempotency, role ownership, SEV1 rollback priority, *actuals vs null*, fail-closed `Decimal` math, ledger hash chain, L2L safety demotion, and worktree env scrubbing.
  - Read-only local structural capability scanner (`cstack.coevolve.scanner`) emitting only opaque labels, capability booleans, and fingerprints (no file contents, paths, secrets, or PII).
  - Drift comparator and Markdown PR checklist generator (`cstack.coevolve.drift`).
- Sanitized synthetic pack `packs/multi-factory-ops/` (6-stage flywheel, 12 closed-loop gates, strict governance/economics/consent rules).
- CLI commands: `conformance`, `coevolve scan`, `coevolve drift`.
- GitHub Actions CI now executes conformance checks against both `minimal-saas` and `multi-factory-ops` packs.
- Co-evolution guide (`docs/coevolution.md`).

## [0.4.0] - 2026-12-19

### Added
- OpenClaw-style local gateway (`cstack.gateway`):
  - Loopback-only (`127.0.0.1`) HTTP + SSE server with strict CSP, `nosniff`, `DENY` framing, and `no-referrer`.
  - Dual-factor browser pairing auth (`HttpOnly; SameSite=Strict` cookie + in-memory `X-Cstack-Session` proof header; neither alone grants access).
  - Role-bound bearer event ingress (`POST /api/events/<role>`).
  - Ephemeral offline demo runtime (`cstack.gateway.demo` / `cstack demo`).
- Monochrome editorial 100vh tabbed Cockpit & Dev Workbench UI (`src/cstack/gateway/ui/`):
  - Zero emoji, zero `innerHTML`, geometric inline SVG, 1px hairlines, 6px status dots, tabular numerals.
  - 6 tabs: Overview (Ranked Pick Ups & Flywheel SVG), Approvals (Tier 2 + Tier 1 Override), Factories (Demand/Delivery + DLQ cards), Learning/L2L (L0–L3 ladder), Workbench (agents, sessions, STOP latch, dry-run dispatch), Ledger & Policy (scoped hashes + SHA-256 chain status).
- CLI commands: `demo`, `serve`.

## [0.3.0] - 2026-12-19

### Added
- Orca/t3code-style dev workbench engine (`cstack.dev`):
  - Tokenless disposable Git worktree manager (`cstack.dev.worktrees`) stripping secrets/cloud tokens, enforcing path-scope allowlists, changed-line caps, and red-test-first gates.
  - Pluggable multi-agent backend router (`cstack.dev.router`) supporting `pi`, `codex`, `claude`, `opencode`, `hermes`, `agy`, and offline `mock` with 1 MiB step log caps.
  - SQLite-backed task session & handoff checkpoint store (`cstack.dev.sessions`) tracking `objective`, `progress`, `unknowns`, `next_action`, and step logs.
  - Bounded autonomy controller (`cstack.dev.autonomy`) with persistent `STOP` latch, concurrency/daily budgets, and independent verifier enforcement (`author != verifier`).
  - Exact-head local CI verifier (`cstack.dev.ci`) binding HEAD/tree/dirty/runner SHA-256 and command log hashes into `cstack.ci-receipt/v1`.
- CLI commands: `worktree`, `agent`, `session`, `autonomy`, `verify-head`.

## [0.2.0] - 2026-12-19

### Added
- Generic flywheel and dual-factory layer (`cstack.factory`):
  - Flywheel stage/edge/gate evaluator enforcing *actuals vs null* with non-color-only Ranked Pick Ups.
  - Demand factory (`S1`–`S5`) with ICP scoring invariant (weights sum to 100).
  - Delivery factory (`D1`–`D5`) with economics/anti-pattern/lock gating, multi-axis benchmark checks, and release calendar freeze rules.
  - Deterministic sensors & trigger router (`cstack.factory.sensors`).
  - Hermes-style bottom-up learning compiler (`cstack.factory.learning`): outcomes → PR proposals → merge-content-verified measurement clock → adopt/revert.
  - Loop-to-Loop (`cstack.factory.l2l`): top-down forecast-error stress tests, SQLite handoff health metrics, safety-first `L0`–`L3` promotion/demotion ladder (Tier 2 required for `L3`), and payload-free DLQ escalation cards.
- Synthetic reference pack `packs/minimal-saas/`.
- CLI commands: `flywheel`, `sensors`, `learn`, `l2l`, `pack`.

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
