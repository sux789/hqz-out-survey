#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""索引一致性 / 占位符残留 / 状态草稿（BLOCKS 文件存在、STATE 引用文档存在、doc 编号连续）。"""
import re
import sys
from pathlib import Path

SCAN_FILES = ["AGENTS.md", "AI_INSTRUCTIONS.md", "CONSTRAINTS.md", "BLOCKS.md", "STATE.md", "deploy.sh"]
SKIP_PARTS = {".git", "__pycache__", "data", "baseline", "out", "dist", "build", "instance",
              ".workbuddy", "node_modules", ".venv", "venv", "__MACOSX", ".idea", ".vscode",
              ".pytest_cache", ".mypy_cache", "android", "www"}


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def find_file(root, name):
    if not name:
        return True
    if (root / name).exists():
        return True
    for p in root.rglob(name):
        parts = set(p.relative_to(root).parts)
        if parts & SKIP_PARTS:
            continue
        if len(p.relative_to(root).parts) <= 4:
            return True
    return False


def blocks_files(text):
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|") or set(s) <= set("|-: "):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 3 or cells[0] in ("编号", "---"):
            continue
        found = re.findall(r"`([^`]+)`", cells[2])
        if not found and ("." in cells[2] or "/" in cells[2]):
            found = [cells[2]]
        out += [f for f in found if not f.startswith("[")]
    return out


def check_index(root):
    issues = []
    blocks = root / "BLOCKS.md"
    if blocks.exists():
        for name in blocks_files(read(blocks)):
            if not find_file(root, name):
                issues.append(f"BLOCKS.md 引用了不存在的文件: {name}")
    state = read(root / "STATE.md")
    for match in re.finditer(r"doc/[^\s，。、）)]+\.md", state):
        if not (root / match.group(0)).exists():
            issues.append(f"STATE.md 引用了不存在的文档: {match.group(0)}")
    docdir = root / "doc"
    nums = []
    if docdir.exists():
        for p in docdir.glob("*.md"):
            m = re.match(r"(\d{3})-", p.name)
            if m:
                nums.append(int(m.group(1)))
    if nums:
        nums = sorted(set(nums))
        missing = [n for n in range(nums[0], nums[-1] + 1) if n not in nums]
        if missing:
            issues.append("doc 编号断档: " + ", ".join(f"{n:03d}" for n in missing))
    return issues


PLACEHOLDER = re.compile(r"\[[^\[\]\n()（）]{1,40}\](?!\()")


def check_placeholder(root):
    issues = []
    for name in SCAN_FILES:
        p = root / name
        if not p.exists():
            continue
        for no, line in enumerate(read(p).splitlines(), start=1):
            if "<!-- ok -->" in line:
                continue
            for match in PLACEHOLDER.finditer(line):
                token = match.group(0)
                # 跳过 Markdown 任务框与 shell 条件测试 [ ... ]（deploy.sh 里的 if [ ... ]）
                if token in ("[ ]", "[x]", "[X]"):
                    continue
                if token.startswith("[ ") or token.endswith(" ]") or token.startswith("[-") or token.startswith("[: "):
                    continue
                issues.append(f"{name}:{no} 残留方括号占位符 {token}")
    return issues


def status_draft(root):
    docdir = root / "doc"
    docs = []
    if docdir.exists():
        for p in docdir.glob("*.md"):
            m = re.match(r"(\d{3})-", p.name)
            if m:
                docs.append((int(m.group(1)), p.name))
    latest = max(docs)[1] if docs else "无"
    ids = re.findall(r"\|\s*(C\d{2,3})\s*\|", read(root / "CONSTRAINTS.md"))
    span = f"{ids[0]}–{ids[-1]}" if ids else "无"
    print(f"- **最近迭代文档**：doc/{latest}")
    print(f"- **活跃约束**：{span}（详见 CONSTRAINTS.md）")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    root = Path(sys.argv[1]).resolve()
    flags = set(sys.argv[2:]) or {"--index", "--placeholder"}
    if "--status" in flags:
        status_draft(root)
        flags.discard("--status")
    issues = []
    if "--index" in flags:
        issues += check_index(root)
    if "--placeholder" in flags:
        issues += check_placeholder(root)
    for item in issues:
        print(f"[ISSUE] {item}")
    if issues:
        print(f"\n索引体检: {len(issues)} 项待处理")
        sys.exit(1)
    print("索引体检: 通过")
    sys.exit(0)
