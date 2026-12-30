"""P0 startup identity and explicit isolation contract; no real backend/client."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from agora.mcp import mcp_bootstrap
from agora.mcp_proxy.config_policy import read_proxy_document
from agora.mcp_proxy.feature_gate import FeatureGate
from agora.mcp_proxy.manager import ProxyManager
from agora.mcp_proxy.registry import ProxyRegistry


@pytest.fixture(autouse=True)
def isolated_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("AGORA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AGORA_ALERT_WEBHOOK", "")
    monkeypatch.setenv("AGORA_QUOTA_WEBHOOK", "")
    monkeypatch.setenv("AGORA_ALERT_LOG", str(tmp_path / "alerts.jsonl"))
    monkeypatch.setenv("AGORA_GATEWAY_OWNER", "")
    monkeypatch.setenv("AGORA_SWARM_ROLE", "")
    for key in ("AGORA_ENABLE_GROUPS", "AGORA_DISABLE_GROUPS", "AGORA_ENABLE_LAYERS"):
        monkeypatch.delenv(key, raising=False)
    FeatureGate.reset_instance()
    monkeypatch.setattr(mcp_bootstrap, "_find_workspace_root", lambda: None)
    yield
    FeatureGate.reset_instance()


def service(name, **kwargs):
    return {"name": name, "command": "synthetic-never-executed", "args": [name], **kwargs}


def registry_for(*services):
    return SimpleNamespace(list_all=lambda: [
        SimpleNamespace(name=name, mcp_endpoint=endpoint) for name, endpoint in services
    ])


def forbid_client(monkeypatch):
    client = Mock(side_effect=AssertionError("synthetic profile must not create a client"))
    monkeypatch.setattr("agora.mcp_proxy.registry.create_client", client)
    monkeypatch.setattr("agora.mcp_proxy.manager.create_client", client)
    return client


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.asyncio
async def test_lazy_identity_invariant_to_config_order(monkeypatch, reverse):
    no_client = forbid_client(monkeypatch)
    reg = ProxyRegistry()
    configs = [service("synthetic-alpha", cwd="/synthetic/alpha", init_timeout=3),
               service("synthetic-beta", cwd="/synthetic/beta", init_timeout=7)]
    if reverse:
        configs.reverse()
    await reg.register_from_registry(
        registry_for(("synthetic-alpha", ""), ("synthetic-beta", "")), configs, lazy=True
    )
    for cfg in configs:
        saved = reg.get_saved_config(cfg["name"])
        assert saved == {**cfg, "mcp_endpoint": "stdio"}
    assert reg.connected_services == []
    no_client.assert_not_called()


@pytest.mark.asyncio
async def test_explicit_empty_and_all_disabled_pause_registry_even_http(monkeypatch):
    no_client = forbid_client(monkeypatch)
    for rows in [[], [service("synthetic-alpha", enabled=False)]]:
        reg = ProxyRegistry()
        reg.save_config("synthetic-alpha", service("synthetic-alpha"))
        reg.acquire("synthetic-alpha")
        await reg.register_from_registry(
            registry_for(("synthetic-alpha", ""), ("synthetic-http", "http://127.0.0.1:9999/mcp")),
            rows,
            lazy=False,
        )
        assert reg.known_services == []
        assert reg.ref_counts == {"synthetic-alpha": 1}
        assert not await reg.lazy_connect("synthetic-alpha")
    no_client.assert_not_called()


@pytest.mark.asyncio
async def test_disabled_cannot_be_saved_or_reactivated_but_enabled_http_works(monkeypatch):
    no_client = forbid_client(monkeypatch)
    reg = ProxyRegistry()
    reg.save_config("synthetic-disabled", service("synthetic-disabled"))
    configs = [service("synthetic-disabled", enabled=False), service("synthetic-stdio")]
    await reg.register_from_registry(
        registry_for(("synthetic-disabled", "http://127.0.0.1:9998/mcp"), ("synthetic-stdio", ""),
                     ("synthetic-http", "http://127.0.0.1:9999/mcp")),
        configs,
        lazy=True,
    )
    assert reg.get_saved_config("synthetic-disabled") is None
    assert reg.get_saved_config("synthetic-stdio")["args"] == ["synthetic-stdio"]
    assert reg.get_saved_config("synthetic-http")["mcp_endpoint"] == "http://127.0.0.1:9999/mcp"
    with pytest.raises(ValueError, match="identity"):
        reg.save_config("synthetic-wrong", service("synthetic-other"))
    pm = ProxyManager()
    assert await pm.add_service(service("synthetic-disabled", enabled=False)) == "skipped: disabled"
    assert not pm.registry.has_saved_config("synthetic-disabled")
    # A later explicit pause removes prior lazy reconnect state without
    # disconnecting clients or relying on the manager's stale cache.
    pm.registry.save_config("synthetic-cached", service("synthetic-cached"))
    pm._configs["synthetic-cached"] = service("synthetic-cached")
    await pm.registry.register_from_registry(registry_for(), [], lazy=True)
    assert await pm.reload_service("synthetic-cached") == "not_found"
    # Simulate an earlier saved alias or cached config; neither may restore.
    pm._configs["synthetic-disabled"] = service("synthetic-disabled")
    assert await pm.reload_service("synthetic-disabled") == "not_found"
    reg._saved_configs["synthetic-wrong"] = service("synthetic-other")
    assert not await reg.lazy_connect("synthetic-wrong")
    no_client.assert_not_called()


@pytest.mark.asyncio
async def test_enabled_transport_metadata_in_eager_registry_mock(monkeypatch):
    no_network = Mock(return_value=object())
    monkeypatch.setattr("agora.mcp_proxy.registry.create_client", no_network)
    reg = ProxyRegistry()
    monkeypatch.setattr(reg, "register_service", AsyncMock(return_value=True))
    cfg = service("synthetic-stdio", cwd="/synthetic/work", env={"SYNTHETIC": "yes"}, init_timeout=7)
    await reg.register_from_registry(registry_for(("synthetic-stdio", "")), [cfg], lazy=False)
    no_network.assert_called_once_with(
        "synthetic-stdio", "stdio", cfg["command"], cfg["args"],
        cwd=cfg["cwd"], env=cfg["env"], init_timeout=7,
    )


@pytest.mark.parametrize("raw", [{"services": []}, [], {"services": [service("synthetic-off", enabled=False)]}])
@pytest.mark.asyncio
async def test_explicit_config_preserved_and_no_bootstrap_start(tmp_path, monkeypatch, raw):
    path = tmp_path / "proxy.json"
    path.write_text(json.dumps(raw))
    before = path.read_bytes()
    monkeypatch.setattr(mcp_bootstrap, "_get_config_path", lambda: path)
    default = Mock(side_effect=AssertionError("no defaults for explicit profile"))
    monkeypatch.setattr(mcp_bootstrap, "_default_config", default)
    pm = SimpleNamespace(start=AsyncMock(side_effect=AssertionError("must not start")))
    assert await mcp_bootstrap.scan_and_launch(pm) == {}
    assert path.read_bytes() == before
    default.assert_not_called()
    pm.start.assert_not_awaited()


@pytest.mark.parametrize("raw", ["{", "null", "{}", '{"services": null}',
                                '{"services":[{"name":"x"},{"name":"x"}]}',
                                '{"services":[{"name":"x","enabled":"false"}]}',
                                '{"services":[{"name":"x","args":"invalid"}]}',
                                '{"services":[{"name":"x","command":5}]}'])
@pytest.mark.asyncio
async def test_invalid_existing_profile_fails_closed(tmp_path, monkeypatch, raw):
    path = tmp_path / "proxy.json"
    path.write_text(raw)
    monkeypatch.setattr(mcp_bootstrap, "_get_config_path", lambda: path)
    pm = SimpleNamespace(start=AsyncMock(side_effect=AssertionError("must not start")))
    default = Mock(side_effect=AssertionError("no default fallback"))
    monkeypatch.setattr(mcp_bootstrap, "_default_config", default)
    with pytest.raises(ValueError):
        await mcp_bootstrap.scan_and_launch(pm)
    assert path.read_text() == raw
    default.assert_not_called()
    pm.start.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_profile_allowed_legacy_default_is_lazy(tmp_path, monkeypatch):
    path = tmp_path / "proxy.json"
    monkeypatch.setattr(mcp_bootstrap, "_get_config_path", lambda: path)
    cfg = service("synthetic-default")
    default = Mock(return_value={"services": [cfg]})
    monkeypatch.setattr(mcp_bootstrap, "_default_config", default)
    pm = SimpleNamespace(start=AsyncMock(return_value={"synthetic-default": "ok: lazy configured"}))
    assert read_proxy_document(path) is None
    assert await mcp_bootstrap.scan_and_launch(pm) == {"synthetic-default": "ok: lazy configured"}
    default.assert_called_once()
    pm.start.assert_awaited_once_with([{**cfg, "mcp_endpoint": "stdio"}], lazy=True)
    assert json.loads(path.read_text())["services"] == [cfg]


@pytest.mark.asyncio
async def test_explicit_flag_wins_over_feature_group(monkeypatch, tmp_path):
    monkeypatch.setenv("AGORA_ENABLE_GROUPS", "L2-engine")
    path = tmp_path / "proxy.json"
    path.write_text(json.dumps({"services": [service("kos", enabled=False)]}))
    monkeypatch.setattr(mcp_bootstrap, "_get_config_path", lambda: path)
    pm = SimpleNamespace(start=AsyncMock(side_effect=AssertionError("must not start")))
    assert await mcp_bootstrap.scan_and_launch(pm) == {}
    pm.start.assert_not_awaited()


def test_proxy_policy_explicit_empty_and_invalid_never_fall_back(tmp_path, monkeypatch):
    from agora.server import tools_proxy

    path = tmp_path / "proxy.json"
    monkeypatch.setattr(tools_proxy, "_PROXY_CONFIG_PATH", path)
    discover = Mock(return_value=[service("synthetic-forge")])
    monkeypatch.setattr(tools_proxy, "_try_load_forge_registry", discover)
    path.write_text("[]")
    assert tools_proxy._load_proxy_policy() == []
    assert tools_proxy._load_proxy_services() == []
    path.write_text("{}")
    with pytest.raises(ValueError):
        tools_proxy._load_proxy_policy()
    discover.assert_not_called()
    path.unlink()
    assert tools_proxy._load_proxy_policy() == [service("synthetic-forge")]


@pytest.mark.asyncio
async def test_periodic_sync_keeps_lazy_and_explicit_pause(monkeypatch):
    from agora.server import tools_proxy

    pm = SimpleNamespace(registry=SimpleNamespace(register_from_registry=AsyncMock()))
    monkeypatch.setattr(tools_proxy, "_get_proxy_manager", lambda: pm)
    monkeypatch.setattr(tools_proxy, "_load_proxy_policy", list)
    monkeypatch.setattr(tools_proxy.asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError()]))
    registry = object()
    with pytest.raises(asyncio.CancelledError):
        await tools_proxy.proxy_sync_loop(registry)
    pm.registry.register_from_registry.assert_awaited_once_with(registry, [], lazy=True)


@pytest.mark.asyncio
async def test_periodic_sync_invalid_profile_does_not_register(monkeypatch):
    from agora.server import tools_proxy

    pm = SimpleNamespace(registry=SimpleNamespace(register_from_registry=AsyncMock()))
    monkeypatch.setattr(tools_proxy, "_get_proxy_manager", lambda: pm)
    monkeypatch.setattr(tools_proxy, "_load_proxy_policy", Mock(side_effect=ValueError("synthetic invalid")))
    monkeypatch.setattr(tools_proxy.asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError()]))
    with pytest.raises(asyncio.CancelledError):
        await tools_proxy.proxy_sync_loop(object())
    pm.registry.register_from_registry.assert_not_awaited()


@pytest.mark.asyncio
async def test_native_init_has_no_eager_fallback_after_empty_bootstrap(monkeypatch):
    from agora.server import dependencies, mcp, tools_proxy

    class StopAfterStartupPolicy(Exception):
        pass

    pm = SimpleNamespace(start=AsyncMock(side_effect=AssertionError("no eager start")),
                         registry=SimpleNamespace(register_from_registry=AsyncMock()))
    monkeypatch.setattr(dependencies, "get_proxy_manager", lambda: None)
    monkeypatch.setattr(dependencies, "set_proxy_manager", Mock())
    monkeypatch.setattr(dependencies, "get_lifecycle_manager", Mock(return_value=None))
    monkeypatch.setattr(dependencies, "set_lifecycle_manager", Mock())
    monkeypatch.setattr(mcp, "ProxyManager", Mock(return_value=pm))
    bootstrap = AsyncMock(return_value={})
    monkeypatch.setattr(mcp.mcp_bootstrap, "scan_and_launch", bootstrap)
    monkeypatch.setattr(tools_proxy, "_load_proxy_policy", list)
    monkeypatch.setattr(tools_proxy, "_register_proxy_tools", Mock(side_effect=StopAfterStartupPolicy))
    with pytest.raises(StopAfterStartupPolicy):
        await mcp._init_proxy()
    bootstrap.assert_awaited_once_with(pm)
    pm.start.assert_not_awaited()
    pm.registry.register_from_registry.assert_awaited_once_with(mcp.registry, [], lazy=True)


@pytest.mark.asyncio
async def test_gateway_owner_respects_empty_and_selected_profile(tmp_path, monkeypatch):
    from agora.auth import mcp_gateway

    data = tmp_path / "data"
    data.mkdir()
    path = data / "agora-proxy-services.json"
    monkeypatch.setattr(mcp_gateway, "KNOWN_BACKENDS", [
        service("synthetic-on", command="known-never-run"), service("synthetic-off")
    ])
    pm = SimpleNamespace(start=AsyncMock(return_value={"synthetic-on": "ok: synthetic"}))
    monkeypatch.setattr(mcp_gateway, "_get_shared_manager", lambda: pm)
    monkeypatch.setattr(mcp_gateway, "_gateway_manager", None)
    monkeypatch.setattr(mcp_gateway, "_health_checker", object())
    path.write_text('{"services":[]}')
    assert await mcp_gateway.start_all() == {}
    pm.start.assert_not_awaited()
    cfg = service("synthetic-on", command="selected-never-run", cwd="/synthetic")
    path.write_text(json.dumps({"services": [cfg, service("synthetic-off", enabled=False)]}))
    assert await mcp_gateway.start_all() == {"synthetic-on": "ok: synthetic"}
    pm.start.assert_awaited_once_with([{**cfg, "mcp_endpoint": "stdio"}])


@pytest.mark.asyncio
async def test_legacy_profile_and_feature_group_refresh(tmp_path, monkeypatch):
    from agora.server import tools_proxy

    path = tmp_path / "proxy.json"
    row = service("kos")
    path.write_text(json.dumps([row]))
    monkeypatch.setattr(mcp_bootstrap, "_get_config_path", lambda: path)
    pm = SimpleNamespace(start=AsyncMock(return_value={"kos": "ok: lazy"}))
    assert await mcp_bootstrap.scan_and_launch(pm) == {"kos": "ok: lazy"}
    pm.start.assert_awaited_once()
    # Passive sync reads the new validated feature policy, not the stale
    # singleton that was loaded before this profile was edited.
    path.write_text(json.dumps({
        "services": [row],
        "feature_groups": {"L2-engine": {"services": ["kos"], "enabled": False}},
    }))
    monkeypatch.setattr(tools_proxy, "_PROXY_CONFIG_PATH", path)
    reg = ProxyRegistry()
    reg.save_config("kos", row)
    no_client = forbid_client(monkeypatch)
    await reg.register_from_registry(registry_for(("kos", "")), tools_proxy._load_proxy_policy(), lazy=True)
    assert not reg.has_saved_config("kos")
    no_client.assert_not_called()


@pytest.mark.asyncio
async def test_gateway_owner_missing_profile_uses_known_and_invalid_prohibits_start(tmp_path, monkeypatch):
    from agora.auth import mcp_gateway

    data = tmp_path / "data"
    data.mkdir()
    path = data / "agora-proxy-services.json"
    monkeypatch.setattr(mcp_gateway, "KNOWN_BACKENDS", [
        service("synthetic-on"), service("synthetic-off", enabled=False)
    ])
    pm = SimpleNamespace(start=AsyncMock(return_value={"synthetic-on": "ok: synthetic"}))
    monkeypatch.setattr(mcp_gateway, "_get_shared_manager", lambda: pm)
    monkeypatch.setattr(mcp_gateway, "_gateway_manager", None)
    monkeypatch.setattr(mcp_gateway, "_health_checker", object())
    assert await mcp_gateway.start_all() == {"synthetic-on": "ok: synthetic"}
    assert [row["name"] for row in pm.start.call_args.args[0]] == ["synthetic-on"]
    pm.start.reset_mock()
    path.write_text("{}")
    with pytest.raises(ValueError):
        await mcp_gateway.start_all()
    pm.start.assert_not_awaited()
