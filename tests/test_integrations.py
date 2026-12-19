"""Tests for cstack.integrations (stdio MCP server & multi-agent bootstrap kit) (v0.13.0)."""

from __future__ import annotations

import io
import json
import pathlib
import tempfile
import unittest

from cstack.integrations import MCP_TOOLS, bootstrap_agent_workspace, handle_mcp_request, run_mcp_stdio


class TestIntegrations(unittest.TestCase):
    def test_mcp_initialize_list_and_call(self) -> None:
        init_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertIsNotNone(init_resp)
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "cstack")

        list_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert list_resp is not None
        self.assertEqual(len(list_resp["result"]["tools"]), len(MCP_TOOLS))
        self.assertGreaterEqual(len(MCP_TOOLS), 10)

        call_resp = handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "cstack_flywheel_eval",
                    "arguments": {"stages": {"s1": 80}, "edges": {"e1": 60}},
                },
            }
        )
        assert call_resp is not None
        self.assertFalse(call_resp["result"]["isError"])
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertEqual(payload["composite_score"], 68)  # 80*0.4 + 60*0.6 = 68

        # stdio loop check
        inp = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "cstack_incident_classify", "arguments": {"severity": "UNKNOWN"}}}) + "\n"
        )
        out = io.StringIO()
        self.assertEqual(run_mcp_stdio(stdin=inp, stdout=out), 0)
        parsed = json.loads(out.getvalue().strip())
        body = json.loads(parsed["result"]["content"][0]["text"])
        self.assertEqual(body["severity"], "SEV1")
        self.assertFalse(body["auto_deploy_allowed"])

    def test_bootstrap_agent_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp) / "target-repo"
            res = bootstrap_agent_workspace(ws)
            self.assertTrue(res["ok"])
            self.assertEqual(res["skill_count"], 6)
            self.assertTrue((ws / "AGENTS.md").is_file())
            self.assertTrue((ws / "CLAUDE.md").is_file())
            mcp_cfg = json.loads((ws / ".mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(mcp_cfg["mcpServers"]["cstack"]["args"], ["run", "--locked", "cstack", "mcp"])
            self.assertTrue((ws / ".agents" / "skills" / "flywheel-eval" / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
