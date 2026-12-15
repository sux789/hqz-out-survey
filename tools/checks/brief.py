#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成会话开场简报 doc/brief.md（≤4KB）：现在 / 门禁 / 约束速查 / 下一步。"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

BUDGET = 4096


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    state = read(root / "STATE.md")
    gates_path = root / "doc/health/last_gates.json"
    gates = {}
    if gates_path.exists():
        try:
            gates = json.loads(gates_path.read_text(encoding="utf-8"))
        except ValueError:
            gates = {}
    constraints = read(root / "CONSTRAINTS.md")
    rows = [line for line in constraints.splitlines() if re.match(r"\|\s*C\d{2,3}\s*\|", line)]
    docs = sorted(p.name for p in (root / "doc").glob("*.md") if re.match(r"\d{3}-", p.name))
    gate_lines = []
    for gate in gates.get("gates", []):
        gate_lines.append(f"- {gate['status']} · {gate['name']}：{gate['detail']}")
    lines = [
        "# 会话简报（自动生成，勿手改）",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## 现在",
    ]
    for line in state.splitlines():
        if line.startswith("- **版本**") or line.startswith("- **能跑**") or line.startswith("- **最近文档**"):
            lines.append(line)
    lines += ["", "## 最近门禁"]
    if gate_lines:
        lines.insert(0, f"总体：{gates.get('overall', '未知')}（{gates.get('generated_at', '')}）")
        lines += gate_lines
    else:
        lines += ["- 尚无门禁结果：先跑 `bash tools/run.sh --json --data data/工作簿1.xlsx`"]
    lines += ["", "## 必跑命令", "```bash",
              "bash tools/ai.sh brief                 # 本简报",
              "bash tools/panorama.sh all             # 人工智能全景指挥全流程",
              "bash tools/run.sh --data data/工作簿1.xlsx --json   # 七门体检",
              "/usr/bin/python3 main.py               # 本地启动（OUT_LOCAL_USER=管理员 免登录）",
              "```", "", "## 约束速查（前 12 条，全文 CONSTRAINTS.md）"]
    for row in rows[:12]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) >= 2:
            lines.append(f"- {cells[0]}：{cells[1][:76]}")
    lines += ["", "## 文档", " · ".join(docs) or "（无）"]
    text = "\n".join(lines) + "\n"
    if len(text.encode("utf-8")) > BUDGET:
        text = text.encode("utf-8")[:BUDGET - 20].decode("utf-8", "ignore") + "\n…（截断）\n"
    out = root / "doc/brief.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"简报已生成：{out}（{len(text.encode('utf-8'))} 字节）")
    print(text)


if __name__ == "__main__":
    main()
