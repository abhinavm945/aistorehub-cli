from pathlib import Path
from unittest.mock import MagicMock, patch
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sihub.client import APIClient
from sihub.mcp import inject_mcp_config


PILOT_SEARCH_ITEMS = [
    {
        "owner_username": "community",
        "repository_slug": "catalog",
        "slug": "ctf-skills",
        "name": "ctf-skills",
        "type": "skill",
        "github_repo_url": "https://github.com/ljagiello/ctf-skills",
        "manifest_data": {"upstream_repo": "ljagiello/ctf-skills", "is_canonical": True, "is_fork": False},
    },
    {
        "owner_username": "community",
        "repository_slug": "catalog",
        "slug": "doop",
        "name": "Doop",
        "type": "mcp_server",
        "github_repo_url": "https://github.com/kgoedecke/doop",
        "manifest_data": {"upstream_repo": "kgoedecke/Doop", "is_canonical": True, "is_fork": False},
    },
    {
        "owner_username": "community",
        "repository_slug": "catalog",
        "slug": "voice-mcp",
        "name": "voice-mcp",
        "type": "mcp_server",
        "github_repo_url": "https://github.com/forgemeshlabs/voice-mcp",
        "manifest_data": {"upstream_repo": "forgemeshlabs/voice-mcp", "is_canonical": False, "is_fork": True},
    },
    {
        "owner_username": "community",
        "repository_slug": "catalog",
        "slug": "mbailey-voice-mcp",
        "name": "voice-mcp",
        "type": "mcp_server",
        "github_repo_url": "https://github.com/mbailey/voice-mcp",
        "manifest_data": {"upstream_repo": "mbailey/voice-mcp", "is_canonical": True, "is_fork": False},
    },
    {
        "owner_username": "community",
        "repository_slug": "catalog",
        "slug": "ui-craft",
        "name": "ui-craft",
        "type": "skill",
        "github_repo_url": "https://github.com/educlopez/ui-craft",
        "manifest_data": {"upstream_repo": "educlopez/ui-craft", "is_canonical": True, "is_fork": False},
    },
    {
        "owner_username": "community",
        "repository_slug": "catalog",
        "slug": "markdownify-mcp",
        "name": "markdownify-mcp",
        "type": "mcp_server",
        "github_repo_url": "https://github.com/zcaceres/markdownify-mcp",
        "manifest_data": {"upstream_repo": "zcaceres/markdownify-mcp", "is_canonical": True, "is_fork": False},
    },
]


def _make_fake_httpx_client():
    fake = MagicMock()
    fake.__enter__.return_value = fake
    fake.__exit__.return_value = False

    def _get(url, params=None, headers=None):
        resp = MagicMock()
        if "/search" in url:
            resp.status_code = 200
            resp.json.return_value = {"items": PILOT_SEARCH_ITEMS}
            return resp
        for item in PILOT_SEARCH_ITEMS:
            if url.endswith(f"/systems/{item['owner_username']}/{item['repository_slug']}/{item['slug']}"):
                resp.status_code = 200
                resp.json.return_value = item
                return resp
        resp.status_code = 404
        resp.json.return_value = {"detail": "Not found"}
        return resp

    fake.get.side_effect = _get
    return fake


def test_canonical_owner_repo_resolves_pilot5_and_separates_fork():
    client = APIClient()
    with patch("sihub.client.httpx.Client", return_value=_make_fake_httpx_client()):
        assert client.get_system("ljagiello", "ctf-skills")["slug"] == "ctf-skills"
        assert client.get_system("kgoedecke", "Doop")["slug"] == "doop"
        assert client.get_system("mbailey", "voice-mcp")["slug"] == "mbailey-voice-mcp"
        assert client.get_system("forgemeshlabs", "voice-mcp")["slug"] == "voice-mcp"
        assert client.get_system("educlopez", "ui-craft")["slug"] == "ui-craft"
        assert client.get_system("zcaceres", "markdownify-mcp")["slug"] == "markdownify-mcp"
        # Legacy @community/slug alias resolves silently to canonical (never fork)
        assert client.get_system("@community", "mbailey-voice-mcp")["slug"] == "mbailey-voice-mcp"


def test_mcp_install_temp_config_only_never_executes_server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = tmp_path / ".cursor" / "mcp.json"
    res = inject_mcp_config(
        "mbailey/voice-mcp",
        {"command": "npx", "args": ["-y", "voice-mcp@0.1.0"]},
        target_client="cursor",
    )
    assert len(res) == 1 and res[0][2] is True
    assert cfg.exists()
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert "mbailey/voice-mcp" in data["mcpServers"]
