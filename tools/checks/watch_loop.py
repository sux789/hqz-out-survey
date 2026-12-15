#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""无人值守只读巡检：文件变化 → 跑快检门禁；失败自动分诊。不改代码、不自动提交。"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

WATCH_DIRS = ["", "static", "templates", "tests", "tools/checks"]
EXTS = {".py", ".js", ".html", ".css", ".md", ".sh"}


def snapshot(root):
    snap = {}
    for sub in WATCH_DIRS:
        base = root / sub if sub else root
        if not base.is_dir():
            continue
        for path in base.iterdir():
            if path.is_file() and path.suffix in EXTS:
                try:
                    snap[str(path)] = path.stat().st_mtime
                except OSError:
                    pass
    return snap


def run_once(root, py):
    res = subprocess.run(["bash", str(root / "tools/run.sh"), "--fast", "--json"], cwd=root)
    if res.returncode != 0:
        subprocess.run([py, str(root / "tools/checks/triage.py"), str(root)], cwd=root)
    return res.returncode


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    root = Path(args.root).resolve()
    py = sys.executable
    if args.once:
        return run_once(root, py)
    print(f"巡检开始：{root}（Ctrl+C 退出）")
    last = snapshot(root)
    while True:
        time.sleep(args.interval)
        current = snapshot(root)
        if current != last:
            last = current
            print("\n检测到文件变化，运行快检门禁…")
            run_once(root, py)


if __name__ == "__main__":
    sys.exit(main())
