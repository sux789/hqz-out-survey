# -*- coding: utf-8 -*-
"""导出项目调查数据为 Excel（一个 sheet，底表全部字段 + 照片/轨迹统计）。"""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def build_project_workbook(filename, columns, rows):
    """columns: 项目列元数据（name/key/editable）；rows: [{uid, fields, ...}]"""
    wb = Workbook()
    ws = wb.active
    ws.title = "林地外业调查"

    sys_headers = ["FID/唯一ID"]
    headers = [item["name"] for item in columns]
    tail = ["照片数", "轨迹点数", "轨迹长度(km)", "已录入项", "更新时间", "录入人"]
    all_headers = sys_headers + headers + tail
    ws.append(all_headers)

    header_fill = PatternFill("solid", fgColor="24543B")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    editable_names = [item["name"] for item in columns if item.get("editable")]
    for row in rows:
        fields = row.get("fields") or {}
        values = [row.get("uid", "")]
        for item in columns:
            value = fields.get(item["name"], "")
            values.append("" if value is None else value)
        overrides = row.get("overrides") or {}
        filled = sum(1 for name in editable_names if str(fields.get(name, "")).strip() != "")
        values += [
            row.get("photo_count", 0),
            row.get("track_points", 0),
            round(float(row.get("track_distance", 0.0)) / 1000.0, 3),
            f"{filled}/{len(editable_names)}",
            row.get("updated_at", ""),
            row.get("updated_by", ""),
        ]
        ws.append(values)

    for index, _name in enumerate(all_headers, start=1):
        ws.column_dimensions[get_column_letter(index)].width = 16
    ws.freeze_panes = "A2"

    # 第二张 sheet：字段映射与口径说明，导出的表自己能说清每个列是什么
    help_ws = wb.create_sheet("字段说明")
    help_ws.append(["表头", "规范键", "可录入", "校验规则", "说明"])
    for item in columns:
        help_ws.append([
            item["name"], item.get("key", ""), "是" if item.get("editable") else "否",
            item.get("type", "text"), item.get("hint", ""),
        ])
    help_ws.append([])
    help_ws.append(["数据来源", "", "", "", f"项目文件：{filename}"])
    help_ws.append(["字段口径", "", "", "", "底表值 + App 录入值（录入值优先，留空回退底表值）"])
    for cell in help_ws[1]:
        cell.font = Font(bold=True)
    for index, width in enumerate((22, 16, 8, 14, 48), start=1):
        help_ws.column_dimensions[get_column_letter(index)].width = width

    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream
