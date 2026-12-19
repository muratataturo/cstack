"""Zero-dependency stdio MCP server exposing cstack tools to agy/claude/codex/opencode/pi."""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any, Mapping, Optional, TextIO

from cstack import __version__
from cstack.backbone import PolicyHarness, SteeringLedger, UnifiedAuditBus
from cstack.coevolve import run_conformance
from cstack.factories import audit_corporate_ops, audit_resilience
from cstack.flywheel import evaluate_stage_edge_score, run_executive_goal_loop
from cstack.governance import classify_incident
from cstack.kernel import DecisionLedger

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "cstack_policy_check",
        "description": "Evaluate active MP-* block/warn rules against a structured context object.",
        "inputSchema": {"type": "object", "properties": {"context": {"type": "object"}}},
    },
    {
        "name": "cstack_decision_record",
        "description": "Append a System-1 human decision (options A/B/C) to the SHA-256 hash-chained ledger.",
        "inputSchema": {
            "type": "object",
            "required": ["decision_id", "prompt", "options", "chosen", "actor"],
            "properties": {
                "decision_id": {"type": "string"},
                "prompt": {"type": "string"},
                "options": {"type": "array", "items": {"type": "string"}},
                "chosen": {"type": "string"},
                "actor": {"type": "string"},
                "rationale": {"type": "string"},
            },
        },
    },
    {
        "name": "cstack_flywheel_eval",
        "description": "Compute L1 flywheel score using exact round(Stage_Avg * 0.40 + Edge_Avg * 0.60).",
        "inputSchema": {
            "type": "object",
            "required": ["stages", "edges"],
            "properties": {
                "stages": {"type": "object"},
                "edges": {"type": "object"},
                "gates": {"type": "array"},
            },
        },
    },
    {
        "name": "cstack_goal_audit",
        "description": "Run L0 Executive Goal Loop unifying goal, gaps, L1 eval, backbone, and factory integration status.",
        "inputSchema": {
            "type": "object",
            "required": ["goal", "gaps", "l1_eval", "backbone_status", "factories"],
            "properties": {
                "goal": {"type": "object"},
                "gaps": {"type": "array"},
                "l1_eval": {"type": "object"},
                "backbone_status": {"type": "object"},
                "factories": {"type": "object"},
            },
        },
    },
    {
        "name": "cstack_corporate_ops_audit",
        "description": "Audit F2 corporate deliverables completeness and fixed-cost hygiene.",
        "inputSchema": {
            "type": "object",
            "required": ["deliverables"],
            "properties": {
                "deliverables": {"type": "array"},
                "recurring_costs": {"type": "array"},
                "monthly_cost_cap": {"type": "string"},
            },
        },
    },
    {
        "name": "cstack_resilience_audit",
        "description": "Audit F3 4 blind spots (dilution, statutory calendar, GTM null-honesty, BCP risks).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "statutory_items": {"type": "array"},
                "gtm_pipeline_values": {"type": "array"},
                "risks": {"type": "array"},
                "dilution_input": {"type": "object"},
            },
        },
    },
    {
        "name": "cstack_steering_check",
        "description": "Verify hash-chained SteeringLedger topics, terminal state, stall rate, and reconsideration candidates.",
        "inputSchema": {
            "type": "object",
            "properties": {"dir": {"type": "string"}, "require_terminal": {"type": "boolean"}},
        },
    },
    {
        "name": "cstack_audit_bus_export",
        "description": "Export an external-audit PBC pack from UnifiedAuditBus.",
        "inputSchema": {
            "type": "object",
            "required": ["period"],
            "properties": {"dir": {"type": "string"}, "period": {"type": "string"}},
        },
    },
    {
        "name": "cstack_incident_classify",
        "description": "Classify SEV1-4 incident response fail-closed (auto-deploy permanently forbidden).",
        "inputSchema": {
            "type": "object",
            "required": ["severity"],
            "properties": {
                "severity": {"type": "string"},
                "touched_paths": {"type": "array", "items": {"type": "string"}},
                "service_down": {"type": "boolean"},
            },
        },
    },
    {
        "name": "cstack_conformance",
        "description": "Run the 20-check executable conformance suite against a built-in pack.",
        "inputSchema": {
            "type": "object",
            "properties": {"pack": {"type": "string"}},
        },
    },
]


