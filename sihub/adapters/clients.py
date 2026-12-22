"""Dedicated MCP configuration adapters for Cursor, Claude Desktop, Windsurf, VS Code, Claude Code, and Zed."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from sihub.adapters.base import BaseClientAdapter


class CursorAdapter(BaseClientAdapter):
    client_key = "cursor"
    display_name = "Cursor"
    supported_transports = ("stdio", "sse", "streamable-http", "http")
    default_servers_key = "mcpServers"

    def candidate_paths(self) -> List[Path]:
        return [
            Path.cwd() / ".cursor" / "mcp.json",
            Path.home() / ".cursor" / "mcp.json",
        ]

    def config_path(self, scope: str = "auto") -> Path:
        ws = Path.cwd() / ".cursor" / "mcp.json"
        usr = Path.home() / ".cursor" / "mcp.json"
        if scope == "workspace":
            return ws
        if scope == "user":
            return usr
        if ws.exists() or ws.parent.exists():
            return ws
        return usr


class ClaudeDesktopAdapter(BaseClientAdapter):
    client_key = "claude"
    display_name = "Claude Desktop"
    supported_transports = ("stdio",)
    default_servers_key = "mcpServers"

    def config_path(self, scope: str = "auto") -> Path:
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA")
            base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
            return base / "Claude" / "claude_desktop_config.json"
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


class WindsurfAdapter(BaseClientAdapter):
    client_key = "windsurf"
    display_name = "Windsurf"
    supported_transports = ("stdio", "sse", "streamable-http", "http")
    default_servers_key = "mcpServers"

    def config_path(self, scope: str = "auto") -> Path:
        return Path.home() / ".codeium" / "windsurf" / "mcp_config.json"


class VSCodeAdapter(BaseClientAdapter):
    client_key = "vscode"
    display_name = "VS Code"
    supported_transports = ("stdio", "sse", "streamable-http", "http")
    default_servers_key = "servers"

    def config_path(self, scope: str = "auto") -> Path:
        return Path.cwd() / ".vscode" / "mcp.json"

    def servers_key(self, data: Optional[Dict[str, Any]] = None) -> str:
        if isinstance(data, dict) and "mcpServers" in data and "servers" not in data:
            return "mcpServers"
        return "servers"


class ClaudeCodeAdapter(BaseClientAdapter):
    client_key = "claude-code"
    display_name = "Claude Code"
    supported_transports = ("stdio", "sse", "streamable-http", "http")
    default_servers_key = "mcpServers"

    def candidate_paths(self) -> List[Path]:
        return [
            Path.cwd() / ".mcp.json",
            Path.home() / ".claude.json",
        ]

    def _app_installed_hint(self) -> bool:
        return (
            (Path.cwd() / ".mcp.json").exists()
            or (Path.home() / ".claude.json").exists()
            or (Path.cwd() / ".claude").exists()
            or (Path.home() / ".claude").exists()
        )

    def config_path(self, scope: str = "auto") -> Path:
        proj = Path.cwd() / ".mcp.json"
        usr = Path.home() / ".claude.json"
        if scope == "user":
            return usr
        if scope == "workspace":
            return proj
        if proj.exists():
            return proj
        if usr.exists() and not (Path.cwd() / ".claude").exists():
            return proj
        return proj


class ZedAdapter(BaseClientAdapter):
    client_key = "zed"
    display_name = "Zed"
    supported_transports = ("stdio",)
    default_servers_key = "context_servers"

    def config_path(self, scope: str = "auto") -> Path:
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA")
            base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
            return base / "Zed" / "settings.json"
        return Path.home() / ".config" / "zed" / "settings.json"

    def servers_key(self, data: Optional[Dict[str, Any]] = None) -> str:
        if isinstance(data, dict) and "mcpServers" in data and "context_servers" not in data:
            return "mcpServers"
        return "context_servers"


class AntigravityAdapter(BaseClientAdapter):
    client_key = "antigravity"
    display_name = "Antigravity"
    supported_transports = ("stdio", "sse", "streamable-http", "http")
    default_servers_key = "mcpServers"

    def config_path(self, scope: str = "auto") -> Path:
        return Path.home() / ".gemini" / "antigravity" / "mcp_config.json"
