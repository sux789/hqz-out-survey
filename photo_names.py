# -*- coding: utf-8 -*-
"""照片目录/文件名模板渲染（服务端权威口径，和 static/photo_tpl.js 对齐）。

占位符与程序参数校验一致；基础数据没有的占位符（如本表的林班号/样地号）渲染为空，
并把连续重复的 - / _ 折叠掉，避免出现 "bb-cc--xb-01" 这类空段。
"""
import re
from datetime import datetime

import sys as _sys

_pp = _sys.modules.get("outsurvey_param_parser")
if _pp is not None:
    APP_NAME = _pp.APP_NAME
else:
    from param_parser import APP_NAME

ILLEGAL = re.compile(r'[\\/:*?"<>|]+')
CONTROL = re.compile(r"[\u0000-\u001f\u007f]+")
MULTI_DASH = re.compile(r"-{2,}")
MULTI_UNDER = re.compile(r"_{2,}")


def _text(value):
    return "" if value is None else CONTROL.sub(" ", str(value)).strip()


def sanitize_seg(value, fallback=""):
    cleaned = _text(value)
    cleaned = ILLEGAL.sub("_", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = MULTI_UNDER.sub("_", cleaned).strip("_")
    return cleaned or ("" if fallback is None else str(fallback))


def collapse_sep(value):
    text = MULTI_DASH.sub("-", value)
    text = MULTI_UNDER.sub("_", text)
    return text.strip("-_")


def file_stamp(moment):
    return moment.strftime("%Y%m%d_%H%M%S")


def show_stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def context(params, key_fields, moment=None):
    """key_fields 是规范键字典（county/township/village/group/number/...）。"""
    moment = moment or datetime.now()
    params = params or {}
    kf = key_fields or {}
    project = _text(params.get("项目名称")) or APP_NAME
    return {
        "项目名称": project,
        "说明": _text(params.get("说明")),
        "县": _text(kf.get("county")),
        "乡镇": _text(kf.get("township")),
        "村": _text(kf.get("village")),
        "村委会": _text(kf.get("village")),
        "村民小组": _text(kf.get("group")),
        "小班号": _text(kf.get("number")),
        "林班号": "",
        "样地号": "",
        "时间": file_stamp(moment),
        "时间显示": show_stamp(moment),
    }


def render(template, ctx):
    def repl(match):
        name = match.group(1).strip()
        return str(ctx.get(name, ""))
    return re.sub(r"\{\{([^{}]*)\}\}", repl, _text(template))


def album_subdir(params, ctx):
    raw = render((params or {}).get("目录") or "{{项目名称}}/{{小班号}}", ctx)
    segs = [collapse_sep(sanitize_seg(seg)) for seg in raw.split("/")]
    segs = [seg for seg in segs if seg and seg not in (".", "..")]
    if segs:
        return "/".join(segs)
    project = sanitize_seg(ctx.get("项目名称"), APP_NAME)
    number = sanitize_seg(ctx.get("小班号"))
    return f"{project}/{number}" if number else project


def photo_name(params, ctx):
    raw = render((params or {}).get("相片文件名") or "{{项目名称}}_{{小班号}}_{{时间}}", ctx)
    cleaned = collapse_sep(sanitize_seg(raw))
    if cleaned:
        return cleaned
    return collapse_sep(f"{sanitize_seg(ctx.get('项目名称'), APP_NAME)}_{sanitize_seg(ctx.get('小班号'))}_{ctx.get('时间')}")


def names_for(params, key_fields, moment=None):
    """→ (subdir, filename_no_ext)。moment 为拍摄时间（datetime）。"""
    ctx = context(params, key_fields, moment)
    return album_subdir(params, ctx), photo_name(params, ctx)


def watermark_lines(params, ctx, coordinates=""):
    marks = list((params or {}).get("水印内容") or [])
    lines = []
    if "项目名称" in marks:
        lines.append(ctx.get("项目名称") or "")
    if "林班" in marks and ctx.get("林班号"):
        lines.append(f"林班：{ctx['林班号']}")
    if "小班" in marks:
        parts = []
        if ctx.get("小班号"):
            parts.append(f"小班：{ctx['小班号']}")
        if ctx.get("样地号"):
            parts.append(f"样地：{ctx['样地号']}")
        if parts:
            lines.append("  ".join(parts))
    for mark, label in (("县", "县"), ("乡镇", "乡镇"), ("村", "村"),
                        ("村民小组", "村民小组"), ("优势树种", "优势树种"),
                        ("现状地类", "现状地类")):
        if mark in marks and ctx.get(mark):
            lines.append(f"{label}：{ctx[mark]}")
    if ctx.get("说明"):
        lines.append(f"说明：{ctx['说明']}")
    if "时间" in marks:
        lines.append(f"时间：{ctx.get('时间显示')}")
    if "坐标" in marks:
        lines.append(f"坐标：{coordinates or '定位未获取'}")
    return [line for line in lines if line]
