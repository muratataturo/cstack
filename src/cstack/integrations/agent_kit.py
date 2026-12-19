"""Portable multi-agent bootstrap kit (AGENTS.md, CLAUDE.md, .mcp.json, .agents/skills/)."""

from __future__ import annotations

import json
import pathlib
from typing import Any

AGENTS_MD = """# AGENTS.md — cstack Management OS Operating Rules

All coding agents (Antigravity, Claude Code, Codex, OpenCode, Pi, Hermes) operating in this repository MUST follow these rules:

1. **System-1 Decision Loop**: When facing ambiguity or trade-offs, present 2–3 labeled options (A/B/C, recommended first). Record accepted choices via `cstack_decision_record` (SHA-256 hash-chained ledger).
2. **System-2 Policy Harness**: Run `cstack_policy_check` (or `uv run cstack policy-check`) before publishing changes. Blocking `MP-*` rules cannot be bypassed.
3. **Actuals vs Null**: Never fabricate metrics or replace missing numbers with `0` or `pass`. Use `Decimal` math for financial calculations.
4. **Tiered Authority & SoD**: Tier 2 actions (close, price, strategy, legal, L3 promotion, release) require human approval with `requester != approver`. Auto-deploy is permanently forbidden.
5. **Exact-Head & Worktree Isolation**: Work in isolated tokenless worktrees, verify exact-head tests + public-safety guard, and require independent verification (`author != verifier`).
6. **40/60 Flywheel Evaluation**: Always prioritize connection closure (`Edge_Avg * 0.60`) over isolated features (`Stage_Avg * 0.40`). Flag local-disk vs `origin/main` drift explicitly.
"""

CLAUDE_MD = """# CLAUDE.md

Read and follow [AGENTS.md](AGENTS.md) as the single source of truth for this repository.
Use the `cstack` MCP server defined in `.mcp.json` (`uv run cstack mcp`).
"""

SKILL_TEMPLATES: dict[str, str] = {
    "executive-goal-loop": """---
name: executive-goal-loop
description: Run L0 executive goal loop unifying gap audits, L1 40/60 eval, backbone, and factory status.
---
Call `cstack_goal_audit` (MCP) or `uv run cstack eval-4060`. Surface `unintegrated_factories` explicitly and never mask `null` metrics.
""",
    "flywheel-eval": """---
name: flywheel-eval
description: Evaluate company or artifact flywheels with the exact Stage 40% + Edge 60% rubric.
---
Call `cstack_flywheel_eval` (MCP). Always check `origin/main` drift before declaring local-disk gaps as missing code.
""",
    "policy-harness": """---
name: policy-harness
description: Enforce MP-* policy rules and promote System-1 decisions to System-2 CI checks.
---
Call `cstack_policy_check` before merging PRs and record irreversible choices via `cstack_decision_record`.
""",
    "steering-loop": """---
name: steering-loop
description: Manage hash-chained experiment timelines and hold/unmet reconsideration loops.
---
Call `cstack_steering_check` with `require_terminal: true` before closing a steering cycle.
""",
    "audit-bus": """---
name: audit-bus
description: Collect normalized audit-envelope/v1 evidence, seal 0444 WORM archives, and export PBC packs.
---
Call `cstack_audit_bus_export` (MCP) and verify zero raw PII and SoD (`requester != approver`).
""",
    "incident-autonomy": """---
name: incident-autonomy
description: Classify SEV1-4 incidents fail-closed with restricted-path diagnose_only protection.
---
Call `cstack_incident_classify` (MCP). Auto-deploy is permanently forbidden.
""",
}


def bootstrap_agent_workspace(target_dir: pathlib.Path | str) -> dict[str, Any]:
    """Install portable AGENTS.md, CLAUDE.md, .mcp.json, and .agents/skills/ for all coding agents."""
    root = pathlib.Path(target_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    agents_path = root / "AGENTS.md"
    agents_path.write_text(AGENTS_MD, encoding="utf-8")
    written.append("AGENTS.md")

    claude_path = root / "CLAUDE.md"
    claude_path.write_text(CLAUDE_MD, encoding="utf-8")
    written.append("CLAUDE.md")

    mcp_path = root / ".mcp.json"
    mcp_cfg = {
        "mcpServers": {
            "cstack": {
                "command": "uv",
                "args": ["run", "--locked", "cstack", "mcp"],
            }
        }
    }
    mcp_path.write_text(json.dumps(mcp_cfg, indent=2) + "\n", encoding="utf-8")
    written.append(".mcp.json")

    for skill_name, body in sorted(SKILL_TEMPLATES.items()):
        sdir = root / ".agents" / "skills" / skill_name
        sdir.mkdir(parents=True, exist_ok=True)
        spath = sdir / "SKILL.md"
        spath.write_text(body, encoding="utf-8")
        written.append(f".agents/skills/{skill_name}/SKILL.md")

    return {"ok": True, "root": str(root), "written": written, "skill_count": len(SKILL_TEMPLATES)}
