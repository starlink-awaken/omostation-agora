"""Configuration decisions for automatic downstream proxy activation.

An absent file permits legacy discovery; an existing empty profile is an
explicit decision, and malformed input must not become discovery.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


def parse_services(raw: object) -> list[dict[str, Any]]:
    if isinstance(raw, dict) and "services" in raw:
        raw = raw["services"]
    if not isinstance(raw, list):
        raise ValueError("Proxy configuration must contain a services list")
    services: list[dict[str, Any]] = []
    names: set[str] = set()
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("Proxy service must be an object")
        name = row.get("name")
        if not isinstance(name, str) or not name or name != name.strip() or name in names:
            raise ValueError("Proxy service names must be nonempty and unique")
        if "enabled" in row and type(row["enabled"]) is not bool:
            raise ValueError("Proxy service enabled must be a boolean")
        for field in ("command", "mcp_endpoint"):
            if field in row and not isinstance(row[field], str):
                raise ValueError(f"Proxy service {field} must be a string")
        if "args" in row and (
            not isinstance(row["args"], list) or any(not isinstance(arg, str) for arg in row["args"])
        ):
            raise ValueError("Proxy service args must be a list of strings")
        if row.get("cwd") is not None and not isinstance(row["cwd"], str):
            raise ValueError("Proxy service cwd must be a string")
        env = row.get("env")
        if env is not None and (
            not isinstance(env, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in env.items())
        ):
            raise ValueError("Proxy service env must map strings to strings")
        timeout = row.get("init_timeout", 10)
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Proxy service init_timeout must be positive and finite")
        names.add(name)
        services.append(dict(row))
    return services


def read_proxy_document(path: Path) -> dict | list | None:
    """Read and validate; None exclusively describes absence of a file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if path.is_symlink():
            raise ValueError("Proxy configuration link has no target") from None
        return None
    parse_services(raw)
    return raw


def explicitly_enabled(config: dict) -> bool:
    """A false/invalid explicit service flag cannot activate a backend."""
    return config.get("enabled", True) is True


def auto_enabled(config: dict) -> bool:
    from agora.mcp_proxy.feature_gate import FeatureGate

    name = config.get("name")
    return bool(
        isinstance(name, str) and name
        and explicitly_enabled(config)
        and FeatureGate.get_instance().is_service_enabled(name, config)
    )
