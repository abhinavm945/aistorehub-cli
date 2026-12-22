from pathlib import Path
from typing import Any, Dict, List, Optional
import httpx
from . import __version__
from .config import get_config, get_token


class APIClient:
    def __init__(self, base_url: Optional[str] = None):
        cfg = get_config()
        self.base_url = (base_url or cfg.get("api_url") or "https://api.aistorehub.in/api/v1").rstrip("/")
        self.token = get_token()

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": f"aistorehub-cli/{__version__}",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def log_event(self, event_name: str, system_id: Optional[str] = None, entity_type: str = "system") -> None:
        """
        Fire-and-forget minimal telemetry event logger (records anonymous event_name and system_id only).
        Respects DO_NOT_TRACK=1, AISTOREHUB_TELEMETRY_DISABLED=1, and `aihub telemetry disable`.
        Never transmits credentials, command arguments, local file paths, or private data.
        """
        from .config import is_telemetry_enabled
        if not is_telemetry_enabled():
            return
        try:
            with httpx.Client(timeout=2.0) as client:
                client.post(
                    f"{self.base_url}/marketplace/events",
                    json={
                        "event_name": event_name,
                        "entity_type": entity_type,
                        "entity_id": system_id or "",
                    },
                    headers=self._headers(),
                )
        except Exception:
            pass

    def whoami(self) -> Dict[str, Any]:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"{self.base_url}/users/me", headers=self._headers())
            if resp.status_code == 401:
                raise Exception("Not authenticated. Please run 'aistorehub login'.")
            resp.raise_for_status()
            return resp.json()

    def search(self, query: str = "", limit: int = 15) -> List[Dict[str, Any]]:
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(
                f"{self.base_url}/search",
                params={"q": query, "page_size": limit, "limit": limit},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json().get("items", [])

    def get_system(self, owner: str, system_slug: str, repo: Optional[str] = None) -> Dict[str, Any]:
        owner_clean = owner.lstrip("@")
        with httpx.Client(timeout=30.0) as client:
            last_resp = None

            # 1. If explicit repo provided, fetch direct endpoint
            if repo:
                resp = client.get(
                    f"{self.base_url}/systems/{owner_clean}/{repo}/{system_slug}",
                    headers=self._headers(),
                )
                last_resp = resp
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code == 429:
                    resp.raise_for_status()

            # 2. Try standard catalog repository (community & standard packages)
            if not repo or repo != "catalog":
                resp = client.get(
                    f"{self.base_url}/systems/{owner_clean}/catalog/{system_slug}",
                    headers=self._headers(),
                )
                last_resp = resp
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code == 429:
                    resp.raise_for_status()

            # 3. Try owner/system_slug/system_slug
            resp = client.get(
                f"{self.base_url}/systems/{owner_clean}/{system_slug}/{system_slug}",
                headers=self._headers(),
            )
            last_resp = resp
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                resp.raise_for_status()

            # 4. Resolve via search catalog (prefer exact upstream owner/repo match FIRST!)
            canonical_target = f"{owner_clean}/{system_slug}".lower()
            repo_search_query = f"{owner_clean}/{system_slug}" if owner_clean.lower() != "community" else system_slug
            candidates: List[Dict[str, Any]] = []
            for q_str in (system_slug, repo_search_query):
                search_resp = client.get(
                    f"{self.base_url}/search",
                    params={"q": q_str, "page_size": 25, "limit": 25},
                    headers=self._headers(),
                )
                if search_resp.status_code == 200:
                    candidates.extend(search_resp.json().get("items", []))
                elif search_resp.status_code == 429:
                    search_resp.raise_for_status()

            def _matches_upstream(it: Dict[str, Any]) -> bool:
                gh_url = str(it.get("github_repo_url") or "").strip().rstrip("/").lower()
                if gh_url.endswith(".git"):
                    gh_url = gh_url[:-4]
                if f"github.com/{canonical_target}" == gh_url or gh_url.endswith(f"github.com/{canonical_target}"):
                    return True
                md = it.get("manifest_data") or {}
                up = str(md.get("upstream_repo") or "").strip().lower()
                return up == canonical_target

            picked = None
            # Priority 1: Exact upstream owner/repo match (prevents fork/duplicate collision!)
            for it in candidates:
                if _matches_upstream(it):
                    picked = it
                    break
            # Priority 2: Legacy @community/slug silent alias fallback (prefer canonical over fork)
            if picked is None and owner_clean.lower() == "community":
                for it in candidates:
                    md = it.get("manifest_data") or {}
                    if it.get("slug") == system_slug and not md.get("is_fork"):
                        picked = it
                        break
            if picked is None:
                for it in candidates:
                    if it.get("slug") == system_slug or it.get("name", "").lower() == system_slug.lower():
                        picked = it
                        break

            if picked is not None:
                o = (picked.get("owner_username") or owner_clean).lstrip("@")
                r = picked.get("repository_slug") or "catalog"
                s = picked.get("slug") or system_slug
                detail_resp = client.get(
                    f"{self.base_url}/systems/{o}/{r}/{s}",
                    headers=self._headers(),
                )
                if detail_resp.status_code == 200:
                    return detail_resp.json()
                return picked

            if last_resp is not None:
                last_resp.raise_for_status()
                return last_resp.json()
            raise Exception(f"System '{owner}/{system_slug}' not found.")

    def download_artifact(self, artifact_id: str) -> bytes:
        with httpx.Client(timeout=60.0) as client:
            resp = client.get(
                f"{self.base_url}/marketplace/artifacts/{artifact_id}/download",
                headers=self._headers(),
            )
            if resp.status_code >= 400:
                try:
                    err_detail = resp.json().get("detail", resp.text)
                except Exception:
                    err_detail = resp.text
                raise Exception(f"Download failed ({resp.status_code}): {err_detail}")
            return resp.content

    def upload_artifact(self, file_path: Path, filename: Optional[str] = None) -> Dict[str, Any]:
        fname = filename or file_path.name
        content_type = "application/zip" if fname.endswith(".zip") else "application/octet-stream"
        with open(file_path, "rb") as f:
            files = {"file": (fname, f, content_type)}
            with httpx.Client(timeout=120.0) as client:
                resp = client.post(
                    f"{self.base_url}/uploads/artifact",
                    files=files,
                    headers=self._headers(),
                )
                if resp.status_code >= 400:
                    try:
                        err_detail = resp.json().get("detail", resp.text)
                    except Exception:
                        err_detail = resp.text
                    raise Exception(f"Upload failed ({resp.status_code}): {err_detail}")
                return resp.json()

    def get_mcp_server_manifest(self, owner: str, system_slug: str) -> Optional[Dict[str, Any]]:
        clean_owner = owner.lstrip("@") or "community"
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(
                    f"{self.base_url}/mcp/servers/{clean_owner}/{system_slug}/server.json",
                    headers=self._headers(),
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return data if isinstance(data, dict) else None
        except Exception:
            pass
        return None

    def get_security_report(self, owner: str, system_slug: str, repo: Optional[str] = None) -> Optional[Dict[str, Any]]:
        clean_owner = owner.lstrip("@") or "community"
        clean_repo = repo or "catalog"
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(
                    f"{self.base_url}/systems/{clean_owner}/{clean_repo}/{system_slug}/security-report",
                    headers=self._headers(),
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return data if isinstance(data, dict) else None
        except Exception:
            pass
        return None

    def create_system(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{self.base_url}/systems",
                json=data,
                headers=self._headers(),
            )
            if resp.status_code >= 400:
                try:
                    err_detail = resp.json().get("detail", resp.text)
                except Exception:
                    err_detail = resp.text
                raise Exception(f"System creation failed ({resp.status_code}): {err_detail}")
            return resp.json()

    def add_version(self, system_id: str, version_data: Dict[str, Any]) -> Dict[str, Any]:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{self.base_url}/systems/id/{system_id}/versions",
                json=version_data,
                headers=self._headers(),
            )
            if resp.status_code >= 400:
                try:
                    err_detail = resp.json().get("detail", resp.text)
                except Exception:
                    err_detail = resp.text
                raise Exception(f"Adding version failed ({resp.status_code}): {err_detail}")
            return resp.json()

    def get_user_repos(self) -> List[Dict[str, Any]]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/repos",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def create_repository(self, name: str, slug: Optional[str] = None, description: Optional[str] = None) -> Dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.base_url}/repos",
                json={
                    "name": name,
                    "slug": slug or name.lower().replace(" ", "-"),
                    "description": description or f"Repository for {name}",
                    "visibility": "public",
                },
                headers=self._headers(),
            )
            if resp.status_code >= 400:
                try:
                    err_detail = resp.json().get("detail", resp.text)
                except Exception:
                    err_detail = resp.text
                raise Exception(f"Repository creation failed ({resp.status_code}): {err_detail}")
            return resp.json()


    # ------------------------------------------------------------------
    # Phase 4 P0: Device & Universal Client Registry Methods (Secret-Free)
    # ------------------------------------------------------------------

    def register_device(
        self,
        device_name: str,
        os_name: str,
        os_version: str = "",
        cli_version: str = "",
    ) -> Dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.base_url}/clients/devices",
                json={
                    "device_name": device_name,
                    "os_name": os_name,
                    "os_version": os_version,
                    "cli_version": cli_version,
                },
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def upload_capabilities(self, device_id: str, device_token: str, capabilities: List[Dict[str, Any]]) -> Dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.put(
                f"{self.base_url}/clients/devices/{device_id}/capabilities",
                json={"capabilities": capabilities},
                headers={"X-Device-Token": device_token},
            )
            resp.raise_for_status()
            return resp.json()

    def upload_device_status(
        self,
        device_id: str,
        device_token: str,
        installations: List[Dict[str, Any]],
        team_id: Optional[str] = None,
        sync_status: Optional[str] = None,
    ) -> Dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.put(
                f"{self.base_url}/clients/devices/{device_id}/status",
                json={
                    "installations": installations,
                    "team_id": team_id,
                    "sync_status": sync_status,
                },
                headers={"X-Device-Token": device_token},
            )
            resp.raise_for_status()
            return resp.json()

    def get_sync_plan(self, device_id: str, device_token: str, team_slug: str, team_token: str) -> Dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/clients/devices/{device_id}/sync-plan",
                params={"team_slug": team_slug},
                headers={"X-Device-Token": device_token, "X-Team-Token": team_token},
            )
            resp.raise_for_status()
            return resp.json()

    def record_client_operation(
        self,
        device_id: str,
        device_token: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.base_url}/clients/devices/{device_id}/operations",
                json=payload,
                headers={"X-Device-Token": device_token},
            )
            resp.raise_for_status()
            return resp.json()


    def report_diagnostic(
        self,
        device_id: str,
        device_token: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.base_url}/clients/devices/{device_id}/diagnostics",
                json=payload,
                headers={"X-Device-Token": device_token},
            )
            resp.raise_for_status()
            return resp.json()

    def get_diagnostic_findings(
        self,
        device_id: str,
        device_token: str,
        server_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        params = {"server_name": server_name} if server_name else {}
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.base_url}/clients/diagnostics",
                params=params,
                headers={"X-Device-Id": device_id, "X-Device-Token": device_token},
            )
            resp.raise_for_status()
            return resp.json()
