from __future__ import annotations

import pytest
from agora.auth import mcp_gateway


class _FakeManager:
    def __init__(self):
        self.seen = []

    async def start(self, backends):
        self.seen = [dict(b) for b in backends]
        return {b["name"]: "ok: 0 tools registered" for b in backends}

    async def shutdown(self):
        pass


class _FakeHealthChecker:
    def __init__(self, manager):
        pass

    async def start(self):
        pass

    async def stop(self):
        pass


@pytest.fixture
def fake_runtime(monkeypatch):
    fm = _FakeManager()
    monkeypatch.setattr(mcp_gateway, "_get_shared_manager", lambda: fm)
    monkeypatch.setattr(mcp_gateway, "BackendHealthChecker", _FakeHealthChecker)
    monkeypatch.setattr(mcp_gateway, "_gateway_manager", None)
    monkeypatch.setattr(mcp_gateway, "_health_checker", None)
    return fm


@pytest.mark.asyncio
async def test_start_all_sets_workspace_root_cwd_from_env(tmp_path, monkeypatch, fake_runtime):
    ws = tmp_path / "ws"
    (ws / "projects").mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_ROOT", str(ws))

    results = await mcp_gateway.start_all()
    assert results
    assert fake_runtime.seen, "manager.start should receive enabled backends"
    for b in fake_runtime.seen:
        assert b["cwd"] == str(ws.resolve())
    await mcp_gateway.stop_all()


@pytest.mark.asyncio
async def test_start_all_resolves_workspace_by_walking_up_not_projects_dir(tmp_path, monkeypatch, fake_runtime):
    ws = tmp_path / "ws"
    (ws / "projects" / "agora").mkdir(parents=True)
    (ws / "projects" / "knowledge" / "kairon").mkdir(parents=True)
    monkeypatch.delenv("WORKSPACE_ROOT", raising=False)
    monkeypatch.delenv("OMOSTATION_WORKSPACE_ROOT", raising=False)
    monkeypatch.setattr(
        mcp_gateway,
        "__file__",
        str(ws / "projects" / "agora" / "src" / "agora" / "auth" / "mcp_gateway.py"),
    )

    await mcp_gateway.start_all()
    assert fake_runtime.seen
    for b in fake_runtime.seen:
        assert b["cwd"] == str(ws.resolve())
        assert b["cwd"] != str((ws / "projects").resolve())
    await mcp_gateway.stop_all()


@pytest.mark.asyncio
async def test_start_all_preserves_explicit_cwd_and_skips_disabled(tmp_path, monkeypatch, fake_runtime):
    ws = tmp_path / "ws"
    (ws / "projects").mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_ROOT", str(ws))
    monkeypatch.setattr(
        mcp_gateway,
        "KNOWN_BACKENDS",
        [
            {"name": "custom", "mcp_endpoint": "", "command": "true", "args": [], "cwd": "/explicit/cwd"},
            {"name": "off", "mcp_endpoint": "", "command": "true", "args": [], "enabled": False},
        ],
    )

    results = await mcp_gateway.start_all()
    assert list(results.keys()) == ["custom"]
    assert len(fake_runtime.seen) == 1
    assert fake_runtime.seen[0]["cwd"] == "/explicit/cwd"
    await mcp_gateway.stop_all()
