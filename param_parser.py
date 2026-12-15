# -*- coding: utf-8 -*-
"""「程序参数」sheet 解析器（林地外业调查）。

与其它的 Excel 驱动应用同构：在基础数据 sheet 之外增加一张「程序参数」sheet
（兼容旧名「参数」），用 key | value 描述 App 显示什么、照片怎么压、存到哪。

约定：
- 表头固定 6 列：key | value | 类型 | 默认值 | 说明 | 示例
- 多值用半角 ';'；拒绝全角分隔符（全角分号会把一个值静默切成两个）
- 未知 key / 非法取值 / 越界数值 / 未知占位符 → ParamError，消息带 Excel 行号
- 没有这张 sheet → 全部取默认值

本应用相对 hqz-exp-survey 的差异（doc/003、doc/004）：
- 没有「样地表」，所以「调查树种」只作为录入候选（不校验材积公式），
  「树种公式代用」只做格式校验，不参与计算。
- 「轨迹」是核心能力，常开；「功能」里的「轨迹」不再决定显隐（默认含拍照与轨迹）。
- 「唯一ID列」写了 FID 但基础数据没有 FID 列时，由导入器自动补 FID（自动流水号）。
- 模板占位符接受本表全部基础数据表头，并兼容旧参数里的 {{林班号}} / {{样地号}}
  （基础数据没有该列时按空值渲染，不报错）。
"""

import re

SHEET_NAMES = ("程序参数", "参数")
HEADER = ("key", "value", "类型", "默认值", "说明", "示例")
FULLWIDTH = {"；": ";", "｜": "|", "，": ","}

FEATURES = ("拍照", "视频", "轨迹", "打卡")
WATERMARKS = ("项目名称", "林班", "小班", "时间", "坐标",
              "说明", "县", "乡镇", "村", "村民小组", "优势树种", "现状地类")
# 内置占位符；基础数据表头（去空白）也会动态并入合法集合
TEMPLATE_VARS = ("项目名称", "说明", "县", "乡镇", "村", "村委会", "村民小组",
                 "小班号", "林班号", "样地号", "时间")
TEXT_LIMITS = {"项目名称": 40, "说明": 80}
SPECIES_SPLIT = re.compile(r"[\s、,，;；/／|｜]+")
ALIAS_SEP = "="
DEFAULT_SOURCE = ""
APP_NAME = "林地外业调查"

KEYS = {
    "功能": ("列表", FEATURES, "拍照",
             "App 详情页显示哪些工具（拍照/视频/轨迹/打卡）；轨迹为本应用核心能力常开"),
    "项目名称": ("文本", None, "",
                 f"照片目录、水印与文件名里的项目名；留空用 App 名「{APP_NAME}」"),
    "说明": ("文本", None, "",
             "照片水印里的一行说明文字；留空不显示"),
    "目录": ("模板", None, "{{项目名称}}/{{小班号}}",
             "照片在相册与云端对象键里的子目录；用半角 / 分层"),
    "相片文件名": ("模板", None, "{{项目名称}}_{{小班号}}_{{时间}}",
                   "照片文件名（不含扩展名）；{{时间}}=YYYYMMDD_HHMMSS"),
    "水印内容": ("列表", WATERMARKS, "项目名称;林班;小班;时间;坐标",
                 "照片水印逐行内容；去掉「坐标」即不写定位"),
    "压缩最长边": ("数值", (320, 4096), 1440,
                   "照片压缩后最长边像素，仅影响新拍照片"),
    "压缩质量": ("数值", (0.3, 1.0), 0.8,
                 "JPEG 质量 0.3-1.0，越小文件越小"),
    "不显示列": ("列表", None, "",
                 "小班列表要隐藏的列名，必须是基础数据表头，多个用半角分号"),
    "调查树种": ("树种", None, "",
                 "录入页的树种候选（空格/顿号/逗号/分号/斜杠分隔）；只做候选提示，不参与公式"),
    "树种公式代用": ("代用", None, "",
                     "兼容项：只校验「A=B」格式；本应用不计算材积，不参与业务"),
    "轨迹采样间隔": ("数值", (1, 60), 5,
                     "记录轨迹时取点间隔（秒），越大越省电"),
    "唯一ID列": ("列名", None, "小班号",
                 "上传检查与覆盖更新的唯一标识列；基础数据没有 FID 列时自动生成 FID"),
}


class ParamError(ValueError):
    """程序参数违规；message 已带 Excel 行号。"""


def _text(value):
    return "" if value is None else str(value).strip()


def normalize_name(value):
    return "".join(_text(value).split())


def find_param_sheet(wb):
    found = [ws for ws in wb.worksheets if normalize_name(ws.title) in SHEET_NAMES]
    if len(found) > 1:
        raise ParamError(
            "工作簿里有多张参数表：%s；只允许一张" % "、".join(ws.title for ws in found)
        )
    return found[0] if found else None


