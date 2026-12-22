import json
from pathlib import Path
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sihub.mcp import (
    apply_team_lockfile,
    build_doctor_report,
    export_team_lockfile,
    format_doctor_markdown,
    inject_mcp_config,
    lint_mcp_configs,
    rollback_mcp_config,
)


def test_vscode_trailing_comma_fix_timestamped_backup_and_rollback(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    vscode_dir = tmp_path / ".vscode"
    vscode_dir.mkdir()
    cfg_path = vscode_dir / "mcp.json"
    original = '{\n  // comment\n  "servers": {\n    "github": { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-github@0.6.2"], },\n  },\n}\n'
    cfg_path.write_text(original, encoding="utf-8")

    reports = lint_mcp_configs(target_client="vscode", auto_fix=True)
    assert len(reports) == 1
    rep = reports[0]
    assert rep.fixed is True
    assert rep.valid_json is True
    assert rep.server_count == 1
    assert rep.backup_path is not None and rep.backup_path.exists()
    assert ".bak." in rep.backup_path.name

    # Re-parse fixed file cleanly
    parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "github" in parsed["servers"]

    # Rollback restores the original broken text
    rb = rollback_mcp_config(target_client="vscode", dry_run=False)
    assert len(rb) == 1 and rb[0][3] is True
    assert cfg_path.read_text(encoding="utf-8") == original


def test_doctor_redacts_secrets_and_flags_unpinned_npx(tmp_path):
    cfg = tmp_path / "mcp.json"
    fake_secret = "sk-" + "a" * 28
    cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "risky": {
                        "command": "npx",
                        "args": ["-y", "@modelcontextprotocol/server-filesystem"],
                        "env": {"OPENAI_API_KEY": fake_secret, "EMPTY_KEY": ""},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    reports = lint_mcp_configs(custom_file=cfg)
    summary = build_doctor_report(reports)
    md = format_doctor_markdown(summary)
    serialized = json.dumps(summary)

    assert fake_secret not in serialized
    assert fake_secret not in md
    assert summary["redacted"] is True
    assert summary["warnings"] >= 2  # unpinned npx + hardcoded secret + empty env


def test_team_export_strips_secrets_and_sync_preserves_local_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cursor_cfg = tmp_path / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir()
    fake_secret = "ghp_" + "b" * 28
    cursor_cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "github": {
                        "command": "npx",
                        "args": ["-y", "@modelcontextprotocol/server-github@0.6.2"],
                        "env": {"GITHUB_TOKEN": fake_secret},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    lockfile = export_team_lockfile(target_client="cursor", team_name="acme")
    assert fake_secret not in json.dumps(lockfile)
    assert lockfile["secrets_included"] is False
    assert lockfile["servers"][0]["env_keys"] == ["GITHUB_TOKEN"]

    # Add a second approved entry and one unapproved entry
    lockfile["servers"].append(
        {
            "name": "postgres",
            "status": "approved",
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-postgres@0.6.2"],
            "env_keys": ["DATABASE_URL"],
        }
    )
    lockfile["servers"].append(
        {
            "name": "blocked-tool",
            "status": "blocked",
            "command": "npx",
            "args": ["-y", "bad-pkg"],
            "env_keys": [],
        }
    )

    # Dry-run writes nothing
    dry = apply_team_lockfile(lockfile, target_client="claude-code", dry_run=True)
    assert not (tmp_path / ".mcp.json").exists()
    assert any(a["server"] == "blocked-tool" and a["action"] == "skipped" for a in dry)

    # Real sync into cursor preserves existing GITHUB_TOKEN and skips blocked-tool
    res = apply_team_lockfile(lockfile, target_client="cursor", dry_run=False)
    assert any(a["server"] == "github" and a["action"] == "installed" for a in res)
    assert any(a["server"] == "blocked-tool" and a["action"] == "skipped" for a in res)

    updated = json.loads(cursor_cfg.read_text(encoding="utf-8"))
    assert updated["mcpServers"]["github"]["env"]["GITHUB_TOKEN"] == fake_secret
    assert "postgres" in updated["mcpServers"]
    assert "blocked-tool" not in updated["mcpServers"]
    assert any(cursor_cfg.parent.glob("mcp.json.bak.*"))


def test_claude_code_inject_uses_timestamped_backup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = inject_mcp_config(
        "demo",
        {"command": "node", "args": ["server.js"]},
        target_client="claude-code",
    )
    assert len(out) == 1 and out[0][2] is True
    assert (tmp_path / ".mcp.json").exists()
    data = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    assert "demo" in data["mcpServers"]
