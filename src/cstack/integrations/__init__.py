"""cstack multi-agent integrations: zero-dep stdio MCP server and AGENTS/Skills bootstrap kit."""

from cstack.integrations.agent_kit import SKILL_TEMPLATES, bootstrap_agent_workspace
from cstack.integrations.mcp_server import MCP_TOOLS, handle_mcp_request, run_mcp_stdio

__all__ = [
    "MCP_TOOLS",
    "SKILL_TEMPLATES",
    "bootstrap_agent_workspace",
    "handle_mcp_request",
    "run_mcp_stdio",
]
