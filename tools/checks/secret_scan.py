#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""密钥扫描：扫项目文本文件里疑似真实凭证的串（不扫 data/ instance/ assets/ 二进制与依赖）。"""
import re
import sys
from pathlib import Path

SKIP_PARTS = {".git", "__pycache__", "node_modules", "data", "instance", "out", "baseline",
              "assets", "android", "www", "vendor", ".venv", "venv", "__MACOSX",
              ".idea", ".vscode", ".workbuddy", ".pytest_cache"}
EXTS = {".py", ".js", ".html", ".css", ".md", ".sh", ".yml", ".yaml", ".json", ".txt", ".appspec"}
PATTERNS = [
    ("腾讯云 SecretId", re.compile(r"AKID[0-9A-Za-z]{24,}")),
    ("阿里云 AccessKey", re.compile(r"LTAI[0-9A-Za-z]{12,}")),
    ("私钥块", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("疑似 API Secret", re.compile(r"(?:sk|pk)-[A-Za-z0-9]{32,}")),
]


def scan(root):
    hits = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in EXTS:
            continue
        rel = path.relative_to(root)
        if set(rel.parts) & SKIP_PARTS:
            continue
        if path.name == "secret_scan.py":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for no, line in enumerate(text.splitlines(), start=1):
            if "nosecret" in line:
                continue
            for label, pattern in PATTERNS:
                if pattern.search(line):
                    hits.append(f"{rel}:{no} 疑似{label}")
    return hits


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    hits = scan(root)
    for hit in hits:
        print(f"[SECRET] {hit}")
    if hits:
        print(f"密钥扫描: 发现 {len(hits)} 处疑似凭证")
        sys.exit(1)
    print("密钥扫描: 通过（未发现疑似凭证）")
    sys.exit(0)
