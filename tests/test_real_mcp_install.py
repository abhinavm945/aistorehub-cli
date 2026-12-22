"""Regression tests for Phase 2 Real CLI Installation and `aihub info`."""

import json
from pathlib import Path
from unittest.mock import patch
import pytest
from click.testing import CliRunner

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sihub.main import cli
from sihub.mcp import inject_mcp_config, resolve_mcp_server_config


def test_resolve_stdio_from_component_config_and_env_keys():
    sys_data = {
        "slug": "markdownify-mcp",
        "owner_username": "community",
        "github_repo_url": "https://github.com/zcaceres/markdownify-mcp",
        "manifest_data": {"upstream_repo": "zcaceres/markdownify-mcp"},
        "current_version": {
            "version": "2.0.0",
            "component_config": {
                "mcp": {
                    "command": "npx",
                    "args": ["-y", "markdownify-mcp@2.0.0"],
                    "env_keys": ["MD_ALLOWED_PATHS", "API_TOKEN"],
                }
            },
        },
        "distribution_offers": [{"channel": "mcp", "endpoint_url": None}],
    }
    cfg = resolve_mcp_server_config(sys_data)
    assert cfg == {
        "command": "npx",
        "args": ["-y", "markdownify-mcp@2.0.0"],
        "env": {
            "MD_ALLOWED_PATHS": "<SET_MD_ALLOWED_PATHS>",
            "API_TOKEN": "<SET_API_TOKEN>",
        },
    }


def test_resolve_stdio_from_server_json_when_system_has_no_component_config():
    sys_data = {
        "slug": "doop",
        "owner_username": "community",
        "manifest_data": {"upstream_repo": "kgoedecke/Doop"},
        "distribution_offers": [],
    }
    server_json = {
        "packages": [
            {
                "transport": {
                    "type": "stdio",
                    "command": "uvx",
                    "args": ["doop-mcp==0.4.1"],
                },
                "environmentVariables": [{"name": "DOOP_API_KEY"}],
            }
        ]
    }
    cfg = resolve_mcp_server_config(sys_data, server_manifest=server_json)
    assert cfg == {
        "command": "uvx",
        "args": ["doop-mcp==0.4.1"],
        "env": {"DOOP_API_KEY": "<SET_DOOP_API_KEY>"},
    }


def test_resolve_real_remote_sse_endpoint_and_reject_synthetic_placeholder():
    real_sys = {
        "slug": "remote-mcp",
        "manifest_data": {"upstream_repo": "acme/remote-mcp"},
        "distribution_offers": [
            {"channel": "mcp", "endpoint_url": "https://mcp.acme.dev/v1/sse"}
        ],
    }
    assert resolve_mcp_server_config(real_sys) == {
        "url": "https://mcp.acme.dev/v1/sse",
        "transport": "sse",
    }

    synthetic_sys = {
        "slug": "markdownify-mcp",
        "manifest_data": {"upstream_repo": "zcaceres/markdownify-mcp"},
        "distribution_offers": [
            {"channel": "mcp", "endpoint_url": "https://mcp.aistorehub.in/community/markdownify-mcp/sse"}
        ],
    }
    with pytest.raises(ValueError, match="No installable MCP transport specification"):
        resolve_mcp_server_config(synthetic_sys)


def test_malformed_stdio_args_raises_value_error():
    bad_sys = {
        "slug": "broken-mcp",
        "manifest_data": {"upstream_repo": "acme/broken-mcp", "stdio": {"command": "npx", "args": "not-a-list"}},
    }
    with pytest.raises(ValueError, match="args"):
        resolve_mcp_server_config(bad_sys)


