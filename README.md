# 林地外业调查

Excel 驱动的林地外业调查 App：管理员在 `/admin/` 上传调查表，调查员在手机端按小班、在「小班号」之后按表头逐行录入基础数据，实时校验并自动保存；每个小班可现拍照片（压缩 + 水印 + EXIF，上传服务器并转存腾讯云 COS）与记录卫星轨迹（保存上传、GPX 导出）。后台还提供覆盖更新（保留历史录入/照片/轨迹）、Excel 导出与 **SHP 下载**。

- **线上**：`https://forest.bibook.top/out-survey/`（gateway 挂载，appspec 在 `deploy/`）
- **本地**：`OUT_LOCAL_USER=管理员 /usr/bin/python3 main.py` → <http://127.0.0.1:5000>
- **App**：`top.bibook.outsurvey`「林地外业调查」，Capacitor 远程 URL 壳（网页更新无需重装）

## 数据与程序参数（以 `data/工作簿1.xlsx` 为准）

- **第一个 sheet**（`data`）是基础数据：16 列表头，1 条示例记录 `小班号 = xb-01`。前 5 列（县区/乡镇/村委会/村民小组/小班号）是固定底表字段；**小班号之后的 11 列**是录入字段（现状地类、起源、立木类型、优势树种（组）、树种组成、龄组（产期）、平均树高(m)、平均胸径/地径(cm)、郁闭度（盖度）、每公顷株数（株）、每公顷蓄积(m3)）。字段映射、别名、校验规则见 `doc/003`、`doc/004`。
- **程序参数 sheet**：13 个 key 全部按工作簿原值生效。其中两条特殊约定：
  1. `唯一ID列 = FID`，但基础数据没有 FID 列 → 导入时**自动生成稳定 FID**（`1, 2, …`），已有小班号与底表历史数据原样保留；覆盖更新按「小班号」匹配，已分配的 FID 不变。
  2. `功能 = 拍照` 按工作簿解析，但**轨迹记录与上传是本应用核心能力，常开**（`has_track=true`）；`功能` 只控制拍照工具显隐。

## 账号与权限

- 统一账号：只读森林门户 `forest-data/web/forest_web.db` 的登录态，不自建账号。
- `/admin/` 需 `is_admin=1`。覆盖更新需上传人本人或管理员；隐藏为软删除（`is_active=0`），可恢复。
- 本地调试：`OUT_LOCAL_USER=姓名 /usr/bin/python3 main.py` 免登录（等同管理员）。

## 核心功能

| 模块 | 说明 |
|---|---|
| 小班列表 | 按乡镇/村筛选、任意字段模糊搜索；显示每个小班录入进度、照片数（含已上云）、轨迹点数/里程 |
| 录入页（手机优化） | 小班号之后按表头逐行渲染；大触控输入框、`inputmode`、候选 chips、行内校验、停顿 1.2s 自动保存 + 底部保存条；上/下一个小班 |
| 拍照 | 现拍（原生相机 / capture 输入，无相册旧图入口）→ EXIF 优先 → 压缩水印 → 上传服务器 → 本地保留 + 转存 COS（`out-survey/` 前缀隔离）→ 状态 `local/cos_ok/cos_failed` 可见，后台可重试 |
| 轨迹 | Leaflet + Esri World Imagery 卫星底图；按「轨迹采样间隔」节流；每 5 点自动上传，断网本机缓存；GPX 导出 |
| 后台 | Excel 新上传 / 覆盖更新（预检、手输文件名确认、写前备份）、下载源文件、导出 Excel、**下载 SHP（zip）**、COS 配置、照片上云状态与重试、操作日志 |
| 导出 | Excel：底表全部字段 + 有效值 + 照片/轨迹统计 + 字段说明 sheet；SHP：WGS-84 点/线图层 + DBF(GBK) + 说明.txt |

## 三条命令

```bash
bash tools/ai.sh brief                         # 开工：4KB 简报 → doc/brief.md
bash tools/run.sh --data data/工作簿1.xlsx --json   # 七门体检 → doc/health/last_gates.json
bash tools/panorama.sh all                     # 人工智能全景指挥全流程（简报/校验/测试/门禁/报告）
```

## 测试

```bash
/usr/bin/python3 -m unittest discover -s tests -v   # 20 项：工作簿/校验/API/照片/COS/轨迹/导出/覆盖/权限/并发种子
node tests/test_photo_tpl.js                        # 26 项断言：目录/文件名/水印
node tests/test_exif.js                             # 20 项：EXIF 读回写
node tests/test_auth_urls.js                        # 9 项：Web/APK 内置页登录与链接解析
```

## 目录结构

```text
app.py / auth.py / audit.py / workbook.py / param_parser.py / photo_names.py
calculations.py / export_xlsx.py / shp_export.py / cos_client.py / cloud_sync.py / main.py
templates/index.html admin.html    static/app.js admin.js style.css photo_tpl.js photo_exif.js icon-192.png
assets/icon.svg icon-1024.png ...  android/（Capacitor 壳）  deploy/ deploy.sh
tools/ai.sh panorama.sh run.sh make_icon.py build_www.py checks/*
tests/test_app.py test_photo_tpl.js test_exif.js
doc/001–010 数据/录入/上传/部署/SHP/AI 全景指挥/头像/验收文档
```

## 文档地图

- 功能说明 `doc/002` ｜ 数据结构与字段映射 `doc/003` ｜ 录入规则与校验 `doc/004`
- 拍照轨迹与上传流程 `doc/005` ｜ 部署说明 `doc/006` ｜ SHP/Excel 导出说明 `doc/007`
- 人工智能全景指挥流程 `doc/008` ｜ 应用头像设计说明 `doc/009` ｜ 验收与测试说明 `doc/010`

## 部署

```bash
bash deploy.sh               # 日常：预检 forest-data → 备份库 → 同步代码/模板/静态 → appspec → 登记 → HUP
INSTALL=1 bash deploy.sh     # 首次：附带 pip install -r requirements.txt
```

部署后匿名访问 `GET /out-survey/` 应 302 到 `/forest/login?next=/out-survey/`。

APK 由 GitHub Actions 打包并发布 GitHub Releases（`top.bibook.outsurvey`）：

- 最新：<https://github.com/sux789/hqz-out-survey/releases/tag/v1.0.1>（资产 `hqz-out-survey-v1.0.1.apk`，修复 APK 内置页登录链接）
- 后续版本：改 `android/app/build.gradle` 的 `versionName` / `versionCode` → 提交 → `git tag -a vX.Y.Z && git push origin vX.Y.Z`（tag 必须等于 `v` + `versionName`）
- Debug 工件：推 `android/**`、`www/**`、`templates/**`、`static/**` 或手动触发，产物 `hqz-out-survey-v<versionName>-debug-apk`

详见 `doc/011` 与 `doc/006`。
