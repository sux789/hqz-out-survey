#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人工智能全景指挥：汇总 STATE / 门禁 / 输入校验 → doc/health/panorama.json + panorama.md。"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    state_text = (root / "STATE.md").read_text(encoding="utf-8") if (root / "STATE.md").exists() else ""
    gates = read_json(root / "doc/health/last_gates.json")
    validation = read_json(root / "out/validation-summary.json")
    version = re.search(r"\*\*版本\*\*：(\S+)", state_text)
    panorama = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "version": version.group(1) if version else "未知",
        "overall": gates.get("overall", "UNKNOWN"),
        "gates": gates.get("gates", []),
        "counts": gates.get("counts", {}),
        "workbook": {
            "filename": validation.get("filename", ""),
            "record_count": validation.get("record_count", 0),
            "id_column": validation.get("id_column", ""),
            "fid_auto": validation.get("fid_auto", False),
            "editable_fields": sum(1 for c in validation.get("headers", []) if c.get("editable")),
            "params": validation.get("params", {}),
        },
        "risks": [],
        "next_steps": [],
    }
    if gates.get("overall") != "PASS":
        panorama["risks"].append("最近一次门禁未全绿，先执行 bash tools/ai.sh triage 分诊")
    if not panorama["workbook"]["filename"]:
        panorama["risks"].append("尚未生成输入校验结果（out/validation-summary.json）")
    else:
        params = panorama["workbook"]["params"]
        if "轨迹" not in (params.get("功能") or []):
            panorama["risks"].append("程序参数「功能」只写拍照：轨迹按本应用核心能力常开（已写入约束 C07）")
        if panorama["workbook"]["fid_auto"]:
            panorama["risks"].append("基础数据无 FID 列：FID 自动生成，覆盖更新按小班号匹配（保留已有 FID）")
    panorama["next_steps"] = [
        "本地启动：OUT_LOCAL_USER=管理员 /usr/bin/python3 main.py",
        "后台配置 COS 并拍照验证 out-survey/ 前缀对象",
        "手机端验证录入自动保存、拍照水印、轨迹上传",
        "首次部署：INSTALL=1 bash deploy.sh",
    ]
    out_dir = root / "doc/health"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "panorama.json").write_text(json.dumps(panorama, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# 人工智能全景指挥 · 态势报告",
        f"- 生成时间：{panorama['generated_at']}",
        f"- 版本：{panorama['version']}",
        f"- 门禁总体：**{panorama['overall']}**（PASS {panorama['counts'].get('PASS', 0)} / "
        f"SKIP {panorama['counts'].get('SKIP', 0)} / WARN {panorama['counts'].get('WARN', 0)} / "
        f"FAIL {panorama['counts'].get('FAIL', 0)}）",
        "", "## 门禁矩阵", "| 门 | 状态 | 说明 |", "|---|---|---|",
    ]
    for gate in panorama["gates"]:
        lines.append(f"| {gate['name']} | {gate['status']} | {gate['detail']} |")
    wb = panorama["workbook"]
    lines += ["", "## 输入工作簿体检",
              f"- 文件：{wb['filename'] or '—'}",
              f"- 小班数：{wb['record_count']}",
              f"- 唯一ID列：{wb['id_column']}{'（自动生成 FID）' if wb['fid_auto'] else ''}",
              f"- 可录入字段：{wb['editable_fields']} 个",
              f"- 项目名称：{wb['params'].get('项目名称', '—')}"]
    lines += ["", "## 风险提示"]
    lines += [f"- {item}" for item in panorama["risks"]] or ["- 无"]
    lines += ["", "## 建议下一步"]
    lines += [f"{i}. {item}" for i, item in enumerate(panorama["next_steps"], 1)]
    (out_dir / "panorama.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"全景报告：{out_dir / 'panorama.md'}（总体 {panorama['overall']}）")
    return 0 if panorama["overall"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
