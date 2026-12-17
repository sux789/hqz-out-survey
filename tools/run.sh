#!/usr/bin/env bash
# tools/run.sh — 唯一验证入口：七门体检，结果写 doc/health/last_gates.json
#
# 用法:
#   bash tools/run.sh --data data/工作簿1.xlsx --json   # 全量（推荐）
#   bash tools/run.sh --fast --json                     # 快检：跳过单测与前端逻辑测试
#   bash tools/run.sh --status                          # 末尾打印 STATE 草稿
# PASS 退出 0；任一门 FAIL 退出 1；有 SKIP/WARN 时总体 INCOMPLETE。
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CHECKS="$ROOT/tools/checks"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"; elif [ -x /usr/bin/python3 ]; then PY=/usr/bin/python3; else PY=python3; fi
DATA=""; FAST=0; STATUS=0; WANT_JSON=0; JSON_OUT=""; ORIGINAL_ARGS="$*"

while [ $# -gt 0 ]; do
  case "$1" in
    --data) DATA="${2:-}"; shift 2;;
    --out)  shift 2;;
    --fast) FAST=1; shift;;
    --status) STATUS=1; shift;;
    --json) WANT_JSON=1; shift;;
    --json=*) WANT_JSON=1; JSON_OUT="${1#*=}"; shift;;
    -h|--help) sed -n '2,9p' "$0"; exit 0;;
    *) echo "未知参数: $1（-h 看用法）"; exit 2;;
  esac
done

if [ -z "$DATA" ] && [ -d "$ROOT/data" ]; then
  for candidate in "$ROOT"/data/*.xlsx; do
    case "$(basename "$candidate")" in "~\$"*) continue;; esac
    if [ -f "$candidate" ]; then DATA="$candidate"; break; fi
  done
fi

FAILS=0; SKIPS=0; WARNS=0
RESULTS="$(mktemp "${TMPDIR:-/tmp}/gates.XXXXXX")"
trap 'rm -f "$RESULTS"' EXIT
CUR_ID=""; CUR_NAME=""

record() { if [ -n "$CUR_ID" ]; then printf '%s\t%s\t%s\t%s\n' "$CUR_ID" "$CUR_NAME" "$1" "$2" >> "$RESULTS"; fi; }
ok()   { printf '  [PASS] %s\n' "$1"; record PASS "$1"; }
skip() { printf '  [SKIP] %s\n' "$1"; SKIPS=$((SKIPS + 1)); record SKIP "$1"; }
warn() { printf '  [WARN] %s\n' "$1"; WARNS=$((WARNS + 1)); record WARN "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1"; FAILS=$((FAILS + 1)); record FAIL "$1"; }

CUR_ID=input_validate; CUR_NAME="门1 输入校验"
echo "== 门1 输入校验（坏数据入口炸掉） =="
if [ -z "$DATA" ] || [ ! -f "$DATA" ]; then
  bad "未找到可校验的 data/*.xlsx"
else
  if "$PY" "$CHECKS/validate.py" "$DATA"; then ok "输入校验通过：$(basename "$DATA")"; else bad "输入校验失败（见上）"; fi
fi

CUR_ID=unit_tests; CUR_NAME="门2 Python 回归"
echo "== 门2 Python 回归（tests/ unittest） =="
if [ "$FAST" = 1 ]; then
  skip "--fast 跳过 Python 回归"
else
  LOG="$(mktemp "${TMPDIR:-/tmp}/unit.XXXXXX")"
  if (cd "$ROOT" && "$PY" -m unittest discover -s tests > "$LOG" 2>&1); then
    COUNT="$(sed -n 's/^Ran \([0-9][0-9]*\) test.*/\1/p' "$LOG" | tail -n 1)"
    ok "Python 回归全部通过（${COUNT:-?} 项）"
  else
    tail -n 25 "$LOG"; bad "Python 回归有失败（见上）"
  fi
  rm -f "$LOG"
fi

CUR_ID=frontend_tests; CUR_NAME="门3 前端纯逻辑"
echo "== 门3 前端纯逻辑（photo_tpl / photo_exif / auth_urls） =="
if [ "$FAST" = 1 ]; then
  skip "--fast 跳过前端逻辑测试"
elif ! command -v node >/dev/null 2>&1; then
  bad "未安装 Node，无法运行 tests/test_photo_tpl.js"
else
  if (cd "$ROOT" && node tests/test_photo_tpl.js >/dev/null && node tests/test_exif.js >/dev/null && node tests/test_auth_urls.js >/dev/null); then
    ok "photo_tpl + photo_exif + auth_urls 断言全部通过"
  else
    bad "前端纯逻辑测试失败（单独运行 node tests/test_photo_tpl.js / test_auth_urls.js 查看）"
  fi
fi

CUR_ID=index; CUR_NAME="门4 索引一致性"
echo "== 门4 索引一致性（BLOCKS/STATE/doc 编号） =="
if "$PY" "$CHECKS/index_check.py" "$ROOT" --index; then ok "索引未腐化"; else bad "索引腐化（见上）"; fi

CUR_ID=placeholder; CUR_NAME="门5 占位符残留"
echo "== 门5 占位符残留 =="
if "$PY" "$CHECKS/index_check.py" "$ROOT" --placeholder; then ok "无残留占位符"; else bad "入口文件有方括号占位符残留"; fi

CUR_ID=secrets; CUR_NAME="门6 密钥扫描"
echo "== 门6 密钥扫描 =="
if "$PY" "$CHECKS/secret_scan.py" "$ROOT"; then ok "无密钥泄漏"; else bad "疑似凭证泄漏（见上）"; fi

CUR_ID=budget; CUR_NAME="门7 上下文预算"
echo "== 门7 上下文预算 =="
if "$PY" "$CHECKS/context_budget.py" "$ROOT"; then ok "入口文件在预算内"; else bad "入口文件超出上下文预算"; fi

if [ "$WANT_JSON" = 1 ]; then
  echo "== 机器可读结果 =="
  EXTRA=""
  if [ "$FAST" = 1 ]; then EXTRA="--fast"; fi
  if ! "$PY" "$CHECKS/emit_json.py" "$RESULTS" "$ROOT" \
      --out "${JSON_OUT:-doc/health/last_gates.json}" --run-data "$DATA" $EXTRA; then
    echo "结果: ERROR（机器结果生成失败）"; exit 2
  fi
fi

if [ "$STATUS" = 1 ]; then
  echo "== STATE 草稿 =="
  "$PY" "$CHECKS/index_check.py" "$ROOT" --status
fi

echo
if [ "$FAILS" -gt 0 ]; then
  echo "结果: FAIL（${FAILS} 门未过）→ 不许提交；用 bash tools/ai.sh triage 分诊"
  exit 1
fi
if [ "$SKIPS" -gt 0 ] || [ "$WARNS" -gt 0 ]; then
  echo "结果: INCOMPLETE（SKIP ${SKIPS} / WARN ${WARNS}）→ 不能宣称全绿"
  exit 0
fi
echo "结果: PASS（七门全过）"
exit 0
