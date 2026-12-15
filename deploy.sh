#!/usr/bin/env bash
# 部署到 gateway（与 hqz-survey / exp-survey / supervision 同一套 appspec 模型）
# - 代码同步：只推运行必需文件；数据目录（instance/）不覆盖
# - appspec 落到 gateway/apps_root：新应用接入 = 一份 appspec，不改 gateway 代码
# - 首页 apps 表登记（幂等）
# - 优雅重载 gateway（HUP），影响面小于 restart
# 首次部署需安装依赖：INSTALL=1 bash deploy.sh
set -euo pipefail

REMOTE=${REMOTE:-www@forest.bibook.top}
DEST=${DEST:-/home/www/bibook_deploy/apps/out-survey}
APPSPEC=${APPSPEC:-./deploy/out-survey.appspec}
GATEWAY=${GATEWAY:-/home/www/bibook_deploy/apps/gateway}
DB=${DB:-/home/www/bibook_deploy/apps/forest-data/web/forest_web.db}
# v1.0 起启用 WAL：备份必须走 sqlite3 .backup（会合并 -wal）
SURVEY_DB=${SURVEY_DB:-/home/www/bibook_deploy/apps/out-survey/instance/out_survey.sqlite3}
KEEP_BACKUPS=${KEEP_BACKUPS:-10}

if [ ! -f "$APPSPEC" ]; then
  echo "缺少 appspec：$APPSPEC" >&2
  exit 2
fi

echo "0/6 预检 forest-data 凭证（统一账号靠它，缺一个全员登录失效）"
if ! ssh "$REMOTE" "test -r /home/www/bibook_deploy/apps/forest-data/web/.secret_key && test -r '$DB'"; then
  echo "预检失败：gateway 进程读不到 forest-data 的 .secret_key 或 forest_web.db" >&2
  echo "  期望：/home/www/bibook_deploy/apps/forest-data/web/{.secret_key,forest_web.db} 对 www 可读" >&2
  exit 3
fi

echo "1/6 备份线上数据库（WAL 下必须用 sqlite3 .backup）"
ssh "$REMOTE" "
  set -e
  DB='${SURVEY_DB}'
  DIR=\$(dirname \"\$DB\")
  mkdir -p \"\$DIR/backups\"
  if [ -f \"\$DB\" ]; then
    TS=\$(date +%Y%m%d_%H%M%S)
    OUT=\"\$DIR/backups/deploy_\${TS}.sqlite3\"
    sqlite3 \"\$DB\" \".backup '\$OUT'\"
    sqlite3 \"\$OUT\" 'PRAGMA integrity_check;' | grep -qx ok || { echo '  备份完整性校验失败，部署中止' >&2; exit 4; }
    ls -1t \"\$DIR/backups\"/*.sqlite3 2>/dev/null | tail -n +$((KEEP_BACKUPS + 1)) | xargs -r rm -f || true
    echo \"  已备份并校验 → \$OUT\"
  else
    echo '  首次部署，无库可备份'
  fi
"

echo "2/6 建目录并同步代码 → ${REMOTE}:${DEST}"
ssh "$REMOTE" "mkdir -p '$DEST/instance' '$GATEWAY/apps_root'"
rsync -avz --exclude '__pycache__/' --exclude '*.pyc' --exclude '.DS_Store' \
  ./app.py ./auth.py ./audit.py ./workbook.py ./param_parser.py ./photo_names.py \
  ./calculations.py ./export_xlsx.py ./shp_export.py ./cos_client.py ./cloud_sync.py \
  ./main.py ./requirements.txt \
  "$REMOTE:$DEST/"
# 默认模板随代码部署（不覆盖线上已有 data/）
rsync -avz --exclude '__pycache__/' --exclude '.DS_Store' ./templates/ "$REMOTE:$DEST/templates/"
rsync -avz --exclude '__pycache__/' --exclude '.DS_Store' ./static/ "$REMOTE:$DEST/static/"
ssh "$REMOTE" "mkdir -p '$DEST/data'"
rsync -avz --exclude '.DS_Store' ./data/工作簿1.xlsx "$REMOTE:$DEST/data/" 2>/dev/null || true

echo "3/6 同步 appspec → ${GATEWAY}/apps_root/out-survey.appspec"
scp -q "$APPSPEC" "$REMOTE:$GATEWAY/apps_root/out-survey.appspec"

echo "4/6 首页 apps 表登记（幂等）"
ssh "$REMOTE" "sqlite3 '$DB' \"INSERT OR IGNORE INTO apps(code,name,description,base_path,is_active,created_at) \
  VALUES('out-survey','林地外业调查','林地外业调查（Excel+拍照轨迹上传+COS+SHP）','/out-survey',1,datetime('now','localtime'))\""

if [ "${INSTALL:-0}" = "1" ]; then
  echo "5/6 安装 Python 依赖"
  ssh "$REMOTE" "cd '$DEST' && python3 -m pip install --user -r requirements.txt"
else
  echo "5/6 跳过依赖安装（首次部署请加 INSTALL=1）"
fi

echo "6/6 优雅重载 gateway 并验证"
ssh "$REMOTE" "pid=\$(systemctl --user show -p MainPID --value gateway.service); \
  if [ -n \"\$pid\" ] && [ \"\$pid\" != 0 ]; then kill -HUP \"\$pid\"; else systemctl --user restart gateway.service; fi"
sleep 3
code=$(curl -s -o /dev/null -w "%{http_code}" https://forest.bibook.top/out-survey/)
loc=$(curl -s -o /dev/null -w "%{redirect_url}" https://forest.bibook.top/out-survey/)
echo "deploy: 已同步；GET /out-survey/ → $code ${loc:+→ $loc}"
case "$loc" in
  *forest/login*) echo "  登录跳转正常（统一账号）" ;;
  *) echo "  警告：未跳到 /forest/login，检查 secret_key / FOREST_DB" >&2 ;;
esac
