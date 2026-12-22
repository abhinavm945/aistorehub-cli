"""CLI tests for Phase 4 P1 diagnostic reporting and cross-client retrieval prototype."""

import json
from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from sihub.main import cli


def test_cli_report_diagnostic_and_fetch_findings(monkeypatch):
    monkeypatch.setenv("AISTOREHUB_DEVICE_ID", "dev-uuid-01")
    monkeypatch.setenv("AISTOREHUB_DEVICE_TOKEN", "ash_dev_tok_01")

    mock_api = MagicMock()
    mock_api.report_diagnostic.return_value = {
        "diagnostic_id": "diag-1",
        "deduplicated": False,
        "diagnosis_summary": "github-mcp version 2.1.0 in cursor: Required environment variable is missing or still set to a placeholder. Missing env key(s): GITHUB_TOKEN.",
        "recommended_action": "Run 'aihub clients status' to inspect missing env key names and set values locally before starting.",
    }
    mock_api.get_diagnostic_findings.return_value = {
        "secrets_included": False,
        "findings": [
            {
                "diagnostic_id": "diag-1",
                "reported_by_client": "cursor",
                "server_name": "github-mcp",
                "observed_version": "2.1.0",
                "event_type": "connection_failure",
                "reason_code": "missing_environment_variable",
                "diagnosis_summary": "github-mcp version 2.1.0 in cursor: Required environment variable is missing or still set to a placeholder. Missing env key(s): GITHUB_TOKEN.",
                "recommended_action": "Run 'aihub clients status' to inspect missing env key names and set values locally before starting.",
            }
        ],
    }

    runner = CliRunner()
    with patch("sihub.main.APIClient", return_value=mock_api):
        r1 = runner.invoke(
            cli,
            [
                "clients",
                "report-diagnostic",
                "--client",
                "cursor",
                "--server",
                "github-mcp",
                "--version",
                "2.1.0",
                "--event",
                "connection_failure",
                "--reason",
                "missing_environment_variable",
                "--missing-env",
                "GITHUB_TOKEN",
            ],
        )
        assert r1.exit_code == 0, r1.output
        assert "Recorded diagnosis" in r1.output
        assert "GITHUB_TOKEN" in r1.output

        r2 = runner.invoke(cli, ["clients", "findings", "--server", "github-mcp", "--for-client", "claude"])
        assert r2.exit_code == 0, r2.output
        assert "Shared Approved Findings (fetched for claude)" in r2.output
        assert "[cursor]" in r2.output
        assert "GITHUB_TOKEN" in r2.output