def _call_tool(name: str, args: Mapping[str, Any], *, workspace: pathlib.Path) -> dict[str, Any]:
    if name == "cstack_policy_check":
        return PolicyHarness().evaluate(args.get("context", {}))
    if name == "cstack_decision_record":
        ledger = DecisionLedger(workspace / ".runtime" / "decisions.jsonl")
        return ledger.record_decision(
            decision_id=str(args["decision_id"]),
            prompt=str(args["prompt"]),
            options=[str(x) for x in args["options"]],
            chosen=str(args["chosen"]),
            actor=str(args["actor"]),
            rationale=str(args.get("rationale", "")),
        )
    if name == "cstack_flywheel_eval":
        return evaluate_stage_edge_score(
            stages=args["stages"],
            edges=args["edges"],
            gates=args.get("gates", ()),
        )
    if name == "cstack_goal_audit":
        return run_executive_goal_loop(
            goal=args["goal"],
            gaps=args["gaps"],
            l1_eval=args["l1_eval"],
            backbone_status=args["backbone_status"],
            factories=args["factories"],
        )
    if name == "cstack_corporate_ops_audit":
        return audit_corporate_ops(
            deliverables=args["deliverables"],
            recurring_costs=args.get("recurring_costs", ()),
            monthly_cost_cap=args.get("monthly_cost_cap"),
        )
    if name == "cstack_resilience_audit":
        return audit_resilience(
            statutory_items=args.get("statutory_items", ()),
            gtm_pipeline_values=args.get("gtm_pipeline_values"),
            risks=args.get("risks", ()),
            dilution_input=args.get("dilution_input"),
        )
    if name == "cstack_steering_check":
        st_dir = pathlib.Path(str(args.get("dir", workspace / "steering")))
        return SteeringLedger(st_dir).check_all(require_terminal=bool(args.get("require_terminal", False)))
    if name == "cstack_audit_bus_export":
        ab_dir = pathlib.Path(str(args.get("dir", workspace / ".runtime" / "audit_bus")))
        return UnifiedAuditBus(ab_dir).export_pbc_pack(period=str(args["period"]))
    if name == "cstack_incident_classify":
        return classify_incident(
            severity=str(args["severity"]),
            touched_paths=args.get("touched_paths", ()),
            service_down=bool(args.get("service_down", False)),
        )
    if name == "cstack_conformance":
        pack = str(args.get("pack", "multi-factory-ops"))
        return run_conformance(REPO_ROOT / "packs" / pack)
    raise ValueError(f"unknown tool: {name!r}")


def handle_mcp_request(
    msg: Mapping[str, Any],
    *,
    workspace: Optional[pathlib.Path] = None,
) -> Optional[dict[str, Any]]:
    """Handle one JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
    method = str(msg.get("method", ""))
    req_id = msg.get("id")
    params = msg.get("params") or {}
    ws = (workspace or pathlib.Path.cwd()).resolve()

    if method.startswith("notifications/"):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "cstack", "version": __version__},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        try:
            tool_name = str(params.get("name", ""))
            tool_args = params.get("arguments") or {}
            output = _call_tool(tool_name, tool_args, workspace=ws)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)})}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def run_mcp_stdio(
    *,
    workspace: Optional[pathlib.Path] = None,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> int:
    """Serve MCP JSON-RPC 2.0 over newline-delimited stdio."""
    for line in stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            stdout.write(json.dumps(err) + "\n")
            stdout.flush()
            continue
        resp = handle_mcp_request(msg, workspace=workspace)
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
