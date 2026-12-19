# cstack

**Minimal, least-privilege Company-as-Code Management OS** — CLI, cognitive UI/UX, and local agent development workbench designed in the spirit of **Pi** (tiny hackable core), **OpenClaw** (local-first least-privilege gateway), and **Hermes Agent** (self-improving closed loop).

## Design Principles

- **Zero runtime dependencies**: Pure Python 3.12+ standard library + SQLite + static local HTML/CSS/SVG.
- **Least privilege by default**: Role-bound event ingress (`CSTACK_{ROLE}_TOKEN`), dual-factor loopback pairing, tokenless disposable Git worktree runners.
- **Scoped policy hashing**: Policy hashes are split into `governance`, `economics`, `factories`, and `content` scopes so editing copy or research notes never invalidates pending Tier 2 human approvals.
- **Tiered authority**: Tier 0 (autonomous), Tier 1 (queued with 24h override window), Tier 2 (explicit human approval with expiry and SoD).
- **Actuals vs null**: Financial and KPI math uses fail-closed `Decimal`; unmeasured values remain `null`, never fabricated as `0` or `pass`.
- **Co-evolution & conformance**: `cstack` remains generic and public-safe while validating its primitives against evolving downstream Company-as-Code repositories via structural scans and executable conformance packs.

## Quickstart

```bash
PYTHONPATH=src python3 -m cstack version
PYTHONPATH=src python3 -m cstack init --dir .runtime/dev
PYTHONPATH=src python3 -m cstack check --dir .runtime/dev
PYTHONPATH=src python3 -m cstack status
```

Or install in editable mode:

```bash
pip install -e .
cstack version
```

## Documentation

- [Architecture](docs/architecture.md)
- [Versioned PR Roadmap](docs/roadmap.md)
- [Changelog](CHANGELOG.md)

## License

MIT
