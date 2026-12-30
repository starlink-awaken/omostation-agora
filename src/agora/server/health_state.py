"""Process-local MCP lifecycle observations, not backend or task authority."""

from __future__ import annotations

from typing import Literal

Startup = Literal["not_started", "starting", "ready", "failed", "stopped"]
Sync = Literal["unknown", "ready"]

_startup: Startup = "not_started"
_sync: Sync = "unknown"


def set_startup(value: Startup) -> None:
    global _startup, _sync
    _startup = value
    if value != "ready":
        _sync = "unknown"


def set_sync(value: Sync) -> None:
    global _sync
    if _startup in ("starting", "ready"):
        _sync = value


def snapshot() -> dict[str, str]:
    return {"startup": _startup, "sync": _sync}


def initialized() -> bool:
    return _startup == "ready" and _sync == "ready"


def require_start_results(results: object) -> None:
    """Empty is an intentional profile; rejected or unobserved entries are not."""
    if not isinstance(results, dict) or any(
        not isinstance(value, str) or not (value == "ok" or value.startswith("ok:"))
        for value in results.values()
    ):
        raise RuntimeError("proxy startup results incomplete")
