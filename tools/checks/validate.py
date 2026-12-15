#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验调查工作簿：python3 tools/checks/validate.py data/工作簿1.xlsx"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [entry for entry in sys.path if Path(entry or ".").resolve() != SCRIPT_DIR]
sys.path.insert(0, str(ROOT))

from workbook import WorkbookError, parse_workbook


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    path = Path(sys.argv[1])
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        print("[FATAL] 仅支持 .xlsx 或 .xlsm 文件")
        return 1
    try:
        parsed = parse_workbook(path)
    except WorkbookError as error:
        print(f"[FATAL] {error}")
        return 1
    except Exception as error:  # 结构性坏数据不得以 traceback 逃逸
        print(f"[FATAL] 文件 {path.name} 结构校验失败：{error}")
        return 1
    editable = [c["name"] for c in parsed["columns"] if c["editable"]]
    print(f"[PASS] {path.name} | {len(parsed['records'])} 个小班 | "
          f"唯一ID列={parsed['id_column']}{'（自动生成 FID）' if parsed['fid_auto'] else ''} | "
          f"可录入字段 {len(editable)} 个")
    print(f"[PASS] 录入字段：{'、'.join(editable)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
