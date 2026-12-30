"""Native lifespan and actual registered ASGI routes, with no external services."""

import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from starlette.applications import Starlette

from agora.mcp import agora_alerts
from agora.server import (
    dependencies,
    health_state,
    tools_health,
    tools_proxy,
)

native = importlib.import_module("agora.server.mcp")
mcp_entry = importlib.import_module("agora.server.mcp_entry")


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setattr(health_state, "_startup", "not_started")
    monkeypatch.setattr(health_state, "_sync", "unknown")
    monkeypatch.setattr(native, "_load_memory_os_env", Mock())
    monkeypatch.setattr(dependencies, "clear_caches", Mock())
    monkeypatch.delenv("AGORA_SWARM_ROLE", raising=False)

    async def wait(*args):
        await asyncio.Event().wait()

    monkeypatch.setattr(tools_proxy, "proxy_sync_loop", wait)
    monkeypatch.setattr(native.mcp, "_additional_http_routes", [])
    mcp_entry._register_common_routes()
    app = Starlette(
        routes=[
            r
            for r in native.mcp._additional_http_routes
            if r.path in {"/health", "/livez", "/readyz"}
        ]
    )
    alerts = Mock()
    monkeypatch.setattr(agora_alerts, "send_alert", alerts)
    return app, alerts


def client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://fixture"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [ValueError("bootstrap"), RuntimeError("owner")])
async def test_failed_native_lifespan_never_reports_ready(
    isolated, monkeypatch, failure
):
    app, alerts = isolated
    monkeypatch.setattr(native, "_init_proxy", AsyncMock(side_effect=failure))
    collector = AsyncMock(return_value={"status": "healthy"})
    monkeypatch.setattr(tools_health, "health_self_check", collector)
    async with native._proxy_lifespan(native.mcp), client(app) as c:
        live = await c.get("/livez")
        assert live.status_code == 200 and live.json()["live"] is True
        for path in ("/health", "/readyz"):
            r = await c.get(path)
            assert r.status_code == 503
            assert r.json()["status"] == "unknown"
            assert r.json()["startup"] == "failed" and r.json()["ready"] is False
        collector.assert_not_awaited()
        alerts.assert_not_called()
    assert health_state.snapshot() == {"startup": "stopped", "sync": "unknown"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "observed, expected", [("healthy", 200), ("degraded", 503), ("unknown", 503)]
)
async def test_gateway_readiness_requires_observed_health(
    isolated, monkeypatch, observed, expected
):
    app, alerts = isolated
    monkeypatch.setattr(native, "_init_proxy", AsyncMock())
    collector = AsyncMock(
        return_value={
            "status": observed,
            "backend_observation": {"status": "registry_only"},
            "backends": {"alive": 0, "standby": 1},
        }
    )
    monkeypatch.setattr(tools_health, "health_self_check", collector)
    async with native._proxy_lifespan(native.mcp), client(app) as c:
        assert (await c.get("/livez")).status_code == 200
        collector.assert_not_called()
        report = await c.get("/health")
        ready = await c.get("/readyz")
        assert report.status_code == ready.status_code == expected
        assert report.json()["status"] == observed
        assert report.json()["backends"]["standby"] == 1
        assert ready.json()["service"] == "agora-mcp"
        assert ready.json()["ready"] is (expected == 200)
        assert (
            ready.json()["status"]
            == {"healthy": "ready", "degraded": "not_ready", "unknown": "unknown"}[
                observed
            ]
        )
        assert all(
            call.kwargs == {"notify": False} for call in collector.await_args_list
        )
        alerts.assert_not_called()
        health_state.set_sync("unknown")
        assert (await c.get("/readyz")).status_code == 503
    async with client(app) as c:
        assert (await c.get("/readyz")).status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        RuntimeError("collector"),
        None,
        {"status": "ok"},
        {"status": True},
        {"status": "healthy"},
    ],
)
async def test_collector_unavailable_is_unknown(isolated, monkeypatch, invalid):
    app, alerts = isolated
    monkeypatch.setattr(native, "_init_proxy", AsyncMock())
    collector = (
        AsyncMock(side_effect=invalid)
        if isinstance(invalid, Exception)
        else AsyncMock(return_value=invalid)
    )
    monkeypatch.setattr(tools_health, "health_self_check", collector)
    async with native._proxy_lifespan(native.mcp), client(app) as c:
        result = await c.get("/health")
        assert result.status_code == 503 and result.json()["status"] == "unknown"
        assert result.json()["ready"] is False and "tools" not in result.json()
        alerts.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "measurement",
    [RuntimeError("checker"), {"fixture": {}}, {"fixture": {"alive": "true"}}],
)
async def test_actual_collector_cannot_turn_unknown_into_alive_or_standby(
    isolated, monkeypatch, measurement
):
    app, alerts = isolated
    monkeypatch.setattr(native, "_init_proxy", AsyncMock())
    monkeypatch.setattr(
        tools_health,
        "_get_registry",
        lambda: SimpleNamespace(list_all=lambda: [], list_healthy=lambda: []),
    )
    checker = (
        Mock(side_effect=measurement)
        if isinstance(measurement, Exception)
        else Mock(return_value=measurement)
    )
    pm = SimpleNamespace(
        registry=SimpleNamespace(_clients={}, entries={}, known_services=["fixture"]),
        _health_checker=SimpleNamespace(get_all_status=checker),
    )
    monkeypatch.setattr(tools_health, "_get_proxy_manager", lambda: pm)
    monkeypatch.setattr(tools_health, "_get_auditor", lambda: None)
    monkeypatch.setattr(tools_health, "_scan_debt_items", lambda: {})
    monkeypatch.setattr(tools_health, "_bos_registry_health", lambda: {})
    async with native._proxy_lifespan(native.mcp), client(app) as c:
        r = await c.get("/readyz")
        assert r.status_code == 503 and r.json()["health_status"] == "unknown"
        assert r.json()["backend_observation"] == {
            "status": "unknown",
            "unknown": ["fixture"],
        }
        b = r.json()["backends"]
        assert b["alive"] == b["standby"] == 0 and b["dead"] == []
        assert (await tools_health.health_self_check())["status"] == "unknown"
        alerts.assert_not_called()


