#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 run.sh 的 TSV 结果写成机器可读 doc/health/last_gates.json（唯一来源）。"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("tsv")
parser.add_argument("root")
parser.add_argument("--out", default="doc/health/last_gates.json")
parser.add_argument("--run-out", default="")
parser.add_argument("--run-data", default="")
parser.add_argument("--fast", action="store_true")
args = parser.parse_args()

gates = []
for line in Path(args.tsv).read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    parts = line.split("\t")
    if len(parts) < 4:
        continue
    gates.append({"id": parts[0], "name": parts[1], "status": parts[2], "detail": parts[3]})

counts = {key: sum(1 for g in gates if g["status"] == key) for key in ("PASS", "SKIP", "WARN", "FAIL")}
overall = "FAIL" if counts["FAIL"] else ("INCOMPLETE" if (counts["SKIP"] or counts["WARN"]) else "PASS")
payload = {
    "schema_version": 1,
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "command": f"bash tools/run.sh {'--fast ' if args.fast else ''}--json",
    "data": args.run_data,
    "out": args.run_out,
    "overall": overall,
    "counts": counts,
    "gates": gates,
}
out = Path(args.root) / args.out
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"机器可读结果 → {out}（{overall}）")
