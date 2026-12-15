#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""改动评审单 doc/review.md：改了哪些文件、风险等级、命中约束、必跑验证。"""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RULES = [
    ("app.py", "后端接口/鉴权/上传写路径", "高", "必跑全部 unittest + 手工验证 /admin 覆盖与 COS 重试"),
    ("workbook.py", "字段映射与录入校验", "高", "必跑 tests/test_app.py 的 WorkbookTests"),
    ("param_parser.py", "程序参数解析", "高", "验证 data/工作簿1.xlsx 解析与坏参数报错"),
    ("cloud_sync.py", "COS 上传与 App 前缀隔离", "高", "验证 out-survey/ 前缀与密钥落库不回显"),
    ("shp_export.py", "SHP 二进制导出", "中", "验证 zip 内 .shp/.shx/.dbf/.prj 结构与坐标"),
    ("static/", "前端交互", "中", "node tests/test_photo_tpl.js；手机视口手测录入/拍照/轨迹"),
    ("templates/", "页面结构", "中", "检查移动端布局与脚本引用"),
    ("deploy.sh", "部署脚本", "高", "bash -n deploy.sh；线上先预检 forest-data"),
    ("tests/", "测试", "低", "unittest discover -s tests -v"),
]


def git_output(root, args):
    try:
        res = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
        return res.stdout if res.returncode == 0 else ""
    except Exception:
        return ""


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    status = git_output(root, ["status", "--porcelain"]) if (root / ".git").exists() else ""
    changed = []
    for line in status.splitlines():
        if len(line) >= 4:
            changed.append(line[3:].strip())
    if not (root / ".git").exists():
        changed = ["（未初始化 git，无法自动列出改动；请人工核对本次修改的文件）"]
    gate_path = root / "doc/health/last_gates.json"
    gates = {}
    if gate_path.exists():
        try:
            gates = json.loads(gate_path.read_text(encoding="utf-8"))
        except ValueError:
            gates = {}
    hits = []
    level = "低"
    order = {"低": 0, "中": 1, "高": 2}
    for pattern, area, risk, verify in RULES:
        if any(pattern in item for item in changed):
            hits.append((pattern, area, risk, verify))
            if order[risk] > order[level]:
                level = risk
    lines = [
        "# 改动评审单（自动生成，勿手改）",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"风险等级：**{level}**（规则算，不由模型自评）",
        "", "## 改动文件"] + [f"- `{item}`" for item in changed] + ["", "## 命中规则"]
    if hits:
        for pattern, area, risk, verify in hits:
            lines += [f"- `{pattern}` · {area} · 风险 {risk}", f"  - 必跑验证：{verify}"]
    else:
        lines.append("- 无（或未识别到关键文件改动）")
    lines += ["", "## 最近一次门禁"]
    if gates.get("gates"):
        lines.append(f"- 总体：{gates.get('overall')}（{gates.get('generated_at', '')}）")
        for gate in gates["gates"]:
            lines.append(f"- {gate['status']} · {gate['name']}：{gate['detail']}")
    else:
        lines.append("- 尚无门禁结果，交付前必须跑 `bash tools/run.sh --data data/工作簿1.xlsx --json`")
    lines += ["", "## 交付前检查", "- [ ] `bash tools/panorama.sh all` 全绿",
              "- [ ] 新增/变更行为有测试覆盖，文档与 STATE.md 已同步",
              "- [ ] 没有把 COS 密钥、账号或真实用户数据写进代码/git"]
    out = root / "doc/review.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"评审单已生成：{out}（风险 {level}）")


if __name__ == "__main__":
    main()