@pytest.mark.asyncio
async def test_explicit_empty_or_registry_only_lazy_is_legal(isolated, monkeypatch):
    app, alerts = isolated
    monkeypatch.setattr(native, "_init_proxy", AsyncMock())
    monkeypatch.setattr(
        tools_health,
        "_get_registry",
        lambda: SimpleNamespace(list_all=lambda: [], list_healthy=lambda: []),
    )
    pm = SimpleNamespace(
        registry=SimpleNamespace(_clients={}, entries={}, known_services=[])
    )
    monkeypatch.setattr(tools_health, "_get_proxy_manager", lambda: pm)
    monkeypatch.setattr(tools_health, "_get_auditor", lambda: None)
    monkeypatch.setattr(tools_health, "_scan_debt_items", lambda: {})
    monkeypatch.setattr(tools_health, "_bos_registry_health", lambda: {})
    async with native._proxy_lifespan(native.mcp), client(app) as c:
        empty = await c.get("/readyz")
        assert empty.status_code == 200 and empty.json()["backends"]["total"] == 0
        pm.registry.known_services = ["lazy"]
        lazy = await c.get("/readyz")
        assert lazy.status_code == 200 and lazy.json()["backends"]["standby"] == 1
        assert lazy.json()["backend_observation"]["status"] == "registry_only"
        alerts.assert_not_called()


@pytest.mark.asyncio
async def test_native_bootstrap_error_result_not_success(monkeypatch):
    monkeypatch.setattr(dependencies, "get_proxy_manager", lambda: None)
    monkeypatch.setattr(dependencies, "set_proxy_manager", Mock())
    monkeypatch.setattr(dependencies, "get_lifecycle_manager", Mock(return_value=None))
    monkeypatch.setattr(dependencies, "set_lifecycle_manager", Mock())
    monkeypatch.setattr(native, "ProxyManager", Mock(return_value=SimpleNamespace()))
    monkeypatch.setattr(
        native.mcp_bootstrap,
        "scan_and_launch",
        AsyncMock(return_value={"fixture": "error: fixture"}),
    )
    with pytest.raises(RuntimeError, match="startup results incomplete"):
        await native._init_proxy()


@pytest.mark.asyncio
async def test_allocated_manager_does_not_confirm_fresh_boot(monkeypatch):
    monkeypatch.setattr(dependencies, "get_proxy_manager", lambda: object())
    with pytest.raises(RuntimeError, match="existing proxy manager"):
        await native._init_proxy()


@pytest.mark.asyncio
async def test_sync_failure_and_success_update_current_health(monkeypatch):
    health_state.set_startup("starting")
    health_state.set_startup("ready")
    health_state.set_sync("ready")
    try:
        pm = SimpleNamespace(
            registry=SimpleNamespace(register_from_registry=AsyncMock())
        )
        monkeypatch.setattr(tools_proxy, "_get_proxy_manager", lambda: pm)
        monkeypatch.setattr(
            tools_proxy,
            "_load_proxy_policy",
            Mock(side_effect=[ValueError("fixture"), []]),
        )
        observed = []

        async def sleep(_delay):
            observed.append(health_state.snapshot()["sync"])
            if len(observed) == 3:
                raise asyncio.CancelledError

        monkeypatch.setattr(tools_proxy.asyncio, "sleep", sleep)
        with pytest.raises(asyncio.CancelledError):
            await tools_proxy.proxy_sync_loop(object())
        assert observed == ["ready", "unknown", "ready"]
    finally:
        health_state.set_startup("not_started")


@pytest.mark.asyncio
async def test_observation_contradiction_is_unknown(isolated, monkeypatch):
    app, alerts = isolated
    monkeypatch.setattr(native, "_init_proxy", AsyncMock())
    monkeypatch.setattr(
        tools_health,
        "health_self_check",
        AsyncMock(
            return_value={
                "status": "healthy",
                "backend_observation": {"status": "unknown"},
            }
        ),
    )
    async with native._proxy_lifespan(native.mcp), client(app) as c:
        r = await c.get("/health")
        assert r.status_code == 503 and r.json()["status"] == "unknown"
        alerts.assert_not_called()
