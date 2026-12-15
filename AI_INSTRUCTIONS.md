# AI 协作协议 + 完成定义（DOD）

## 1. 角色与边界

- **人类**：拍板需求、确认数据口径、在手机上做外业实测、决定是否部署。
- **AI**：读 brief、定位积木、改代码 + 补测试 + 更文档、跑门禁；不绕过门禁、不手改生成物、不把密钥写进仓库、不在未通过测试时宣称完成。
- **只读 vs 写入**：`tools/ai.sh brief/explain/triage/watch` 只读业务代码（只写 `doc/brief.md`、`doc/review.md`、`doc/health/*`）；业务写入只由显式任务触发。

## 2. 标准工作流（六步）

1. **读状态**：`bash tools/ai.sh brief`；歧义名词查 `GLOSSARY.md`。
2. **定位积木**：在 `BLOCKS.md` 找到目标（先报编号），`bash tools/ai.sh context B0x` 看契约与依赖。
3. **先写/改断言**：后端行为进 `tests/test_app.py`；照片命名/水印进 `tests/test_photo_tpl.js`；数据口径更新 `doc/004`。
4. **改实现**：最小改动；服务端校验是权威，前端只做即时提示；错误消息带 Excel 行号或字段名。
5. **验证**：`bash tools/panorama.sh all` 或 `bash tools/run.sh --data data/工作簿1.xlsx --json`；FAIL 用 `triaged`。
6. **收尾**：更新 `STATE.md`、`CONSTRAINTS.md`（新增约束递增编号）、新增 `doc/NNN`；写清反转的旧约束。

## 3. 完成定义（DOD，机器判定）

- 门 1 输入校验 PASS（`data/工作簿1.xlsx` 解析通过；无程序参数时取默认值）。
- 门 2 Python 回归 PASS；门 3 前端纯逻辑 PASS（新增行为必须有断言）。
- 门 4 索引一致 / 门 5 无占位符残留 / 门 6 无密钥泄漏 / 门 7 上下文预算 PASS。
- `bash tools/panorama.sh all` 退出码 0，`doc/health/panorama.md` 门禁总体为 PASS。
- 文档与实现一致：字段、参数、路由、环境变量、部署步骤、测试数量均同步。
- 没有遗留未说明的 SKIP/WARN；如有必须在 `STATE.md` 写明原因。

## 4. 求解纪律

- **先复现再修**：看到 FAIL 先看门禁原文与测试日志，不猜；复现路径写进 `doc/health/TRIAGE.md` 的事实区。
- **坏数据入口炸掉**：Excel 解析错误必须带行号与字段名；禁止静默跳过或回退成空值。
- **历史数据优先**：覆盖更新不得丢已录入字段、照片、轨迹、FID；写库前备份。
- **App 隔离**：COS 对象键强制 `out-survey/` 前缀；本地 `instance/` 独立目录；不碰其它 App 的目录/前缀/settings。
- **交付可验证**：每条需求对应到测试名或手工验收项（见 `doc/010`）。

## 5. 版本与文档

- 每次功能变更写 `doc/NNN-版本_主题.md`，包含：背景、改动、字段/接口影响、测试、约束变化、遗留项。
- `STATE.md` 记录版本、能跑方式、核心口径、最近文档、下一步；`CONSTRAINTS.md` 只增不删（被反转标注清楚）。
- 生成物（`doc/brief.md`、`doc/review.md`、`doc/health/*`、`out/*`）不手改。
