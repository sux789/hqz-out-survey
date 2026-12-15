# -*- coding: utf-8 -*-
"""基础数据工作簿解析（林地外业调查）。

规则（doc/003、doc/004）：
- 第一个 sheet 永远是基础数据（程序参数放第一张 → 报错）。
- 表头按文本定位：找含「小班号」的那一行（前 15 行内，支持合并单元格）。
- 表头**不硬编码列号**：小班号之前的列是行政区划/固定字段，小班号之后的列
  是「按表头逐行录入」的字段；遇到未知表头按文本字段接受，不静默丢弃。
- 「唯一ID列」来自程序参数（默认小班号）：
  · 指向表内真实列 → 取值非空且唯一（带 Excel 行号报错）；
  · 写 FID 但表里没有 FID 列 → 自动生成 FID 流水号（保留已有小班号用于覆盖匹配）。
- 录入字段的历史值（底表里已填的）在导入时按同一套规则校验，坏值带行号拒收。
"""

import re
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

import sys as _sys
_param_parser = _sys.modules.get("outsurvey_param_parser")
if _param_parser is None:
    from param_parser import (ParamError, find_param_sheet, parse_program_params,
                              peek_param_value, APP_NAME)
else:
    ParamError = _param_parser.ParamError
    find_param_sheet = _param_parser.find_param_sheet
    parse_program_params = _param_parser.parse_program_params
    peek_param_value = _param_parser.peek_param_value
    APP_NAME = _param_parser.APP_NAME


class WorkbookError(ValueError):
    pass


APP_NAME_FALLBACK = "林地外业调查"

# 规范字段键 → 表头别名（去空白、统一括号后匹配；顺序即优先级）
ALIASES = {
    "county": ["县(区)", "县（区）", "县"],
    "township": ["乡(镇、街道)", "乡（镇、街道）", "乡镇(街道)", "乡镇"],
    "village": ["村委会、社区", "村委会", "村"],
    "group": ["村民小组", "村民小组(组)", "组"],
    "number": ["小班号"],
    "land_type": ["现状地类", "地类"],
    "origin": ["起源"],
    "stand_type": ["立木类型"],
    "dominant_species": ["优势树种(组)", "优势树种", "优势树种（组）"],
    "composition": ["树种组成"],
    "age_group": ["龄组(产期)", "龄组", "龄组（产期）"],
    "avg_height": ["平均树高(m)", "平均树高（m）", "平均树高"],
    "avg_dbh": ["平均胸径/地径(cm)", "平均胸径/地径（cm）", "平均胸径/地径", "平均胸径"],
    "canopy": ["郁闭度(盖度)", "郁闭度（盖度）", "郁闭度"],
    "per_ha_count": ["每公顷株数(株)", "每公顷株数（株）", "每公顷株数"],
    "per_ha_volume": ["每公顷蓄积(m3)", "每公顷蓄积（m3）", "每公顷蓄积(m³)",
                      "每公顷蓄积(M3)", "每公顷蓄积"],
}

# 规范键 → 中文标签（模板占位符、水印、映射说明共用）
KEY_LABELS = {
    "county": "县", "township": "乡镇", "village": "村", "group": "村民小组",
    "number": "小班号", "land_type": "现状地类", "origin": "起源",
    "stand_type": "立木类型", "dominant_species": "优势树种", "composition": "树种组成",
    "age_group": "龄组", "avg_height": "平均树高", "avg_dbh": "平均胸径",
    "canopy": "郁闭度", "per_ha_count": "每公顷株数", "per_ha_volume": "每公顷蓄积",
}

