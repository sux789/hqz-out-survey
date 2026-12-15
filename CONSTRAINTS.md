# 硬约束注册表

> 规则：新约束递增编号；每条标注来源版本；被反转的旧约束**不删**，标注「已被 Cxx 反转」。
> 能升级成可执行断言的约束优先升级（测试或 `tools/checks/`）。AI 改代码前必读。

| 编号 | 约束 | 来源版本 | 反转链 |
|---|---|---|---|
| C01 | `tools/` 与 `deploy.sh` 中 shell 变量后紧跟非 ASCII 字符必须写 `${var}`。原因：macOS 自带 bash 3.2 会把多字节字符并入变量名 → `unbound variable` | v1.0 | — |
| C02 | 禁止手改生成物（`doc/brief.md`、`doc/review.md`、`doc/health/*`、`out/*`、`www/static/`）。改来源后重跑命令；手改即产生第二份真相 | v1.0 | — |
| C03 | 文件检查/密钥扫描/索引检查必须跳过 `__MACOSX`、`.idea`、`.vscode`、缓存目录与 `instance/`。原因：幽灵文件造假 PASS；运行库可能含用户数据 | v1.0 | — |
| C04 | 第一个 sheet 永远是基础数据（程序参数放第一张 → 报错）；表头按文本与合并区域定位，禁止硬编码列号；结构性坏数据/坏值必须带 Excel 行号报错，不许 Python 异常逃逸 | v1.0 | — |
| C05 | 唯一ID列来自程序参数（默认 `小班号`）。本应用工作簿配 `FID` 但底表无 FID 列 → 导入时自动生成稳定 FID 流水号；此时覆盖更新按 `小班号` 匹配（要求表内唯一）且**保留已分配 FID**；表里有 FID 列则按 FID 值严格匹配（非空且唯一）。保留已有小班号与底表历史数据 | v1.0 | — |
| C06 | 「程序参数」sheet 是配置不是数据：未知 key / 重复 key / 全角分隔符 / 非法取值 / 越界数值 / 隐藏列不在表头 / 未知占位符全部带 Excel 行号报错；无参数表时取默认值 | v1.0 | — |
| C07 | **轨迹常开**：轨迹记录与上传是核心能力，不因 `功能` 缺少「轨迹」而关闭；`功能` 只控制拍照工具显隐（`has_photo`）。本应用工作簿 `功能=拍照` 仍显示轨迹。原因：需求明确要求每小班轨迹记录与上传 | v1.0 | 反转 exp-survey C17 |
| C08 | **录入范围 = 小班号之后的表头列**（顺序即表头顺序），小班号及之前列固定不可改。录入写入 `survey_json`（覆盖层），读取时有效值 = 底表值 + 覆盖值；留空提交 = 清除覆盖、回退底表值；未知/不可录入字段拒绝并列出可录入字段 | v1.0 | — |
| C09 | **覆盖更新保历史**：按唯一键对齐后就地更新原记录（id 不变 → 照片/轨迹外键不丢）；保留 `survey_json`、`track_json`、照片；仅旧表有的行不删；写库前备份 JSON 到 `instance/backups/`；确认文件名必须服务端比对；失败删除本次落盘文件与库内写入保持一致 | v1.0 | — |
| C10 | **App 上传目录隔离**：COS 对象键固定以 `out-survey/` 开头（`cos_prefix` 只允许 `out-survey` 或其子目录，其它前缀报错）；本地 `instance/photos`、`instance/uploads`、`instance/out_survey.sqlite3` 独立；COS 凭据仅存本应用 SQLite settings，接口不回显 SecretKey，留空不覆盖 | v1.0 | — |
| C11 | **上传/覆盖/隐藏/存储设置只在 `/admin/`**：所有 `/admin/api/*` 必须 `@admin_required`；App 端 `POST /api/projects` 永久 403；覆盖限上传人本人或管理员；隐藏=软删除只置 `is_active=0`，归档确认必须服务端比对文件名 | v1.0 | — |
| C12 | **登录态只读 forest-data**：`SECRET_KEY` 取 `forest-data/web/.secret_key`；`SESSION_COOKIE_PATH="/"`、不设 `APPLICATION_ROOT`、不写 session；跳转只用 `request.script_root` / `login_url`；清历史前缀 cookie | v1.0 | — |
| C13 | SQLite 启用 WAL + `timeout=15s` + `busy_timeout=15000`；备份必须 `sqlite3 .backup`（`deploy.sh`）；坏 JSON 读取转成带定位的 `WorkbookError` 而非 500 | v1.0 | — |
| C14 | **SHP 导出**：纯标准库写 ESRI Shapefile（Point + PolyLine），WGS-84（x=经度 y=纬度），DBF 用 GBK + `.cpg=GBK`；代表点=轨迹点均值（无轨迹取照片坐标均值），无坐标小班跳过并在 `说明.txt` 列出；字段对照写入说明 | v1.0 | — |
| C15 | **Excel 导出**：有效值口径（覆盖值优先于底表），首列 FID/唯一ID，附加照片数/轨迹点数/轨迹长度/已录入项/更新时间/录入人，并附「字段说明」sheet | v1.0 | — |
| C16 | **手机录入界面人性化**：字段按表头逐行单列；输入框最小高度 ≥48px、字号 16px、数值用 `inputmode`；即时行内校验 + 候选 chips + 自动保存（1.2s 防抖）+ 底部固定保存条 + 上下小班切换；来源标签区分 底表/已录入/待填 | v1.0 | — |
| C17 | **照片口径**：只许现拍（不提供相册旧图入口）；压缩按参数「压缩最长边/压缩质量」；水印按「水印内容」由 `photo_tpl.js` 生成；时间/坐标优先原片 EXIF；服务器按模板重算权威目录/文件名（缺列占位符渲染为空并折叠重复分隔符），同名自动追加 `_2`；本地保留 + COS 更新状态机 `local/cos_ok/cos_failed`，失败可后台重试 | v1.0 | — |
| C18 | **审计日志不阻断业务**：写日志失败只告警；actor 只认登录态；关键动作（上传/覆盖/隐藏/恢复/录入/拍照/轨迹/导出/重试/存储设置）必须留痕 | v1.0 | — |
| C19 | **缓存口径**：HTML `no-cache`；静态资源带 `?v=ASSET_VERSION` 长缓存；模板修改需递增 `ASSET_VERSION`（发版后 WebView 不拿旧 JS） | v1.0 | — |
| C20 | **交付门禁**：`bash tools/run.sh --data data/工作簿1.xlsx --json` 七门全 PASS、`bash tools/panorama.sh all` 退出 0 才可宣称完成；新增行为必须带断言；`STATE.md` 与 `doc/NNN` 同步 | v1.0 | — |
| C21 | **应用身份配置**：App 名「林地外业调查」、appId `top.bibook.outsurvey`、网关前缀 `/out-survey`、部署目录 `/home/www/bibook_deploy/apps/out-survey`、数据库 `instance/out_survey.sqlite3`；头像产物由 `tools/make_icon.py` 生成，不手改 PNG | v1.0 | — |
