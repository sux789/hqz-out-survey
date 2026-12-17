# STATE — 状态快照

- **版本**：v1.0.1 ｜ **更新**：2026-12-17
- **能跑**：`OUT_LOCAL_USER=管理员 /usr/bin/python3 main.py` → <http://127.0.0.1:5000>；未设置环境变量则跳森林门户登录。
- **账号**：只读 forest-data 门户（`is_admin=1` 管理员），不自建账号；`OUT_LOCAL_USER` 仅本地调试。
- **数据**：启动时若库为空且 `data/工作簿1.xlsx` 存在，自动导入为种子项目（上传人「系统初始化」）；后台可继续上传/覆盖/隐藏。
- **基础表**：16 列；前 5 列固定（县区/乡镇/村委会/村民小组/小班号），小班号之后 11 列录入；首条 `xb-01` 历史值保留。
- **唯一ID列**：程序参数 `FID`，底表无 FID 列 → 自动生成稳定流水号；覆盖更新按小班号匹配并保留旧 FID。
- **参数**：项目名称「2026年度威信县中幼林抚育」、功能「拍照」、调查树种「杉木 柳杉 其他阔叶」、轨迹采样 5s、压缩 1440px/0.8、目录/文件名/水印均按工作簿；**轨迹常开**（C07）。
- **录入**：小班号之后按表头逐行；覆盖层 `survey_json`，留空清除回退底表；服务端 `validate_field` 权威校验（数字范围/小数位/整数/树种组成系数合计 10）；手机端自动保存 + 底部保存条 + 上下小班。
- **照片**：现拍 → EXIF 优先 → 压缩水印 → `POST /api/subcompartments/<id>/photos` → 本地保留 + COS 转存（`out-survey/` 前缀）；状态 `local/cos_ok/cos_failed`，后台可重试。
- **轨迹**：Leaflet + Esri 卫星底图；watchPosition 节流；每 5 点自动上传；localStorage 断网缓存；GPX 导出。
- **导出**：Excel 一键（有效值 + 统计 + 字段说明）；SHP zip（WGS-84 点/线图层 + DBF GBK + 说明.txt），后台「下载 SHP」。
- **已验证**：Python 20 项 + Node photo_tpl 26 项 + photo_exif 20 项 + auth_urls 9 项；七门门禁 + 全景报告脚本；线上首次部署与 v1.0.1 APK 登录回跳修复见 `doc/012`。
- **部署**：`bash deploy.sh`（预检→备份→同步→appspec→登记→HUP）；**2026-12-17 首次上线** `https://forest.bibook.top/out-survey/`（appspec+apps 表已登记、种子项目 1 个）；APK `top.bibook.outsurvey` 由 GitHub Actions 出包（仓库 `sux789/hqz-out-survey`，`v1.0.1` 资产 `hqz-out-survey-v1.0.1.apk`，versionCode 2；命名与签名见 `doc/011`）。
- **头像**：`assets/icon-1024.png` 等 + `static/icon-192.png` + android mipmaps；生成脚本 `tools/make_icon.py`。
- **最近文档**：doc/012-v1.0.1_首次上线与App登录修复.md ｜ **活跃约束**：C01–C21
- **已知限制**：1. 底表不含几何边界，SHP 只能导出调查点/轨迹线（代表点口径见 doc/007）；2. 底表无林班号/样地号列，参数模板里的这两个占位符渲染为空并折叠分隔符；3. 无全量离线包（在线优先，仅轨迹点断网缓存）；4. COS 真实桶上传需管理员在后台配置凭据后现场验证。
- **下一步**：1. 把 `hqz-out-survey-v1.0.1.apk` 传到蒲公英并真机验证登录回跳/内置页/拍照；2. 线上 `/admin/` 配置 COS 并用测试项目实拍验证对象键；3. 移动端实测录入自动保存、水印、轨迹上传；4. 按现场反馈调整水印/字号与目录模板（改程序参数即可，不改代码）。

## 资产活跃度

| 资产 | 版本 | 作用 | 处置 |
|---|---|---|---|
| `workbook.py` | v1.0 | 基础表解析、字段规则、FID 自动规则、统一校验 | 保留 |
| `param_parser.py` | v1.0 | 程序参数校验与默认值（轨迹常开、FID 宽容） | 保留 |
| `photo_names.py` / `static/photo_tpl.js` | v1.0 | 目录/文件名/水印模板（服务端 + 前端同口径） | 保留 |
| `app.py` | v1.0 | 路由、上传/覆盖、照片/COS、轨迹、导出、权限 | 保留 |
| `cloud_sync.py` / `cos_client.py` | v1.0 | COS 签名与 App 隔离前缀上传 | 保留 |
| `shp_export.py` / `export_xlsx.py` | v1.0 | SHP zip 与 Excel 导出 | 保留 |
| `static/app.js` / `admin.js` / `style.css` | v1.0.1 | 手机录入界面、后台、移动优先样式 | 保留 |
| `static/auth_urls.js` | v1.0.1 | Web/APK 内置页登录与链接地址解析（APK 走绝对站点地址 + `from_app=1`） | 保留 |
| `auth.py` / `audit.py` | v1.0 | 门户统一账号、审计日志 | 保留 |
| `tools/ai.sh` / `panorama.sh` / `run.sh` | v1.0 | AI 全景指挥与七门门禁 | 保留 |
| `tools/checks/*` | v1.0 | 校验/索引/密钥/预算/简报/评审/分诊/巡检/报告 | 保留 |
| `tests/*` | v1.0.1 | 20 + 55 项回归断言（含并发种子、登录地址解析） | 保留 |
| `tools/make_icon.py` / `assets/*` | v1.0 | 应用头像生成与产物 | 保留 |
