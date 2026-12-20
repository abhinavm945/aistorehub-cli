# AIStoreHub CLI (`aistorehub` / `aihub`)

[![PyPI Version](https://img.shields.io/pypi/v/aistorehub.svg)](https://pypi.org/project/aistorehub/)
[![PyPI Downloads](https://img.shields.io/pypi/dm/aistorehub?color=10b981&label=PyPI%20Downloads&logo=pypi&logoColor=white)](https://pypi.org/project/aistorehub/)
[![PyPI Weekly](https://img.shields.io/pypi/dw/aistorehub?color=059669&label=Weekly%20Installs)](https://pypi.org/project/aistorehub/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Python: 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)

The official command-line interface for **[AIStoreHub](https://www.aistorehub.in)** - the open registry for auditing permissions and installing open-source MCP servers, AI skills, and agents.

* **Web Platform:** [https://www.aistorehub.in](https://www.aistorehub.in)
* **MCP Directory:** [https://www.aistorehub.in/categories/mcp-servers](https://www.aistorehub.in/categories/mcp-servers)
* **Documentation:** [https://www.aistorehub.in/docs](https://www.aistorehub.in/docs)
* **CLI Reference:** [https://www.aistorehub.in/cli](https://www.aistorehub.in/cli)

---

## Featured MCPs & 1-Click Install Commands

| System / Tool | Description | 1-Click Install Command |
| :--- | :--- | :--- |
| **[Omniroute MCP](https://www.aistorehub.in/community/catalog/omniroute)** | Multi-LLM intelligent model router with fallback | `aihub mcp install community/omniroute --client cursor` |
| **[PostgreSQL Inspector](https://www.aistorehub.in/community/catalog/mcp-server-postgres)** | Real-time schema discovery & SQL query explain | `aihub mcp install community/mcp-server-postgres --client cursor` |
| **[Filesystem MCP](https://www.aistorehub.in/community/catalog/mcp-filesystem)** | Scoped directory sandboxing for Claude & Cursor | `aihub mcp install community/mcp-filesystem --client cursor` |
| **[Claude Code](https://www.aistorehub.in/community/catalog/claude-code)** | Terminal coding agent | `aihub mcp install community/claude-code --client cursor` |

---

## Technical Guides & Documentation

* **[Top 25 Model Context Protocol Servers Handbook (2026)](https://www.aistorehub.in/blog/top-mcp-servers-cursor-claude-2026)**
* **[How to Build & Publish an MCP Server in Python with FastMCP](https://www.aistorehub.in/blog/how-to-build-python-mcp-server-fastmcp)**
* **[Where is claude_desktop_config.json? Exact Paths for Windows & Mac](https://www.aistorehub.in/blog/claude-desktop-mcp-setup-troubleshooting-guide)**
* **[How to Add & Configure MCP in Cursor: Complete mcp.json Setup Guide](https://www.aistorehub.in/blog/cursor-mcp-setup-guide-troubleshooting-tools)**
* **[Fixing MCP Error -32000 Connection Closed & Exit Code 1 Errors](https://www.aistorehub.in/blog/mcp-connection-closed-exit-code-debugging-guide)**

---

## ⚡ Quick Install

```bash
pip install aistorehub
```

> **Tip:** Both `aistorehub` and `aihub` commands are installed. You can also invoke the CLI directly anywhere with `python -m aihub` or `python -m aistorehub`!

---

## 🚀 Key Features

* **1-Click MCP Auto-Configuration**: Automatically injects MCP server configs into **Claude Desktop**, **Cursor IDE**, and **Windsurf** with automatic timestamped `.bak` safety backups.
* **Interactive Terminal Search**: Query indexed MCP servers, AI skills, and agents from your terminal.
* **Provenance & Metadata Inspection**: View upstream repository sources, licensing, and maintainer claim status before installing.
* **10-Second Manifest Inspector**: Inspect local folders to auto-detect system prompts, tool schemas, and capabilities before publishing.

---

## 📖 Command Reference

### 1. Authenticate (1-Click Browser Login & CI)
```bash
# 1-Click browser authorization with OAuth PKCE (RFC 7636 / RFC 8252):
aihub login

# CI/CD & Automation: Pipe token via standard input (avoids shell history & ps exposure):
echo $AISTOREHUB_TOKEN | aihub login --token-stdin

# Interactive terminal login with hidden prompt:
aihub login --interactive

# Inspect current authenticated user:
aihub whoami

# Log out and purge stored credentials:
aihub logout
```

> **🔒 Credential Storage at Rest**: The CLI automatically secures your Personal Access Token in your operating system's native credential vault (**Windows Credential Manager**, **macOS Keychain**, or **Linux Secret Service**) via `keyring`. In headless Linux / container environments without an active secret service daemon, credentials fall back to a dedicated `~/.aistorehub/credentials.json` file locked with restrictive POSIX permissions (`0o600`, owner-only read/write). Plaintext tokens are never written to general configuration files.

### 2. Search Systems & Agents
```bash
# Search by keyword, problem, or capability:
aihub search "sql optimizer"
aihub search "mcp-server-postgres"
```

### 3. Inspect System Metadata & Provenance
```bash
# Check version, license, upstream repo, and quickstart instructions:
aihub info mcp-server-postgres
```

### 4. 1-Click MCP Server Installation
```bash
# Configure into Cursor, Claude Desktop, or Windsurf:
aihub mcp install community/mcp-server-postgres --client cursor
aihub mcp install community/mcp-server-postgres --client claude
aihub mcp install community/mcp-server-postgres --client windsurf
```

### 6. Inspect Local Folders for Publishing
```bash
# Auto-detect manifests, tools, prompts, and view filtered files:
aihub inspect ./my-agent-folder
```

### 7. Package & Publish with `.aihubignore` & `.gitignore`
```bash
# Package, quarantine scan, and publish an AI system:
aihub publish ./my-agent-folder --type agent
```

#### 🛡️ Smart File Exclusion & Security Rules
When inspecting or packaging a system (`aihub inspect` / `aihub publish`), the CLI automatically filters out sensitive credentials, temporary environments, and bulky build outputs before creating the release bundle:
1. **`.aihubignore` (Highest Priority)**: Define custom patterns specifically for your AIStoreHub release. Rules here override `.gitignore` and default rules (supports standard globbing, directory slashes `dir/`, and `!negation`).
2. **`.gitignore` (Standard Fallback)**: Standard git repository exclusions are respected automatically.
3. **Default Safety Exclusions**: Always filters `.env*`, `.venv/`, `node_modules/`, `__pycache__/`, `.git/`, `credentials.json`, `*.pem`, `*.key`, `id_rsa*`, etc.
4. **Guaranteed Whitelist Protection**: Critical metadata and documentation files are **never ignored** (`.env.example`, `manifest.json`, `aistorehub.json`, `README.md`).

---

## ⚙️ Environment Variables

You can optionally configure authentication, custom endpoints, and telemetry via environment variables:

* `AISTOREHUB_TOKEN` or `AIHUB_TOKEN`: Personal Access Token (PAT).
* `AISTOREHUB_API_URL` or `AIHUB_API_URL`: Custom API endpoint (default: `https://api.aistorehub.in/api/v1`).
* `DO_NOT_TRACK=1`, `AISTOREHUB_TELEMETRY_DISABLED=1`, or `AISTOREHUB_TELEMETRY=0`: Disables anonymous CLI usage telemetry.

---

## 🔒 Telemetry & Privacy (Transparent, Pseudonymous & Opt-outable)

AIStoreHub CLI records minimal, client-reported activity events (`install_success` and `install_failed`) to help open-source maintainers track install reliability across IDEs.

* **What the CLI sends**: Event name (`install_success` or `install_failed`), target system ID, client (`cursor`, `claude`, `windsurf`), OS (`windows`, `darwin`, `linux`), and CLI version.
* **What is NEVER collected**: Passwords, Personal Access Tokens (PATs), shell commands, arguments, local file paths, directory contents, or private code.
* **Server-side Network Metadata & Retention**:
  * On ingestion, the backend derives a one-way 32-character SHA-256 hash of the incoming IP address (`ip_hash`) solely to enforce sliding-window duplicate suppression (120-second debounce) and protect against metric inflation.
  * Raw client IP addresses are discarded in-memory and are never written to application database tables.
* **Complete Opt-Out Controls (Supported in Code)**:
  * **Per-Command Flag**: Pass `--no-telemetry` on any command (`aihub mcp install <target> --no-telemetry`).
  * **Persistent Config**: Run `aihub telemetry disable` (persists `telemetry: false` in `~/.aistorehub/config.json`). Re-enable anytime with `aihub telemetry enable`.
  * **Environment Variables**: Export `DO_NOT_TRACK=1`, `AISTOREHUB_TELEMETRY_DISABLED=1`, or `AISTOREHUB_TELEMETRY=0` in your shell profile.
  * **Inspect Status**: Run `aihub telemetry status` anytime to see whether telemetry is currently active or disabled.
  * **Opt-Out Scope**: When telemetry is disabled via any of the above mechanisms, the CLI client suppresses all event reporting logic - zero network calls are dispatched to telemetry endpoints, and telemetry failure never blocks installation.

---

## 📚 Resources & Documentation

* **Marketplace & Catalog**: [https://www.aistorehub.in](https://www.aistorehub.in)
* **CLI Reference**: [https://www.aistorehub.in/cli](https://www.aistorehub.in/cli)
* **Full Documentation**: [https://www.aistorehub.in/docs](https://www.aistorehub.in/docs)

---

## 📄 License

MIT © [AIStoreHub Team](https://www.aistorehub.in)
