---
type: ssot
last_updated: 2026-09-04
owner: governance-team
last-reviewed: 2026-12-23
lifecycle: entry
status: active
---

# AGENTS.md — Agora

> Scope: project-local developer guide for `agora`.
> Workspace rules live in [`https://github.com/starlink-awaken/omostation/blob/main/AGENTS.md`](https://github.com/starlink-awaken/omostation/blob/main/AGENTS.md); project metadata lives in [`https://github.com/starlink-awaken/omostation/blob/main/docs/project-registry.yaml`](https://github.com/starlink-awaken/omostation/blob/main/docs/project-registry.yaml).

## Role

- Layer: I0
- Stack: Python / uv / pytest
- Responsibility: BOS URI 路由与 MCP Hub

Do not copy volatile facts such as test counts, tool counts, service counts, ports, or current health into this file.

## Before Editing

1. Read this file and [`CLAUDE.md`](CLAUDE.md) when it exists.
2. Check `git status --short` inside this project and at the workspace root.
3. Read the specific source or tests you are about to change.
4. Prefer project-local commands and targeted tests.

## Commands

    ```bash
    uv sync
uv run pytest "tests/" -q
uv run ruff check "src/"
    ```

## Key Files

- `etc/bos-services.yaml`
- `src/agora/mcp/resolver/`
- `src/agora/auth/`
- `src/agora/bus/`
- `src/agora/mcp/bos_metrics.py` — B1 能力使用度量 (capability_status: 按 domain/package/action 聚合)
- `src/agora/mcp/capability_catalog.py` — B1/B2 能力目录 + 僵尸识别 (有效状态: zombie→deprecated)
- `src/agora/mcp/bos_router.py` — B2 语义路由 (resolve_with_capability: 能力声明+准入生命周期过滤)
- `src/agora/external_connections.py` — B2 能力准入 (register_capability 使用度量驱动生命周期)
- `src/agora/external_resources/capability_provider.py` — BOS 能力经 external.resources 暴露给 mesh 能力目录

## Gotchas

- `mcp_gateway` 启动 backend 的 cwd 通过 `_resolve_workspace_root()` 解析（`WORKSPACE_ROOT`/`OMOSTATION_WORKSPACE_ROOT` 优先，向上找含 `projects/agora` 的目录），不要用 `parents[4]` 充当 Workspace 根（它对应 `projects/`）。
- Dependabot 语言依赖分组仅含 minor/patch（`update-types`），跨大版本单独开 PR；`groups` 配 `patterns: ["*"]` 会绕过 `ignore` 的 semver-major 限制。

- `BOS 服务清单以 etc/bos-services.yaml 为唯一读源。`
- `端口以 https://github.com/starlink-awaken/omostation/blob/main/protocols/port-registry.yaml 为准，不在文档里硬编码。`
- `server/mcp 类入口不要继续膨胀，新增能力优先落到专门模块。`
- `能力治理三层闭环 (B1→B2→B3): 度量 → 准入 → 发现。修改 capability 状态必须从使用度量 (bos_metrics) 驱动，不要硬编码 deprecated。`
- `僵尸能力 (active 声明 + 超 stale_days 零调用) 经 capability_catalog.get() 返回 deprecated 被语义路由拦截；无使用记录的新能力不判僵尸 (避免误杀)。`
- `uv.lock` 跟踪入库，须随依赖变更一并提交；本地 `.venv/`、`.env*`（除 `.env.example`）与密钥文件已加入 `.gitignore`，禁止入库。

## Verification

- Documentation-only changes: run `uv run --with "pyyaml" python "https://github.com/starlink-awaken/omostation/blob/main/bin/ssot/doc-ssot-lint.py" --json` from this project or from the workspace root.
- Code changes: run the narrowest relevant project test first, then broaden if shared contracts changed.
- Cross-layer behavior: verify the caller and the callee, not just the touched module.

## SSOT Pointers

- Workspace architecture: [`https://github.com/starlink-awaken/omostation/blob/main/ARCHITECTURE.md`](https://github.com/starlink-awaken/omostation/blob/main/ARCHITECTURE.md)
- Layer index: [`https://github.com/starlink-awaken/omostation/blob/main/LAYER-INDEX.md`](https://github.com/starlink-awaken/omostation/blob/main/LAYER-INDEX.md)
- Project metadata: [`https://github.com/starlink-awaken/omostation/blob/main/docs/project-registry.yaml`](https://github.com/starlink-awaken/omostation/blob/main/docs/project-registry.yaml)
- Runtime state: [`https://github.com/starlink-awaken/omostation/blob/main/.omo/state/system.yaml`](https://github.com/starlink-awaken/omostation/blob/main/.omo/state/system.yaml)（运行态文件，未入库；按需用 `bin/gac/materialize-system-state.py` 物化）
- System index: [`https://github.com/starlink-awaken/omostation/blob/main/docs/SYSTEM-INDEX.md`](https://github.com/starlink-awaken/omostation/blob/main/docs/SYSTEM-INDEX.md) — 统一导航入口
- Projects index: [`https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-PROJECTS.md`](https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-PROJECTS.md) — 项目索引
- Tools index: [`https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-TOOLS.md`](https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-TOOLS.md) — 工具索引
- Knowledge index: [`https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-KNOWLEDGE.md`](https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-KNOWLEDGE.md) — 知识索引
- Agents index: [`https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-AGENTS.md`](https://github.com/starlink-awaken/omostation/blob/main/docs/INDEX-AGENTS.md) — Agent索引
