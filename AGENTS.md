# AGENTS — AI 代理入口（自动加载）

> 本文件遵循 AGENTS.md 约定，可被支持该标准的 AI 编码工具自动注入上下文。

## 会话第一件事：读状态，别读全部

```bash
bash tools/ai.sh brief      # → doc/brief.md（≤4KB：现在 / 门禁 / 约束速查 / 下一步）
```

下面清单按需回查，不要每会话整篇通读：

1. `AI_INSTRUCTIONS.md` — 协作协议 + 完成定义（DOD）
2. `CONSTRAINTS.md` — 硬约束注册表（违反 = 返工）
3. `BLOCKS.md` — 积木注册表（改动先报积木编号）
4. `STATE.md` — 当前状态与已知限制
5. `GLOSSARY.md` — 术语表（名词有歧义先查这里）
6. `doc/002`–`doc/010` — 功能/数据/录入/上传/部署/SHP/AI 全景指挥/头像/验收

## 一条命令判定「做完」

```bash
bash tools/run.sh --data data/工作簿1.xlsx --json   # 七门体检 → doc/health/last_gates.json
bash tools/panorama.sh all                          # 人工智能全景指挥全流程（推荐）
```

- 门 1 输入校验 → 门 2 Python 回归 → 门 3 前端纯逻辑 → 门 4 索引一致 → 门 5 占位符 → 门 6 密钥扫描 → 门 7 上下文预算
- 结果写 `doc/health/last_gates.json`；**全绿之前不要说完成**；有 FAIL 先 `bash tools/ai.sh triage`。

## 交付前 / 排障时

- `bash tools/ai.sh explain` — 改动评审单 `doc/review.md`（风险等级由规则算）
- `bash tools/ai.sh triage` — 最近一次门禁 FAIL/SKIP → `doc/health/TRIAGE.md`
- `bash tools/ai.sh watch --once` — 只读巡检（不改代码、不自动提交）
- `bash tools/ai.sh capabilities --json` — 可用命令 / 产物 / 只读边界
- `bash tools/ai.sh context B06` — 某积木的契约、依赖与文件
- `bash tools/panorama.sh status` — 查看最近的 AI 全景指挥态势报告

## 修改纪律

- 字段/校验改动同时改 `workbook.py`（服务端权威）+ `static/app.js`（前端即时校验）+ 对应测试与 `doc/004`。
- 拍照命名改动同时改 `photo_names.py` + `static/photo_tpl.js` + 两个测试。
- 上传/覆盖/COS/权限改动必须带回归测试，并更新 `CONSTRAINTS.md` / `STATE.md` / 版本说明文档。
- 部署严格走 `deploy.sh`，**部署时不改业务代码**。
- 写迭代/设计文档 `doc/NNN-版本_主题.md`，同步 `STATE.md` 与 `CONSTRAINTS.md`。

## 环境

- 本机 Python：`/usr/bin/python3`（已有 Flask 3.1 / openpyxl 3.1）；Node 22。
- 本地启动：`OUT_LOCAL_USER=管理员 /usr/bin/python3 main.py`；测试用 `unittest` 与 `node`。
- 森林门户凭证：`forest-data/web/.secret_key` 与 `forest_web.db`（线上 `/home/www/bibook_deploy/apps/forest-data/web/`）。
