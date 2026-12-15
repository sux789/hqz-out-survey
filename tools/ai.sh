#!/bin/bash
# tools/ai.sh — AI 与评审者统一入口（子命令制）
#   bash tools/ai.sh brief                 生成 doc/brief.md（≤4KB 开场简报）
#   bash tools/ai.sh capabilities [--json] 可用命令/产物/只读边界
#   bash tools/ai.sh context B03 [--json]  查看某积木契约/依赖
#   bash tools/ai.sh plan [--json]         按 BLOCKS 依赖生成执行流
#   bash tools/ai.sh explain               改动评审单 doc/review.md
#   bash tools/ai.sh triage                最近门禁 FAIL → doc/health/TRIAGE.md
#   bash tools/ai.sh watch [--once]        只读巡检（文件一变跑快检 + 分诊）
#   bash tools/ai.sh gates [参数]          等价 bash tools/run.sh --json ...
#   bash tools/ai.sh panorama [子命令]     转交人工智能全景指挥 tools/panorama.sh
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"; elif [ -x /usr/bin/python3 ]; then PY=/usr/bin/python3; else PY=python3; fi
CMD="${1:-}"; shift 2>/dev/null || true

case "$CMD" in
  brief) exec "$PY" "$ROOT/tools/checks/brief.py" "$ROOT" "$@";;
  capabilities|context|plan) exec "$PY" "$ROOT/tools/checks/agent.py" "$ROOT" "$CMD" "$@";;
  explain) exec "$PY" "$ROOT/tools/checks/explain.py" "$ROOT" "$@";;
  triage) exec "$PY" "$ROOT/tools/checks/triage.py" "$ROOT" "$@";;
  watch) exec "$PY" "$ROOT/tools/checks/watch_loop.py" "$ROOT" "$@";;
  gates) exec bash "$ROOT/tools/run.sh" --json "$@";;
  panorama) exec bash "$ROOT/tools/panorama.sh" "$@";;
  -h|--help|help|"") sed -n '2,11p' "$0"; [ -z "$CMD" ] && exit 2; exit 0;;
  *) echo "未知子命令: ${CMD}（bash tools/ai.sh -h 看用法）"; exit 2;;
esac
