# cstack

**Minimal, least-privilege Company-as-Code Management OS** — CLI, cognitive UI/UX, and local agent development workbench designed in the spirit of **Pi** (tiny hackable core), **OpenClaw** (local-first least-privilege gateway), and **Hermes Agent** (self-improving closed loop).

## 3-Layer Architecture (`v0.13.0`)

- **Backbone (`cstack.backbone` + `cstack.kernel`)**:
  - Management Policy Harness (`MP-01`–`MP-08` `block`/`warn` + System-1 → System-2 `confirm -> promoted` circuit)
  - Unified Audit Evidence Bus (`audit-envelope/v1`, raw-PII ban, SoD, Type II cadence, immutable `0444` WORM, PBC pack export)
  - Steering Experiment Ledger (hash-chained topics, `require_terminal`, `parent_experiment_id` reconsideration, stall rate)
  - Scoped Policy Loader (`governance` / `economics` / `factories` / `content`), immutable SQLite `journal`, `handoffs`, runtime consent gate, fail-closed `Decimal` math, backup + DR drill
- **4-Layer Flywheel (`cstack.flywheel` + `cstack.factory`)**:
  - `L0` Executive Goal Loop (multi-year target, N-domain gap audit, explicit `unintegrated_factories`)
  - `L1` Company Flywheel Eval (exact `round(Stage_Avg * 0.40 + Edge_Avg * 0.60)` + `origin/main` drift hygiene)
  - `L2` Domain Inner QA & Feedback Loop (same 40/60 shipping rubric + explicit `awaiting_telemetry`)
  - `L3` Persistent Self-Improvement Loop (`learning_outcomes` → `learning_experiments` → hash-checked merge → `adopted`/`reverted` + L2L forecast-error feedback + intermediate `improvement_cards` + adaptive `retry_budget`)
- **7 Factories (`cstack.factories` + `cstack.dev` + `cstack.governance`)**:
  - `F1` Software Delivery (tokenless worktrees, exact-head CI, release windows, benchmark gates)
  - `F2` Corporate Ops (deliverable completeness + fixed-cost hygiene)
  - `F3` Executive Resilience (dilution, statutory calendar, GTM *actuals vs null*, BCP risks)
  - `F4` Sales Factory Core (pricing SSOT SHA-256 pinning, proposal QA, loss-taxonomy → Steering bridge)
  - `F5` Governance / Trust Pack (multi-domain separation + Trust Pack manifest)
  - `F6` Incident Autonomy (SEV1–4 fail-closed, restricted paths → `diagnose_only`, no auto-deploy)
  - `F7` Unified Audit Evidence Bus
- **Drop-In Multi-Agent Integration (`cstack.integrations`)**:
  - Zero-dep stdio MCP server (`uv run --locked cstack mcp`, 10 tools)
  - `uv run --locked cstack bootstrap --dir <repo>` installs `AGENTS.md`, `CLAUDE.md`, `.mcp.json`, and 6 `.agents/skills/*/SKILL.md` templates for **Antigravity, Claude Code, Codex, OpenCode, Pi, and Hermes**
- **Cognitive Cockpit & Gateway (`cstack.gateway`)**: `127.0.0.1` HTTP + SSE, dual-factor pairing auth, zero-emoji monochrome 100vh tabbed UI.
- **Co-Evolution & Conformance (`cstack.coevolve`)**: 20 executable checks (`C01`–`C20`) + v2 path/symbol drift scanner.

## Quickstart (`uv` + Python `>=3.14`)

```bash
uv sync --locked
uv run --locked cstack doctor

# Instant offline demo cockpit & dev workbench (http://127.0.0.1:8769/)
uv run --locked cstack demo

# Run conformance validation across built-in synthetic packs
uv run --locked cstack conformance --pack minimal-saas
uv run --locked cstack conformance --pack multi-factory-ops

# Probe installed coding-agent CLIs
uv run --locked cstack agent probe

# Compare downstream repositories safely (local, read-only structural flags only)
uv run --locked cstack coevolve drift \
  --source ../repo-a:repo-a \
  --source ../repo-b:repo-b \
  --markdown
```

## Documentation

- [Architecture](docs/architecture.md)
- [Co-Evolution Workflow](docs/coevolution.md)
- [Versioned PR Roadmap](docs/roadmap.md)
- [Changelog](CHANGELOG.md)

## License

MIT
