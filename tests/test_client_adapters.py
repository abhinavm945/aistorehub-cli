"""Comprehensive Phase 4 P0 tests for the 6 client adapters, universal install, sync, repair, and secret redaction."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from sihub.adapters import (
    ClientStatus,
    detect_all_clients,
    get_adapter,
    redact_secrets,
)
from sihub.main import cli
from sihub.mcp import (
    collect_clients_status,
    install_across_clients,
    reconcile_desired_vs_observed,
)


def _setup_fake_env(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    work = tmp_path / "work"
    appdata = tmp_path / "appdata"
    home.mkdir()
    work.mkdir()
    appdata.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.setattr(Path, "cwd", staticmethod(lambda: work))
    monkeypatch.setenv("APPDATA", str(appdata))
    return home, work, appdata


def test_six_adapters_detect_write_verify_backup_and_remove_preserving_settings(tmp_path, monkeypatch):
    home, work, appdata = _setup_fake_env(tmp_path, monkeypatch)

    # Seed pre-existing configs with unrelated settings and another server
    (work / ".cursor").mkdir()
    (work / ".cursor" / "mcp.json").write_text(json.dumps({"mcpServers": {"existing": {"command": "echo"}}}), encoding="utf-8")

    claude_cfg = get_adapter("claude").config_path()
    claude_cfg.parent.mkdir(parents=True, exist_ok=True)
    claude_cfg.write_text(json.dumps({"globalShortcut": "Ctrl+Space", "mcpServers": {"other": {"command": "node"}}}), encoding="utf-8")

    ws_cfg = get_adapter("windsurf").config_path()
    ws_cfg.parent.mkdir(parents=True, exist_ok=True)
    ws_cfg.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")

    vsc_cfg = get_adapter("vscode").config_path()
    vsc_cfg.parent.mkdir(parents=True, exist_ok=True)
    # JSONC trailing comma + inputs array
    vsc_cfg.write_text('{\n  "inputs": [{"id": "apiKey"}],\n  "servers": {},\n}\n', encoding="utf-8")

    cc_cfg = get_adapter("claude-code").config_path()
    cc_cfg.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")

    ag_cfg = get_adapter("antigravity").config_path()
    ag_cfg.parent.mkdir(parents=True, exist_ok=True)
    ag_cfg.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")

    zed_cfg = get_adapter("zed").config_path()
    zed_cfg.parent.mkdir(parents=True, exist_ok=True)
    zed_cfg.write_text(json.dumps({"theme": "One Dark", "vim_mode": True, "context_servers": {"keep": {"command": "ls"}}}), encoding="utf-8")

    detections = detect_all_clients()
    assert len(detections) == 7
    assert all(d.installed for d in detections)

    stdio_cfg = {"command": "npx", "args": ["-y", "markdownify-mcp@2.1.0"], "env": {"API_KEY": "<SET_API_KEY>"}}
    for key in ("cursor", "claude", "windsurf", "vscode", "claude-code", "zed", "antigravity"):
        adapter = get_adapter(key)
        res = adapter.write_config("zcaceres/markdownify-mcp", stdio_cfg)
        assert res.success is True, f"{key} failed: {res.error}"
        assert res.verified is True
        assert res.backup_path is not None and res.backup_path.exists()

    # Verify unrelated settings survived in Claude, VS Code, and Zed
    claude_after = json.loads(claude_cfg.read_text(encoding="utf-8"))
    assert claude_after["globalShortcut"] == "Ctrl+Space"
    assert "other" in claude_after["mcpServers"]
    assert "zcaceres/markdownify-mcp" in claude_after["mcpServers"]

    vsc_after = json.loads(vsc_cfg.read_text(encoding="utf-8"))
    assert vsc_after["inputs"] == [{"id": "apiKey"}]
    assert "zcaceres/markdownify-mcp" in vsc_after["servers"]

    zed_after = json.loads(zed_cfg.read_text(encoding="utf-8"))
    assert zed_after["theme"] == "One Dark"
    assert zed_after["vim_mode"] is True
    assert "keep" in zed_after["context_servers"]
    assert "zcaceres/markdownify-mcp" in zed_after["context_servers"]

    # Remove server from Zed and confirm unrelated keys + 'keep' server remain
    rm_res = get_adapter("zed").remove_server("zcaceres/markdownify-mcp")
    assert rm_res.success is True
    zed_removed = json.loads(zed_cfg.read_text(encoding="utf-8"))
    assert zed_removed["theme"] == "One Dark"
    assert "keep" in zed_removed["context_servers"]
    assert "zcaceres/markdownify-mcp" not in zed_removed["context_servers"]


def test_all_clients_partial_failure_on_unsupported_transport_preserves_healthy_clients(tmp_path, monkeypatch):
    _home, work, _appdata = _setup_fake_env(tmp_path, monkeypatch)

    # Detect 4 clients: cursor + vscode (support SSE) and claude + zed (stdio-only)
    (work / ".cursor").mkdir()
    (work / ".vscode").mkdir()
    get_adapter("claude").config_path().parent.mkdir(parents=True, exist_ok=True)
    get_adapter("zed").config_path().parent.mkdir(parents=True, exist_ok=True)
    get_adapter("zed").config_path().write_text(json.dumps({"theme": "Tokyo Night"}), encoding="utf-8")

    remote_cfg = {"url": "https://mcp.example.com/sse", "transport": "sse"}
    report = install_across_clients("example/remote-mcp", remote_cfg, all_clients=True)

    assert report.overall_status == "partial_failure"
    assert report.succeeded_count == 2
    assert report.failed_count == 2

    by_key = {o.client_key: o for o in report.outcomes}
    assert by_key["cursor"].status == "succeeded"
    assert by_key["vscode"].status == "succeeded"
    assert by_key["claude"].status == "failed"
    assert "Unsupported transport" in by_key["claude"].message
    assert by_key["zed"].status == "failed"
    assert "Unsupported transport" in by_key["zed"].message

    # Zed's file was not modified and Claude's file was not created
    assert json.loads(get_adapter("zed").config_path().read_text(encoding="utf-8")) == {"theme": "Tokyo Night"}
    assert not get_adapter("claude").config_path().exists()


def test_reconcile_desired_vs_observed_is_idempotent_and_preserves_secrets(tmp_path, monkeypatch):
    _home, work, _appdata = _setup_fake_env(tmp_path, monkeypatch)
    (work / ".cursor").mkdir()
    (work / ".cursor" / "mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "zcaceres/markdownify-mcp": {
                        "command": "npx",
                        "args": ["-y", "markdownify-mcp@2.0.0"],
                        "env": {"MD_API_KEY": "sk-real-local-secret-1234567890abcdef"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    lockfile = {
        "servers": [
            {
                "name": "zcaceres/markdownify-mcp",
                "status": "approved",
                "command": "npx",
                "args": ["-y", "markdownify-mcp@2.1.0"],
                "env_keys": ["MD_API_KEY"],
            }
        ]
    }

    plan1 = reconcile_desired_vs_observed(lockfile, target_clients=["cursor"])
    assert len(plan1) == 1
    assert plan1[0]["action"] == "update"

    # Apply update via adapter
    wr = get_adapter("cursor").write_config(plan1[0]["server"], plan1[0]["config"], preserve_existing_env=True)
    assert wr.success is True

    # Confirm real local secret was preserved
    cursor_data = get_adapter("cursor").read_config()
    assert cursor_data["mcpServers"]["zcaceres/markdownify-mcp"]["env"]["MD_API_KEY"] == "sk-real-local-secret-1234567890abcdef"

    # Second reconciliation is idempotent ('in_sync')
    plan2 = reconcile_desired_vs_observed(lockfile, target_clients=["cursor"])
    assert plan2[0]["action"] == "in_sync"

    # collect_clients_status never exposes the secret value
    status_rows = collect_clients_status()
    serialized = json.dumps(status_rows)
    assert "sk-real-local-secret" not in serialized
    cursor_row = next(r for r in status_rows if r["client_key"] == "cursor")
    assert cursor_row["status"] == ClientStatus.CONFIGURED
    assert cursor_row["servers"][0]["status"] == ClientStatus.CONFIGURED
    assert cursor_row["servers"][0]["env_keys"] == ["MD_API_KEY"]


def test_secret_redaction_strips_tokens_and_auth_headers():
    raw = "Failed with ghp_1234567890abcdef123456 and API_KEY=mysecret99 and Authorization: Bearer tok_abc123"
    clean = redact_secrets(raw)
    assert "ghp_1234567890abcdef123456" not in clean
    assert "mysecret99" not in clean
    assert "tok_abc123" not in clean
    assert "[REDACTED]" in clean


def test_cli_clients_and_mcp_install_all_clients_never_execute_servers(tmp_path, monkeypatch):
    _home, work, _appdata = _setup_fake_env(tmp_path, monkeypatch)
    (work / ".cursor").mkdir()
    (work / ".vscode").mkdir()
    get_adapter("zed").config_path().parent.mkdir(parents=True, exist_ok=True)

    sys_payload = {
        "id": "sys-md-1",
        "slug": "markdownify-mcp",
        "owner_username": "community",
        "manifest_data": {"upstream_repo": "zcaceres/markdownify-mcp"},
        "current_version": {
            "version": "2.1.0",
            "component_config": {
                "mcp": {
                    "command": "npx",
                    "args": ["-y", "markdownify-mcp@2.1.0"],
                    "env_keys": ["MD_ALLOWED_PATHS"],
                }
            },
        },
    }

    mock_api = MagicMock()
    mock_api.get_system.return_value = sys_payload
    mock_api.get_mcp_server_manifest.return_value = None
    mock_api.get_diagnostic_findings.return_value = {
        "findings": [{"reported_by_client": "cursor", "observed_version": "2.1.0", "event_type": "connection_failure", "diagnosis_summary": "Prior missing MD_ALLOWED_PATHS noticed"}]
    }

    runner = CliRunner()
    with patch("sihub.main.APIClient", return_value=mock_api), patch(
        "subprocess.Popen", side_effect=AssertionError("Must never execute MCP server")
    ):
        res_clients = runner.invoke(cli, ["clients", "--json"])
        assert res_clients.exit_code == 0, res_clients.output
        parsed = json.loads(res_clients.output)
        assert len(parsed) == 7

        # Simulate registered device credentials to verify zero-secret operation reporting
        monkeypatch.setenv("AISTOREHUB_DEVICE_ID", "dev-uuid-123")
        monkeypatch.setenv("AISTOREHUB_DEVICE_TOKEN", "ash_dev_tok_xyz")

        res_install = runner.invoke(cli, ["mcp", "install", "zcaceres/markdownify-mcp", "--all-clients"])
        assert res_install.exit_code == 0, res_install.output
        assert "AIStoreHub Universal Installer" in res_install.output
        assert "Successful: 3" in res_install.output
        assert "Failed:     0" in res_install.output
        assert "No MCP servers were executed." in res_install.output

        # Verify device registry was updated without secrets
        assert mock_api.upload_device_status.called
        assert mock_api.record_client_operation.called
        op_call_payload = mock_api.record_client_operation.call_args[0][2]
        assert op_call_payload["operation_type"] == "install"
        assert op_call_payload["overall_status"] == "succeeded"

        res_status = runner.invoke(cli, ["clients", "status"])
        assert res_status.exit_code == 0, res_status.output
        assert "zcaceres/markdownify-mcp" in res_status.output
        assert "MD_ALLOWED_PATHS" in res_status.output


def test_interactive_target_selection_installs_only_chosen_clients(tmp_path, monkeypatch):
    _home, work, _appdata = _setup_fake_env(tmp_path, monkeypatch)
    (work / ".cursor").mkdir()
    (work / ".vscode").mkdir()

    sys_payload = {
        "id": "sys-md-2",
        "slug": "markdownify-mcp",
        "owner_username": "community",
        "manifest_data": {"upstream_repo": "zcaceres/markdownify-mcp"},
        "current_version": {
            "version": "2.1.0",
            "component_config": {"mcp": {"command": "npx", "args": ["-y", "markdownify-mcp@2.1.0"]}},
        },
    }
    mock_api = MagicMock()
    mock_api.get_system.return_value = sys_payload
    mock_api.get_mcp_server_manifest.return_value = None
    mock_api.get_diagnostic_findings.return_value = {
        "findings": [{"reported_by_client": "cursor", "observed_version": "2.1.0", "event_type": "connection_failure", "diagnosis_summary": "Prior missing MD_ALLOWED_PATHS noticed"}]
    }

    runner = CliRunner()
    with patch("sihub.main.APIClient", return_value=mock_api):
        # Select only client [1] (Cursor), skipping [2] (VS Code)
        res = runner.invoke(cli, ["mcp", "install", "zcaceres/markdownify-mcp", "--interactive"], input="1\n")
        assert res.exit_code == 0, res.output
        assert "Successful: 1" in res.output
        assert get_adapter("cursor").config_path().exists()
        assert not get_adapter("vscode").config_path().exists()


def test_controlled_install_corrupt_status_and_repair_preserves_healthy_client_and_secrets(tmp_path, monkeypatch):
    _home, work, _appdata = _setup_fake_env(tmp_path, monkeypatch)
    (work / ".cursor").mkdir()
    (work / ".vscode").mkdir()

    cursor_cfg = get_adapter("cursor").config_path()
    cursor_cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "zcaceres/markdownify-mcp": {
                        "command": "npx",
                        "args": ["-y", "markdownify-mcp@2.0.0"],
                        "env": {"MD_API_KEY": "sk-live-secret-keep-me"},
                    }
                }
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    vscode_cfg = get_adapter("vscode").config_path()
    vscode_cfg.write_text(json.dumps({"inputs": [{"id": "k"}], "servers": {}}, indent=2), encoding="utf-8")

    # 1. Install/update into both compatible clients
    rep = install_across_clients(
        "zcaceres/markdownify-mcp",
        {"command": "npx", "args": ["-y", "markdownify-mcp@2.1.0"], "env": {"MD_API_KEY": "<SET_MD_API_KEY>"}},
        all_clients=True,
    )
    assert rep.overall_status == "succeeded"
    assert rep.succeeded_count == 2
    cursor_snapshot = cursor_cfg.read_text(encoding="utf-8")

    # 2. Corrupt VS Code JSON -> status reports 'error' for vscode, 'configured' for cursor
    vscode_cfg.write_text('{"servers": {broken', encoding="utf-8")
    runner = CliRunner()
    res_err_stat = runner.invoke(cli, ["clients", "status", "--json"])
    assert res_err_stat.exit_code == 0
    assert "sk-live-secret-keep-me" not in res_err_stat.output
    stat_map = {r["client_key"]: r for r in json.loads(res_err_stat.output)}
    assert stat_map["cursor"]["status"] == "configured"
    assert stat_map["vscode"]["status"] == "error"

    # 3. Trailing-comma JSONC in VS Code -> repair --dry-run and repair --yes fix it with backup, leaving Cursor untouched
    vscode_cfg.write_text(
        '{\n  "inputs": [{"id": "k"}],\n  "servers": {\n    "zcaceres/markdownify-mcp": {"command": "npx", "args": ["-y", "markdownify-mcp@2.1.0"],},\n  },\n}\n',
        encoding="utf-8",
    )
    res_dry = runner.invoke(cli, ["clients", "repair", "--dry-run"])
    assert res_dry.exit_code == 0, res_dry.output
    res_rep = runner.invoke(cli, ["clients", "repair", "--yes"])
    assert res_rep.exit_code == 0, res_rep.output

    repaired_vsc = json.loads(vscode_cfg.read_text(encoding="utf-8"))
    assert "zcaceres/markdownify-mcp" in repaired_vsc["servers"]
    assert len(list((work / ".vscode").glob("mcp.json.bak.*"))) >= 1
    assert cursor_cfg.read_text(encoding="utf-8") == cursor_snapshot
    assert json.loads(cursor_cfg.read_text(encoding="utf-8"))["mcpServers"]["zcaceres/markdownify-mcp"]["env"]["MD_API_KEY"] == "sk-live-secret-keep-me"


def test_install_fails_open_when_diagnostics_api_unavailable_and_filters_stale_findings(tmp_path, monkeypatch):
    _home, work, _appdata = _setup_fake_env(tmp_path, monkeypatch)
    (work / ".cursor").mkdir()
    monkeypatch.setenv("AISTOREHUB_DEVICE_ID", "dev-uuid-123")
    monkeypatch.setenv("AISTOREHUB_DEVICE_TOKEN", "ash_dev_tok_xyz")

    sys_payload = {
        "id": "sys-md-3",
        "slug": "markdownify-mcp",
        "owner_username": "community",
        "manifest_data": {"upstream_repo": "zcaceres/markdownify-mcp"},
        "current_version": {
            "version": "2.1.0",
            "component_config": {"mcp": {"command": "npx", "args": ["-y", "markdownify-mcp@2.1.0"]}},
        },
    }
    mock_api = MagicMock()
    mock_api.get_system.return_value = sys_payload
    mock_api.get_mcp_server_manifest.return_value = None
    mock_api.get_diagnostic_findings.side_effect = RuntimeError("Diagnostics service timeout")

    runner = CliRunner()
    with patch("sihub.main.APIClient", return_value=mock_api):
        res = runner.invoke(cli, ["mcp", "install", "zcaceres/markdownify-mcp", "--all-clients"])
        assert res.exit_code == 0, res.output
        assert "Could not retrieve prior cross-client findings; continuing installation." in res.output
        assert "Successful: 1" in res.output

    # Stale version (1.0.0) & repair_applied findings are filtered out on 2.1.0 install
    mock_api.get_diagnostic_findings.side_effect = None
    mock_api.get_diagnostic_findings.return_value = {
        "findings": [
            {"reported_by_client": "cursor", "observed_version": "1.0.0", "event_type": "connection_failure", "diagnosis_summary": "OLD_1_0_0_WARN"},
            {"reported_by_client": "cursor", "observed_version": "2.1.0", "event_type": "repair_applied", "diagnosis_summary": "REPAIR_INFO"},
            {"reported_by_client": "cursor", "observed_version": "2.1.0", "event_type": "connection_failure", "diagnosis_summary": "CURRENT_2_1_0_WARN"},
        ]
    }
    with patch("sihub.main.APIClient", return_value=mock_api):
        res2 = runner.invoke(cli, ["mcp", "install", "zcaceres/markdownify-mcp", "--all-clients"])
        assert res2.exit_code == 0
        assert "CURRENT_2_1_0_WARN" in res2.output
        assert "OLD_1_0_0_WARN" not in res2.output
        assert "REPAIR_INFO" not in res2.output


def test_repair_emits_diagnostic_only_when_fixed_and_without_secrets(tmp_path, monkeypatch):
    _home, work, _appdata = _setup_fake_env(tmp_path, monkeypatch)
    (work / ".cursor").mkdir()
    (work / ".vscode").mkdir()
    get_adapter("cursor").config_path().write_text(
        json.dumps({"mcpServers": {"s": {"command": "npx", "args": ["-y", "p@1"], "env": {"K": "sk-secret-value-123"}}}}),
        encoding="utf-8",
    )
    get_adapter("vscode").config_path().write_text('{"servers": {"s": {"command": "npx",},},}', encoding="utf-8")
    monkeypatch.setenv("AISTOREHUB_DEVICE_ID", "dev-uuid-123")
    monkeypatch.setenv("AISTOREHUB_DEVICE_TOKEN", "ash_dev_tok_xyz")

    mock_api = MagicMock()
    runner = CliRunner()
    with patch("sihub.main.APIClient", return_value=mock_api):
        res = runner.invoke(cli, ["clients", "repair", "--yes"])
        assert res.exit_code == 0, res.output
        assert mock_api.report_diagnostic.call_count == 1
        sent_payload = mock_api.report_diagnostic.call_args[0][2]
        assert sent_payload["event_type"] == "repair_applied"
        assert "sk-secret-value-123" not in json.dumps(sent_payload)