def _split(value, row_no, key):
    for bad, good in FULLWIDTH.items():
        if bad in value:
            raise ParamError(
                f"程序参数第{row_no}行 key「{key}」：使用了全角分隔符「{bad}」，"
                f"请改成半角「{good}」"
            )
    return [item.strip() for item in value.split(";") if item.strip()]


def _number(value, row_no, key, low, high, integer):
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ParamError(f"程序参数第{row_no}行 key「{key}」：必须是数字，实际 {value!r}") from exc
    if not (low <= result <= high):
        raise ParamError(
            f"程序参数第{row_no}行 key「{key}」：{result} 超出范围 {low}-{high}"
        )
    if integer:
        if not result.is_integer():
            raise ParamError(f"程序参数第{row_no}行 key「{key}」：必须是整数，实际 {result}")
        return int(result)
    return round(result, 3)


def _text_param(key, value, row_no):
    text = _text(value)
    if any(ord(ch) < 32 for ch in text):
        raise ParamError(f"程序参数第{row_no}行 key「{key}」：不能包含换行或控制字符")
    limit = TEXT_LIMITS.get(key)
    if limit and len(text) > limit:
        raise ParamError(f"程序参数第{row_no}行 key「{key}」：长度 {len(text)} 超过 {limit} 字")
    if key == "项目名称":
        for bad in ("/", "\\", ".."):
            if bad in text:
                raise ParamError(
                    f"程序参数第{row_no}行 key「项目名称」：不能包含 {bad!r}；分层目录请写在「目录」里"
                )
    return text


def _template_param(key, value, row_no, allowed_vars=TEMPLATE_VARS):
    text = _text(value)
    if not text:
        raise ParamError(f"程序参数第{row_no}行 key「{key}」：模板不能为空")
    leftover = re.sub(r"\{\{[^{}]*\}\}", "", text)
    if "{" in leftover or "}" in leftover:
        raise ParamError(
            f"程序参数第{row_no}行 key「{key}」：占位符必须写成 {{{{列名}}}}（双花括号完整配对），"
            f"实际 {text!r}"
        )
    used = [item.strip() for item in re.findall(r"\{\{([^{}]*)\}\}", text)]
    unknown = [item for item in used if item not in allowed_vars]
    if unknown:
        raise ParamError(
            f"程序参数第{row_no}行 key「{key}」：未知占位符 {'、'.join(unknown)}；"
            f"可用 {'、'.join(sorted(allowed_vars))}"
        )
    if key == "相片文件名" and ("/" in text or "\\" in text):
        raise ParamError(
            f"程序参数第{row_no}行 key「相片文件名」：不能包含 / 或 \\；分层目录请写在「目录」里"
        )
    if key == "目录":
        if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
            raise ParamError(
                f"程序参数第{row_no}行 key「目录」：必须是相对路径，不能以 / 或盘符开头"
            )
        if any(seg.strip() in (".", "..") for seg in text.split("/")):
            raise ParamError(f"程序参数第{row_no}行 key「目录」：不允许 . 或 .. 路径段")
    return text


def _list_items(key, value, row_no, headers):
    items = _split(value, row_no, key)
    if key == "功能":
        unknown = [item for item in items if item not in FEATURES]
        if unknown:
            raise ParamError(
                f"程序参数第{row_no}行「功能」：未知取值 {('、'.join(unknown))}；"
                f"可选 {'、'.join(FEATURES)}"
            )
    elif key == "水印内容":
        unknown = [item for item in items if item not in WATERMARKS]
        if unknown:
            raise ParamError(
                f"程序参数第{row_no}行「水印内容」：未知取值 {('、'.join(unknown))}；"
                f"可选 {'、'.join(WATERMARKS)}"
            )
    elif key == "不显示列":
        unknown = [item for item in items if item not in headers]
        if unknown:
            raise ParamError(
                f"程序参数第{row_no}行「不显示列」：{('、'.join(unknown))} 不在基础数据表头中；"
                f"现有表头：{'、'.join(sorted(headers))}"
            )
    return items


def _column_param(key, value, row_no, headers):
    """唯一ID列：必须是基础数据表头（去空白后全等），或是 FID（缺列时自动生成）。"""
    text = normalize_name(value)
    if not text:
        raise ParamError(
            f"程序参数第{row_no}行 key「{key}」：不能为空；默认「小班号」"
        )
    if text.upper() == "FID" or text in headers:
        return "FID" if text.upper() == "FID" else text
    raise ParamError(
        f"程序参数第{row_no}行 key「{key}」：{_text(value)!r} 不在基础数据表头中；"
        f"现有表头：{'、'.join(sorted(headers))}（FID 可缺列自动生成）"
    )


def peek_param_value(wb, key):
    """解析表头前只读地取某个 key 的原文（不做校验）。"""
    ws = find_param_sheet(wb)
    if ws is None:
        return ""
    for row_no in range(1, ws.max_row + 1):
        if _text(ws.cell(row_no, 1).value) == key:
            return _text(ws.cell(row_no, 2).value)
    return ""


