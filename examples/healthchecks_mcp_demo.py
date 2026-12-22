"""Sample $299 Custom MCP Connector Demo: Read-Only Healthchecks.io MCP Server (stdio JSON-RPC).

Exposes 5 read-only tools compatible with Healthchecks.io's restricted read-only API key:
  1. list_checks
  2. get_check
  3. list_status_changes
  4. list_badges
  5. get_check_summary
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional

import httpx

BASE_URL = "https://healthchecks.io/api/v3"

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "list_checks",
        "description": "List all Healthchecks.io checks visible to the read-only API key.",
        "inputSchema": {
            "type": "object",
            "properties": {"tag": {"type": "string", "description": "Optional tag filter"}},
        },
    },
    {
        "name": "get_check",
        "description": "Retrieve metadata and current status for one check UUID.",
        "inputSchema": {
            "type": "object",
            "properties": {"uuid": {"type": "string"}},
            "required": ["uuid"],
        },
    },
    {
        "name": "list_status_changes",
        "description": "List status change flip events (up/down) for one check UUID.",
        "inputSchema": {
            "type": "object",
            "properties": {"uuid": {"type": "string"}},
            "required": ["uuid"],
        },
    },
    {
        "name": "list_badges",
        "description": "List status badge URLs configured for the project.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_check_summary",
        "description": "Return a concise count of up, down, grace, and paused checks.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _hc_get(path: str, api_key: str, params: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    if not api_key:
        raise ValueError("Missing HEALTHCHECKS_API_KEY environment variable.")
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(f"{BASE_URL}{path}", headers={"X-Api-Key": api_key}, params=params or {})
        resp.raise_for_status()
        return resp.json()


def call_tool(name: str, arguments: Dict[str, Any], api_key: Optional[str] = None) -> Dict[str, Any]:
    key = api_key if api_key is not None else os.environ.get("HEALTHCHECKS_API_KEY", "").strip()
    if name == "list_checks":
        params = {"tag": arguments["tag"]} if arguments.get("tag") else None
        return _hc_get("/checks/", key, params=params)
    if name == "get_check":
        return _hc_get(f"/checks/{arguments['uuid']}", key)
    if name == "list_status_changes":
        return _hc_get(f"/checks/{arguments['uuid']}/flips/", key)
    if name == "list_badges":
        return _hc_get("/badges/", key)
    if name == "get_check_summary":
        checks = _hc_get("/checks/", key).get("checks", [])
        counts: Dict[str, int] = {"up": 0, "down": 0, "grace": 0, "paused": 0, "new": 0}
        for c in checks:
            st = str(c.get("status", "new")).lower()
            counts[st] = counts.get(st, 0) + 1
        return {"total": len(checks), "by_status": counts}
    raise ValueError(f"Unknown tool: {name}")


def handle_rpc_request(req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    req_id = req.get("id")
    method = req.get("method")
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "healthchecks-readonly-mcp-demo", "version": "0.1.0"},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = req.get("params") or {}
        try:
            out = call_tool(params.get("name", ""), params.get("arguments") or {})
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, indent=2)}]},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
            }
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        resp = handle_rpc_request(json.loads(line))
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
