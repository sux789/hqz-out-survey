# 积木注册表

> 改动前先报积木编号，`bash tools/ai.sh context B0x` 查契约与依赖；`bash tools/ai.sh plan` 生成执行顺序。

| 编号 | 积木 | 文件 | 依赖 | 契约 |
|---|---|---|---|---|
| B01 | 程序参数解析 | `param_parser.py` | — | 解析「程序参数」sheet；带行号报错；`public_params` 含 `has_track=true`、`has_photo`；`唯一ID列` 允许 `FID`；模板占位符含基础数据表头 |
| B02 | 工作簿与字段规则 | `workbook.py` | B01 | 第一个 sheet 为底表；定位「小班号」表头；小班号之后列可录入；`validate_field` 为服务端权威校验；`parse_workbook` 返回 records/columns/params/id_info |
| B03 | 照片命名与水印 | `photo_names.py`, `static/photo_tpl.js` | B01 | 两侧同口径：目录/文件名模板渲染、空占位符折叠、项目名兜底「林地外业调查」、水印行顺序 |
| B04 | 计算与导出 | `calculations.py`, `export_xlsx.py`, `shp_export.py` | B02 | Haversine 距离/质心；Excel 一表 + 字段说明；SHP zip（points + tracks + prj + cpg + 说明.txt），GBK/DBF |
| B05 | 腾讯云 COS | `cos_client.py`, `cloud_sync.py` | — | 标准库 v5 签名 PUT/DELETE/signed_url；软件层强制 `out-survey` 前缀；settings 从本应用 SQLite 读取 |
| B06 | 后端应用 | `app.py`, `main.py` | B01, B02, B03, B04, B05, B09 | Flask 工厂 `create_app(prefix)`；WAL SQLite；/api 与 /admin/api 路由；照片上传→本地+COS 状态机；SHP/Excel 导出；种子导入 `data/工作簿1.xlsx` |
| B07 | 前端录入与工具 | `static/app.js`, `static/photo_exif.js`, `static/auth_urls.js`, `static/style.css` | B03, B06 | 路由 #/ → #/project/id → #/sub/id；逐行表单+即时校验+自动保存；拍照压缩水印上传；轨迹地图/缓存/上传；手机优先样式 |
| B08 | 页面与后台 | `templates/index.html`, `templates/admin.html`, `static/admin.js` | B06, B07 | 移动端视口页面；后台 Excel 上传/覆盖/隐藏、下载 SHP、COS 存储表单、照片状态重试、日志 |
| B09 | 认证与审计 | `auth.py`, `audit.py` | — | 只读 forest-data 登录态；@login_required/@admin_required；audit_log 写入失败不影响业务 |
| B10 | AI 全景指挥入口 | `tools/ai.sh`, `tools/panorama.sh`, `tools/run.sh` | B11 | 统一子命令；七门体检写 last_gates.json；全景报告 panorama.md/json；只读巡检 |
| B11 | 门禁检查脚本 | `tools/checks/validate.py`, `tools/checks/index_check.py`, `tools/checks/secret_scan.py`, `tools/checks/context_budget.py`, `tools/checks/brief.py`, `tools/checks/explain.py`, `tools/checks/triage.py`, `tools/checks/watch_loop.py`, `tools/checks/agent.py`, `tools/checks/emit_json.py`, `tools/checks/panorama_report.py` | — | 每个脚本独立可跑、退出码 0/1/2；不修改业务代码 |
| B12 | 部署与 App 壳 | `deploy.sh`, `deploy/out-survey.appspec`, `capacitor.config.json`, `tools/build_www.py`, `android/app/src/main/java/top/bibook/outsurvey/MainActivity.java` | B06 | gateway appspec 挂载 `/out-survey`；deploy.sh 预检+备份+同步+HUP；Capacitor 远程壳 appId top.bibook.outsurvey；原生相机插件 |
| B13 | 测试 | `tests/test_app.py`, `tests/test_photo_tpl.js`, `tests/test_exif.js`, `tests/test_auth_urls.js` | B02, B03, B04, B05, B06 | Python 20 项 + 前端 55 项断言；覆盖字段映射/FID/校验/照片/COS/轨迹/导出/覆盖/权限/并发种子/登录地址 |
| B14 | 应用头像 | `tools/make_icon.py`, `assets/icon.svg` | — | 可复现生成 assets/icon-*.png、static/icon-192.png、favicon、android mipmaps |
| B15 | 项目文档 | `README.md`, `doc/002-v1.0_功能说明.md`, `doc/003-v1.0_数据结构与字段映射.md`, `doc/004-v1.0_录入规则与校验.md`, `doc/005-v1.0_拍照轨迹与上传流程.md`, `doc/006-v1.0_部署说明.md`, `doc/007-v1.0_SHP导出与Excel导出说明.md`, `doc/008-v1.0_人工智能全景指挥流程.md`, `doc/009-v1.0_应用头像设计说明.md`, `doc/010-v1.0_验收与测试说明.md`, `doc/011-v1.0.0_GitHub打包与产物命名.md`, `doc/012-v1.0.1_首次上线与App登录修复.md` | B01, B02, B03, B04, B05, B06, B07, B08, B10, B11, B12, B13, B14 | 文档与实现一致；字段/参数/接口/部署/测试数量可核对 |