def _species_items(key, value, row_no):
    text = _text(value)
    if not text:
        return []
    items = [item for item in SPECIES_SPLIT.split(text) if item]
    seen, duplicated = set(), []
    for item in items:
        if item in seen and item not in duplicated:
            duplicated.append(item)
        seen.add(item)
    if duplicated:
        raise ParamError(
            f"程序参数第{row_no}行 key「{key}」：树种重复 {('、'.join(duplicated))}；每个树种只写一次"
        )
    return items


def _species_aliases(value, row_no):
    text = _text(value)
    if not text:
        return {}
    result = {}
    for item in [part for part in SPECIES_SPLIT.split(text) if part]:
        name, sep, target = item.replace("＝", ALIAS_SEP).partition(ALIAS_SEP)
        name, target = name.strip(), target.strip()
        if not sep or not name or not target:
            raise ParamError(
                f"程序参数第{row_no}行 key「树种公式代用」：{item!r} 不是「树种=树种」"
            )
        if name == target:
            raise ParamError(f"程序参数第{row_no}行 key「树种公式代用」：{name} 不能用自己代用")
        if name in result:
            raise ParamError(
                f"程序参数第{row_no}行 key「树种公式代用」：树种重复 {name}；每个树种只写一次"
            )
        result[name] = target
    return result


def default_params():
    params = {}
    for key, spec in KEYS.items():
        kind, _allowed, default, _desc = spec[0], spec[1], spec[2], spec[3]
        if kind == "列表":
            params[key] = _split(default, 0, key) if default else []
        elif kind == "树种":
            params[key] = _species_items(key, default, 0)
        elif kind == "代用":
            params[key] = {}
        else:
            params[key] = default
    params["source_sheet"] = DEFAULT_SOURCE
    params["app_name"] = APP_NAME
    return params


def public_params(params):
    clean = {key: params[key] for key in KEYS}
    clean["source_sheet"] = params.get("source_sheet", "")
    clean["app_name"] = params.get("app_name", APP_NAME)
    # 轨迹为本应用核心能力：常开（功能参数里是否写「轨迹」不改变这一点，doc/003）
    clean["has_track"] = True
    clean["has_photo"] = (not clean["功能"]) or ("拍照" in clean["功能"]) or ("视频" in clean["功能"])
    return clean


def parse_program_params(wb, base_headers):
    ws = find_param_sheet(wb)
    if ws is None:
        return default_params()
    if ws.max_row < 2:
        raise ParamError("程序参数 sheet 只有表头，没有配置行")

    headers = set(base_headers)
    allowed_vars = tuple(TEMPLATE_VARS) + tuple(base_headers)
    columns = 6
    header_checked = False
    rows = []
    seen = set()
    for row_no in range(1, ws.max_row + 1):
        cells = [_text(ws.cell(row_no, index).value) for index in range(1, columns + 1)]
        key, value = cells[0], cells[1]
        if not key and not any(cells):
            continue
        if not header_checked:
            if [cells[0].lower(), cells[1].lower()] != ["key", "value"]:
                raise ParamError(
                    f"程序参数第{row_no}行不是标准表头（应为 key|value|类型|默认值|说明|示例），"
                    f"实际 A={key!r} B={value!r}"
                )
            header_checked = True
            continue
        if key == "key":
            continue
        if key not in KEYS:
            raise ParamError(
                f"程序参数第{row_no}行：未知 key「{key}」；合法 key：{'、'.join(KEYS)}"
            )
        if key in seen:
            raise ParamError(f"程序参数第{row_no}行：key「{key}」重复配置")
        seen.add(key)
        rows.append((row_no, key, value))
    if not header_checked:
        raise ParamError("程序参数 sheet 未找到 key|value 表头")

    values = {}
    defaults = default_params()
    for row_no, key, value in rows:
        spec = KEYS[key]
        kind, allowed = spec[0], spec[1]
        if value == "" and key not in ("唯一ID列", "目录", "相片文件名", "项目名称", "说明"):
            continue  # 留空 = 用默认值
        if kind == "列表":
            values[key] = _list_items(key, value, row_no, headers)
        elif kind == "列名":
            values[key] = _column_param(key, value, row_no, headers)
        elif kind == "文本":
            values[key] = _text_param(key, value, row_no)
        elif kind == "模板":
            values[key] = _template_param(key, value, row_no, allowed_vars)
        elif kind == "树种":
            values[key] = _species_items(key, value, row_no)
        elif kind == "代用":
            values[key] = _species_aliases(value, row_no)
        else:
            low, high = allowed
            values[key] = _number(value, row_no, key, low, high, integer=key != "压缩质量")

    params = default_params()
    params.update(values)
    if not params.get("功能"):
        params["功能"] = list(defaults["功能"])
    params["source_sheet"] = ws.title
    return params
