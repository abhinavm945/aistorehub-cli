"""Base adapter contract, status model, safe JSONC/atomic-write helpers, and secret redaction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Tuple


class ClientStatus:
    """Explicit client/server health dimensions (config presence != runtime health)."""

    NOT_DETECTED = "not_detected"
    NOT_CONFIGURED = "not_configured"
    CONFIGURED = "configured"
    PROCESS_RUNNING = "process_running"
    CONNECTION_HEALTHY = "connection_healthy"
    TOOL_CALL_SUCCESS = "tool_call_success"
    DEGRADED = "degraded"
    ERROR = "error"
    UNKNOWN = "unknown"


_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{16,}|gho_[A-Za-z0-9]{16,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]+PRIVATE KEY-----|xox[baprs]-[A-Za-z0-9-]{10,})"
)
_KV_SECRET_RE = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:TOKEN|KEY|SECRET|PASSWORD|PASS|AUTH)[A-Z0-9_]*)\s*([=:])\s*([^\s,;\"']+)"
)
_BEARER_RE = re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)([^\s\"']+)")


def redact_secrets(text: str) -> str:
    """Redact tokens, passwords, and credential-like strings from diagnostics."""
    if not text:
        return text
    cleaned = _SECRET_VALUE_RE.sub("[REDACTED]", text)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1\2[REDACTED]", cleaned)
    return cleaned


def strip_jsonc(raw: str) -> str:
    """Strip // line comments, /* */ block comments, and trailing commas outside strings."""
    out: List[str] = []
    i = 0
    n = len(raw)
    in_str = False
    esc = False
    while i < n:
        ch = raw[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue

        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and raw[i + 1] == "/":
            i += 2
            while i < n and raw[i] not in ("\r", "\n"):
                i += 1
        elif ch == "/" and i + 1 < n and raw[i + 1] == "*":
            i += 2
            while i + 1 < n and not (raw[i] == "*" and raw[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1

    no_comments = "".join(out)
    # Remove trailing commas before } or ] outside strings
    res: List[str] = []
    in_str = False
    esc = False
    m = len(no_comments)
    j = 0
    while j < m:
        ch = no_comments[j]
        if in_str:
            res.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            j += 1
            continue
        if ch == '"':
            in_str = True
            res.append(ch)
            j += 1
            continue
        if ch == ",":
            k = j + 1
            while k < m and no_comments[k] in (" ", "\t", "\r", "\n"):
                k += 1
            if k < m and no_comments[k] in ("}", "]"):
                j += 1
                continue
        res.append(ch)
        j += 1
    return "".join(res)


def create_timestamped_backup(path: Path) -> Optional[Path]:
    """Create a timestamped backup copy (<file>.bak.YYYYMMDD-HHMMSS-ffffff) before mutating."""
    if not path.exists():
        return None
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    backup_path = Path(f"{path}.bak.{ts}")
    shutil.copy2(path, backup_path)
    return backup_path


def atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    """Write JSON atomically via a temporary file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def detect_transport(server_config: Dict[str, Any]) -> str:
    """Return canonical transport string ('stdio', 'sse', 'streamable-http', 'http', or 'unknown')."""
    if isinstance(server_config.get("command"), str) and server_config["command"].strip():
        return "stdio"
    if isinstance(server_config.get("url"), str) and server_config["url"].strip():
        return str(server_config.get("transport") or "sse").strip().lower()
    return "unknown"


@dataclass
class ClientDetection:
    client_key: str
    display_name: str
    installed: bool
    config_exists: bool
    config_path: Path
    supported_transports: Tuple[str, ...]
    status: str  # ClientStatus.NOT_DETECTED | NOT_CONFIGURED | CONFIGURED | ERROR
    configured_servers: int = 0
    reason: str = ""


@dataclass
class AdapterWriteResult:
    client_key: str
    display_name: str
    config_path: Path
    success: bool
    verified: bool = False
    backup_path: Optional[Path] = None
    error: Optional[str] = None


@dataclass
class OperationClientOutcome:
    client_key: str
    display_name: str
    config_path: Path
    status: str  # "succeeded" | "failed" | "skipped"
    verified: bool = False
    backup_path: Optional[Path] = None
    message: str = ""


@dataclass
class UniversalInstallReport:
    operation_id: str
    server_name: str
    transport: str
    overall_status: str  # "succeeded" | "partial_failure" | "failed"
    outcomes: List[OperationClientOutcome] = field(default_factory=list)

    @property
    def succeeded_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "succeeded")

    @property
    def failed_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "failed")


class BaseClientAdapter(ABC):
    """Shared contract for all AI client configuration adapters."""

    client_key: str
    display_name: str
    supported_transports: Tuple[str, ...]
    default_servers_key: str = "mcpServers"

    @abstractmethod
    def config_path(self, scope: str = "auto") -> Path:
        """Resolve the target configuration file path for this client."""

    def candidate_paths(self) -> List[Path]:
        """Return candidate config paths in priority order."""
        return [self.config_path()]

    def _app_installed_hint(self) -> bool:
        """Return True if client directory or binary appears present on disk."""
        for p in self.candidate_paths():
            if p.exists() or p.parent.exists():
                return True
        return False

    def servers_key(self, data: Optional[Dict[str, Any]] = None) -> str:
        """Determine the JSON key holding MCP server definitions."""
        return self.default_servers_key

    def detect(self) -> ClientDetection:
        path = self.config_path()
        cfg_exists = path.exists()
        installed = cfg_exists or self._app_installed_hint()
        if not installed:
            return ClientDetection(
                client_key=self.client_key,
                display_name=self.display_name,
                installed=False,
                config_exists=False,
                config_path=path,
                supported_transports=self.supported_transports,
                status=ClientStatus.NOT_DETECTED,
                reason="Client directory or config not found",
            )

        if not cfg_exists:
            return ClientDetection(
                client_key=self.client_key,
                display_name=self.display_name,
                installed=True,
                config_exists=False,
                config_path=path,
                supported_transports=self.supported_transports,
                status=ClientStatus.NOT_CONFIGURED,
                reason="Client detected; MCP config file not created yet",
            )

        try:
            data = self.read_config(path)
            s_key = self.servers_key(data)
            servers = data.get(s_key)
            count = len(servers) if isinstance(servers, dict) else 0
            status = ClientStatus.CONFIGURED if count > 0 else ClientStatus.NOT_CONFIGURED
            return ClientDetection(
                client_key=self.client_key,
                display_name=self.display_name,
                installed=True,
                config_exists=True,
                config_path=path,
                supported_transports=self.supported_transports,
                status=status,
                configured_servers=count,
                reason=f"{count} server(s) configured" if count else "No MCP servers configured",
            )
        except Exception as exc:
            return ClientDetection(
                client_key=self.client_key,
                display_name=self.display_name,
                installed=True,
                config_exists=True,
                config_path=path,
                supported_transports=self.supported_transports,
                status=ClientStatus.ERROR,
                reason=redact_secrets(str(exc)),
            )

    def read_config(self, path: Optional[Path] = None) -> Dict[str, Any]:
        target = path or self.config_path()
        if not target.exists():
            return {}
        raw = target.read_text(encoding="utf-8")
        if not raw.strip():
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = json.loads(strip_jsonc(raw))
        if not isinstance(parsed, dict):
            raise ValueError(f"Expected JSON object at root of {target}")
        return parsed

    def validate_transport(self, server_config: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        tr = detect_transport(server_config)
        if tr == "unknown":
            return False, "Missing stdio command or remote URL"
        if tr not in self.supported_transports:
            return (
                False,
                f"Unsupported transport '{tr}' for {self.display_name} "
                f"(supported: {', '.join(self.supported_transports)})",
            )
        return True, None

    def backup_config(self, path: Optional[Path] = None) -> Optional[Path]:
        return create_timestamped_backup(path or self.config_path())

    def write_config(
        self,
        server_name: str,
        server_config: Dict[str, Any],
        preserve_existing_env: bool = True,
        path: Optional[Path] = None,
    ) -> AdapterWriteResult:
        target = path or self.config_path()
        ok_tr, tr_err = self.validate_transport(server_config)
        if not ok_tr:
            return AdapterWriteResult(
                client_key=self.client_key,
                display_name=self.display_name,
                config_path=target,
                success=False,
                error=tr_err,
            )

        backup_path: Optional[Path] = None
        try:
            data: Dict[str, Any] = {}
            if target.exists():
                backup_path = self.backup_config(target)
                try:
                    data = self.read_config(target)
                except Exception:
                    data = {}

            s_key = self.servers_key(data)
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
            atomic_write_json(target, data)

            verified, verify_err = self.verify_config(server_name, merged_cfg, path=target)
            if not verified:
                return AdapterWriteResult(
                    client_key=self.client_key,
                    display_name=self.display_name,
                    config_path=target,
                    success=False,
                    verified=False,
                    backup_path=backup_path,
                    error=verify_err or "Verification failed after write",
                )

            return AdapterWriteResult(
                client_key=self.client_key,
                display_name=self.display_name,
                config_path=target,
                success=True,
                verified=True,
                backup_path=backup_path,
            )
        except Exception as exc:
            return AdapterWriteResult(
                client_key=self.client_key,
                display_name=self.display_name,
                config_path=target,
                success=False,
                verified=False,
                backup_path=backup_path,
                error=redact_secrets(str(exc)),
            )

    def verify_config(
        self,
        server_name: str,
        expected_config: Dict[str, Any],
        path: Optional[Path] = None,
    ) -> Tuple[bool, Optional[str]]:
        target = path or self.config_path()
        try:
            data = self.read_config(target)
        except Exception as exc:
            return False, f"Invalid JSON after write: {redact_secrets(str(exc))}"
        s_key = self.servers_key(data)
        servers = data.get(s_key)
        if not isinstance(servers, dict) or server_name not in servers:
            return False, f"Server '{server_name}' missing under '{s_key}' after write"
        written = servers[server_name]
        if not isinstance(written, dict):
            return False, f"Server '{server_name}' entry is not an object"
        if "command" in expected_config and written.get("command") != expected_config.get("command"):
            return False, "Written command mismatch"
        if "url" in expected_config and written.get("url") != expected_config.get("url"):
            return False, "Written URL mismatch"
        return True, None

    def remove_server(self, server_name: str, path: Optional[Path] = None) -> AdapterWriteResult:
        target = path or self.config_path()
        if not target.exists():
            return AdapterWriteResult(
                client_key=self.client_key,
                display_name=self.display_name,
                config_path=target,
                success=False,
                error="Config file does not exist",
            )
        backup_path: Optional[Path] = None
        try:
            data = self.read_config(target)
            s_key = self.servers_key(data)
            servers = data.get(s_key)
            if not isinstance(servers, dict) or server_name not in servers:
                return AdapterWriteResult(
                    client_key=self.client_key,
                    display_name=self.display_name,
                    config_path=target,
                    success=False,
                    error=f"Server '{server_name}' not found",
                )
            backup_path = self.backup_config(target)
            del servers[server_name]
            atomic_write_json(target, data)
            return AdapterWriteResult(
                client_key=self.client_key,
                display_name=self.display_name,
                config_path=target,
                success=True,
                verified=True,
                backup_path=backup_path,
            )
        except Exception as exc:
            return AdapterWriteResult(
                client_key=self.client_key,
                display_name=self.display_name,
                config_path=target,
                success=False,
                backup_path=backup_path,
                error=redact_secrets(str(exc)),
            )
