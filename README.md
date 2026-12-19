# cstack

**Minimal, least-privilege Company-as-Code Management OS** — CLI, cognitive UI/UX, and local agent development workbench designed in the spirit of **Pi** (tiny hackable core), **OpenClaw** (local-first least-privilege gateway), and **Hermes Agent** (self-improving closed loop).

## Architecture at a Glance

- `cstack.kernel`: Scoped SHA-256 policy loader (`governance` / `economics` / `factories` / `content`), strict role-bound contracts, `AuditEnvelope` (PII ban + SoD), fail-closed `Decimal` math (*actuals vs null*), hash-chained System-1 ledger, single-SQLite transactional outbox (`events`/`state`/`approvals`/`outbox`), Tier 0/1/2 authority, backup + DR restore drill.
- `cstack.factory`: Generic flywheel evaluator (stages/edges/gates + non-color-only Ranked Pick Ups), Demand (`S1–S5`), Delivery (`D1–D5` + release windows), deterministic sensors router, PR-gated learning compiler, L2L feedforward stress tests, L0–L3 autonomy ladder, DLQ cards.
- `cstack.dev`: Orca/t3code-style tokenless disposable Git worktrees (path allowlist, line cap, red-test-first gate), pluggable multi-agent router (`pi`, `codex`, `claude`, `opencode`, `hermes`, `agy`, `mock`), SQLite task sessions & checkpoints, autonomy `STOP` latch, exact-head CI receipts.
- `cstack.gateway`: Loopback-only (`127.0.0.1`) HTTP + SSE server, dual-factor pairing auth (`HttpOnly` cookie + in-memory `X-Cstack-Session`), offline `demo` mode, monochrome editorial 100vh tabbed Cockpit & Dev Workbench UI (zero emoji, strict CSP).
- `cstack.coevolve`: Executable 12-check conformance suite, read-only local structural capability scanner (no secrets/paths/content emitted), drift reporter, and PR proposal generator.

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
