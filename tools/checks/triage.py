#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把最近一次门禁 FAIL/SKIP 转成 doc/health/TRIAGE.md（事实 + 候选原因 + 处置顺序）。"""
import json
import sys
from datetime import datetime
from pathlib import Path

CAUSES = {
    "input_validate": ["Excel 表头/参数表格式不符合规则（看 [FATAL] 行号）", "data/ 下选错文件或文件被占用"],
    "unit_tests": ["最近改动破坏后端/字段校验/导出逻辑", "新环境依赖未安装（Flask/openpyxl）"],
    "frontend_tests": ["photo_tpl.js 模板渲染与 photo_names.py 不一致", "Node 未安装或路径错误"],
    "index": ["BLOCKS/STATE 引用了不存在的文件", "doc 编号断档"],
    "placeholder": ["入口文档里残留方括号占位符"],
    "secrets": ["代码或文档里写入了疑似真实 AK/SK/私钥"],
    "budget": ["入口文件膨胀超过预算，应下沉到 doc/"],
}


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    gate_file = root / "doc/health/last_gates.json"
    out = root / "doc/health/TRIAGE.md"
    if not gate_file.exists():
        out.write_text("# 分诊单\n\n尚无门禁结果，请先运行 `bash tools/run.sh --json`。\n", encoding="utf-8")
        print("尚无门禁结果")
        return 0
    data = json.loads(gate_file.read_text(encoding="utf-8"))
    bad = [g for g in data.get("gates", []) if g["status"] in ("FAIL", "SKIP", "WARN")]
    lines = ["# 分诊单（自动生成）", f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
             f"总体：{data.get('overall')}", "", "## 事实"]
    if not bad:
        lines.append("- 没有 FAIL/SKIP/WARN，全部门禁通过。")
    for gate in bad:
        lines.append(f"- {gate['status']} · {gate['name']}（{gate['id']}）：{gate['detail']}")
    lines += ["", "## 候选原因（待验证，不是结论）"]
    for gate in bad:
        for cause in CAUSES.get(gate["id"], ["查看对应检查脚本输出"]):
            lines.append(f"- {gate['id']}：{cause}")
    lines += ["", "## 处置顺序", "1. 先复现失败门：`bash tools/run.sh --json`",
              "2. 只修事实对应的那一处，再重跑门禁", "3. 结论写进 doc/NNN 并更新 STATE.md"]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"分诊单已生成：{out}（{len(bad)} 项待处理）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
