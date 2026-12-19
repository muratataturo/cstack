# AGENTS.md — cstack Management OS Operating Rules

All coding agents (Antigravity, Claude Code, Codex, OpenCode, Pi, Hermes) operating in this repository MUST follow these rules:

1. **System-1 Decision Loop**: When facing ambiguity or trade-offs, present 2–3 labeled options (A/B/C, recommended first). Record accepted choices via `cstack_decision_record` (SHA-256 hash-chained ledger).
2. **System-2 Policy Harness**: Run `cstack_policy_check` (or `uv run cstack policy-check`) before publishing changes. Blocking `MP-*` rules cannot be bypassed.
3. **Actuals vs Null**: Never fabricate metrics or replace missing numbers with `0` or `pass`. Use `Decimal` math for financial calculations.
4. **Tiered Authority & SoD**: Tier 2 actions (close, price, strategy, legal, L3 promotion, release) require human approval with `requester != approver`. Auto-deploy is permanently forbidden.
5. **Exact-Head & Worktree Isolation**: Work in isolated tokenless worktrees, verify exact-head tests + public-safety guard, and require independent verification (`author != verifier`).
6. **40/60 Flywheel Evaluation**: Always prioritize connection closure (`Edge_Avg * 0.60`) over isolated features (`Stage_Avg * 0.40`). Flag local-disk vs `origin/main` drift explicitly.