# 录入字段的校验规则（未列出的表头按文本 200 字处理）
RULES = {
    "land_type": {
        "type": "text", "max_len": 50,
        "suggestions": ["乔木林地", "竹林地", "灌木林地", "疏林地", "未成林造林地",
                        "迹地", "苗圃地", "宜林地", "其他林地"],
        "hint": "如 乔木林地 / 灌木林地",
    },
    "origin": {"type": "text", "max_len": 20, "suggestions": ["天然", "人工", "飞播", "其他"],
               "hint": "如 天然 / 人工"},
    "stand_type": {"type": "text", "max_len": 20, "suggestions": [],
                   "hint": "如 纯林 / 混交林"},
    "dominant_species": {"type": "text", "max_len": 50, "species": True,
                         "suggestions": [], "hint": "可从「调查树种」候选里选或手填"},
    "composition": {"type": "composition", "max_len": 80, "suggestions": [],
                    "hint": "如 7杉木3柳杉（系数合计 10），或只写树种名 杉木、柳杉"},
    "age_group": {"type": "text", "max_len": 20,
                  "suggestions": ["幼龄林", "中龄林", "近熟林", "成熟林", "过熟林",
                                  "初产期", "盛产期", "衰产期"],
                  "hint": "如 中龄林 / 成熟林"},
    "avg_height": {"type": "number", "min": 0, "max": 100, "decimals": 2,
                   "hint": "数字，0–100，最多 2 位小数"},
    "avg_dbh": {"type": "number", "min": 0, "max": 300, "decimals": 2,
                "hint": "数字，0–300，最多 2 位小数"},
    "canopy": {"type": "number", "min": 0, "max": 1, "decimals": 2,
               "hint": "0–1 的小数（如 0.65 表示郁闭度 0.65）"},
    "per_ha_count": {"type": "integer", "min": 0, "max": 100000,
                     "hint": "非负整数（株/公顷）"},
    "per_ha_volume": {"type": "number", "min": 0, "max": 1000000, "decimals": 3,
                      "hint": "非负数字，最多 3 位小数（m³/公顷）"},
}

COMPOSITION_TOKEN = re.compile(r"(\d+(?:\.\d+)?)\s*([^\d\s,，、;；/／|]+)")
COMPOSITION_SEPS = re.compile(r"[\s,，、;；/／|]+")


def normalize(value):
    if value is None:
        return ""
    text = str(value).strip()
    text = text.replace("（", "(").replace("）", ")").replace("／", "/")
    return re.sub(r"\s+", "", text)


def json_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def merged_value(ws, row, column):
    cell = ws.cell(row, column)
    if cell.value is not None:
        return cell.value
    for merged in ws.merged_cells.ranges:
        if merged.min_row <= row <= merged.max_row and merged.min_col <= column <= merged.max_col:
            return ws.cell(merged.min_row, merged.min_col).value
    return None


def uid_text(value):
    """唯一标识取值 → 文本。12 与 12.0 视为同一个（Excel 数字号常见）。"""
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value).strip()


def key_for_header(header):
    norm = normalize(header)
    for key, aliases in ALIASES.items():
        if norm in {normalize(alias) for alias in aliases}:
            return key
    return None


def _locate_header_row(ws):
    for row in range(1, min(ws.max_row, 15) + 1):
        for column in range(1, ws.max_column + 1):
            if normalize(merged_value(ws, row, column)) == "小班号":
                return row
    return None


def find_base_headers(ws):
    """→ (header_row, data_start, headers_meta, header_names)。"""
    header_row = _locate_header_row(ws)
    if not header_row:
        raise WorkbookError("第一个 sheet 未找到「小班号」表头（表头行需在前 15 行内）")
    data_start = header_row + 1
    for merged in ws.merged_cells.ranges:
        if merged.min_row <= header_row <= merged.max_row:
            data_start = max(data_start, merged.max_row + 1)

    headers = []
    seen = {}
    for column in range(1, ws.max_column + 1):
        raw = merged_value(ws, header_row, column)
        name = "" if raw is None else str(raw).strip()
        if not name:
            continue
        norm = normalize(name)
        if norm in seen:
            raise WorkbookError(f"第一个 sheet 表头重复：{name}")
        seen[norm] = column
        headers.append({"index": column, "name": name, "norm": norm, "col": column})
    if not headers:
        raise WorkbookError("第一个 sheet 没有表头")
    name_to_idx = {item["norm"]: i for i, item in enumerate(headers)}
    if "小班号" not in name_to_idx:
        raise WorkbookError("第一个 sheet 缺少必需字段：小班号")
    number_idx = name_to_idx["小班号"]
    for i, item in enumerate(headers):
        key = key_for_header(item["name"])
        rule = dict(RULES.get(key) or {"type": "text", "max_len": 200, "hint": "文本"})
        rule.setdefault("suggestions", [])
        rule.setdefault("hint", "文本")
        item["key"] = key
        item["editable"] = i > number_idx
        item["rule"] = rule
    return header_row, data_start, headers, [item["name"] for item in headers]


