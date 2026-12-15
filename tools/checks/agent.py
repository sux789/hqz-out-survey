#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agent 入口：capabilities / context <积木编号> / plan（由 BLOCKS.md 生成执行流）。"""
import json
import sys
from pathlib import Path


def read_blocks(root):
    rows = []
    path = root / "BLOCKS.md"
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s.startswith("|") or set(s) <= set("|-: "):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 4 or cells[0] in ("编号", "---"):
            continue
        rows.append({"id": cells[0], "name": cells[1], "file": cells[2],
                     "depends": cells[3], "contract": cells[4] if len(cells) > 4 else ""})
    return rows


def main():
    root = Path(sys.argv[1]).resolve()
    cmd = sys.argv[2] if len(sys.argv) > 2 else "capabilities"
    rest = sys.argv[3:]
    as_json = "--json" in rest
    blocks = read_blocks(root)
    if cmd == "capabilities":
        payload = {
            "commands": ["bash tools/ai.sh brief", "bash tools/ai.sh explain",
                         "bash tools/ai.sh triage", "bash tools/ai.sh watch --once",
                         "bash tools/ai.sh plan", "bash tools/panorama.sh all",
                         "bash tools/run.sh --data data/工作簿1.xlsx --json"],
            "artifacts": ["doc/brief.md", "doc/review.md", "doc/health/last_gates.json",
                          "doc/health/TRIAGE.md", "doc/health/panorama.md"],
            "write_boundary": "watch/triage 只读；run.sh 只写 doc/health；业务代码仅人工/AI 显式修改",
            "blocks": [b["id"] for b in blocks],
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            for key, value in payload.items():
                print(f"{key}: {', '.join(value) if isinstance(value, list) else value}")
        return 0
    if cmd == "context":
        wanted = rest[0] if rest else ""
        row = next((b for b in blocks if b["id"] == wanted), None)
        if not row:
            print(f"未找到积木 {wanted}；可用：{', '.join(b['id'] for b in blocks)}")
            return 1
        if as_json:
            print(json.dumps(row, ensure_ascii=False, indent=2))
        else:
            print(f"{row['id']} {row['name']}\n  文件：{row['file']}\n  依赖：{row['depends']}\n  契约：{row['contract']}")
        return 0
    if cmd == "plan":
        done, ordered = set(), []
        pending = list(blocks)
        while pending:
            progressed = False
            for row in list(pending):
                deps = [d.strip() for d in row["depends"].replace("，", ",").split(",") if d.strip() and d.strip() != "—"]
                if all(dep in done or not dep.startswith("B") for dep in deps):
                    ordered.append(row)
                    done.add(row["id"])
                    pending.remove(row)
                    progressed = True
            if not progressed:
                ordered += pending
                break
        if as_json:
            print(json.dumps(ordered, ensure_ascii=False, indent=2))
        else:
            for index, row in enumerate(ordered, 1):
                print(f"{index}. {row['id']} {row['name']}（{row['file']}）← {row['depends']}")
        return 0
    print(f"未知子命令：{cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
