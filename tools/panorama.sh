#!/usr/bin/env bash
# 人工智能全景指挥（AI Panorama Command）— 一条命令跑完全景流程
#
# 用法:
#   bash tools/panorama.sh all       # 全流程：简报→输入校验→单测→前端→七门→全景报告
#   bash tools/panorama.sh brief     # 仅生成 doc/brief.md
#   bash tools/panorama.sh validate  # 仅校验 data/*.xlsx → out/validation-summary.json
#   bash tools/panorama.sh tests     # 仅 Python + Node 测试
#   bash tools/panorama.sh gates     # 仅七门体检（写 doc/health/last_gates.json）
#   bash tools/panorama.sh report    # 仅生成 doc/health/panorama.{md,json}
#   bash tools/panorama.sh status    # 打印最近全景报告
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"; elif [ -x /usr/bin/python3 ]; then PY=/usr/bin/python3; else PY=python3; fi
DATA="${DATA:-$ROOT/data/工作簿1.xlsx}"
LOG_DIR="$ROOT/doc/health"
LOG="$LOG_DIR/panorama.log"
mkdir -p "$LOG_DIR" "$ROOT/out"
CMD="${1:-all}"
RC=0

say() { printf '[全景指挥] %s\n' "$1" | tee -a "$LOG"; }
step_brief() { say "① 生成开场简报"; "$PY" "$ROOT/tools/checks/brief.py" "$ROOT" >/dev/null && say "简报 → doc/brief.md"; }
step_validate() { say "② 输入工作簿校验：$(basename "$DATA")"; "$PY" "$ROOT/main.py" --data "$DATA" --out "$ROOT/out" | tee -a "$LOG" || RC=1; }
step_tests() {
  say "③ 单元回归（Python + Node）"
  if (cd "$ROOT" && "$PY" -m unittest discover -s tests > "$LOG_DIR/.unit.log" 2>&1); then
    tail -n 3 "$LOG_DIR/.unit.log" | tee -a "$LOG"
  else
    tail -n 30 "$LOG_DIR/.unit.log" | tee -a "$LOG"
    say "Python 单测未通过"; RC=1
  fi
  rm -f "$LOG_DIR/.unit.log"
  if (cd "$ROOT" && node tests/test_photo_tpl.js >/dev/null 2>&1 && node tests/test_exif.js >/dev/null 2>&1); then
    say "前端纯逻辑测试通过（photo_tpl + photo_exif）"
  else
    say "前端纯逻辑测试未通过"; RC=1
  fi
}
step_gates() { say "④ 七门体检"; bash "$ROOT/tools/run.sh" --data "$DATA" --json 2>&1 | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || RC=1; }
step_report() { say "⑤ 生成全景态势报告"; "$PY" "$ROOT/tools/checks/panorama_report.py" "$ROOT" | tee -a "$LOG" || RC=1; }

case "$CMD" in
  brief) step_brief;;
  validate) step_validate;;
  tests) step_tests;;
  gates) step_gates;;
  report) step_report;;
  status) if [ -f "$LOG_DIR/panorama.md" ]; then cat "$LOG_DIR/panorama.md"; else say "尚无全景报告，先执行 bash tools/panorama.sh all"; fi;;
  all) say "开始 人工智能全景指挥 全流程 $(date '+%Y-%m-%d %H:%M:%S')"; step_brief; step_validate; step_tests; step_gates; step_report;;
  -h|--help) sed -n '2,11p' "$0"; exit 0;;
  *) echo "未知子命令：${CMD}（bash tools/panorama.sh -h 看用法）"; exit 2;;
esac
exit "$RC"