def validate_field(meta, value, label):
    """按字段规则校验并规范化一个录入值。空 → ""。错误消息带 label。"""
    rule = meta.get("rule")
    if rule is None:
        # 兼容 public_columns 产出的扁平列定义（API 保存时用它做校验）
        rule = {
            "type": meta.get("type", "text"), "min": meta.get("min"),
            "max": meta.get("max"), "decimals": meta.get("decimals"),
            "max_len": meta.get("max_len", 200),
        }
    kind = rule.get("type", "text")
    if value is None:
        return ""
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return ""
    else:
        text = str(value).strip()
        if text == "":
            return ""
    if kind in ("number", "integer"):
        if isinstance(value, bool):
            raise WorkbookError(f"{label}必须是数字")
        try:
            number = float(text)
        except (TypeError, ValueError) as exc:
            raise WorkbookError(f"{label}必须是数字，实际 {value!r}") from exc
        if number != number or number in (float("inf"), float("-inf")):
            raise WorkbookError(f"{label}必须是有限数字")
        low = rule.get("min")
        high = rule.get("max")
        low = 0 if low is None else low
        high = 1000000 if high is None else high
        if not (low <= number <= high):
            raise WorkbookError(f"{label}必须在 {low} 到 {high} 之间，实际 {value!r}")
        if kind == "integer":
            if not number.is_integer():
                raise WorkbookError(f"{label}必须是整数，实际 {value!r}")
            return int(number)
        decimals = rule.get("decimals")
        decimals = 2 if decimals is None else decimals
        return round(number, decimals)
    # 文本 / 树种组成
    clean = re.sub(r"[\r\n\t]+", " ", text).strip()
    if any(ord(ch) < 32 for ch in clean):
        raise WorkbookError(f"{label}不能包含控制字符")
    if len(clean) > rule.get("max_len", 200):
        raise WorkbookError(f"{label}最多 {rule.get('max_len', 200)} 个字符")
    if kind == "composition":
        if any(ch.isdigit() for ch in clean):
            pairs = []
            position = 0
            for match in COMPOSITION_TOKEN.finditer(clean):
                gap = clean[position:match.start()]
                if gap and not COMPOSITION_SEPS.fullmatch(gap):
                    raise WorkbookError(
                        f"{label}无法解析 {clean!r}；应写成「系数+树种」，如 7杉木3柳杉"
                    )
                name = match.group(2).strip()
                if not name:
                    raise WorkbookError(f"{label}的树种名称为空")
                pairs.append((float(match.group(1)), name))
                position = match.end()
            tail = clean[position:]
            if not pairs or (tail and not COMPOSITION_SEPS.fullmatch(tail)):
                raise WorkbookError(
                    f"{label}无法解析 {clean!r}；应写成「系数+树种」，如 7杉木3柳杉"
                )
            total = round(sum(item[0] for item in pairs), 6)
            if abs(total - 10) > 1e-6:
                raise WorkbookError(
                    f"{label}的系数合计必须为 10（当前 {total:g}），如 7杉木3柳杉"
                )
        else:
            names = [part for part in COMPOSITION_SEPS.split(clean) if part]
            if not names:
                raise WorkbookError(f"{label}不能为空")
    return clean


