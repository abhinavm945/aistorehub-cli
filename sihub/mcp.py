from datetime import datetime, timezone
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse


_SYNTHETIC_MCP_HOST_RE = re.compile(r"^https?://mcp\.aistorehub\.in/[^/]+/[^/]+/sse/?$", re.IGNORECASE)


def _is_valid_remote_url(url: str) -> bool:
    u = url.strip()
    if not u or _SYNTHETIC_MCP_HOST_RE.match(u):
        return False
    parsed = urlparse(u)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _normalize_stdio_spec(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    cmd = raw.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return None
    raw_args = raw.get("args", [])
    if raw_args is None:
        args: List[str] = []
    elif isinstance(raw_args, list) and all(isinstance(a, (str, int, float)) for a in raw_args):
        args = [str(a) for a in raw_args]
    else:
        raise ValueError("Malformed stdio configuration: 'args' must be a list of strings.")

    cfg: Dict[str, Any] = {"command": cmd.strip(), "args": args}
    env_out: Dict[str, str] = {}
    if isinstance(raw.get("env"), dict):
        for k, v in raw["env"].items():
            if isinstance(k, str) and k.strip():
                env_out[k.strip()] = str(v) if v not in (None, "") else f"<SET_{k.strip()}>"
    if isinstance(raw.get("env_keys"), list):
        for k in raw["env_keys"]:
            if isinstance(k, str) and k.strip() and k.strip() not in env_out:
                env_out[k.strip()] = f"<SET_{k.strip()}>"
    if env_out:
        cfg["env"] = env_out
    return cfg


def resolve_mcp_server_config(
    sys_data: Dict[str, Any],
    server_manifest: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Resolves real MCP server configuration strictly from upstream/system metadata.
    Precedence:
      1. Stdio specification in current_version.component_config, manifest_data, or server.json.
      2. Explicit non-synthetic remote SSE/HTTP endpoint in distribution_offers, manifest_data,
         component_config, or server.json.
    Never synthesizes a fallback https://mcp.aistorehub.in/<owner>/<slug>/sse endpoint.
    """
    if not isinstance(sys_data, dict):
        raise ValueError("Invalid system metadata.")

    curr_ver = sys_data.get("current_version") or {}
    comp_cfg = curr_ver.get("component_config") if isinstance(curr_ver, dict) else None
    manifest = sys_data.get("manifest_data") or {}
    offers = sys_data.get("distribution_offers") or []

    # 1. Explicit stdio specs
    stdio_candidates: List[Any] = []
    if isinstance(comp_cfg, dict):
        stdio_candidates.extend([comp_cfg.get("mcp"), comp_cfg.get("stdio"), comp_cfg])
        if isinstance(comp_cfg.get("mcpServers"), dict) and comp_cfg["mcpServers"]:
            stdio_candidates.append(next(iter(comp_cfg["mcpServers"].values())))
    if isinstance(manifest, dict):
        stdio_candidates.extend([manifest.get("mcp_config"), manifest.get("mcp_server"), manifest.get("stdio"), manifest])
        if isinstance(manifest.get("mcpServers"), dict) and manifest["mcpServers"]:
            stdio_candidates.append(next(iter(manifest["mcpServers"].values())))
    if isinstance(server_manifest, dict) and isinstance(server_manifest.get("packages"), list):
        for pkg in server_manifest["packages"]:
            if not isinstance(pkg, dict):
                continue
            tr = pkg.get("transport") or {}
            if isinstance(tr, dict) and str(tr.get("type", "")).lower() == "stdio":
                env_keys = [
                    ev.get("name")
                    for ev in (pkg.get("environmentVariables") or [])
                    if isinstance(ev, dict) and ev.get("name")
                ]
                cmd = tr.get("command") or pkg.get("command")
                args = tr.get("args") if tr.get("args") is not None else pkg.get("args")
                if not cmd and isinstance(pkg.get("runtimeHint"), str) and pkg["runtimeHint"].strip() in ("npx", "uvx", "node", "python", "python3", "docker"):
                    cmd = pkg["runtimeHint"].strip()
                    ident = pkg.get("identifier")
                    pkg_args = [
                        a.get("value") or a.get("name")
                        for a in (pkg.get("packageArguments") or [])
                        if isinstance(a, dict) and (a.get("value") or a.get("name"))
                    ]
                    rt_args = [
                        a.get("value") or a.get("name")
                        for a in (pkg.get("runtimeArguments") or [])
                        if isinstance(a, dict) and (a.get("value") or a.get("name"))
                    ]
                    args = rt_args + ([str(ident)] if ident else []) + pkg_args
                stdio_candidates.append({
                    "command": cmd,
                    "args": args,
                    "env": tr.get("env") or pkg.get("env"),
                    "env_keys": env_keys,
                })

    for cand in stdio_candidates:
        normalized = _normalize_stdio_spec(cand)
        if normalized:
            return normalized

    # 2. Explicit non-synthetic remote SSE/Streamable-HTTP endpoint
    url_candidates: List[Tuple[str, str]] = []
    if isinstance(offers, list):
        for offer in offers:
            if isinstance(offer, dict) and offer.get("channel") == "mcp" and offer.get("endpoint_url"):
                o_tr = str(offer.get("transport") or "sse").lower()
                url_candidates.append((str(offer["endpoint_url"]), o_tr))
    if isinstance(comp_cfg, dict) and isinstance(comp_cfg.get("url"), str):
        url_candidates.append((comp_cfg["url"], str(comp_cfg.get("transport") or "sse").lower()))
    if isinstance(manifest, dict) and isinstance(manifest.get("endpoint_url"), str):
        url_candidates.append((manifest["endpoint_url"], str(manifest.get("transport") or "sse").lower()))
    if isinstance(server_manifest, dict):
        if isinstance(server_manifest.get("remotes"), list):
            for rem in server_manifest["remotes"]:
                if isinstance(rem, dict) and isinstance(rem.get("url"), str):
                    r_type = str(rem.get("type") or "sse").lower()
                    if r_type in ("sse", "streamable-http", "http"):
                        url_candidates.append((rem["url"], r_type))
        if isinstance(server_manifest.get("packages"), list):
            for pkg in server_manifest["packages"]:
                if not isinstance(pkg, dict):
                    continue
                tr = pkg.get("transport") or {}
                if isinstance(tr, dict) and isinstance(tr.get("url"), str):
                    t_type = str(tr.get("type") or "sse").lower()
                    if t_type in ("sse", "streamable-http", "http"):
                        url_candidates.append((tr["url"], t_type))

    for raw_url, t_type in url_candidates:
        if _is_valid_remote_url(raw_url):
            return {"url": raw_url.strip(), "transport": t_type}

    slug = sys_data.get("slug") or "unknown"
    upstream = (
        (manifest.get("upstream_repo") if isinstance(manifest, dict) else None)
        or sys_data.get("github_repo_url")
        or slug
    )
    raise ValueError(
        f"No installable MCP transport specification found for '{upstream}'. "
        "Neither a stdio command/args config nor a valid remote SSE endpoint is declared."
    )


CLIENT_CHOICES = ["all", "cursor", "claude", "windsurf", "zed", "vscode", "claude-code", "antigravity"]

_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{16,}|gho_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+PRIVATE KEY-----|xox[baprs]-[A-Za-z0-9-]{10,})"
)
_PINNED_NPM_RE = re.compile(r"^(@[^/]+/)?[^@]+@.+$")


def get_claude_config_path() -> Path:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Claude" / "claude_desktop_config.json"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def get_cursor_config_paths() -> List[Path]:
    return [
        Path.cwd() / ".cursor" / "mcp.json",
        Path.home() / ".cursor" / "mcp.json",
    ]


def get_windsurf_config_path() -> Path:
    return Path.home() / ".codeium" / "windsurf" / "mcp_config.json"


def get_zed_config_path() -> Path:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Zed" / "settings.json"
    else:
        return Path.home() / ".config" / "zed" / "settings.json"


def get_vscode_config_path() -> Path:
    return Path.cwd() / ".vscode" / "mcp.json"


def get_claude_code_config_path() -> Path:
    return Path.cwd() / ".mcp.json"


def get_antigravity_config_path() -> Path:
    return Path.home() / ".gemini" / "antigravity" / "mcp_config.json"


def _servers_key_for_client(client_key: str, data: Optional[Dict[str, Any]] = None) -> str:
    if client_key == "vscode":
        if isinstance(data, dict) and "mcpServers" in data and "servers" not in data:
            return "mcpServers"
        return "servers"
    if client_key == "zed":
        if isinstance(data, dict) and "mcpServers" in data and "context_servers" not in data:
            return "mcpServers"
        return "context_servers"
    return "mcpServers"


def _extract_servers_dict(data: Dict[str, Any]) -> Tuple[Optional[str], Any]:
    for key in ("mcpServers", "mcp_servers", "servers", "context_servers"):
        if key in data:
            return key, data.get(key)
    return None, None


def create_timestamped_backup(path: Path) -> Optional[Path]:
    """Create a timestamped backup copy (<file>.bak.YYYYMMDD-HHMMSS) before mutating."""
    if not path.exists():
        return None
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    backup_path = Path(f"{path}.bak.{ts}")
    shutil.copy2(path, backup_path)
    return backup_path


def _iter_client_targets(target_client: str = "all") -> List[Tuple[str, str, Path]]:
    """Return list of (client_key, display_name, path) tuples."""
    targets: List[Tuple[str, str, Path]] = []
    if target_client in ("all", "claude"):
        targets.append(("claude", "Claude Desktop", get_claude_config_path()))
    if target_client in ("all", "cursor"):
        for p in get_cursor_config_paths():
            scope = "Workspace" if p.parent == Path.cwd() / ".cursor" else "Global User"
            targets.append(("cursor", f"Cursor ({scope})", p))
    if target_client in ("all", "windsurf"):
        targets.append(("windsurf", "Windsurf", get_windsurf_config_path()))
    if target_client in ("all", "vscode"):
        targets.append(("vscode", "VS Code", get_vscode_config_path()))
    if target_client in ("all", "claude-code"):
        targets.append(("claude-code", "Claude Code", get_claude_code_config_path()))
    if target_client in ("all", "zed"):
        targets.append(("zed", "Zed", get_zed_config_path()))
    if target_client in ("all", "antigravity"):
        targets.append(("antigravity", "Antigravity", get_antigravity_config_path()))
    return targets


def _find_latest_backup(path: Path) -> Optional[Path]:
    parent = path.parent
    if not parent.exists():
        return None
    candidates = sorted(
        parent.glob(f"{path.name}.bak.*"),
        key=lambda p: p.name,
        reverse=True,
    )
    if candidates:
        return candidates[0]
    legacy = Path(f"{path}.bak")
    if legacy.exists():
        return legacy
    return None


def rollback_mcp_config(
    target_client: str = "all",
    dry_run: bool = False,
) -> List[Tuple[str, Path, Optional[Path], bool, str]]:
    """
    Restore the latest timestamped backup for each matching client config.
    Returns list of (display_name, config_path, backup_path, restored, message).
    """
    results: List[Tuple[str, Path, Optional[Path], bool, str]] = []
    for _key, label, path in _iter_client_targets(target_client):
        latest = _find_latest_backup(path)
        if not latest:
            results.append((label, path, None, False, "No backup found"))
            continue
        if dry_run:
            results.append((label, path, latest, True, f"Would restore from {latest.name}"))
            continue
        try:
            if path.exists():
                create_timestamped_backup(path)
            shutil.copy2(latest, path)
            results.append((label, path, latest, True, f"Restored from {latest.name}"))
        except Exception as exc:
            results.append((label, path, latest, False, str(exc)))
    return results


def inject_mcp_config(
    server_name: str,
    server_config: Dict[str, Any],
    target_client: str = "all",
    preserve_existing_env: bool = True,
) -> List[Tuple[str, Path, bool]]:
    """
    Injects or updates server_config in detected AI clients with timestamped backups.
    Returns list of (client_name, path, success).
    """
    results: List[Tuple[str, Path, bool]] = []
    cursor_written = False

    for client_key, label, path in _iter_client_targets(target_client):
        # Match historical behavior: update only the first writable Cursor path when target_client is cursor/all
        if client_key == "cursor" and cursor_written:
            continue
        # Only touch Zed / VS Code / Claude Code when explicitly requested or when parent/file exists
        if target_client == "all" and client_key in ("vscode", "claude-code", "zed"):
            if not path.exists() and not path.parent.exists():
                continue
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data: Dict[str, Any] = {}
            if path.exists():
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        data = loaded
                    create_timestamped_backup(path)
                except Exception:
                    create_timestamped_backup(path)
                    data = {}

            s_key = _servers_key_for_client(client_key, data)
            if s_key not in data or not isinstance(data[s_key], dict):
                data[s_key] = {}

            merged_cfg = json.loads(json.dumps(server_config))
            if preserve_existing_env and isinstance(merged_cfg.get("env"), dict):
                prev_srv = data[s_key].get(server_name)
                if isinstance(prev_srv, dict) and isinstance(prev_srv.get("env"), dict):
                    for k, v in merged_cfg["env"].items():
                        prev_val = prev_srv["env"].get(k)
                        if prev_val and isinstance(v, str) and (
                            v.startswith("<") or "YOUR_" in v.upper() or "SET_" in v.upper()
                        ):
                            merged_cfg["env"][k] = prev_val

            data[s_key][server_name] = merged_cfg

            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)

            if client_key == "cursor":
                cursor_written = True
            results.append((label, path, True))
        except Exception:
            results.append((label, path, False))

    return results


def list_mcp_servers(target_client: str = "all") -> Dict[str, Dict[str, Any]]:
    """
    Scans and reads configured MCP servers from all detected AI clients.
    Returns: { client_name: { "path": Path, "servers": { server_name: config } } }
    """
    clients: Dict[str, Dict[str, Any]] = {}
    for _key, label, path in _iter_client_targets(target_client):
        if not path.exists():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                continue
            _, servers = _extract_servers_dict(data)
            if isinstance(servers, dict) and servers:
                clients[label] = {"path": path, "servers": servers}
        except Exception:
            continue
    return clients


def remove_mcp_config(
    server_name: str,
    target_client: str = "all",
) -> List[Tuple[str, Path, bool]]:
    """
    Removes server_name from detected AI clients with timestamped backups.
    Returns list of (client_name, path, success).
    """
    results: List[Tuple[str, Path, bool]] = []
    for _key, label, path in _iter_client_targets(target_client):
        if not path.exists():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                continue
            s_key, servers = _extract_servers_dict(data)
            if s_key and isinstance(servers, dict) and server_name in servers:
                create_timestamped_backup(path)
                del data[s_key][server_name]
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
                results.append((label, path, True))
        except Exception:
            results.append((label, path, False))
    return results


class LintIssue:
    def __init__(self, severity: str, server: str, message: str, suggestion: str = ""):
        self.severity = severity  # "ERROR", "WARN", "INFO"
        self.server = server
        self.message = message
        self.suggestion = suggestion

    def to_dict(self) -> Dict[str, str]:
        return {
            "severity": self.severity,
            "server": self.server,
            "message": self.message,
            "suggestion": self.suggestion,
        }


class ClientLintReport:
    def __init__(self, client_name: str, path: Path):
        self.client_name = client_name
        self.path = path
        self.exists = False
        self.valid_json = True
        self.syntax_error: Optional[str] = None
        self.server_count = 0
        self.servers_summary: List[Dict[str, Any]] = []
        self.issues: List[LintIssue] = []
        self.fixed = False
        self.backup_path: Optional[Path] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "client": self.client_name,
            "path": str(self.path),
            "exists": self.exists,
            "valid_json": self.valid_json,
            "syntax_error": self.syntax_error,
            "server_count": self.server_count,
            "fixed": self.fixed,
            "backup": str(self.backup_path) if self.backup_path else None,
            "servers": self.servers_summary,
            "issues": [i.to_dict() for i in self.issues],
        }


def _check_unpinned_npx(cmd: str, args: List[Any]) -> Optional[str]:
    binary = Path(cmd.strip()).name.lower()
    if binary not in ("npx", "npx.cmd"):
        return None
    for arg in args:
        s = str(arg).strip()
        if not s or s.startswith("-"):
            continue
        if not _PINNED_NPM_RE.match(s):
            return s
        return None
    return None


def _lint_single_file(client_name: str, path: Path, auto_fix: bool = False) -> ClientLintReport:
    report = ClientLintReport(client_name, path)
    if not path.exists():
        report.exists = False
        return report

    report.exists = True
    raw_text = path.read_text(encoding="utf-8", errors="replace")

    data = None
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as err:
        report.valid_json = False
        report.syntax_error = f"{err.msg} at line {err.lineno}, col {err.colno}"

        has_trailing_commas = bool(re.search(r",\s*([}\]])", raw_text))
        has_comments = bool(re.search(r"(//.*|/\*.*?\*/)", raw_text, re.DOTALL))

        if has_trailing_commas or has_comments:
            clean_candidate = re.sub(r"//.*", "", raw_text)
            clean_candidate = re.sub(r"/\*.*?\*/", "", clean_candidate, flags=re.DOTALL)
            clean_candidate = re.sub(r",\s*([}\]])", r"\1", clean_candidate)

            try:
                fixed_data = json.loads(clean_candidate)
                if auto_fix:
                    report.backup_path = create_timestamped_backup(path)
                    path.write_text(json.dumps(fixed_data, indent=2), encoding="utf-8")
                    report.fixed = True
                    report.valid_json = True
                    data = fixed_data
                    bak_name = report.backup_path.name if report.backup_path else ".bak"
                    report.issues.append(
                        LintIssue(
                            "INFO",
                            "FILE",
                            f"Auto-fixed JSON formatting errors (removed trailing commas/comments). Backup: {bak_name}",
                            "Run 'aihub rollback' if you ever want to restore the previous file.",
                        )
                    )
                else:
                    report.issues.append(
                        LintIssue(
                            "ERROR",
                            "FILE",
                            f"JSON syntax error ({report.syntax_error}). Found trailing commas or comments which break IDE clients.",
                            "Run 'aihub doctor --fix' to automatically clean and repair this config.",
                        )
                    )
            except Exception:
                pass

        if not report.fixed:
            if not any(i.severity == "ERROR" for i in report.issues):
                report.issues.append(
                    LintIssue(
                        "ERROR",
                        "FILE",
                        f"Syntax error: {report.syntax_error}",
                        "Fix manual syntax error in your editor.",
                    )
                )
            return report

    if not isinstance(data, dict):
        report.issues.append(
            LintIssue(
                "ERROR",
                "ROOT",
                f"Config root must be a JSON object ({{...}}), found {type(data).__name__}.",
                'Wrap your servers inside { "mcpServers": { ... } } (or "servers" for VS Code).',
            )
        )
        return report

    _, servers = _extract_servers_dict(data)
    if servers is None:
        report.issues.append(
            LintIssue(
                "WARN",
                "ROOT",
                'Missing "mcpServers" / "servers" / "context_servers" object in configuration.',
                'Define your tools under "mcpServers" (or "servers" for VS Code / "context_servers" for Zed).',
            )
        )
        return report

    if not isinstance(servers, dict):
        report.issues.append(
            LintIssue(
                "ERROR",
                "ROOT",
                f"Servers entry must be a key-value object, got {type(servers).__name__}.",
                "Change it to an object keyed by server name.",
            )
        )
        return report

    report.server_count = len(servers)

    for name, srv in servers.items():
        if not isinstance(srv, dict):
            report.issues.append(
                LintIssue("ERROR", name, f"Server config must be an object, got {type(srv).__name__}.")
            )
            continue

        cmd = srv.get("command")
        args = srv.get("args") if isinstance(srv.get("args"), list) else []
        env = srv.get("env") if isinstance(srv.get("env"), dict) else {}

        # Safe redacted metadata summary for shareable doctor reports
        report.servers_summary.append(
            {
                "name": name,
                "command": str(cmd).strip() if isinstance(cmd, str) else None,
                "args_count": len(args),
                "env_keys": sorted(str(k) for k in env.keys()),
                "has_url": bool(srv.get("url")),
            }
        )

        # Remote HTTP/SSE server entries may use url instead of command
        if not cmd and srv.get("url"):
            continue

        if not cmd or not isinstance(cmd, str) or not cmd.strip():
            report.issues.append(
                LintIssue(
                    "ERROR",
                    name,
                    'Missing required "command" (or "url") attribute.',
                    'Specify execution binary (e.g., "npx", "python", "uvx", "docker") or remote "url".',
                )
            )
        else:
            clean_cmd = cmd.strip()
            binary_name = Path(clean_cmd).name
            if not shutil.which(clean_cmd) and not shutil.which(binary_name):
                if binary_name in ("npx", "node", "uvx", "python", "python3", "docker", "uv"):
                    report.issues.append(
                        LintIssue(
                            "WARN",
                            name,
                            f'Binary "{clean_cmd}" was not found in your current system PATH.',
                            f"Verify that {binary_name} is installed and accessible from terminal shells.",
                        )
                    )

            unpinned_pkg = _check_unpinned_npx(clean_cmd, args)
            if unpinned_pkg:
                report.issues.append(
                    LintIssue(
                        "WARN",
                        name,
                        f'Unpinned npx package "{unpinned_pkg}" will execute latest upstream code on launch.',
                        f'Pin an explicit version (e.g., "{unpinned_pkg}@<version>") to prevent unexpected drift.',
                    )
                )

        raw_args = srv.get("args")
        if raw_args is not None:
            if not isinstance(raw_args, list):
                report.issues.append(
                    LintIssue("ERROR", name, f'"args" must be an array of strings, got {type(raw_args).__name__}.')
                )
            else:
                for idx, arg in enumerate(raw_args):
                    arg_str = str(arg)
                    if (arg_str.startswith("./") or arg_str.startswith(".\\")) and not Path(arg_str).exists():
                        report.issues.append(
                            LintIssue(
                                "WARN",
                                name,
                                f'Arg [{idx}] "{arg_str}" is a relative path that does not exist in the current directory.',
                                "AI clients often launch servers from their own root directory. Use an absolute path.",
                            )
                        )

        raw_env = srv.get("env")
        if raw_env is not None:
            if not isinstance(raw_env, dict):
                report.issues.append(
                    LintIssue("ERROR", name, f'"env" must be a key-value object of strings, got {type(raw_env).__name__}.')
                )
            else:
                for env_k, env_v in raw_env.items():
                    val = str(env_v).strip()
                    if not val:
                        report.issues.append(
                            LintIssue(
                                "WARN",
                                name,
                                f'Environment variable "{env_k}" is empty.',
                                f"Provide a valid value for {env_k}.",
                            )
                        )
                    elif (
                        "<" in val
                        or "YOUR_" in val.upper()
                        or "KEY_HERE" in val.upper()
                        or "SET_" in val.upper()
                        or val.startswith("sk-ant-api...")
                        or val.startswith("sk-proj-...")
                    ):
                        report.issues.append(
                            LintIssue(
                                "ERROR",
                                name,
                                f'Environment variable "{env_k}" contains an unconfigured placeholder.',
                                f"Replace placeholder with your actual {env_k} credentials locally.",
                            )
                        )
                    elif _SECRET_VALUE_RE.search(val):
                        report.issues.append(
                            LintIssue(
                                "WARN",
                                name,
                                f'Environment variable "{env_k}" appears to hold a hardcoded secret token (value redacted).',
                                "Avoid committing this file to git; keep secrets local and out of team lockfiles.",
                            )
                        )

    return report


def lint_mcp_configs(
    target_client: str = "all",
    custom_file: Optional[Path] = None,
    auto_fix: bool = False,
) -> List[ClientLintReport]:
    """
    Scans, lints, and optionally auto-fixes MCP configurations across detected AI clients.
    """
    reports: List[ClientLintReport] = []
    if custom_file:
        reports.append(_lint_single_file("Custom Config", custom_file, auto_fix=auto_fix))
        return reports

    for _key, label, path in _iter_client_targets(target_client):
        reports.append(_lint_single_file(label, path, auto_fix=auto_fix))
    return reports


def build_doctor_report(reports: List[ClientLintReport]) -> Dict[str, Any]:
    """Build a secret-redacted JSON-serializable summary suitable for sharing."""
    existing = [r for r in reports if r.exists]
    total_errors = 0
    total_warnings = 0
    total_servers = 0
    seen_server_clients: Dict[str, List[str]] = {}

    for rep in existing:
        if not rep.valid_json:
            total_errors += 1
        total_servers += rep.server_count
        for iss in rep.issues:
            if iss.severity == "ERROR":
                total_errors += 1
            elif iss.severity == "WARN":
                total_warnings += 1
        for srv in rep.servers_summary:
            seen_server_clients.setdefault(srv["name"], []).append(rep.client_name)

    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "clients_checked": len(reports),
        "clients_found": len(existing),
        "total_servers": total_servers,
        "unique_servers": len(seen_server_clients),
        "errors": total_errors,
        "warnings": total_warnings,
        "status": "fail" if total_errors > 0 else "warn" if total_warnings > 0 else "pass",
        "redacted": True,
        "note": "Environment variable values are never included in this report.",
        "clients": [r.to_dict() for r in existing],
    }


def format_doctor_markdown(summary: Dict[str, Any]) -> str:
    lines = [
        "# AIStoreHub Environment Doctor Report",
        "",
        f"- **Generated:** {summary.get('generated_at', '')}",
        f"- **Status:** {summary.get('status', 'unknown').upper()}",
        f"- **Clients Found:** {summary.get('clients_found', 0)} / {summary.get('clients_checked', 0)}",
        f"- **Servers Detected:** {summary.get('total_servers', 0)} ({summary.get('unique_servers', 0)} unique)",
        f"- **Issues:** {summary.get('errors', 0)} error(s), {summary.get('warnings', 0)} warning(s)",
        f"- **Secrets Redacted:** Yes (env values omitted)",
        "",
    ]
    if not summary.get("clients"):
        lines.append("No MCP configuration files were detected.")
        return "\n".join(lines) + "\n"

    for c in summary["clients"]:
        state = "PASS" if c["valid_json"] and not any(i["severity"] in ("ERROR", "WARN") for i in c["issues"]) else "FAIL" if not c["valid_json"] or any(i["severity"] == "ERROR" for i in c["issues"]) else "WARN"
        lines.append(f"## [{state}] {c['client']}")
        lines.append(f"- Path: `{c['path']}`")
        lines.append(f"- Servers: {c['server_count']}")
        if c.get("issues"):
            lines.append("- Findings:")
            for iss in c["issues"]:
                tip = f" Tip: {iss['suggestion']}" if iss.get("suggestion") else ""
                lines.append(f"  - **[{iss['severity']}]** `{iss['server']}`: {iss['message']}{tip}")
        else:
            lines.append("- Findings: None.")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def export_team_lockfile(
    target_client: str = "all",
    team_name: str = "team-stack",
) -> Dict[str, Any]:
    """
    Export detected MCP servers into a canonical, secret-free aistorehub.lock.json.
    Secret values are strictly replaced with placeholder keys.
    """
    discovered = list_mcp_servers(target_client=target_client)
    merged_servers: Dict[str, Dict[str, Any]] = {}

    for label, payload in discovered.items():
        servers = payload.get("servers", {})
        for srv_name, srv_cfg in servers.items():
            if not isinstance(srv_cfg, dict):
                continue
            entry = merged_servers.get(srv_name)
            env_keys: List[str] = []
            if isinstance(srv_cfg.get("env"), dict):
                env_keys = sorted(str(k) for k in srv_cfg["env"].keys())
            if entry is None:
                merged_servers[srv_name] = {
                    "name": srv_name,
                    "status": "approved",
                    "repo_url": None,
                    "pinned_sha": None,
                    "command": srv_cfg.get("command"),
                    "args": srv_cfg.get("args", []) if isinstance(srv_cfg.get("args"), list) else [],
                    "url": srv_cfg.get("url"),
                    "env_keys": env_keys,
                    "clients": [label],
                }
            else:
                if label not in entry["clients"]:
                    entry["clients"].append(label)
                for k in env_keys:
                    if k not in entry["env_keys"]:
                        entry["env_keys"].append(k)
                entry["env_keys"].sort()

    return {
        "schema_version": "1.0",
        "team": team_name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "secrets_included": False,
        "servers": list(merged_servers.values()),
    }


def apply_team_lockfile(
    lockfile_data: Dict[str, Any],
    target_client: str = "all",
    dry_run: bool = False,
) -> List[Dict[str, Any]]:
    """
    Apply approved entries from an aistorehub.lock.json across matching AI clients.
    Blocked or unapproved entries are skipped.
    """
    servers = lockfile_data.get("servers", [])
    if not isinstance(servers, list):
        raise ValueError("Lockfile 'servers' field must be a list.")

    actions: List[Dict[str, Any]] = []
    for item in servers:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        status = str(item.get("status") or "approved").lower()
        if not name:
            continue
        if status != "approved":
            actions.append({"server": name, "action": "skipped", "reason": f"status={status}", "clients": []})
            continue

        cfg: Dict[str, Any] = {}
        if item.get("command"):
            cfg["command"] = item["command"]
            cfg["args"] = item.get("args", []) if isinstance(item.get("args"), list) else []
        elif item.get("url"):
            cfg["url"] = item["url"]
        else:
            actions.append({"server": name, "action": "skipped", "reason": "missing command/url", "clients": []})
            continue

        env_keys = item.get("env_keys") or []
        if isinstance(env_keys, list) and env_keys:
            cfg["env"] = {str(k): f"<SET_{str(k).upper()}>" for k in env_keys}

        if dry_run:
            actions.append(
                {
                    "server": name,
                    "action": "would_install",
                    "reason": "dry_run",
                    "clients": [label for _k, label, _p in _iter_client_targets(target_client)],
                }
            )
            continue

        res = inject_mcp_config(name, cfg, target_client=target_client, preserve_existing_env=True)
        actions.append(
            {
                "server": name,
                "action": "installed",
                "reason": "ok",
                "clients": [f"{lbl}:{'ok' if ok else 'err'}" for lbl, _p, ok in res],
            }
        )

    return actions



# ---------------------------------------------------------------------------
# Phase 4 P0: Universal Client Manager & Desired-vs-Observed Reconciliation
# ---------------------------------------------------------------------------

def install_across_clients(
    server_name: str,
    server_config: Dict[str, Any],
    target_clients: Optional[List[str]] = None,
    all_clients: bool = False,
    preserve_existing_env: bool = True,
) -> "UniversalInstallReport":
    """
    Install an MCP server across selected or all detected compatible clients.
    Reports per-client outcomes independently without rolling back successful clients.
    """
    import uuid
    from sihub.adapters import (
        OperationClientOutcome,
        UniversalInstallReport,
        detect_all_clients,
        detect_transport,
        get_adapter,
    )

    op_id = str(uuid.uuid4())
    tr = detect_transport(server_config)
    outcomes: List[OperationClientOutcome] = []

    if all_clients:
        detections = detect_all_clients()
        selected = [get_adapter(d.client_key) for d in detections if d.installed]
    elif target_clients:
        selected = [get_adapter(k) for k in target_clients]
    else:
        detections = detect_all_clients()
        selected = [get_adapter(d.client_key) for d in detections if d.installed]

    for adapter in selected:
        res = adapter.write_config(
            server_name=server_name,
            server_config=server_config,
            preserve_existing_env=preserve_existing_env,
        )
        if res.success:
            outcomes.append(
                OperationClientOutcome(
                    client_key=adapter.client_key,
                    display_name=adapter.display_name,
                    config_path=res.config_path,
                    status="succeeded",
                    verified=res.verified,
                    backup_path=res.backup_path,
                    message="Configured and verified",
                )
            )
        else:
            outcomes.append(
                OperationClientOutcome(
                    client_key=adapter.client_key,
                    display_name=adapter.display_name,
                    config_path=res.config_path,
                    status="failed",
                    verified=False,
                    backup_path=res.backup_path,
                    message=res.error or "Configuration write error",
                )
            )

    succ = sum(1 for o in outcomes if o.status == "succeeded")
    fail = sum(1 for o in outcomes if o.status == "failed")
    if succ > 0 and fail == 0:
        overall = "succeeded"
    elif succ > 0 and fail > 0:
        overall = "partial_failure"
    else:
        overall = "failed"

    return UniversalInstallReport(
        operation_id=op_id,
        server_name=server_name,
        transport=tr,
        overall_status=overall,
        outcomes=outcomes,
    )


def collect_clients_status() -> List[Dict[str, Any]]:
    """
    Collect explicit detection and configuration status across all 6 AI clients.
    Never labels a server healthy merely because its config file exists;
    config-only state is reported as 'configured'.
    """
    from sihub.adapters import ClientStatus, detect_transport, get_all_adapters, redact_secrets

    rows: List[Dict[str, Any]] = []
    for adapter in get_all_adapters():
        det = adapter.detect()
        servers_out: List[Dict[str, Any]] = []
        if det.installed and det.config_exists and det.status != ClientStatus.ERROR:
            try:
                data = adapter.read_config(det.config_path)
                s_key = adapter.servers_key(data)
                raw_servers = data.get(s_key)
                if isinstance(raw_servers, dict):
                    for srv_name, srv_cfg in raw_servers.items():
                        if not isinstance(srv_cfg, dict):
                            servers_out.append({"name": str(srv_name), "status": ClientStatus.ERROR, "issue": "Invalid entry"})
                            continue
                        tr = detect_transport(srv_cfg)
                        env_dict = srv_cfg.get("env") if isinstance(srv_cfg.get("env"), dict) else {}
                        missing_env = [
                            str(k)
                            for k, v in env_dict.items()
                            if isinstance(v, str) and (not v.strip() or v.startswith("<") or "SET_" in v.upper() or "YOUR_" in v.upper())
                        ]
                        srv_status = ClientStatus.DEGRADED if missing_env else ClientStatus.CONFIGURED
                        servers_out.append(
                            {
                                "name": str(srv_name),
                                "transport": tr,
                                "status": srv_status,
                                "env_keys": [str(k) for k in env_dict.keys()],
                                "missing_env_keys": missing_env,
                            }
                        )
            except Exception as exc:
                det.status = ClientStatus.ERROR
                det.reason = redact_secrets(str(exc))

        rows.append(
            {
                "client_key": det.client_key,
                "display_name": det.display_name,
                "installed": det.installed,
                "config_exists": det.config_exists,
                "config_path": str(det.config_path),
                "supported_transports": list(det.supported_transports),
                "status": det.status,
                "reason": det.reason,
                "servers": servers_out,
            }
        )
    return rows


def reconcile_desired_vs_observed(
    lockfile_data: Dict[str, Any],
    target_clients: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Compare desired approved lockfile servers against observed local client configs.
    Returns idempotent reconciliation plan items ('add', 'update', 'in_sync', 'skip').
    """
    from sihub.adapters import detect_all_clients, get_adapter

    desired_servers = lockfile_data.get("servers", [])
    if not isinstance(desired_servers, list):
        raise ValueError("Lockfile 'servers' field must be a list.")

    if target_clients:
        adapters = [get_adapter(k) for k in target_clients]
    else:
        adapters = [get_adapter(d.client_key) for d in detect_all_clients() if d.installed]

    plan: List[Dict[str, Any]] = []
    for item in desired_servers:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        status = str(item.get("status") or "approved").lower()
        if not name:
            continue
        if status != "approved":
            plan.append({"server": name, "client_key": "*", "action": "skip", "reason": f"status={status}"})
            continue

        cfg: Dict[str, Any] = {}
        if item.get("command"):
            cfg["command"] = item["command"]
            cfg["args"] = item.get("args", []) if isinstance(item.get("args"), list) else []
        elif item.get("url"):
            cfg["url"] = item["url"]
            if item.get("transport"):
                cfg["transport"] = item["transport"]
        else:
            plan.append({"server": name, "client_key": "*", "action": "skip", "reason": "missing command/url"})
            continue

        env_keys = item.get("env_keys") or []
        if isinstance(env_keys, list) and env_keys:
            cfg["env"] = {str(k): f"<SET_{str(k).upper()}>" for k in env_keys}

        for adapter in adapters:
            ok_tr, tr_err = adapter.validate_transport(cfg)
            if not ok_tr:
                plan.append({"server": name, "client_key": adapter.client_key, "action": "skip", "reason": tr_err or "unsupported transport"})
                continue

            observed_cfg = None
            if adapter.config_path().exists():
                try:
                    data = adapter.read_config()
                    s_key = adapter.servers_key(data)
                    srvs = data.get(s_key)
                    if isinstance(srvs, dict):
                        observed_cfg = srvs.get(name)
                except Exception:
                    observed_cfg = None

            if observed_cfg is None:
                plan.append({"server": name, "client_key": adapter.client_key, "action": "add", "config": cfg, "reason": "missing from client"})
            else:
                same_cmd = observed_cfg.get("command") == cfg.get("command") and observed_cfg.get("args") == cfg.get("args")
                same_url = observed_cfg.get("url") == cfg.get("url")
                obs_env = observed_cfg.get("env") if isinstance(observed_cfg.get("env"), dict) else {}
                missing_keys = [k for k in (cfg.get("env") or {}).keys() if k not in obs_env]
                if same_cmd and same_url and not missing_keys:
                    plan.append({"server": name, "client_key": adapter.client_key, "action": "in_sync", "reason": "matches desired state"})
                else:
                    plan.append({"server": name, "client_key": adapter.client_key, "action": "update", "config": cfg, "reason": "drift detected"})

    return plan
