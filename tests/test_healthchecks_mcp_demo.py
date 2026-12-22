"""Tests for the Healthchecks.io 5-tool read-only MCP connector demo."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

import healthchecks_mcp_demo as hc


def test_healthchecks_demo_lists_5_tools_and_executes_read_only_summary(monkeypatch):
    monkeypatch.setenv("HEALTHCHECKS_API_KEY", "hc_readonly_test_key")

    list_resp = hc.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = list_resp["result"]["tools"]
    assert len(tools) == 5
    assert {t["name"] for t in tools} == {
        "list_checks",
        "get_check",
        "list_status_changes",
        "list_badges",
        "get_check_summary",
    }

    mock_http_resp = MagicMock()
    mock_http_resp.json.return_value = {
        "checks": [
            {"name": "DB Backup", "status": "up"},
            {"name": "Billing Cron", "status": "down"},
        ]
    }
    mock_client = MagicMock()
    mock_client.__enter__.return_value.get.return_value = mock_http_resp

    with patch("healthchecks_mcp_demo.httpx.Client", return_value=mock_client):
        call_resp = hc.handle_rpc_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_check_summary", "arguments": {}}}
        )
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        assert payload["total"] == 2
        assert payload["by_status"]["up"] == 1
        assert payload["by_status"]["down"] == 1