def parse_base_rows(ws, headers, id_column):
    """读取基础数据行并做唯一性检查。返回 (records, id_info)。"""
    id_column = (id_column or "小班号").strip()
    norm_id = normalize(id_column)
    by_norm = {item["norm"]: item for item in headers}
    number_meta = by_norm["小班号"]
    if norm_id.upper() == "FID" and "FID" not in by_norm:
        id_info = {"column": "FID", "explicit": False, "fid_auto": True,
                   "header": None, "natural_header": number_meta["name"]}
    elif norm_id in by_norm:
        meta = by_norm[norm_id]
        id_info = {"column": norm_id, "explicit": True, "fid_auto": False,
                   "header": meta["name"], "natural_header": number_meta["name"]}
    else:
        raise WorkbookError(
            f"程序参数「唯一ID列」= {id_column!r} 不在基础数据表头中；"
            f"现有表头：{'、'.join(item['name'] for item in headers)}"
        )

    id_label = "FID" if id_info["fid_auto"] else id_info["header"]
    header_row, _data_start = _header_row_of(ws, headers)
    rows = []
    seen = {}
    data_start = _data_start
    for row_number in range(data_start, ws.max_row + 1):
        values = [ws.cell(row_number, item["index"]).value for item in headers]
        if all(value is None or str(value).strip() == "" for value in values):
            continue
        data = {}
        for item, value in zip(headers, values):
            raw = json_value(value)
            if item["editable"] or item["key"] in RULES:
                cleaned = validate_field(item, raw, f"第 {row_number} 行「{item['name']}」")
                data[item["name"]] = cleaned
            else:
                data[item["name"]] = raw.strip() if isinstance(raw, str) else raw
        if id_info["fid_auto"]:
            key_value = uid_text(data.get(number_meta["name"]))
            key_label = "小班号（FID 缺列时用作匹配键）"
        else:
            key_value = uid_text(data.get(id_info["header"]))
            key_label = id_label
        if not key_value:
            raise WorkbookError(f"第 {row_number} 行：「{key_label}」为空")
        seen.setdefault(key_value, []).append(row_number)
        rows.append((row_number, data, key_value))

    repeated = [(key, nums) for key, nums in seen.items() if len(nums) > 1]
    if repeated:
        detail = "；".join(
            f"{key}（第{'、'.join(str(n) for n in nums[:5])}行）" for key, nums in repeated[:5]
        )
        hint = ("基础数据没有 FID 列时按「小班号」匹配覆盖，小班号必须唯一"
                if id_info["fid_auto"] else
                f"请在「程序参数」里把「唯一ID列」设为真正唯一的列（如调查编号）")
        raise WorkbookError(f"唯一标识「{id_label}」在表内重复：{detail}；{hint}")

    records = []
    for row_number, data, match_key in rows:
        records.append({
            "source_row": row_number,
            "data": data,
            "match_key": match_key,
            "uid": "" if id_info["fid_auto"] else match_key,
        })
    if not records:
        raise WorkbookError("第一个 sheet 没有基础数据行")
    return records, id_info


def _header_row_of(ws, headers):
    first = headers[0]["norm"]
    for row in range(1, min(ws.max_row, 15) + 1):
        if normalize(merged_value(ws, row, headers[0]["index"])) == first:
            data_start = row + 1
            for merged in ws.merged_cells.ranges:
                if merged.min_row <= row <= merged.max_row:
                    data_start = max(data_start, merged.max_row + 1)
            return row, data_start
    raise WorkbookError("无法定位表头行")


def public_columns(headers, params):
    """给前端的列元数据：含校验规则、候选值、是否可录入。"""
    species = list((params or {}).get("调查树种") or [])
    columns = []
    for item in headers:
        rule = item["rule"]
        suggestions = list(rule.get("suggestions") or [])
        if rule.get("species"):
            for name in species:
                if name not in suggestions:
                    suggestions.append(name)
        columns.append({
            "name": item["name"],
            "key": item["key"] or "",
            "editable": bool(item["editable"]),
            "type": rule.get("type", "text"),
            "min": rule.get("min"),
            "max": rule.get("max"),
            "decimals": rule.get("decimals"),
            "max_len": rule.get("max_len", 200),
            "hint": rule.get("hint", "文本"),
            "suggestions": suggestions,
        })
    return columns


def template_key_fields(headers, values):
    """把字段值映射成规范键（供模板/水印使用）+ 原始表头名键。"""
    result = {}
    for item in headers:
        name = item["name"] if isinstance(item, dict) else item
        value = (values or {}).get(name, "")
        if isinstance(item, dict) and item.get("key"):
            result[item["key"]] = value
        result[name] = value
    # 兼容中文占位符
    for key, label in KEY_LABELS.items():
        if key in result:
            result[label] = result[key]
    return result


def parse_workbook(path):
    path = Path(path)
    try:
        wb = load_workbook(path, data_only=False)
    except Exception as exc:
        raise WorkbookError(f"无法读取 Excel：{exc}") from exc
    if not wb.worksheets:
        raise WorkbookError("工作簿没有 sheet")
    first = wb.worksheets[0]
    if find_param_sheet(wb) is first:
        raise WorkbookError(
            "第一个 sheet 是「程序参数」；第一个 sheet 必须是基础数据，请把程序参数放到后面的 sheet"
        )
    _row, _start, headers, names = find_base_headers(first)
    try:
        params = parse_program_params(wb, names)
    except ParamError as exc:
        raise WorkbookError(str(exc)) from exc
    id_column = params.get("唯一ID列") or "小班号"
    records, id_info = parse_base_rows(first, headers, id_column)
    return {
        "records": records,
        "headers": headers,
        "columns": public_columns(headers, params),
        "params": params,
        "id_column": id_column,
        "id_info": id_info,
        "fid_auto": id_info["fid_auto"],
    }
