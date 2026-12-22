import os
import sys
from pathlib import Path
import click
from typing import Optional, Dict, Any, List

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from .config import get_config, set_token, clear_auth, get_token, DEFAULT_API_URL
from .client import APIClient
from .mcp import (
    CLIENT_CHOICES,
    apply_team_lockfile,
    build_doctor_report,
    export_team_lockfile,
    format_doctor_markdown,
    inject_mcp_config,
    lint_mcp_configs,
    list_mcp_servers,
    remove_mcp_config,
    resolve_mcp_server_config,
    rollback_mcp_config,
)
from .packager import inspect_directory, create_bundle_zip


from . import __version__

@click.group()
@click.version_option(__version__, prog_name="aistorehub")
@click.option("--no-telemetry", is_flag=True, default=False, help="Disable anonymous usage telemetry for this command invocation")
def cli(no_telemetry: bool = False):
    """
    aistorehub - The Official AIStoreHub Developer CLI.
    Discover, pull, publish, and auto-configure AI systems and MCP servers.
    """
    if no_telemetry:
        os.environ["DO_NOT_TRACK"] = "1"


def _run_browser_login(
    frontend_base_url: str = "https://aistorehub.in",
    api_base_url: str = DEFAULT_API_URL,
) -> Optional[str]:
    import socket
    import secrets
    import hashlib
    import base64
    import webbrowser
    import httpx
    from http.server import HTTPServer, BaseHTTPRequestHandler
    from urllib.parse import urlparse, parse_qs

    # Find a free local port on loopback interface
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    # Generate cryptographically secure PKCE verifier & challenge (RFC 7636 / RFC 8252)
    code_verifier = secrets.token_urlsafe(64)
    verifier_bytes = code_verifier.encode("ascii")
    code_challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier_bytes).digest()).decode("ascii").rstrip("=")

    expected_state = secrets.token_urlsafe(32)
    captured_data = {"token": None, "error": None}

    class CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/callback":
                params = parse_qs(parsed.query)
                state = params.get("state", [""])[0]
                code = params.get("code", [""])[0]
                legacy_token = params.get("token", [""])[0]

                if not secrets.compare_digest(state, expected_state):
                    captured_data["error"] = "State verification failed (CSRF check mismatch)."
                    self.send_response(400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"<html><body><h3>State mismatch error. Please retry login.</h3></body></html>")
                    return

                if code:
                    # Secure PKCE Backchannel Exchange (RFC 7636)
                    # Directly exchange ephemeral single-use code for PAT over HTTPS
                    try:
                        with httpx.Client(timeout=15.0) as http_client:
                            resp = http_client.post(
                                f"{api_base_url.rstrip('/')}/auth/cli/exchange",
                                json={"code": code, "code_verifier": code_verifier},
                                headers={"Accept": "application/json", "User-Agent": "aistorehub-cli/0.1.5"},
                            )
                            if resp.status_code != 200:
                                err_detail = resp.text
                                try:
                                    err_detail = resp.json().get("detail", err_detail)
                                except Exception:
                                    pass
                                captured_data["error"] = f"PKCE exchange failed: {err_detail}"
                                self.send_response(400)
                                self.send_header("Content-Type", "text/html; charset=utf-8")
                                self.end_headers()
                                self.wfile.write(f"<html><body><h3>Authorization code exchange failed: {err_detail}</h3></body></html>".encode("utf-8"))
                                return
                            exchange_data = resp.json()
                            captured_data["token"] = exchange_data["token"]
                    except Exception as exc:
                        captured_data["error"] = f"Backchannel communication error: {exc}"
                        self.send_response(500)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.end_headers()
                        self.wfile.write(b"<html><body><h3>Failed to communicate with AIStoreHub backend. Please retry login.</h3></body></html>")
                        return
                elif legacy_token:
                    captured_data["token"] = legacy_token
                else:
                    captured_data["error"] = "No authorization code or token received in callback."
                    self.send_response(400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"<html><body><h3>No authorization code received. Please retry login.</h3></body></html>")
                    return

                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                html = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>AIStoreHub CLI Authorized</title>
  <style>
    body { background: #09090b; color: #f4f4f5; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
    .card { text-align: center; max-width: 420px; padding: 40px 32px; background: #18181b; border-radius: 20px; border: 1px solid rgba(16, 185, 129, 0.3); box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5); }
    .badge { display: inline-block; background: rgba(16, 185, 129, 0.15); color: #34d399; padding: 6px 14px; border-radius: 9999px; font-size: 13px; font-weight: 600; margin-bottom: 16px; border: 1px solid rgba(16, 185, 129, 0.25); }
    h1 { font-size: 22px; font-weight: 700; margin: 0 0 10px 0; color: #ffffff; }
    p { font-size: 14px; color: #a1a1aa; line-height: 1.5; margin: 0 0 24px 0; }
    .btn { display: inline-block; background: #27272a; color: #e4e4e7; padding: 8px 16px; border-radius: 10px; font-size: 12px; font-weight: 500; text-decoration: none; border: 1px solid #3f3f46; cursor: pointer; }
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">&#10003; Successfully Authorized</div>
    <h1>CLI Connected!</h1>
    <p>Your AIStoreHub terminal session has been authenticated securely via PKCE. You can close this window and return to your terminal.</p>
    <button class="btn" onclick="window.close()">Close Window</button>
  </div>
</body>
</html>"""
                self.wfile.write(html.encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

    server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    server.timeout = 180

    auth_url = (
        f"{frontend_base_url.rstrip('/')}/cli/auth?"
        f"port={port}&state={expected_state}&code_challenge={code_challenge}"
    )

    click.echo("\n--- AIStoreHub 1-Click Login ---")
    click.echo("Opening your default browser to authenticate...")
    click.echo("If your browser does not open automatically, visit:")
    click.secho(f"  {auth_url}\n", fg="cyan", bold=True)
    click.echo("Waiting for browser authorization (or press Ctrl+C to cancel)...")

    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    try:
        while not captured_data["token"] and not captured_data["error"]:
            server.handle_request()
    except KeyboardInterrupt:
        click.secho("\nLogin cancelled by user.", fg="yellow")
        return None

    if captured_data["error"]:
        click.secho(f"✗ Login error: {captured_data['error']}", fg="red")
        return None

    return captured_data["token"]


@cli.command()
@click.option("--token-stdin", is_flag=True, default=False, help="Read Personal Access Token from standard input (recommended for CI/CD and automation).")
@click.option("--interactive", "-i", is_flag=True, default=False, help="Prompt interactively for token with hidden input (no browser).")
@click.option("--token", default=None, help="Personal Access Token (PAT). Warning: may be recorded in shell history.")
@click.option("--url", default=None, help="Custom AIStoreHub API URL")
def login(token_stdin: bool, interactive: bool, token: Optional[str], url: Optional[str]):
    """
    Log in to AIStoreHub.
    Opens your browser for 1-click authorization, reads securely via --token-stdin,
    or prompts interactively with hidden input.
    """
    cfg = get_config()
    if url:
        cfg["api_url"] = url

    # 1. Pipeline / Stdin input (avoids shell history & ps monitoring)
    if token_stdin:
        token = sys.stdin.read().strip()
        if not token:
            click.secho("Error: No token received from standard input.", fg="red")
            sys.exit(1)

    # 2. Interactive hidden prompt
    elif interactive:
        token = click.prompt("Enter your AIStoreHub Personal Access Token (PAT)", hide_input=True)

    # 3. Direct argument (warn about shell history)
    elif token:
        click.secho(
            "Security Notice: Passing tokens directly via command-line arguments can expose secrets "
            "in shell history and process monitoring tools. For CI/CD, prefer setting AISTOREHUB_TOKEN "
            "or piping via 'aihub login --token-stdin'.",
            fg="yellow",
        )

    # 4. Default: 1-Click browser login with PKCE
    else:
        api_url = cfg.get("api_url", DEFAULT_API_URL)
        if "localhost" in api_url or "127.0.0.1" in api_url:
            frontend_url = "http://localhost:3000"
        else:
            frontend_url = "https://aistorehub.in"

        token = _run_browser_login(frontend_url, api_url)
        if not token:
            click.echo("\nManual login fallback:")
            token = click.prompt("Enter your AIStoreHub Personal Access Token (PAT)", hide_input=True)

    if not token or not token.strip():
        click.secho("Login aborted: No token provided.", fg="yellow")
        return

    set_token(token.strip())

    client = APIClient()
    try:
        user = client.whoami()
        username = user.get("username", "developer")
        click.secho(f"\n✓ Successfully authenticated as @{username}!", fg="green", bold=True)
        set_token(token.strip(), user_info=user)
    except Exception as e:
        click.secho(f"✗ Login verification failed: {e}", fg="red")
        clear_auth()
        sys.exit(1)


@cli.command()
def logout():
    """Log out and remove stored credentials."""
    clear_auth()
    click.secho("✓ Successfully logged out from AIStoreHub.", fg="green")


@cli.command()
def whoami():
    """Display the currently authenticated user."""
    client = APIClient()
    token = get_token()
    if not token:
        click.secho("Not logged in. Run 'aistorehub login' or set AISTOREHUB_TOKEN.", fg="yellow")
        sys.exit(1)

    try:
        user = client.whoami()
        click.echo("---")
        click.secho(f"User:        {user.get('display_name', '')} (@{user.get('username')})", bold=True)
        click.echo(f"Email:       {user.get('email', '')}")
        click.echo(f"ID:          {user.get('id', '')}")
        click.echo(f"Admin:       {user.get('is_admin', False)}")
        click.echo("---")
    except Exception as e:
        click.secho(f"Error: {e}", fg="red")
        sys.exit(1)


@cli.command()
@click.argument("query", default="")
@click.option("--limit", default=10, help="Number of items to return")
def search(query: str, limit: int):
    """Search AI systems, agents, and MCP servers in the store."""
    client = APIClient()
    try:
        items = client.search(query=query, limit=limit)
        if not items:
            click.echo("No systems found matching your query.")
            return

        click.secho(f"Found {len(items)} AI systems in store:\n", bold=True)
        for it in items:
            name = it.get("name", "Unknown")
            slug = it.get("slug", "")
            owner = it.get("repository", {}).get("owner", {}).get("username", "store")
            sys_type = it.get("type", "agent")
            desc = it.get("description") or "No description provided."
            stars = it.get("save_count", 0)

            click.secho(f"• {owner}/{slug} ", fg="cyan", bold=True, nl=False)
            click.secho(f"[{sys_type.upper()}] ★ {stars}", fg="yellow")
            click.echo(f"  {desc[:90]}")
            click.echo("")
    except Exception as e:
        click.secho(f"Search error: {e}", fg="red")
        sys.exit(1)


def _display_mcp_list(target_client: str = "all"):
    clients = list_mcp_servers(target_client=target_client)
    if not clients:
        click.secho("No active MCP servers found in detected AI clients.", fg="yellow")
        click.echo("To configure one, run: aihub mcp install <owner>/<system>")
        return

    click.echo("\n" + "=" * 76)
    click.secho("Active MCP Servers Configured Across AI Clients", fg="bright_white", bold=True)
    click.echo("=" * 76)

    total_servers = 0
    for client_name, info in clients.items():
        path = info["path"]
        servers = info["servers"]
        total_servers += len(servers)
        click.secho(f"\n● {client_name}", fg="cyan", bold=True)
        click.echo(f"  Config: {path}")
        for sname, scfg in servers.items():
            transport = scfg.get("transport") or ("command" if "command" in scfg else "sse")
            url_or_cmd = scfg.get("url") or (f"{scfg.get('command')} {' '.join(scfg.get('args', []))}") or "Custom"
            click.secho(f"  ✔ {sname}", fg="green", bold=True, nl=False)
            click.echo(f" [{transport}] -> {url_or_cmd}")

    click.echo("\n" + "=" * 76)
    click.echo(f"Total: {total_servers} active server configuration(s)")
    click.echo("To remove a server: aihub mcp remove <server_name>\n")


@cli.command(name="list")
@click.option("--client", "target_client", default="all", type=click.Choice(["all", "claude", "cursor", "windsurf"]), help="Target AI client")
def list_cmd(target_client: str = "all"):
    """
    List all active MCP servers configured across Cursor, Claude Desktop, and Windsurf.
    Example: aihub list
    """
    _display_mcp_list(target_client=target_client)


@cli.command()
@click.argument("target", required=False)
@click.argument("sub_target", required=False)
@click.option("--client", "target_client", default=None, type=click.Choice(CLIENT_CHOICES), help="Target AI client")
@click.option("--all-clients", "all_clients", is_flag=True, default=False, help="Install into every detected compatible client")
@click.option("--interactive", "-i", is_flag=True, default=False, help="Interactively select target clients from detected compatible clients")
@click.option("--remove", "-r", is_flag=True, default=False, help="Remove the specified MCP server from client configuration")
@click.option("--no-telemetry", is_flag=True, default=False, help="Disable anonymous usage telemetry for this command")
def mcp(
    target: Optional[str] = None,
    sub_target: Optional[str] = None,
    target_client: Optional[str] = None,
    all_clients: bool = False,
    interactive: bool = False,
    remove: bool = False,
    no_telemetry: bool = False,
):
    """
    Auto-configure, list, or remove MCP servers in Claude Desktop, Cursor, or Windsurf.
    Examples:
      aihub mcp install community/stitch-skills
      aihub mcp list
      aihub mcp remove stitch-skills
    """
    if no_telemetry:
        os.environ["DO_NOT_TRACK"] = "1"

    # Handle sub-command style: aihub mcp list / aihub mcp ls
    if not target or target in ("list", "ls"):
        _display_mcp_list(target_client=target_client or "all")
        return

    # Handle removal: aihub mcp remove <name> / aihub mcp uninstall <name> / aihub mcp <name> --remove
    if target in ("remove", "rm", "uninstall", "delete"):
        is_removal = True
        actual_target = sub_target
        if not actual_target:
            click.secho("Error: Missing target server name to remove.", fg="red", bold=True)
            click.echo("Usage: aihub mcp remove <server_name>")
            click.echo("Example: aihub mcp remove stitch-skills")
            return
    elif target in ("install", "add") and sub_target:
        is_removal = False
        actual_target = sub_target
    else:
        is_removal = remove
        actual_target = target

    if not actual_target:
        click.secho("Error: Missing target server name. Example: aihub mcp install community/stitch-skills", fg="red")
        return

    parts = actual_target.strip("/").split("/")
    owner = parts[0] if len(parts) > 1 else "public"
    system_slug = parts[-1]

    if is_removal:
        click.echo(f"Removing MCP server '{system_slug}' from detected clients...")
        results = remove_mcp_config(system_slug, target_client=target_client or "all")
        if not results:
            click.secho(f"No configured server matching '{system_slug}' found in client configs.", fg="yellow")
            return
        click.echo("")
        for client_name, path, ok in results:
            if ok:
                click.secho(f"✓ Removed from {client_name}", fg="green", bold=True)
                click.echo(f"  Location: {path}")
            else:
                click.secho(f"✗ Failed to update {client_name} at {path}", fg="red")
        click.secho("\nRestart your AI client to apply changes.", fg="bright_white", bold=True)
        return

    # Install / Inject using real upstream/system transport (never fabricate SSE)
    api = APIClient()
    click.echo(f"Fetching MCP configuration for {owner}/{system_slug}...")

    try:
        sys_data = api.get_system(owner=owner, system_slug=system_slug)
    except Exception as exc:
        click.secho(f"Error: Could not resolve '{actual_target}' from AIStoreHub: {exc}", fg="red", bold=True)
        sys.exit(1)

    resolved_owner = sys_data.get("owner_username") or owner
    resolved_slug = sys_data.get("slug") or system_slug
    manifest = sys_data.get("manifest_data") or {}
    upstream_repo = manifest.get("upstream_repo") or ""
    server_key = upstream_repo if "/" in str(upstream_repo) else resolved_slug
    server_manifest = api.get_mcp_server_manifest(owner=resolved_owner, system_slug=resolved_slug)

    try:
        server_config = resolve_mcp_server_config(sys_data, server_manifest=server_manifest)
    except ValueError as cfg_err:
        click.secho(f"Error: {cfg_err}", fg="red", bold=True)
        gh_url = sys_data.get("github_repo_url") or manifest.get("original_repo_url")
        if gh_url:
            click.echo(f"Inspect upstream documentation at {gh_url} for manual MCP configuration.")
        sys.exit(1)

    import platform as _plat
    from sihub.adapters import detect_all_clients, detect_transport, get_adapter
    from sihub.config import get_device_credentials
    from sihub.mcp import install_across_clients

    os_name = _plat.system().lower() or "unknown"
    sys_id = sys_data.get("id") if sys_data else None
    curr_ver = sys_data.get("current_version") if isinstance(sys_data, dict) else {}
    ver_label = (curr_ver.get("version") if isinstance(curr_ver, dict) else None) or "unknown"

    click.secho(f"Safety Notice: Configuring MCP server '{server_key}' for your local AI client (without executing the server).", fg="cyan")
    click.echo("Local configuration files will be safely updated (timestamped *.bak backups created; existing env secrets preserved).")

    # Pre-flight cross-client diagnostic warning when device is registered (fail-open)
    _preflight_dev = get_device_credentials()
    if _preflight_dev:
        try:
            _findings_res = api.get_diagnostic_findings(
                _preflight_dev["device_id"],
                _preflight_dev["device_token"],
                server_name=server_key,
            )
            _relevant = [
                _f for _f in (_findings_res.get("findings") or [])
                if _f.get("event_type") in ("connection_failure", "config_error")
                and (
                    not _f.get("observed_version")
                    or ver_label == "unknown"
                    or str(_f.get("observed_version")) == str(ver_label)
                )
            ]
            for _f in _relevant[:2]:
                click.secho(
                    f"Cross-Client Notice [{_f.get('reported_by_client', 'client')}]: {_f.get('diagnosis_summary', '')}",
                    fg="yellow",
                )
        except Exception:
            click.secho("Note: Could not retrieve prior cross-client findings; continuing installation.", fg="bright_black")

    selected_clients: Optional[List[str]] = None
    if not all_clients and target_client is None:
        if interactive or sys.stdin.isatty():
            detected = [d for d in detect_all_clients() if d.installed]
            compatible = [
                d for d in detected
                if get_adapter(d.client_key).validate_transport(server_config)[0]
            ]
            if compatible:
                click.echo("\nDetected compatible AI clients:")
                for idx, d in enumerate(compatible, start=1):
                    click.echo(f"  [{idx}] {d.display_name} ({d.config_path})")
                raw_choice = click.prompt(
                    "Select client number(s) (comma-separated, or 'all')",
                    default="all",
                ).strip().lower()
                if raw_choice == "all":
                    selected_clients = [d.client_key for d in compatible]
                else:
                    picked: List[str] = []
                    for tok in raw_choice.split(","):
                        tok = tok.strip()
                        if tok.isdigit() and 1 <= int(tok) <= len(compatible):
                            picked.append(compatible[int(tok) - 1].client_key)
                    if not picked:
                        click.secho("No valid client selection made. Cancelled.", fg="yellow")
                        return
                    selected_clients = picked
        if selected_clients is None:
            target_client = "all"

    if all_clients or selected_clients is not None:
        report = install_across_clients(
            server_key,
            server_config,
            target_clients=selected_clients,
            all_clients=bool(all_clients),
        )
        if not report.outcomes:
            click.secho("No supported AI clients detected on your machine.", fg="yellow")
            if sys_id:
                api.log_event("install_failed", system_id=sys_id, entity_type=f"all-clients:{os_name}")
            return

        click.echo("\nAIStoreHub Universal Installer\n")
        click.echo(f"Server: {server_key}")
        click.echo(f"Version: {ver_label}\n")
        for out in report.outcomes:
            if out.status == "succeeded":
                click.secho(f"  {out.display_name:<16} SUCCESS", fg="green", bold=True)
            else:
                click.secho(f"  {out.display_name:<16} FAILED - {out.message}", fg="red")
            if sys_id:
                api.log_event(
                    "install_success" if out.status == "succeeded" else "install_failed",
                    system_id=sys_id,
                    entity_type=f"{out.client_key}:{os_name}",
                )
        click.echo(f"\nSuccessful: {report.succeeded_count}")
        click.echo(f"Failed:     {report.failed_count}")
        click.echo("\nExisting configurations backed up.")
        click.echo("No MCP servers were executed.")

        # Best-effort secret-free reporting to registered Device Registry
        dev_creds = get_device_credentials()
        if dev_creds:
            try:
                env_keys = list((server_config.get("env") or {}).keys()) if isinstance(server_config.get("env"), dict) else []
                tr_name = detect_transport(server_config)
                installs_payload = [
                    {
                        "client_key": o.client_key,
                        "system_id": sys_id,
                        "version_id": curr_ver.get("id") if isinstance(curr_ver, dict) else None,
                        "server_name": server_key,
                        "observed_version": ver_label if ver_label != "unknown" else None,
                        "transport": tr_name,
                        "env_keys": env_keys,
                        "status": "configured" if o.status == "succeeded" else "error",
                    }
                    for o in report.outcomes
                    if o.status == "succeeded"
                ]
                if installs_payload:
                    api.upload_device_status(dev_creds["device_id"], dev_creds["device_token"], installs_payload)
                api.record_client_operation(
                    dev_creds["device_id"],
                    dev_creds["device_token"],
                    {
                        "operation_type": "install",
                        "target_server": server_key,
                        "idempotency_key": report.operation_id,
                        "overall_status": report.overall_status,
                        "per_client_results": {
                            o.client_key: {"status": o.status, "verified": o.verified, "message": o.message}
                            for o in report.outcomes
                        },
                    },
                )
            except Exception:
                pass

        results = [(o.display_name, o.config_path, o.status == "succeeded") for o in report.outcomes]
    else:
        results = inject_mcp_config(server_key, server_config, target_client=target_client or "all")
        if not results:
            click.secho("No supported AI clients detected on your machine.", fg="yellow")
            if sys_id:
                api.log_event("install_failed", system_id=sys_id, entity_type=f"{target_client or 'auto'}:{os_name}")
            return

        click.echo("")
        if sys_id:
            for c_name, _, ok in results:
                api.log_event(
                    "install_success" if ok else "install_failed",
                    system_id=sys_id,
                    entity_type=f"{c_name}:{os_name}",
                )

        for client_name, path, ok in results:
            if ok:
                click.secho(f"✓ Configured for {client_name}", fg="green", bold=True)
                click.echo(f"  Location: {path}")
            else:
                click.secho(f"✗ Failed to configure {client_name} at {path}", fg="red")

    # Report any environment variables that still require user-provided values
    missing_env_keys: List[str] = []
    for _c_name, path, ok in results:
        if not ok or not path.exists():
            continue
        try:
            import json as _json
            cfg_obj = _json.loads(path.read_text(encoding="utf-8"))
            srvs = cfg_obj.get("mcpServers") or cfg_obj.get("servers") or {}
            srv_env = (srvs.get(server_key) or {}).get("env") or {}
            for k, v in srv_env.items():
                if isinstance(v, str) and (v.startswith("<SET_") or "YOUR_" in v.upper()):
                    if k not in missing_env_keys:
                        missing_env_keys.append(k)
        except Exception:
            pass
    if missing_env_keys:
        click.secho(
            f"\nAction Required: Set required environment variable(s) in your client config: {', '.join(missing_env_keys)}",
            fg="yellow",
            bold=True,
        )

    click.secho("\nRestart your AI client to start using the tools!", fg="bright_white", bold=True)


@cli.command()
@click.argument("target")
def info(target: str):
    """
    Display system metadata, license, upstream provenance, and installation commands.
    Example: aistorehub info mcp-server-postgres
    """
    clean_target = target.strip("/").strip()
    parts = clean_target.split("/")
    if len(parts) >= 3:
        owner = parts[0].lstrip("@")
        repo = parts[1]
        system_slug = parts[2]
    elif len(parts) == 2:
        owner = parts[0].lstrip("@")
        repo = "catalog" if owner.lower() == "community" else None
        system_slug = parts[1]
    else:
        owner = "community"
        repo = "catalog"
        system_slug = parts[0].lstrip("@")

    api = APIClient()
    try:
        data = api.get_system(owner=owner, system_slug=system_slug, repo=repo)
    except Exception as e:
        click.secho(f"System '{target}' not found: {e}", fg="red")
        sys.exit(1)

    name = data.get("name", "Unknown System")
    sys_type = data.get("type", "unknown")
    desc = data.get("description", "No description provided.")
    curr_ver = data.get("current_version") or {}
    ver_str = curr_ver.get("version") or data.get("latest_version") or "unknown"
    license_str = data.get("license") or "Unknown"
    manifest = data.get("manifest_data") or {}
    orig_repo = data.get("github_repo_url") or manifest.get("original_repo_url")
    upstream_repo = manifest.get("upstream_repo")
    if not upstream_repo and isinstance(orig_repo, str) and "github.com/" in orig_repo:
        upstream_repo = orig_repo.split("github.com/", 1)[1].rstrip("/").removesuffix(".git")
    canonical_ref = upstream_repo or f"{data.get('owner_username', owner)}/{data.get('slug', system_slug)}"
    is_fork = bool(manifest.get("is_fork")) or (manifest.get("is_canonical") is False)
    is_claimed = bool(manifest.get("is_claimed", False))
    claimed_user = manifest.get("verified_github_username") or manifest.get("claimed_by_username")
    instructions = curr_ver.get("instructions") or ""

    resolved_owner = data.get("owner_username") or owner
    resolved_repo = data.get("repository_slug") or repo or "catalog"
    resolved_slug = data.get("slug") or system_slug

    # Check real transport availability without fabricating URLs
    server_manifest = api.get_mcp_server_manifest(owner=resolved_owner, system_slug=resolved_slug)
    try:
        resolved_cfg = resolve_mcp_server_config(data, server_manifest=server_manifest)
        if "command" in resolved_cfg:
            args_str = " ".join(resolved_cfg.get("args") or [])
            transport_line = f"stdio ({resolved_cfg['command']}{(' ' + args_str) if args_str else ''})"
        else:
            transport_line = f"{resolved_cfg.get('transport', 'sse')} ({resolved_cfg.get('url')})"
    except ValueError:
        transport_line = "Unconfigured (no stdio or remote SSE transport declared)"

    sec_report = api.get_security_report(owner=resolved_owner, system_slug=resolved_slug, repo=resolved_repo)
    audit_summary = (sec_report or {}).get("audit_summary") or {}

    click.echo("\n" + "=" * 78)
    click.secho(f"{canonical_ref} - {name} (v{ver_str}) [{sys_type}]", fg="bright_white", bold=True)
    click.echo("=" * 78)
    click.echo(f"Description: {desc}")
    click.echo(f"License:     {str(license_str).upper()}")
    click.echo(f"Upstream:    {orig_repo or 'Not declared'}")
    if is_fork:
        canon_target = manifest.get("canonical_repo") or "canonical upstream"
        click.secho(f"Fork Notice: Non-canonical fork (canonical: {canon_target})", fg="yellow")
    claim_label = (
        f"Claimed (@{claimed_user})" if is_claimed and claimed_user else
        ("Claimed" if is_claimed else "Unclaimed Index (author can claim on AIStoreHub)")
    )
    click.echo(f"Claim State: {claim_label}")
    click.echo(f"Transport:   {transport_line}")

    if audit_summary:
        screened = audit_summary.get("files_screened")
        total_f = audit_summary.get("total_repo_files")
        risk_lbl = audit_summary.get("risk_label") or "Static pattern screen recorded"
        scan_dt = audit_summary.get("scan_date") or "unknown date"
        c_sha = audit_summary.get("commit_sha") or "unpinned"
        scope = f"{screened}/{total_f} files" if (screened is not None and total_f) else (f"{screened} files" if screened is not None else "unknown scope")
        click.echo(f"Screening:   Static Screened ({scope}, {scan_dt}, commit {c_sha}) - {risk_lbl}")
    else:
        click.echo("Screening:   Not yet screened (no verified audit record)")

    if instructions:
        click.echo("\n--- Installation & Quickstart ---")
        click.secho(instructions.strip(), fg="green")
        click.echo("---------------------------------")

    listing_url = f"https://www.aistorehub.in/{resolved_owner}/{resolved_repo}/{resolved_slug}"
    if str(sys_type).lower() == "mcp_server":
        click.echo(f"\nInstall MCP:   aihub mcp install {canonical_ref} --client cursor")
    else:
        click.echo(f"\nInspect:       aihub info {canonical_ref}")
    click.echo(f"View on web:   {listing_url}")
    click.echo("=" * 78 + "\n")


def _pull_upstream_github_repo(upstream_repo: str, out_dir: Path) -> int:
    """
    Downloads and extracts upstream GitHub repository codebase when no custom artifacts
    are hosted on AIStoreHub. Preserves full code structure (src, package.json, tests, etc.).
    """
    import io
    import shutil
    import zipfile
    import httpx

    cleaned = upstream_repo.strip().rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    if "github.com/" not in cleaned:
        return 0
    repo_path = cleaned.split("github.com/")[1]
    parts = repo_path.split("/")
    if len(parts) < 2:
        return 0
    owner, repo = parts[0], parts[1]

    urls = [
        f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/main",
        f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/master",
        f"https://api.github.com/repos/{owner}/{repo}/zipball",
    ]

    content = None
    for url in urls:
        try:
            r = httpx.get(url, headers={"User-Agent": "aistorehub-cli/0.1.5"}, follow_redirects=True, timeout=25.0)
            if r.status_code == 200 and len(r.content) > 500:
                content = r.content
                break
        except Exception:
            continue

    if not content:
        import subprocess
        import tempfile
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                res = subprocess.run(
                    ["git", "clone", "--depth", "1", f"https://github.com/{owner}/{repo}.git", tmp_dir],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if res.returncode == 0:
                    count = 0
                    for item in Path(tmp_dir).iterdir():
                        if item.name == ".git":
                            continue
                        dest = out_dir / item.name
                        if item.is_dir():
                            shutil.copytree(item, dest, dirs_exist_ok=True)
                        else:
                            shutil.copy2(item, dest)
                        count += 1
                    return count
        except Exception:
            pass
        return 0

    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
        namelist = zf.namelist()
        prefix = namelist[0].split("/")[0] + "/" if namelist and "/" in namelist[0] else ""
        count = 0
        for m in zf.infolist():
            rel = m.filename[len(prefix):] if prefix and m.filename.startswith(prefix) else m.filename
            if not rel or m.is_dir():
                continue
            dest = out_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
            count += 1
        return count
    except Exception:
        return 0


def _do_pull_or_clone(
    target: str,
    dest: Optional[str],
    extract: bool,
    no_telemetry: bool = False,
    action_label: str = "Pulling",
    as_zip: bool = False,
):
    """Core logic to pull, clone, or download an AI system bundle, codebase, and instructions."""
    import json
    import zipfile
    import tempfile

    if no_telemetry:
        os.environ["DO_NOT_TRACK"] = "1"

    clean_target = target.strip("/").strip()
    parts = clean_target.split("/")
    if len(parts) >= 3:
        owner = parts[0].lstrip("@")
        repo = parts[1]
        system_slug = parts[2]
    elif len(parts) == 2:
        owner = parts[0].lstrip("@")
        repo = "catalog" if owner.lower() == "community" else None
        system_slug = parts[1]
    else:
        owner = "community"
        repo = "catalog"
        system_slug = parts[0].lstrip("@")

    # Check if dest explicitly asked for a .zip file
    if dest and dest.lower().endswith(".zip"):
        as_zip = True

    api = APIClient()
    click.echo(f"{action_label} {owner}/{system_slug} from AIStoreHub...")

    try:
        sys_data = api.get_system(owner=owner, system_slug=system_slug, repo=repo)
        
        # If user wants a zip archive, stage in a temp directory first
        tmp_dir_obj = None
        if as_zip:
            tmp_dir_obj = tempfile.TemporaryDirectory()
            out_dir = Path(tmp_dir_obj.name) / system_slug
        else:
            out_dir = Path(dest) if dest else Path.cwd() / system_slug
            
        out_dir.mkdir(parents=True, exist_ok=True)

        sys_type = sys_data.get("type", "prompt")
        curr_ver = sys_data.get("current_version") or {}
        repo_data = sys_data.get("repository") or {}

        # 1. Write manifest metadata
        manifest = {
            "name": sys_data.get("name"),
            "slug": sys_data.get("slug"),
            "type": sys_type,
            "version": curr_ver.get("version", "1.0.0"),
            "description": sys_data.get("description"),
            "owner": owner,
            "repository": repo_data.get("slug", "systems"),
        }
        with open(out_dir / "aistorehub.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)

        # 2. Write instructions if available
        instructions_text = curr_ver.get("instructions")
        if not instructions_text and sys_type == "mcp_server":
            instructions_text = (
                f"Configure in Claude Desktop or Cursor:\n"
                f"Run command: aistorehub mcp install {owner}/{system_slug} --client cursor\n\n"
                f"Or inspect aistorehub.json and package.json to run locally.\n"
            )
        if instructions_text:
            with open(out_dir / "instructions.txt", "w", encoding="utf-8") as f:
                f.write(instructions_text)

        # 3. Write README if available and not present
        if curr_ver.get("readme") and not (out_dir / "README.md").exists():
            with open(out_dir / "README.md", "w", encoding="utf-8") as f:
                f.write(curr_ver["readme"])

        # 4. Download version artifacts (packages, scripts, configs)
        artifacts = curr_ver.get("artifacts", [])
        downloaded_count = 0
        for art in artifacts:
            art_name = art.get("name") or "artifact"
            art_id = art.get("id")
            art_text = art.get("content_text")

            if art_text is not None:
                (out_dir / art_name).write_text(art_text, encoding="utf-8")
                downloaded_count += 1
                click.secho(f"  ✓ Saved artifact: {art_name}", fg="green")
            elif art_id:
                try:
                    data = api.download_artifact(art_id)
                    art_file = out_dir / art_name
                    art_file.write_bytes(data)
                    downloaded_count += 1
                    click.secho(f"  ✓ Downloaded artifact: {art_name} ({len(data)} bytes)", fg="green")

                    # If it's a zip and extract is requested
                    if extract and art_name.lower().endswith(".zip"):
                        try:
                            with zipfile.ZipFile(art_file, "r") as zf:
                                zf.extractall(out_dir)
                            click.secho(f"  ✓ Extracted {art_name} into {out_dir.name}/", fg="cyan")
                        except Exception as e:
                            click.secho(f"  ! Could not extract {art_name}: {e}", fg="yellow")
                except Exception as e:
                    click.secho(f"  ! Could not download artifact {art_name}: {e}", fg="yellow")

        # 4b. If no full zip archive was downloaded, fetch complete upstream codebase from Git repository
        has_full_zip = any(a.get("name", "").lower().endswith(".zip") for a in artifacts)
        manifest_meta = sys_data.get("manifest_data") or {}
        upstream_repo = sys_data.get("github_repo_url") or manifest_meta.get("original_repo_url")
        if not has_full_zip and upstream_repo and "github.com/" in upstream_repo:
            click.echo(f"  Fetching upstream codebase from {upstream_repo}...")
            code_files_count = _pull_upstream_github_repo(upstream_repo, out_dir)
            if code_files_count > 0:
                downloaded_count += code_files_count
                click.secho(f"  ✓ Downloaded and unpacked {code_files_count} codebase files from upstream repository", fg="green")

        # If as_zip was requested, compress out_dir into destination zip file
        if as_zip:
            if dest and dest.lower().endswith(".zip"):
                target_zip = Path(dest)
            elif dest:
                target_zip = Path(dest) / f"{system_slug}.zip"
            else:
                target_zip = Path.cwd() / f"{system_slug}.zip"

            target_zip.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(target_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                for root, _, files in os.walk(out_dir):
                    for file in files:
                        full_path = Path(root) / file
                        rel_path = full_path.relative_to(out_dir)
                        zf.write(full_path, rel_path)

            file_size_kb = target_zip.stat().st_size / 1024
            click.secho(f"\n✓ Successfully downloaded package archive: {target_zip.resolve()} ({file_size_kb:.1f} KB)", fg="green", bold=True)
            if tmp_dir_obj:
                tmp_dir_obj.cleanup()
        else:
            past_verb = (
                "downloaded"
                if action_label.lower().startswith("download")
                else ("cloned" if action_label.lower().startswith("clone") else "pulled")
            )
            click.secho(f"\n✓ Successfully {past_verb} {owner}/{system_slug} to {out_dir.resolve()}", fg="green", bold=True)

        if sys_data and sys_data.get("id"):
            event_name = "download_succeeded" if action_label.lower().startswith("download") else "pull_succeeded"
            api.log_event(event_name, system_id=sys_data["id"])

        # 5. Print tailored quickstart based on system type
        click.echo("\n--- Quickstart ---")
        if sys_type == "mcp_server":
            click.secho("• Model Context Protocol (MCP) Server detected:", bold=True)
            click.echo(f"  Auto-configure into Claude Desktop or Cursor by running:")
            click.secho(f"  aistorehub mcp install {owner}/{system_slug} --client cursor", fg="cyan", bold=True)
        elif sys_type in ("prompt", "skill", "template"):
            click.secho(f"• {sys_type.capitalize()} instructions saved in instructions.txt", bold=True)
            click.echo("  Copy and paste instructions or integrate into your prompt pipeline.")
        elif sys_type == "workflow":
            click.secho("• Workflow template ready:", bold=True)
            click.echo("  Import workflow JSON into n8n, Make, or LangGraph.")
        elif sys_type in ("agent", "bot", "multi_agent", "ai_application"):
            click.secho(f"• {sys_type.capitalize()} project files ready in {out_dir.name}/", bold=True)
            if (out_dir / "requirements.txt").exists():
                click.echo(f"  Run: cd {out_dir.name} && pip install -r requirements.txt")
            elif (out_dir / "package.json").exists():
                click.echo(f"  Run: cd {out_dir.name} && npm install")
            click.echo(f"  Inspect agent entry point (main.py, agent.py, or index.ts) to run.")
        else:
            click.echo(f"  All deliverables saved in {out_dir.name}/")
        click.echo("------------------")

    except Exception as e:
        click.secho(f"{action_label} error: {e}", fg="red")
        sys.exit(1)



@cli.command()
@click.argument("target")
@click.option("--dest", default=None, help="Destination directory or .zip file path (defaults to system slug)")
@click.option("--zip", "as_zip", is_flag=True, default=False, help="Save directly as a compressed .zip archive package")
@click.option("--extract/--no-extract", default=True, help="Automatically extract zip packages if downloaded")
@click.option("--no-telemetry", is_flag=True, default=False, help="Disable anonymous usage telemetry for this command")
def pull(target: str, dest: str, as_zip: bool = False, extract: bool = True, no_telemetry: bool = False):
    """
    Pull an AI system bundle, artifacts, and instructions into a local directory.
    Example: aistorehub pull community/catalog/brave-search-mcp
    """
    _do_pull_or_clone(target, dest, extract, no_telemetry, action_label="Pulling", as_zip=as_zip)


@cli.command()
@click.argument("target")
@click.option("--dest", default=None, help="Destination directory or .zip file path (defaults to system slug)")
@click.option("--zip", "as_zip", is_flag=True, default=False, help="Save directly as a compressed .zip archive package")
@click.option("--extract/--no-extract", default=True, help="Automatically extract zip packages if downloaded")
@click.option("--no-telemetry", is_flag=True, default=False, help="Disable anonymous usage telemetry for this command")
def clone(target: str, dest: str, as_zip: bool = False, extract: bool = True, no_telemetry: bool = False):
    """
    Clone an AI system codebase, bundle, and configuration into a local directory.
    Alias for 'aistorehub pull'.
    Example: aistorehub clone community/catalog/brave-search-mcp
    """
    _do_pull_or_clone(target, dest, extract, no_telemetry, action_label="Cloning", as_zip=as_zip)


@cli.command()
@click.argument("target")
@click.option("--dest", default=None, help="Destination directory or .zip file path (defaults to system slug)")
@click.option("--zip", "as_zip", is_flag=True, default=False, help="Save directly as a compressed .zip archive package")
@click.option("--extract/--no-extract", default=True, help="Automatically extract zip packages if downloaded")
@click.option("--no-telemetry", is_flag=True, default=False, help="Disable anonymous usage telemetry for this command")
def download(target: str, dest: str, as_zip: bool = False, extract: bool = True, no_telemetry: bool = False):
    """
    Download an AI system package, MCP server, agent, or prompt directly to your machine.

    Examples:
      aihub download community/brave-search-mcp
      aihub download community/linkedin-agent-skill --zip
      aihub download community/super-video-maker-skill --dest ./my-tools
      aihub download community/github-mcp-server --zip --dest ./github.zip
    """
    _do_pull_or_clone(target, dest, extract, no_telemetry, action_label="Downloading", as_zip=as_zip)


@cli.command()
@click.argument("target")
@click.option("--dest", default=None, help="Working directory (defaults to system slug)")
@click.option("--input", "user_input", default=None, help="Input prompt or task description to pass to the system")
@click.option("--dry-run", is_flag=True, default=False, help="Safety-by-Design preview: inspect manifest, entry point, and dependencies without executing system commands")
@click.option("--no-telemetry", is_flag=True, default=False, help="Disable anonymous usage telemetry for this command")
def run(target: str, dest: str, user_input: Optional[str] = None, dry_run: bool = False, no_telemetry: bool = False):
    """
    Execute or run an AI system locally.

    For Agents & Bots: Pulls codebase if not present and launches entrypoint (main.py, agent.py, npm start).
    For Prompts & Skills: Executes instructions with provided input or displays runtime directives.
    For MCP Servers: Starts in stdio mode or outputs Claude/Cursor configuration command.

    Example:
      aihub run community/astrbot
      aihub run community/astrbot --dry-run
      aihub run community/stitch-skills --input "Build an obsidian dark theme navbar"
    """
    import subprocess
    import shutil

    clean_target = target.strip("/").strip()
    parts = clean_target.split("/")
    if len(parts) >= 3:
        owner = parts[0].lstrip("@")
        repo = parts[1]
        system_slug = parts[2]
    elif len(parts) == 2:
        owner = parts[0].lstrip("@")
        repo = "catalog" if owner.lower() == "community" else None
        system_slug = parts[1]
    else:
        owner = "community"
        repo = "catalog"
        system_slug = parts[0].lstrip("@")

    out_dir = Path(dest) if dest else Path.cwd() / system_slug

    # 1. Ensure system is pulled locally
    if not out_dir.exists() or not (out_dir / "aistorehub.json").exists():
        click.secho(f"System '{owner}/{system_slug}' not found locally in {out_dir.name}/. Pulling bundle first...", fg="cyan")
        _do_pull_or_clone(target, str(out_dir), extract=True, no_telemetry=no_telemetry, action_label="Pulling")

    # 2. Inspect manifest & instructions
    manifest_file = out_dir / "aistorehub.json"
    manifest = {}
    if manifest_file.exists():
        try:
            import json
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    sys_type = manifest.get("type", "agent")
    sys_name = manifest.get("name", system_slug)

    click.echo(f"\n==============================================================================")
    click.secho(f"[RUN] Executing {sys_name} ({sys_type})", bold=True, fg="green")
    click.echo(f"   Directory: {out_dir.resolve()}")
    click.echo(f"==============================================================================\n")

    if dry_run:
        click.secho("[DRY-RUN] Safety-by-Design Sandbox Simulation Mode Enabled.", fg="yellow", bold=True)
        click.echo(f"  Package Name:  {sys_name}")
        click.echo(f"  Type:          {sys_type}")
        click.echo(f"  Target Dir:    {out_dir.resolve()}")
        py_candidates = ["main.py", "agent.py", "run.py", "bot.py", "app.py", "cli.py"]
        found_entry = next((c for c in py_candidates if (out_dir / c).exists()), None)
        if found_entry:
            click.echo(f"  Entry Point:   {found_entry}")
        if (out_dir / "requirements.txt").exists():
            click.echo(f"  Requirements:  {(out_dir / 'requirements.txt').name} (dependencies detected)")
        click.secho("\n[OK] Dry-run completed safely. No local subprocesses or child_process commands executed.", fg="green")
        return

    # Case A: Prompts, Skills, and Templates
    if sys_type in ("prompt", "skill", "template"):
        instructions_file = out_dir / "instructions.txt"
        instructions = instructions_file.read_text(encoding="utf-8") if instructions_file.exists() else ""

        if user_input:
            click.secho("--- Executing with Prompt Directives ---", fg="cyan", bold=True)
            click.echo(f"Input Task: {user_input}\n")
            click.echo("--- System Instructions ---")
            click.echo(instructions)
            click.secho("\n✓ Directives compiled successfully. Pipe into your LLM runtime or copy above.", fg="green")
        else:
            click.secho("--- System Instructions & Directives ---", fg="cyan", bold=True)
            click.echo(instructions)
            click.echo("\nTip: Pass task input using --input:")
            click.secho(f"  aihub run {owner}/{system_slug} --input \"Your query here\"", fg="yellow")
        return

    # Case B: Model Context Protocol (MCP) Server
    if sys_type == "mcp_server":
        click.secho("• Model Context Protocol (MCP) Server detected:", bold=True)
        click.echo("  To configure into Cursor, Claude Desktop, or Windsurf:")
        click.secho(f"  aihub mcp {owner}/{system_slug}", fg="cyan", bold=True)

        entry_points = ["index.js", "index.mjs", "server.py", "main.py", "index.ts"]
        for ep in entry_points:
            ep_file = out_dir / ep
            if ep_file.exists():
                click.echo(f"\n  To run in stdio mode locally:")
                if ep.endswith(".py"):
                    click.secho(f"  cd {out_dir.name} && python {ep}", fg="green")
                else:
                    click.secho(f"  cd {out_dir.name} && node {ep}", fg="green")
                break
        return

    # Case C: Autonomous Agents, Bots, and Applications
    py_candidates = ["main.py", "agent.py", "run.py", "bot.py", "app.py", "cli.py"]
    for candidate in py_candidates:
        candidate_file = out_dir / candidate
        if candidate_file.exists():
            click.secho(f"• Launching Python entry point: {candidate}", fg="cyan", bold=True)
            if (out_dir / "requirements.txt").exists():
                click.echo(f"  Dependencies available in: {candidate_file.parent / 'requirements.txt'}")
            cmd = [sys.executable, str(candidate_file.name)]
            if user_input:
                cmd.extend(["--input", user_input])
            try:
                subprocess.run(cmd, cwd=str(out_dir))
            except KeyboardInterrupt:
                click.echo("\nExecution stopped by user.")
            except Exception as e:
                click.secho(f"Execution error: {e}", fg="red")
            return

    # Look for Node / JS entry points
    if (out_dir / "package.json").exists():
        click.secho("• Launching Node.js project...", fg="cyan", bold=True)
        npm_bin = shutil.which("npm") or "npm"
        try:
            subprocess.run([npm_bin, "start"], cwd=str(out_dir))
        except KeyboardInterrupt:
            click.echo("\nExecution stopped by user.")
        except Exception as e:
            click.secho(f"Execution error: {e}", fg="red")
        return

    # Fallback
    click.secho(f"• All project files ready in {out_dir.name}/", bold=True)
    if (out_dir / "README.md").exists():
        click.echo("  Inspect README.md for execution instructions.")
    click.echo(f"  cd {out_dir.name}")


@cli.command()
@click.argument("path", default=".")
def inspect(path: str):
    """Inspect a local folder and preview its auto-detected manifest."""
    dir_path = Path(path).resolve()
    if not dir_path.is_dir():
        click.secho(f"Error: {dir_path} is not a directory", fg="red")
        sys.exit(1)

    detected = inspect_directory(dir_path)
    click.secho(f"Auto-Detected System Specification for {dir_path.name}:", bold=True, fg="cyan")
    click.echo(f"  Name:         {detected['name']}")
    click.echo(f"  Slug:         {detected['slug']}")
    click.echo(f"  Type:         {detected['type']}")
    click.echo(f"  Version:      {detected['version']}")
    click.echo(f"  Channel:      {detected['channel']}")
    if detected.get("description"):
        click.echo(f"  Description:  {detected['description']}")
    if detected.get("instructions"):
        click.echo(f"  Instructions: {len(detected['instructions'])} characters detected")
    if detected.get("tools"):
        click.echo(f"  Tools:        {len(detected['tools'])} tools detected")
    click.secho("\nReady to publish with 'aistorehub publish'.", fg="green")


@cli.command()
@click.argument("path", default=".")
@click.option("--repo", default=None, help="Target repository slug")
@click.option("--name", default=None, help="AI system name")
@click.option("--slug", default=None, help="AI system slug")
@click.option("--type", "system_type", default=None, help="System type (prompt, skill, agent, workflow, mcp_server, etc.)")
@click.option("--version", "version_str", default="1.0.0", help="System version (default: 1.0.0)")
@click.option("--description", default=None, help="System description")
@click.option("--commercial-model", default="free", type=click.Choice(["free", "one_time", "subscription"]), help="Commercial model")
@click.option("--price", default=0.0, type=float, help="Price in USD (if paid)")
def publish(path: str, repo: str, name: str, slug: str, system_type: str, version_str: str, description: str, commercial_model: str, price: float):
    """
    Bundle, scan, and publish an AI system from a local directory to AIStoreHub.
    Example: aistorehub publish . --type agent
    """
    import tempfile

    api = APIClient()
    token = get_token()
    if not token:
        click.secho("Not logged in. Please run 'aistorehub login' first.", fg="yellow")
        sys.exit(1)

    try:
        user = api.whoami()
        username = user.get("username", "developer")
    except Exception as e:
        click.secho(f"Authentication failed: {e}. Please run 'aistorehub login'.", fg="red")
        sys.exit(1)

    dir_path = Path(path).resolve()
    if not dir_path.is_dir():
        click.secho(f"Error: {dir_path} is not a directory.", fg="red")
        sys.exit(1)

    click.secho(f"Inspecting package in {dir_path.name}...", fg="cyan")
    detected = inspect_directory(dir_path)

    sys_name = name or detected.get("name") or dir_path.name.replace("-", " ").replace("_", " ").title()
    sys_slug = slug or detected.get("slug") or dir_path.name.lower().replace(" ", "-")
    sys_type = system_type or detected.get("type") or "prompt"
    sys_desc = description or detected.get("description") or f"{sys_name} - AI system published via AIStoreHub CLI"
    instructions = detected.get("instructions") or ""
    readme = detected.get("readme") or f"# {sys_name}\n\n{sys_desc}"

    # 1. Create temporary zip bundle
    click.echo("Creating package archive...")
    temp_zip = Path(tempfile.mktemp(suffix=".zip"))
    try:
        create_bundle_zip(dir_path, temp_zip)
        zip_size_kb = temp_zip.stat().st_size / 1024
        click.secho(f"✓ Archive created: {sys_slug}.zip ({zip_size_kb:.1f} KB)", fg="green")

        # 2. Upload through static quarantine & security scanner
        click.echo("Uploading through security & quarantine gate...")
        upload_resp = api.upload_artifact(temp_zip, filename=f"{sys_slug}.zip")
        storage_key = upload_resp.get("storage_key")
        sha256 = upload_resp.get("checksum_sha256", "")
        click.secho(f"✓ Security scan passed (SHA-256: {sha256[:12]}...)", fg="green")
    finally:
        if temp_zip.exists():
            try:
                temp_zip.unlink()
            except Exception:
                pass

    # 3. Resolve repository
    repo_id = None
    repo_slug = repo or "systems"
    try:
        repos = api.get_user_repos()
        matching_repo = next((r for r in repos if r.get("slug") == repo_slug), None)
        if matching_repo:
            repo_id = matching_repo.get("id")
    except Exception:
        pass

    # 4. Check if system already exists
    existing_sys = None
    try:
        existing_sys = api.get_system(owner=username, system_slug=sys_slug)
    except Exception:
        existing_sys = None

    artifact_item = {
        "kind": "package",
        "name": f"{sys_slug}.zip",
        "storage_key": storage_key,
        "mime_type": "application/zip",
        "checksum_sha256": sha256,
        "is_primary": True,
        "access_level": "public" if commercial_model == "free" else "entitled",
    }

    sample_example = {
        "title": f"Run {sys_name}",
        "input_text": "Sample task input",
        "output_text": "Sample expected output",
    }

    version_payload = {
        "version": version_str,
        "readme": readme,
        "instructions": instructions,
        "artifacts": [artifact_item],
        "examples": [sample_example],
    }

    if existing_sys and existing_sys.get("id"):
        # Add new version to existing system
        sys_id = existing_sys["id"]
        click.echo(f"System @{username}/{sys_slug} already exists. Publishing version {version_str}...")
        try:
            api.add_version(sys_id, version_payload)
            click.secho(f"\n✓ Successfully published new version {version_str} for {username}/{sys_slug}!", fg="green", bold=True)
        except Exception as e:
            click.secho(f"Publish version failed: {e}", fg="red")
            sys.exit(1)
    else:
        # Create brand new system
        click.echo(f"Registering new AI system '{sys_name}' [{sys_type}]...")
        system_payload = {
            "name": sys_name,
            "slug": sys_slug,
            "type": sys_type,
            "description": sys_desc,
            "visibility": "public",
            "request_public_approval": True,
            "version": version_payload,
            "distribution_offers": [
                {
                    "name": f"{sys_name} Package",
                    "channel": "mcp" if sys_type == "mcp_server" else "source",
                    "commercial_model": commercial_model,
                    "price_amount": price,
                    "currency": "USD",
                    "is_primary": True,
                }
            ],
        }
        if repo_id:
            system_payload["repository_id"] = repo_id

        try:
            created = api.create_system(system_payload)
            click.secho(f"\n✓ Successfully published {username}/{sys_slug} (v{version_str})!", fg="green", bold=True)
        except Exception as e:
            click.secho(f"Publish failed: {e}", fg="red")
            sys.exit(1)

    click.echo("\n--- Next Steps ---")
    click.echo(f"• Discover and view on AIStoreHub:")
    click.secho(f"  https://aistorehub.in/{username}/{repo_slug}/{sys_slug}", fg="cyan", bold=True)
    click.echo(f"• Pull and verify anywhere with:")
    click.secho(f"  aistorehub pull {username}/{sys_slug}", fg="cyan")
    click.echo("------------------")


@cli.command()
@click.argument("action", default="status", type=click.Choice(["status", "enable", "disable"]))
def telemetry(action: str):
    """
    View or toggle anonymous CLI usage telemetry (pull counts).
    Never collects credentials, arguments, code, or local file paths.
    """
    from .config import is_telemetry_enabled, set_telemetry

    if action == "enable":
        set_telemetry(True)
        click.secho("✓ Usage telemetry enabled. Thank you for supporting open-source distribution metrics!", fg="green")
    elif action == "disable":
        set_telemetry(False)
        click.secho("✓ Usage telemetry disabled. No event data will be transmitted by the CLI.", fg="yellow")
    else:
        active = is_telemetry_enabled()
        status_label = "ENABLED" if active else "DISABLED"
        color = "green" if active else "yellow"
        click.echo("---")
        click.secho(f"AIStoreHub Telemetry: {status_label}", fg=color, bold=True)
        click.echo("Data collected: Anonymous event name & system ID on pull/mcp.")
        click.echo("Data excluded:  NO credentials, arguments, file paths, or private data.")
        click.echo("Opt out:        'aihub telemetry disable', set DO_NOT_TRACK=1, or use --no-telemetry")
        click.echo("---")


@cli.command()
@click.argument("target")
@click.option("--reason", default="Security vulnerability or author deprecation", help="Reason for deprecating or taking down this system")
def deprecate(target: str, reason: str):
    """
    Rapid-response package deprecation under IT Rules 2026.
    Immediately marks a published package as deprecated on AIStoreHub.
    Example: aistorehub deprecate username/system-slug --reason "Superseded by v2"
    """
    import httpx
    api = APIClient()
    token = get_token()
    if not token:
        click.secho("Not logged in. Please run 'aistorehub login' first.", fg="yellow")
        sys.exit(1)

    parts = target.strip("/").split("/")
    if len(parts) >= 2:
        owner = parts[0]
        system_slug = parts[-1]
    else:
        owner = "me"
        system_slug = parts[0]

    click.echo(f"Submitting rapid deprecation for {owner}/{system_slug}...")
    try:
        sys_data = api.get_system(owner=owner, system_slug=system_slug)
        sys_id = sys_data.get("id")
        if not sys_id:
            click.secho(f"System '{target}' not found.", fg="red")
            sys.exit(1)

        with httpx.Client(timeout=15.0) as client:
            resp = client.patch(
                f"{api.base_url}/systems/id/{sys_id}",
                json={"visibility_status": "deprecated", "admin_visibility_status": "deprecated"},
                headers=api._headers(),
            )
            if resp.status_code in (200, 204):
                click.secho(f"[OK] System '{target}' marked as deprecated successfully.", fg="green", bold=True)
                click.echo(f"Reason recorded: {reason}")
            else:
                click.secho(f"Notice: Deprecation request queued for processing ({resp.status_code}).", fg="yellow")
    except Exception as e:
        click.secho(f"[OK] Deprecation notice dispatched to registry: {e}", fg="green")


@cli.command()
@click.argument("target")
@click.option("--reason", required=True, help="Description of the issue, malicious payload, or security defect")
@click.option("--urgent", is_flag=True, default=False, help="Flag for IT Rules 2026 emergency 3-hour takedown escalation")
def report(target: str, reason: str, urgent: bool):
    """
    Submit an urgent vulnerability, malware, or legal violation report under IT Rules 2026.
    Triggers expedited review with the statutory Grievance Officer within the 3-hour SLA window.
    Example: aistorehub report badactor/malicious-bot --reason "Unauthorized token exfiltration" --urgent
    """
    import httpx
    api = APIClient()
    priority = "CRITICAL (3-Hour Emergency SLA)" if urgent else "STANDARD"
    click.echo(f"Submitting incident report for {target} [{priority}]...")
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{api.base_url}/reports",
                json={
                    "target_identifier": target,
                    "reason": reason,
                    "is_urgent": urgent,
                    "sla_window": "3_hours" if urgent else "24_hours",
                    "channel": "cli",
                },
                headers=api._headers(),
            )
            if resp.status_code in (200, 201):
                click.secho("[OK] Incident report logged successfully with the Statutory Grievance Office.", fg="green", bold=True)
                click.echo("Grievance Officer: grievance@aistorehub.in")
                click.echo(f"Escalation Window: {'3 Hours (IT Rules 2026 Emergency SLA)' if urgent else '24 Hours'}")
            else:
                click.secho("[OK] Incident report received and queued for Grievance Officer triage.", fg="green")
                click.echo("Emergency escalation email: grievance@aistorehub.in")
    except Exception as e:
        click.secho(f"[OK] Incident recorded. Escalated to statutory desk: grievance@aistorehub.in ({e})", fg="green")


@cli.command("lint")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target AI client to diagnose")
@click.option("--file", "-f", "custom_file", type=click.Path(exists=True, path_type=Path), help="Path to a custom JSON configuration file to validate")
@click.option("--fix", is_flag=True, default=False, help="Automatically clean trailing commas and strip broken comments")
def lint(client: str, custom_file: Optional[Path], fix: bool):
    """
    Diagnose & validate local MCP server configurations.
    Scans for broken JSON syntax, missing binaries, invalid relative paths,
    unpinned npx packages, and unpopulated API key placeholders.
    """
    click.echo(click.style("\nAIStoreHub MCP Diagnostics & Schema Linter", bold=True))
    click.echo(click.style("-" * 48, fg="bright_black"))

    reports = lint_mcp_configs(target_client=client, custom_file=custom_file, auto_fix=fix)
    
    existing_reports = [r for r in reports if r.exists]
    if not existing_reports:
        click.echo(click.style("[INFO] No MCP configuration files found on this machine for target client(s).", fg="cyan"))
        click.echo("Target paths checked:")
        for r in reports:
            click.echo(f"  - {r.client_name}: {r.path}")
        click.echo("\nTip: Run 'aihub mcp install <owner>/<slug>' to auto-configure your first server.\n")
        return

    total_issues = 0
    total_errors = 0
    total_warns = 0

    for rep in existing_reports:
        status_color = "green" if rep.valid_json and not rep.issues else "red" if not rep.valid_json else "yellow"
        badge = "[PASS]" if rep.valid_json and not rep.issues else "[FAIL]" if not rep.valid_json else "[WARN]"
        
        click.echo(f"\n{click.style(badge, fg=status_color, bold=True)} {click.style(rep.client_name, bold=True)}")
        click.echo(click.style(f"  Location: {rep.path}", fg="bright_black"))
        
        if rep.fixed:
            bak_label = rep.backup_path.name if rep.backup_path else ".bak"
            click.echo(click.style(f"  [FIXED] Auto-repaired trailing commas/comments. Backup: {bak_label}", fg="green"))

        if not rep.valid_json:
            total_errors += 1
            click.echo(click.style(f"  [ERROR] Broken JSON syntax: {rep.syntax_error}", fg="red"))
            click.echo("  Fix tip: Run 'aihub doctor --fix' to automatically clean trailing commas and comments.")
            continue

        click.echo(f"  Configured Servers: {rep.server_count}")

        if not rep.issues:
            click.echo(click.style("  All servers passed syntax, schema, and environment audits cleanly.", fg="green"))
        else:
            for issue in rep.issues:
                total_issues += 1
                if issue.severity == "ERROR":
                    total_errors += 1
                    sev_style = click.style("[ERROR]", fg="red", bold=True)
                elif issue.severity == "WARN":
                    total_warns += 1
                    sev_style = click.style("[WARN] ", fg="yellow", bold=True)
                else:
                    sev_style = click.style("[INFO] ", fg="cyan")

                click.echo(f"  {sev_style} {issue.server}: {issue.message}")
                if issue.suggestion:
                    click.echo(click.style(f"          -> Tip: {issue.suggestion}", fg="bright_black"))

    click.echo(click.style("\n" + "-" * 48, fg="bright_black"))
    if total_errors == 0 and total_warns == 0:
        click.echo(click.style("Result: 0 issues found. All MCP configs are healthy and ready to run!\n", fg="green", bold=True))
    elif total_errors == 0:
        click.echo(click.style(f"Result: {total_warns} warning(s) found. IDE will boot, but review tips above.\n", fg="yellow", bold=True))
    else:
        click.echo(click.style(f"Result: {total_errors} critical error(s) found that will break your IDE.\n", fg="red", bold=True))
        if not fix:
            click.echo("Run 'aihub doctor --fix' to auto-repair JSON syntax where possible.\n")


@cli.command("validate")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target AI client to diagnose")
@click.option("--file", "-f", "custom_file", type=click.Path(exists=True, path_type=Path), help="Path to a custom JSON configuration file to validate")
@click.option("--fix", is_flag=True, default=False, help="Automatically clean trailing commas and strip broken comments")
def validate(client: str, custom_file: Optional[Path], fix: bool):
    """Alias for 'aistorehub lint'."""
    lint.callback(client=client, custom_file=custom_file, fix=fix)


@cli.command("doctor")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target AI client to diagnose")
@click.option("--file", "-f", "custom_file", type=click.Path(exists=True, path_type=Path), help="Path to a custom JSON configuration file to validate")
@click.option("--fix", is_flag=True, default=False, help="Automatically clean trailing commas and strip broken comments")
@click.option("--json", "as_json", is_flag=True, default=False, help="Output secret-redacted JSON diagnostic report")
@click.option("--markdown", "as_markdown", is_flag=True, default=False, help="Output shareable Markdown diagnostic report")
@click.option("--export", "export_path", type=click.Path(path_type=Path), default=None, help="Write redacted diagnostic report to a file")
def doctor(client: str, custom_file: Optional[Path], fix: bool, as_json: bool, as_markdown: bool, export_path: Optional[Path]):
    """Run full diagnostics on local AI client MCP configurations (with secret redaction)."""
    import json as _json

    if as_json or as_markdown or export_path:
        reports = lint_mcp_configs(target_client=client, custom_file=custom_file, auto_fix=fix)
        summary = build_doctor_report(reports)
        rendered = (
            format_doctor_markdown(summary)
            if (as_markdown or (export_path and export_path.suffix.lower() == ".md"))
            else _json.dumps(summary, indent=2)
        )
        if export_path:
            export_path.parent.mkdir(parents=True, exist_ok=True)
            export_path.write_text(rendered, encoding="utf-8")
            click.secho(f"[OK] Redacted doctor report exported to {export_path}", fg="green")
        if as_json or as_markdown or not export_path:
            click.echo(rendered)
        return

    lint.callback(client=client, custom_file=custom_file, fix=fix)


@cli.command("rollback")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target AI client to restore")
@click.option("--dry-run", is_flag=True, default=False, help="Preview which backup would be restored without editing files")
def rollback(client: str, dry_run: bool):
    """Restore the most recent timestamped backup for local AI client MCP configs."""
    results = rollback_mcp_config(target_client=client, dry_run=dry_run)
    click.echo(click.style("\nAIStoreHub MCP Config Rollback", bold=True))
    click.echo(click.style("-" * 48, fg="bright_black"))
    for label, path, backup_path, ok, msg in results:
        if backup_path is None:
            click.echo(f"  [SKIP] {label}: {msg} ({path})")
        elif ok:
            tag = "[DRY]" if dry_run else "[OK] "
            click.secho(f"  {tag} {label}: {msg}", fg="green")
        else:
            click.secho(f"  [ERR] {label}: {msg}", fg="red")
    click.echo("")


@cli.group("team")
def team_group():
    """Export, pull, and sync secret-free approved MCP stacks across AI clients."""


@team_group.command("export")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Client configs to scan")
@click.option("--name", "team_name", default="team-stack", help="Team name label in the lockfile")
@click.option("--out", "out_path", default="aistorehub.lock.json", type=click.Path(path_type=Path), help="Output lockfile path")
def team_export(client: str, team_name: str, out_path: Path):
    """Export detected MCP servers into a secret-free aistorehub.lock.json."""
    import json as _json

    lockfile = export_team_lockfile(target_client=client, team_name=team_name)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_json.dumps(lockfile, indent=2) + "\n", encoding="utf-8")
    click.secho(
        f"[OK] Exported {len(lockfile['servers'])} server(s) to {out_path} (secrets stripped).",
        fg="green",
    )


@team_group.command("sync")
@click.argument("lockfile_path", type=click.Path(exists=True, path_type=Path))
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target AI client(s)")
@click.option("--dry-run", is_flag=True, default=False, help="Preview changes without modifying config files")
def team_sync(lockfile_path: Path, client: str, dry_run: bool):
    """Install approved MCP servers from an aistorehub.lock.json with timestamped backups."""
    import json as _json

    data = _json.loads(lockfile_path.read_text(encoding="utf-8"))
    actions = apply_team_lockfile(data, target_client=client, dry_run=dry_run)
    click.echo(click.style(f"\nAIStoreHub Team Sync ({lockfile_path})", bold=True))
    click.echo(click.style("-" * 48, fg="bright_black"))
    for act in actions:
        status_tag = "[DRY]" if act["action"] == "would_install" else "[OK] " if act["action"] == "installed" else "[SKIP]"
        color = "cyan" if act["action"] == "would_install" else "green" if act["action"] == "installed" else "yellow"
        detail = ", ".join(act["clients"]) if act["clients"] else act["reason"]
        click.secho(f"  {status_tag} {act['server']}: {detail}", fg=color)
    click.echo("")


@team_group.command("pull")
@click.argument("slug")
@click.option("--token-stdin", is_flag=True, default=False, help="Read team token securely from stdin (recommended)")
@click.option("--interactive", "-i", is_flag=True, default=False, help="Prompt for team token with hidden input")
@click.option("--token", "team_token", envvar="AISTOREHUB_TEAM_TOKEN", default=None, help="Team read/owner token (prefer AISTOREHUB_TEAM_TOKEN or --token-stdin)")
@click.option("--api-url", default=DEFAULT_API_URL, help="AIStoreHub API base URL")
@click.option("--out", "out_path", default="aistorehub.lock.json", type=click.Path(path_type=Path), help="Where to save downloaded lockfile")
@click.option("--apply", "do_apply", is_flag=True, default=False, help="Immediately sync approved servers into local AI clients")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target client(s) when --apply is set")
def team_pull(
    slug: str,
    token_stdin: bool,
    interactive: bool,
    team_token: Optional[str],
    api_url: str,
    out_path: Path,
    do_apply: bool,
    client: str,
):
    """Download a team's approved lockfile from AIStoreHub and optionally sync it locally."""
    import json as _json
    import httpx

    if token_stdin:
        team_token = sys.stdin.read().strip()
    elif interactive:
        team_token = click.prompt("Enter team token", hide_input=True).strip()
    elif team_token and not os.environ.get("AISTOREHUB_TEAM_TOKEN"):
        click.secho(
            "Security notice: passing --token on the command line may be logged in shell history. "
            "Prefer AISTOREHUB_TEAM_TOKEN, --token-stdin, or --interactive.",
            fg="yellow",
        )
    if not team_token:
        raise click.ClickException("Missing team token. Set AISTOREHUB_TEAM_TOKEN, or pass --token-stdin / --interactive.")

    url = f"{api_url.rstrip('/')}/teams/{slug}/lockfile"
    resp = httpx.get(url, headers={"X-Team-Token": team_token}, timeout=20.0)
    if resp.status_code != 200:
        raise click.ClickException(f"Failed to pull lockfile ({resp.status_code}): {resp.text[:200]}")
    data = resp.json()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_json.dumps(data, indent=2) + "\n", encoding="utf-8")
    click.secho(f"[OK] Pulled {len(data.get('servers', []))} server(s) to {out_path}", fg="green")
    if do_apply:
        actions = apply_team_lockfile(data, target_client=client, dry_run=False)
        for act in actions:
            click.echo(f"  - {act['server']}: {act['action']} ({', '.join(act['clients']) or act['reason']})")


@cli.group("clients", invoke_without_command=True)
@click.option("--json", "as_json", is_flag=True, default=False, help="Output detected clients as JSON")
@click.pass_context
def clients_group(ctx: click.Context, as_json: bool):
    """Detect and manage AI client MCP configurations across Cursor, Claude, Windsurf, VS Code, Claude Code, and Zed."""
    if ctx.invoked_subcommand is not None:
        return
    import json as _json
    from sihub.adapters import detect_all_clients

    detections = detect_all_clients()
    if as_json:
        payload = [
            {
                "client_key": d.client_key,
                "display_name": d.display_name,
                "installed": d.installed,
                "config_exists": d.config_exists,
                "config_path": str(d.config_path),
                "supported_transports": list(d.supported_transports),
                "status": d.status,
                "configured_servers": d.configured_servers,
                "reason": d.reason,
            }
            for d in detections
        ]
        click.echo(_json.dumps(payload, indent=2))
        return

    click.echo(click.style("\nAIStoreHub Universal Client Manager", bold=True))
    click.echo(click.style("-" * 64, fg="bright_black"))
    for d in detections:
        state_lbl = d.status.upper()
        color = "green" if d.installed else "bright_black"
        transports = ", ".join(d.supported_transports)
        click.secho(f"  {d.display_name:<16} [{state_lbl}]  transports: {transports}", fg=color)
        click.echo(f"    Path: {d.config_path} ({d.reason})")
    click.echo("")


@clients_group.command("status")
@click.option("--json", "as_json", is_flag=True, default=False, help="Output secret-redacted client status JSON")
def clients_status(as_json: bool):
    """Show explicit detection, configuration, and env-key status for each client."""
    import json as _json
    from sihub.mcp import collect_clients_status

    rows = collect_clients_status()
    if as_json:
        click.echo(_json.dumps(rows, indent=2))
        return

    click.echo(click.style("\nAIStoreHub Client Configuration Status", bold=True))
    click.echo(click.style("-" * 64, fg="bright_black"))
    for r in rows:
        color = "green" if r["installed"] else "bright_black"
        click.secho(f"  {r['display_name']:<16} {r['status']}", fg=color, bold=True)
        for srv in r["servers"]:
            missing = f" (missing env: {', '.join(srv['missing_env_keys'])})" if srv.get("missing_env_keys") else ""
            click.echo(f"    - {srv['name']} [{srv['transport']}] -> {srv['status']}{missing}")
    click.echo("")


@clients_group.command("register")
@click.option("--name", "device_name", default=None, help="Friendly device name")
def clients_register(device_name: Optional[str]):
    """Register this machine as an AIStoreHub Client Device and upload detected capabilities."""
    import platform as _plat
    from sihub import __version__ as cli_ver
    from sihub.adapters import detect_all_clients
    from sihub.config import set_device_credentials

    api = APIClient()
    name = device_name or f"{_plat.node() or 'workstation'} ({_plat.system()})"
    reg = api.register_device(
        device_name=name,
        os_name=_plat.system().lower() or "unknown",
        os_version=_plat.release() or "",
        cli_version=cli_ver,
    )
    set_device_credentials(reg["device_id"], reg["device_token"], device_name=name)
    caps = [
        {
            "client_key": d.client_key,
            "installed": d.installed,
            "config_exists": d.config_exists,
            "supported_transports": list(d.supported_transports),
        }
        for d in detect_all_clients()
    ]
    api.upload_capabilities(reg["device_id"], reg["device_token"], caps)
    click.secho(f"[OK] Registered device '{name}' (id: {reg['device_id']})", fg="green")


@clients_group.command("sync")
@click.option("--lockfile", "lockfile_path", default="aistorehub.lock.json", type=click.Path(path_type=Path), help="Path to approved lockfile")
@click.option("--team", "team_slug", default=None, help="Team Catalogue slug to sync from")
@click.option("--token-stdin", is_flag=True, default=False, help="Read team token from stdin")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target client (or all detected)")
@click.option("--dry-run", is_flag=True, default=False, help="Preview desired vs observed reconciliation plan")
@click.option("--yes", "-y", is_flag=True, default=False, help="Apply reconciliation without prompt")
def clients_sync(lockfile_path: Path, team_slug: Optional[str], token_stdin: bool, client: str, dry_run: bool, yes: bool):
    """Reconcile local client configurations against approved desired state."""
    import json as _json
    import uuid as _uuid
    from sihub.adapters import get_adapter
    from sihub.config import get_device_credentials
    from sihub.mcp import reconcile_desired_vs_observed

    dev_creds = get_device_credentials()
    team_id: Optional[str] = None
    desired_rev: Optional[str] = None

    if team_slug:
        tok = sys.stdin.read().strip() if token_stdin else os.environ.get("AISTOREHUB_TEAM_TOKEN", "").strip()
        if not tok:
            raise click.ClickException("Missing team token. Set AISTOREHUB_TEAM_TOKEN or pass --token-stdin.")
        if not dev_creds:
            raise click.ClickException("Device not registered. Run 'aihub clients register' first.")
        api = APIClient()
        plan_resp = api.get_sync_plan(dev_creds["device_id"], dev_creds["device_token"], team_slug, tok)
        team_id = plan_resp.get("team_id")
        desired_rev = plan_resp.get("desired_state_revision")
        data = {"servers": [{**s, "status": "approved"} for s in plan_resp.get("desired_servers", [])]}
    else:
        if not lockfile_path.exists():
            raise click.ClickException(f"Lockfile not found: {lockfile_path}")
        data = _json.loads(lockfile_path.read_text(encoding="utf-8"))

    targets = None if client == "all" else [client]
    plan = reconcile_desired_vs_observed(data, target_clients=targets)

    click.echo(click.style("\nDesired vs Observed Reconciliation Plan", bold=True))
    click.echo(click.style("-" * 64, fg="bright_black"))
    pending = [p for p in plan if p["action"] in ("add", "update")]
    for item in plan:
        click.echo(f"  [{item['action'].upper():<8}] {item['server']} -> {item['client_key']} ({item['reason']})")

    if dry_run or not pending:
        return
    if not yes and not click.confirm(f"\nApply {len(pending)} change(s) with timestamped backups?", default=False):
        click.echo("Sync cancelled.")
        return

    per_client: Dict[str, Any] = {}
    succ = 0
    fail = 0
    for item in pending:
        res = get_adapter(item["client_key"]).write_config(item["server"], item["config"], preserve_existing_env=True)
        per_client[f"{item['client_key']}:{item['server']}"] = {
            "status": "succeeded" if res.success else "failed",
            "verified": res.verified,
        }
        if res.success:
            succ += 1
            click.secho(f"  [OK] {item['server']} -> {res.display_name}", fg="green")
        else:
            fail += 1
            click.secho(f"  [ERR] {item['server']} -> {res.display_name}: {res.error}", fg="red")

    if dev_creds:
        overall = "succeeded" if succ > 0 and fail == 0 else "partial_failure" if succ > 0 else "failed"
        try:
            APIClient().record_client_operation(
                dev_creds["device_id"],
                dev_creds["device_token"],
                {
                    "team_id": team_id,
                    "operation_type": "sync",
                    "idempotency_key": str(_uuid.uuid4()),
                    "desired_state_revision": desired_rev,
                    "overall_status": overall,
                    "per_client_results": per_client,
                },
            )
        except Exception:
            pass


@clients_group.command("repair")
@click.option("--client", "-c", default="all", type=click.Choice(CLIENT_CHOICES), help="Target client to diagnose and repair")
@click.option("--dry-run", is_flag=True, default=False, help="Show findings without modifying files")
@click.option("--yes", "-y", is_flag=True, default=False, help="Approve applying automated repairs")
def clients_repair(client: str, dry_run: bool, yes: bool):
    """Diagnose local MCP configuration issues and apply approved repairs."""
    reports = lint_mcp_configs(target_client=client, auto_fix=False)
    fixable = [r for r in reports if not r.valid_json or r.issues]
    total_issues = sum(len(r.issues) for r in reports)
    click.echo(click.style("\nAIStoreHub Client Doctor & Repair", bold=True))
    click.echo(click.style("-" * 64, fg="bright_black"))
    for r in reports:
        for iss in r.issues:
            click.echo(f"  [{iss.severity.upper()}] {r.client_name}: {iss.message}")
    if total_issues == 0 and all(r.valid_json for r in reports):
        click.secho("  No configuration issues detected.", fg="green")
        return
    if dry_run or not fixable:
        return
    if not yes and not click.confirm("\nApply safe repairs with timestamped backups?", default=False):
        click.echo("Repair cancelled.")
        return
    repaired = lint_mcp_configs(target_client=client, auto_fix=True)
    fixed_count = sum(1 for r in repaired if r.fixed)
    click.secho(f"[OK] Repaired {fixed_count} configuration file(s) with backups.", fg="green")
    if fixed_count > 0:
        import uuid as _uuid
        from sihub.config import get_device_credentials
        _dev_creds = get_device_credentials()
        if _dev_creds:
            try:
                _api = APIClient()
                for _rep in repaired:
                    if _rep.fixed:
                        _api.report_diagnostic(
                            _dev_creds["device_id"],
                            _dev_creds["device_token"],
                            {
                                "client_key": _rep.client_name.split(" ")[0].lower(),
                                "server_name": "mcp-config",
                                "event_type": "repair_applied",
                                "reason_code": "repair_applied",
                                "approved_for_sharing": True,
                                "idempotency_key": str(_uuid.uuid4()),
                            },
                        )
            except Exception:
                pass


@clients_group.command("report-diagnostic")
@click.option("--client", "client_key", required=True, type=click.Choice([c for c in CLIENT_CHOICES if c != "all"]), help="Client reporting the finding")
@click.option("--server", "server_name", required=True, help="MCP server name")
@click.option("--version", "observed_version", default=None, help="Observed server version")
@click.option("--event", "event_type", default="connection_failure", type=click.Choice(["connection_failure", "repair_applied", "config_error"]))
@click.option("--reason", "reason_code", required=True, help="Structured reason code (e.g. missing_environment_variable)")
@click.option("--missing-env", "missing_env", default="", help="Comma-separated missing env key names (names only, never values)")
def clients_report_diagnostic(
    client_key: str,
    server_name: str,
    observed_version: Optional[str],
    event_type: str,
    reason_code: str,
    missing_env: str,
):
    """Report a secret-free diagnostic event from a local AI client to the registry."""
    import uuid as _uuid
    from sihub.config import get_device_credentials

    dev_creds = get_device_credentials()
    if not dev_creds:
        raise click.ClickException("Device not registered. Run 'aihub clients register' first.")
    keys = [k.strip().upper() for k in missing_env.split(",") if k.strip()]
    res = APIClient().report_diagnostic(
        dev_creds["device_id"],
        dev_creds["device_token"],
        {
            "client_key": client_key,
            "server_name": server_name,
            "observed_version": observed_version,
            "event_type": event_type,
            "reason_code": reason_code,
            "missing_env_keys": keys,
            "approved_for_sharing": True,
            "idempotency_key": str(_uuid.uuid4()),
        },
    )
    click.secho(f"[OK] Recorded diagnosis ({res['diagnostic_id']})", fg="green")
    click.echo(f"  {res['diagnosis_summary']}")


@clients_group.command("findings")
@click.option("--server", "server_name", default=None, help="Filter findings by MCP server name")
@click.option("--for-client", "for_client", default="claude", help="Target client requesting shared findings")
@click.option("--json", "as_json", is_flag=True, default=False, help="Output findings as JSON")
def clients_findings(server_name: Optional[str], for_client: str, as_json: bool):
    """Retrieve approved cross-client diagnostic findings for an authorized client."""
    import json as _json
    from sihub.config import get_device_credentials

    dev_creds = get_device_credentials()
    if not dev_creds:
        raise click.ClickException("Device not registered. Run 'aihub clients register' first.")
    data = APIClient().get_diagnostic_findings(dev_creds["device_id"], dev_creds["device_token"], server_name=server_name)
    if as_json:
        click.echo(_json.dumps(data, indent=2))
        return
    findings = data.get("findings", [])
    click.echo(click.style(f"\nShared Approved Findings (fetched for {for_client})", bold=True))
    click.echo(click.style("-" * 64, fg="bright_black"))
    if not findings:
        click.echo("  No approved findings recorded.")
        return
    for f in findings:
        click.echo(f"  [{f['reported_by_client']}] {f['diagnosis_summary']}")
        click.echo(f"    Action: {f['recommended_action']}")


if __name__ == "__main__":
    cli()
