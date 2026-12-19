# cstack Architecture

`cstack` distills proven Company-as-Code patterns into a **minimal, zero-dependency Management OS** spanning three layers:

1. **Pi-style Core (`cstack.kernel`, `cstack.factory`)**: Tiny, readable Python 3.12+ stdlib + SQLite engine. No external DB, message broker, or heavy web framework required.
2. **OpenClaw-style Local Gateway & Dev Workbench (`cstack.gateway`, `cstack.dev`)**: Loopback-only (`127.0.0.1`) HTTP + SSE server with dual-factor pairing auth, monochrome editorial 100vh cognitive cockpit, and tokenless Git worktree / multi-agent router workbench.
3. **Hermes-style Self-Improving Loop (`cstack.factory.learning`, `cstack.factory.l2l`, `cstack.coevolve`)**: Outcome-to-PR learning compiler, top-down forecast-error stress tests, L0-L3 autonomy ladder, and co-evolution conformance validation.

## Key Invariants

### 1. Scoped Policy Hashing
Downstream monolithic policy hashing caused harmless copy or research edits to invalidate pending human approvals and in-flight work. `cstack` computes independent SHA-256 digests per scope:

- `governance` — authority tiers, anti-patterns, required review rules (invalidates pending Tier 2 approvals when changed)
- `economics` — unit economics floors, capacity caps, budget ceilings (invalidates economic/release approvals when changed)
- `factories` — lifecycle definitions, quality gates, sensor cadences (tracked per workflow run)
- `content` — templates, research notes, copy (never invalidates approvals)

### 2. Least-Privilege Event Bus & Authority Tiers
All state transitions flow through a single SQLite database (`events`, `state`, `outbox`, `approvals`, `ledger`):

- Strict role-bound ingress: each event `kind` has exactly one owning producer `role`.
- Unknown fields, `NaN`, and `Infinity` are rejected at ingress.
- **Tier 0** (autonomous): queued directly to the transactional outbox.
- **Tier 1** (reversible): queued with a configurable override window (default 24h).
- **Tier 2** (irreversible / high impact): cannot be sent directly; must create an approval request bound to `governance`/`economics` policy scope hashes, expiry TTL, and Separation of Duties (`requester != approver`).

### 3. Transactional Outbox & Pre-Dispatch Re-Check
State changes and outbox rows commit atomically inside `BEGIN IMMEDIATE`. Before dispatching any leased item, the delivery layer re-checks live invariants (approval still valid, policy scope unchanged, lock not engaged, rollback prioritized). Repeated failures transition rows to `dead` (DLQ) without leaking raw payloads.

### 4. Actuals vs Null & Fail-Closed Math
All financial and unit-economics metrics use `Decimal`. Missing inputs stay `None`/`null` and fail closed rather than silently turning into `0` or `pass`.

### 5. Tamper-Evident Decision & Audit Ledger
System-1 human decisions (labeled options A/B/C with rationale) and normalized audit envelopes append to a SHA-256 hash-chained ledger verified by `cstack ledger verify`.

### 6. Co-Evolution Without Leakage
`cstack` stays generic and safe for public hosting. Reference packs under `packs/` capture synthetic structural contracts only. A local read-only scanner (`cstack coevolve scan --source <path>`) inspects downstream repositories for structural capability drift without copying proprietary code, credentials, or customer data.
