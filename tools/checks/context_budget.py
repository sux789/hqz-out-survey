#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上下文预算门：根目录入口文件总量不得超过预算（AI 每会话必读的成本上限）。"""
import sys
from pathlib import Path

ENTRY_FILES = ["AGENTS.md", "AI_INSTRUCTIONS.md", "CONSTRAINTS.md", "BLOCKS.md", "STATE.md", "GLOSSARY.md"]
BUDGET_KB = 48


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    total = 0
    details = []
    for name in ENTRY_FILES:
        path = root / name
        size = path.stat().st_size if path.exists() else 0
        total += size
        details.append(f"{name}={size}")
    kb = total / 1024.0
    print("入口文件：" + " ".join(details))
    if kb > BUDGET_KB:
        print(f"[FAIL] 入口文件合计 {kb:.1f}KB > 预算 {BUDGET_KB}KB，请下沉到 doc/")
        return 1
    print(f"[PASS] 入口文件合计 {kb:.1f}KB ≤ 预算 {BUDGET_KB}KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
