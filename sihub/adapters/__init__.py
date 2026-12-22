"""Universal client adapter registry."""

from __future__ import annotations

from typing import Dict, List

from sihub.adapters.base import (
    AdapterWriteResult,
    BaseClientAdapter,
    ClientDetection,
    ClientStatus,
    OperationClientOutcome,
    UniversalInstallReport,
    detect_transport,
    redact_secrets,
)
from sihub.adapters.clients import (
    AntigravityAdapter,
    ClaudeCodeAdapter,
    ClaudeDesktopAdapter,
    CursorAdapter,
    VSCodeAdapter,
    WindsurfAdapter,
    ZedAdapter,
)

ADAPTER_CLASSES = (
    CursorAdapter,
    ClaudeDesktopAdapter,
    WindsurfAdapter,
    VSCodeAdapter,
    ClaudeCodeAdapter,
    ZedAdapter,
    AntigravityAdapter,
)

ADAPTER_BY_KEY: Dict[str, BaseClientAdapter] = {cls.client_key: cls() for cls in ADAPTER_CLASSES}


def get_all_adapters() -> List[BaseClientAdapter]:
    return [cls() for cls in ADAPTER_CLASSES]


def get_adapter(client_key: str) -> BaseClientAdapter:
    key = client_key.strip().lower()
    if key not in ADAPTER_BY_KEY:
        raise ValueError(f"Unsupported client '{client_key}'. Valid clients: {', '.join(ADAPTER_BY_KEY.keys())}")
    return ADAPTER_BY_KEY[key]


def detect_all_clients() -> List[ClientDetection]:
    return [adapter.detect() for adapter in get_all_adapters()]


__all__ = [
    "ADAPTER_BY_KEY",
    "ADAPTER_CLASSES",
    "AdapterWriteResult",
    "BaseClientAdapter",
    "ClientDetection",
    "ClientStatus",
    "OperationClientOutcome",
    "UniversalInstallReport",
    "detect_all_clients",
    "detect_transport",
    "get_adapter",
    "get_all_adapters",
    "redact_secrets",
]