def test_stdio_install_preserves_existing_env_and_creates_backup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cursor_cfg = tmp_path / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir(parents=True)
    cursor_cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "zcaceres/markdownify-mcp": {
                        "command": "npx",
                        "args": ["-y", "markdownify-mcp@1.0.0"],
                        "env": {"MD_ALLOWED_PATHS": "/Users/dev/docs"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    results = inject_mcp_config(
        "zcaceres/markdownify-mcp",
        {
            "command": "npx",
            "args": ["-y", "markdownify-mcp@2.0.0"],
            "env": {"MD_ALLOWED_PATHS": "<SET_MD_ALLOWED_PATHS>", "NEW_KEY": "<SET_NEW_KEY>"},
        },
        target_client="cursor",
    )
    assert len(results) == 1 and results[0][2] is True
    updated = json.loads(cursor_cfg.read_text(encoding="utf-8"))
    srv = updated["mcpServers"]["zcaceres/markdownify-mcp"]
    assert srv["args"] == ["-y", "markdownify-mcp@2.0.0"]
    assert srv["env"]["MD_ALLOWED_PATHS"] == "/Users/dev/docs"
    assert srv["env"]["NEW_KEY"] == "<SET_NEW_KEY>"
    backups = list((tmp_path / ".cursor").glob("mcp.json.bak.*"))
    assert len(backups) == 1


def test_cli_mcp_install_and_info_end_to_end_never_executes_server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".cursor").mkdir()

    fake_sys = {
        "id": "sys-md-1",
        "slug": "markdownify-mcp",
        "name": "Markdownify MCP",
        "type": "mcp_server",
        "owner_username": "community",
        "repository_slug": "catalog",
        "license": "mit",
        "description": "Convert files and web pages to Markdown.",
        "github_repo_url": "https://github.com/zcaceres/markdownify-mcp",
        "manifest_data": {"upstream_repo": "zcaceres/markdownify-mcp", "is_claimed": False},
        "current_version": {
            "version": "2.0.0",
            "component_config": {
                "mcp": {"command": "npx", "args": ["-y", "markdownify-mcp@2.0.0"], "env_keys": ["MD_ALLOWED_PATHS"]}
            },
        },
        "distribution_offers": [],
    }
    fake_sec = {
        "audit_summary": {
            "files_screened": 63,
            "total_repo_files": 182,
            "scan_date": "2026-12-20",
            "commit_sha": "3e4f4d05",
            "risk_label": "Approve with limits: MD_ALLOWED_PATHS unset in stdio",
        }
    }

    runner = CliRunner()
    with patch("sihub.client.APIClient.get_system", return_value=fake_sys), \
         patch("sihub.client.APIClient.get_mcp_server_manifest", return_value=None), \
         patch("sihub.client.APIClient.get_security_report", return_value=fake_sec), \
         patch("sihub.client.APIClient.log_event"), \
         patch("subprocess.Popen") as popen_mock, \
         patch("subprocess.run") as run_mock:
        res_install = runner.invoke(cli, ["mcp", "install", "zcaceres/markdownify-mcp", "--client", "cursor"])
        assert res_install.exit_code == 0, res_install.output
        assert popen_mock.call_count == 0
        assert run_mock.call_count == 0

        res_info = runner.invoke(cli, ["info", "zcaceres/markdownify-mcp"])
        assert res_info.exit_code == 0, res_info.output
        assert "zcaceres/markdownify-mcp" in res_info.output
        assert "2.0.0" in res_info.output
        assert "stdio (npx -y markdownify-mcp@2.0.0)" in res_info.output
        assert "63/182 files" in res_info.output
        assert "aistorehub pull" not in res_info.output.lower()

    written = json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert written["mcpServers"]["zcaceres/markdownify-mcp"]["command"] == "npx"
    assert written["mcpServers"]["zcaceres/markdownify-mcp"]["env"] == {"MD_ALLOWED_PATHS": "<SET_MD_ALLOWED_PATHS>"}


def test_cli_mcp_install_missing_transport_exits_nonzero_without_writing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".cursor").mkdir()
    missing_sys = {
        "id": "sys-no-cfg",
        "slug": "no-cfg-mcp",
        "owner_username": "community",
        "repository_slug": "catalog",
        "github_repo_url": "https://github.com/acme/no-cfg-mcp",
        "manifest_data": {"upstream_repo": "acme/no-cfg-mcp"},
        "distribution_offers": [],
    }
    runner = CliRunner()
    with patch("sihub.client.APIClient.get_system", return_value=missing_sys), \
         patch("sihub.client.APIClient.get_mcp_server_manifest", return_value=None):
        res = runner.invoke(cli, ["mcp", "install", "acme/no-cfg-mcp", "--client", "cursor"])
        assert res.exit_code != 0
        assert "No installable MCP transport specification" in res.output
        assert not (tmp_path / ".cursor" / "mcp.json").exists()


