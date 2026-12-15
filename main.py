# -*- coding: utf-8 -*-
"""林地外业调查入口。

用法：
  /usr/bin/python3 main.py                          # 本地启动（默认 http://127.0.0.1:5000）
  OUT_LOCAL_USER=管理员 /usr/bin/python3 main.py    # 免登录本地调试（等同管理员）
  /usr/bin/python3 main.py --data data/工作簿1.xlsx --out out/   # 只校验工作簿
"""
import argparse
import json
from pathlib import Path

from workbook import parse_workbook


def validate_workbook(data_path, out_dir):
    path = Path(data_path)
    if not path.is_file():
        raise SystemExit(f"找不到 Excel：{path}")
    parsed = parse_workbook(path)
    result = {
        "filename": path.name,
        "sheet_name": parsed["params"].get("source_sheet") or "（无程序参数，取默认）",
        "id_column": parsed["id_column"],
        "fid_auto": parsed["fid_auto"],
        "record_count": len(parsed["records"]),
        "headers": [{"name": c["name"], "key": c["key"], "editable": c["editable"],
                     "type": c["type"]} for c in parsed["columns"]],
        "params": {k: v for k, v in parsed["params"].items()
                   if k not in ("source_sheet", "app_name")},
        "records": [{
            "source_row": r["source_row"], "match_key": r["match_key"],
            "uid": r["uid"], "data": r["data"],
        } for r in parsed["records"]],
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "validation-summary.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[PASS] {path.name} | {len(parsed['records'])} 个小班 | "
          f"唯一ID列={parsed['id_column']}{'（自动生成 FID）' if parsed['fid_auto'] else ''} | "
          f"可录入字段 {sum(1 for c in parsed['columns'] if c['editable'])} 个")
    print(f"       校验结果：{target}")


def main():
    parser = argparse.ArgumentParser(description="林地外业调查")
    parser.add_argument("--data", help="工作簿路径（仅校验，不启动服务）")
    parser.add_argument("--out", default="out", help="校验结果输出目录")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    if args.data:
        validate_workbook(args.data, args.out)
        return
    from app import app
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
