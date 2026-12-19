# Versioned PR Roadmap

`cstack` evolves strictly through small, verified pull requests tied to semantic versions.

| Version | PR | Scope | Verification Gate |
|---|---|---|---|
| `v0.1.0` | PR #1 | Minimal CaC OS Kernel: scoped policy hash, role-bound contracts, `AuditEnvelope`, `Decimal` math, hash-chained ledger, SQLite bus/outbox, Tier 0/1/2 authority, backup/DR, CLI, CI & public-safety guard | Unit tests (Py 3.12/3.13), CLI smoke, public-safety guard |
| `v0.2.0` | PR #2 | Flywheel & Dual Factories: stage/edge/gate evaluator, Ranked Pick Ups, Demand (S1-S5) & Delivery (D1-D5) factories, sensors, PR-gated learning compiler, L2L feedforward & L0-L3 autonomy ladder, `packs/minimal-saas` | Factory & L2L end-to-end tests |
| `v0.3.0` | PR #3 | Dev Workbench Engine: tokenless disposable Git worktree runner (path scope, line cap, red-test-first), multi-agent router (`pi`, `codex`, `claude`, `opencode`, `hermes`, `agy`, `mock`), session checkpoints, bounded autonomy loop (`STOP` latch), exact-head CI verifier | Worktree sandbox & autonomy gate tests |
| `v0.4.0` | PR #4 | Local Gateway & Cognitive UI/UX: loopback-only `127.0.0.1` HTTP + SSE server, dual-factor pairing auth, offline demo mode, monochrome 100vh tabbed Cockpit + Dev Workbench UI (zero emoji, strict CSP) | Auth/CSRF/CSP tests, SSE snapshot tests, UI contract check |
| `v0.5.0` | PR #5 | Co-Evolution & Conformance: `packs/multi-factory-ops` synthetic mirror, executable conformance runner, read-only local structural scanner & drift reporter | Conformance suite passing on all packs + local structural validation |
