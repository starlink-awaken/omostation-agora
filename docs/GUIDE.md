# Agora 引导与使用手册

> 服务融合中枢（Service Convergence Hub）：MCP Hub + `bos://` URI 路由网格。

## 这是什么

Agora 把工作区内外的服务、工具与 MCP Server 统一登记、发现与路由：

- **注册**：服务登记进 registry，供人/Agent 查询。
- **路由**：`bos://<domain>/<package>/<action>` 统一寻址，跨层调用只走网格。
- **市场**：MCP 工具市场与仓库管理。
- **管道**：把工具串成可复用的 pipeline。

## 安装

```bash
uv sync
```

> Agora 是 monorepo 组件，`pyproject.toml` 通过 `[tool.uv.sources]` 以本地路径依赖
> `bus-foundation` / `ecos` / `family-hub` / `metaos` 与 kairon 的若干包。
> 独立检出需按 monorepo 布局备齐兄弟面（见仓库 `docs/GUIDE.md` 的「前置条件」）。

## 快速开始

```bash
# 1. 看服务列表
uv run agora list

# 2. 看健康度
uv run agora health

# 3. 解析一条 BOS 路由
uv run agora bos resolve bos://memory/mos/status

# 4. 搜索工具
uv run agora search "knowledge"
```

## 命令参考

| 命令 | 用途 |
|---|---|
| `agora list` | 列出所有已注册服务 |
| `agora info <id>` | 查看服务详情 |
| `agora register` / `unregister` | 注册 / 注销服务 |
| `agora discover` | 自动发现工作区内的 MCP 服务 |
| `agora bos resolve <uri>` | 解析 `bos://` 路由 |
| `agora routes` | 查看路由表 |
| `agora search <kw>` | 按关键字搜服务 |
| `agora stats` / `agora health` | 统计与健康检查 |
| `agora market` / `repo` | MCP 工具市场 / 仓库 |
| `agora pipeline` / `pipelines` | 管道定义与执行 |
| `agora mcp` | 启动 MCP Server |
| `agora --json` | 机器可读输出（脚本友好） |

完整列表：`uv run agora --help`。

## 示例

- [`../examples/agora_cli_demo.sh`](../examples/agora_cli_demo.sh) —— 注册、发现、解析路由的最小闭环。

## 常见任务

**把一个新服务接入网格**：在 `projects/agora/etc/bos-services.yaml` 增加条目（域/包/动作/传输/状态），
然后 `agora list` 确认可见，用 `agora bos resolve` 验证路由。

**排查路由不通**：先 `agora health`，再 `agora routes` 看目标是否注册、传输是否匹配。

## 延伸阅读

- [README.md](../README.md) · [ARCHITECTURE.md](../ARCHITECTURE.md)
- [docs/API.md](API.md) · [docs/FAQ.md](FAQ.md) · [docs/TROUBLESHOOTING.md](TROUBLESHOOTING.md)
- BOS 服务清单：`etc/bos-services.yaml`
