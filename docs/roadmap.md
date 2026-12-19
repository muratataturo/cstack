# Versioned PR Roadmap

`cstack` evolves strictly through small, verified pull requests tied to semantic versions.

| Version | PR | Scope | Verification Gate |
|---|---|---|---|
| `v0.1.0` | PR #1 | Minimal CaC OS Kernel: scoped policy hash, role-bound contracts, `AuditEnvelope`, `Decimal` math, hash-chained ledger, SQLite bus/outbox, Tier 0/1/2 authority, backup/DR, CLI, CI & public-safety guard | Unit tests (Py 3.12/3.13), CLI smoke, public-safety guard |
| `v0.2.0` | PR #2 | Flywheel & Dual Factories: stage/edge/gate evaluator, Ranked Pick Ups, Demand (S1-S5) & Delivery (D1-D5) factories, sensors, PR-gated learning compiler, L2L feedforward & L0-L3 autonomy ladder, `packs/minimal-saas` | Factory & L2L end-to-end tests |
| `v0.3.0` | PR #3 | Dev Workbench Engine: tokenless disposable Git worktree runner (path scope, line cap, red-test-first), multi-agent router (`pi`, `codex`, `claude`, `opencode`, `hermes`, `agy`, `mock`), session checkpoints, bounded autonomy loop (`STOP` latch), exact-head CI verifier | Worktree sandbox & autonomy gate tests |
| `v0.4.0` | PR #4 | Local Gateway & Cognitive UI/UX: loopback-only `127.0.0.1` HTTP + SSE server, dual-factor pairing auth, offline demo mode, monochrome 100vh tabbed Cockpit + Dev Workbench UI (zero emoji, strict CSP) | Auth/CSRF/CSP tests, SSE snapshot tests, UI contract check |
| `v0.5.0` | PR #5 | Co-Evolution & Conformance: `packs/multi-factory-ops` synthetic mirror, executable conformance runner, read-only local structural scanner & drift reporter | Conformance suite passing on all packs + local structural validation |
| `v0.6.0` | PR #6 | Toolchain & Honesty Audit: `uv` + Python `>=3.14` (`.python-version`, `uv.lock`, `uv run --locked` CI), `cstack doctor`, honest roadmap for true closed-loop wiring | CI on `uv` + Python `3.14` |
| `v0.7.0` | PR #7 | True Closed-Loop Runtime Wiring: immutable SQLite `journal` (triggers block UPDATE/DELETE), contract & consent-tag runtime gate, inter-module `handoffs` contract table, live DB-derived flywheel metrics (replacing static demo dicts) | End-to-end closed-loop DB flywheel tests |
| `v0.8.0` | PR #8 | Persistent Per-Module Self-Improvement: SQLite-persisted `learning_outcomes`, `learning_experiments` (PR patch + merge-hash clock + adopt/revert), `l2l_targets`/`l2l_plans`, handoff optimizer & adaptive retry budget, live UI binding | Full outcome -> PR -> merge -> measure -> adopt/revert cycle test |
| `v0.9.0` | PR #9 | Governance Modules & Deep Structural Co-Evolution: `security_audit_gate`, `incident_autonomy` (SEV1-4 fail-closed), `agent_workforce_governance`, deep schema/AST co-evolution scanner, 20-check conformance suite | Conformance 20/20 + deep drift scan |
