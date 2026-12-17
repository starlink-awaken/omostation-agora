#!/usr/bin/env bash
# Agora 最小闭环演示：列服务 → 健康检查 → 解析 BOS 路由 → 搜索工具。
#
# 运行：cd omostation-agora && uv run bash examples/agora_cli_demo.sh
set -euo pipefail

echo "== 1. 服务列表 =="
uv run agora list

echo
echo "== 2. 健康检查 =="
uv run agora health || echo "(健康检查需要本地服务在跑；此处仅演示调用方式)"

echo
echo "== 3. 解析 BOS 路由 =="
uv run agora bos resolve bos://memory/mos/status || echo "(路由目标未注册时会有提示)"

echo
echo "== 4. 搜索工具 =="
uv run agora search "memory" || true

echo
echo "== 5. 机器可读输出 =="
uv run agora stats --json | head -20 || uv run agora stats || true