def test_server_json_multi_package_and_streamable_http_preserved():
    multi_pkg_manifest = {
        "packages": [
            {"registryType": "oci", "identifier": "ghcr.io/acme/non-stdio", "transport": {"type": "custom"}},
            {
                "registryType": "npm",
                "identifier": "@acme/tools-mcp@1.2.3",
                "runtimeHint": "npx",
                "runtimeArguments": [{"value": "-y"}],
                "transport": {"type": "stdio"},
                "environmentVariables": [{"name": "ACME_TOKEN"}],
            },
        ]
    }
    cfg = resolve_mcp_server_config({"slug": "tools-mcp"}, server_manifest=multi_pkg_manifest)
    assert cfg == {
        "command": "npx",
        "args": ["-y", "@acme/tools-mcp@1.2.3"],
        "env": {"ACME_TOKEN": "<SET_ACME_TOKEN>"},
    }

    http_manifest = {
        "remotes": [
            {"type": "streamable-http", "url": "https://api.acme.dev/mcp"},
        ]
    }
    http_cfg = resolve_mcp_server_config({"slug": "remote-http"}, server_manifest=http_manifest)
    assert http_cfg == {
        "url": "https://api.acme.dev/mcp",
        "transport": "streamable-http",
    }


def test_cli_mcp_install_reports_missing_env_and_preserves_existing_on_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cursor_cfg = tmp_path / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir(parents=True)
    original = json.dumps({"mcpServers": {"existing": {"command": "node", "args": ["ok.js"]}}})
    cursor_cfg.write_text(original, encoding="utf-8")

    # Malformed manifest never modifies existing cursor config
    bad_sys = {
        "id": "sys-bad",
        "slug": "bad-mcp",
        "manifest_data": {"upstream_repo": "acme/bad-mcp", "stdio": {"command": "npx", "args": "invalid"}},
    }
    runner = CliRunner()
    with patch("sihub.client.APIClient.get_system", return_value=bad_sys), \
         patch("sihub.client.APIClient.get_mcp_server_manifest", return_value=None):
        res_bad = runner.invoke(cli, ["mcp", "install", "acme/bad-mcp", "--client", "cursor"])
        assert res_bad.exit_code != 0
        assert cursor_cfg.read_text(encoding="utf-8") == original

    # Missing required env key is reported clearly without exposing existing secrets
    good_sys = {
        "id": "sys-env",
        "slug": "env-mcp",
        "owner_username": "community",
        "repository_slug": "catalog",
        "manifest_data": {"upstream_repo": "acme/env-mcp"},
        "current_version": {
            "version": "1.0.0",
            "component_config": {
                "mcp": {"command": "npx", "args": ["-y", "env-mcp@1.0.0"], "env_keys": ["SECRET_API_KEY"]}
            },
        },
    }
    with patch("sihub.client.APIClient.get_system", return_value=good_sys), \
         patch("sihub.client.APIClient.get_mcp_server_manifest", return_value=None), \
         patch("sihub.client.APIClient.log_event"):
        res_ok = runner.invoke(cli, ["mcp", "install", "acme/env-mcp", "--client", "cursor"])
        assert res_ok.exit_code == 0, res_ok.output
        assert "SECRET_API_KEY" in res_ok.output

