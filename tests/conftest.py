"""conftest — 集成测试子进程降级 + 测试工具.

POC_SERVICES 已升级到 mcp_stdio transport (P54-W0)，
内部用 asyncio.run() 启动 MCP bridge，在 pytest-asyncio 中嵌套调用非法。

此 conftest 在测试模式下将所有 mcp_stdio 降级为 stdio（同步 select+Popen），
使子进程测试在 pytest-asyncio 中可用。
同时为已迁出的后端提供 echo mock。
"""

from __future__ import annotations

import pathlib

import pytest


class FakeToolCatalog:
    """Minimal mock of ToolCatalog for LifecycleManager / Orchestrator tests.

    Provides an in-memory ``tools`` dict with the same interface contract
    that vida._catalog uses::

        get_tool(tool_id)       -> dict | None
        update_status(id, s)   -> None
        record_usage(id)       -> None
        list_tools(status=...) -> list[dict]
        search_tools(...)      -> list[dict]
        add_tool(item)         -> None
        count_by_status()      -> dict[str, int]
        close()                -> None
    """

    def __init__(self, _tools: dict | None = None):
        self.tools: dict[str, dict] = _tools if _tools is not None else {}
        self.usage_records: dict[str, float] = {}

    # ── Read ────────────────────────────────
    def get_tool(self, tool_id: str) -> dict | None:
        return self.tools.get(tool_id)

    def list_tools(self, status: str | None = None) -> list[dict]:
        if status is None:
            return list(self.tools.values())
        return [t for t in self.tools.values() if t.get("status") == status]

    def search_tools(self, query: str = "", limit: int = 20, **filters) -> list[dict]:
        results = []
        for tid, t in self.tools.items():
            if (
                not query
                or query.lower() in tid.lower()
                or query.lower() in t.get("name", "").lower()
            ) and all(t.get(k) == v for k, v in filters.items()):
                results.append(t)
        return results[:limit]

    def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for t in self.tools.values():
            s = t.get("status", "unknown")
            counts[s] = counts.get(s, 0) + 1
        return counts

    # ── Write ───────────────────────────────
    def add_tool(self, item: dict) -> None:
        self.tools[item.get("id") or item.get("name", "unknown")] = item

    def update_status(self, tool_id: str, status: str) -> None:
        if tool_id in self.tools:
            self.tools[tool_id]["status"] = status

    def record_usage(self, tool_id: str) -> None:
        if tool_id in self.tools:
            self.usage_records[tool_id] = __import__("time").time()

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def downgrade_mcp_stdio_to_stdio(monkeypatch: pytest.MonkeyPatch):
    """自动降级 POC_SERVICES 的 mcp_stdio transport 到 stdio.

    不影响测试验证路由层逻辑 — 仅替换通信方式。
    """
    from agora.mcp import bos_resolver as br

    for svc in br.POC_SERVICES:
        if hasattr(svc, "transport") and svc.transport == "mcp_stdio":
            monkeypatch.setattr(svc, "transport", "stdio")


@pytest.fixture(autouse=True)
def allow_local_route_registration(monkeypatch: pytest.MonkeyPatch):
    """测试显式使用本地降级舱，生产默认仍由 admission fail-closed。"""
    monkeypatch.setenv("AGORA_ADMISSION_MODE", "degraded")


@pytest.fixture(autouse=True)
def _no_live_router_llm(monkeypatch):
    """SmartRouter 的 LLM 选路默认直连本机门面; 测试不应依赖真实推理(结果不稳定且慢)。
    需要 LLM 的用例直接给 router._llm 注入 mock, 不受此开关影响。"""
    monkeypatch.setenv("AGORA_SMART_ROUTER_LLM", "off")


# ── 宿主态依赖用例登记 ────────────────────────────────────────────
# 下列用例需要 monorepo 根的生成态文件（.omo/_knowledge/bos-registry.json、
# .omo/_truth/registry/connector-manifest.yaml）或 omo CLI / 托管 Python。
# 独立检出（CI）没有这些面 —— 按主仓 tests/AGENTS.md 的「宿主态依赖」实践
# 跳过并注明理由；在真实 monorepo 工作区（有 docs/project-registry.yaml）里照常运行。
def _monorepo_root():
    for parent in pathlib.Path(__file__).resolve().parents:
        if (parent / "docs" / "project-registry.yaml").is_file():
            return parent
    return None


_HOST_STATE_AVAILABLE = _monorepo_root() is not None

_HOST_BOUND = {
    "test_analysis_workflow.py": {
        "test_registry_analysis_uris_are_current",
        "test_parse_registered_analysis_uris",
        "test_analysis_summary",
    },
    "test_connectors_bos.py": {
        "test_manifest_exists",
    },
    "test_event_ledger_bos.py": {
        "test_append_read_verify_roundtrip",
        "test_status_report",
        "test_duplicate_write_fails",
        "test_async_resolve_ledger_status",
    },
    "test_mcp_stdio_inventory_probe.py": {
        "test_inventory_probe_stdio_transcript_is_clean_and_bounded",
    },
}


def pytest_collection_modifyitems(config, items):
    if _HOST_STATE_AVAILABLE:
        return
    skip = pytest.mark.skip(
        reason="宿主态依赖：需要 monorepo 根的生成态 registry 与 omo CLI/托管 Python"
    )
    for item in items:
        module_name = pathlib.Path(item.module.__file__).name
        bound = _HOST_BOUND.get(module_name)
        if not bound:
            continue
        if item.name.split("[", 1)[0] in bound:
            item.add_marker(skip)
