# -*- coding: utf-8 -*-
"""SHP 导出（纯标准库，ESRI Shapefile + DBF，WGS-84）。

为什么自己做：服务器 shared_venv 没有 pyshp/GDAL，而导出只用到点与折线两种几何、
十来个字段，按 ESRI Shapefile 技术规范（1998）直接写二进制最可控。

产物（zip）：
- xiaoban_points.shp/.shx/.dbf/.prj/.cpg   小班调查点（Point），每个有坐标的小班一条
- xiaoban_tracks.shp/.shx/.dbf/.prj/.cpg   小班轨迹线（PolyLine），≥2 个轨迹点的小班一条
- 说明.txt                                 字段中英文对照、代表点规则、跳过清单

坐标来源与口径（doc/007）：
- 小班代表点 = 轨迹点经纬度均值（有轨迹时）；没有轨迹则取照片坐标均值；
  两者都没有的小班无法生成几何，跳过并在 说明.txt 列出。
- 属性值 = App 实际展示的有效值（底表值 + 录入值覆盖），坐标顺序 x=经度 y=纬度。
- DBF 文本按 GBK 编码（cpg 声明 GBK），ArcMap 10.x / QGIS 中文不乱码。
"""
import struct
import zipfile
from datetime import datetime
from io import BytesIO

import sys as _sys

_calc = _sys.modules.get("outsurvey_calculations")
if _calc is not None:
    centroid = _calc.centroid
    haversine_distance = _calc.haversine_distance
else:
    from calculations import centroid, haversine_distance

PRJ = ('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
       'SPHEROID["WGS_1984",6378137.0,298.257223563]],'
       'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
CPG = "GBK"

POINT_FIELDS = [
    ("UID", 40), ("XBH", 40), ("XIAN", 30), ("XIANG", 30), ("CUN", 30),
    ("ZU", 30), ("XZDL", 24), ("QIYUAN", 16), ("LMLX", 16), ("YSSZ", 30),
    ("SZZC", 40), ("LINGZU", 16), ("PJSH", 12), ("PJXJ", 12), ("YBD", 10),
    ("HMZZS", 12), ("HMZXJ", 12), ("PHOTOS", 8), ("TRKPNT", 8), ("TRKLEN", 12),
    ("SRCPT", 8), ("UPDATED", 24), ("UPDBY", 24),
]
TRACK_FIELDS = [
    ("UID", 40), ("XBH", 40), ("TRKPNT", 8), ("TRKLEN", 12), ("START", 24), ("END", 24),
]

FIELD_MAP = [
    ("UID", "唯一ID（FID/唯一ID列）"), ("XBH", "小班号"), ("XIAN", "县(区)"),
    ("XIANG", "乡(镇、街道)"), ("CUN", "村委会、社区"), ("ZU", "村民小组"),
    ("XZDL", "现状地类"), ("QIYUAN", "起源"), ("LMLX", "立木类型"),
    ("YSSZ", "优势树种（组）"), ("SZZC", "树种组成"), ("LINGZU", "龄组（产期）"),
    ("PJSH", "平均树高(m)"), ("PJXJ", "平均胸径/地径(cm)"), ("YBD", "郁闭度（盖度）"),
    ("HMZZS", "每公顷株数（株）"), ("HMZXJ", "每公顷蓄积(m3)"), ("PHOTOS", "照片数"),
    ("TRKPNT", "轨迹点数"), ("TRKLEN", "轨迹长度(km)"), ("SRCPT", "代表点来源"),
    ("UPDATED", "最后录入时间"), ("UPDBY", "最后录入人"),
]


def _gbk_bytes(value, width):
    text = "" if value is None else str(value)
    if isinstance(value, float):
        text = f"{value:g}"
    raw = text.encode("gbk", "replace")
    if len(raw) > width:
        # 按字符边界截断，避免把双字节汉字切成半个
        out = bytearray()
        for ch in text:
            piece = ch.encode("gbk", "replace")
            if len(out) + len(piece) > width:
                break
            out.extend(piece)
        raw = bytes(out)
    return raw + b" " * (width - len(raw))


def build_dbf(fields, rows):
    """fields: [(name, width)]；rows: [dict]。返回 dbf 字节。"""
    today = datetime.now()
    num_records = len(rows)
    header_len = 32 + 32 * len(fields) + 1
    record_len = 1 + sum(width for _name, width in fields)
    header = bytearray()
    header += struct.pack("<BBBBIHH20x", 0x03, today.year - 1900, today.month, today.day,
                          num_records, header_len, record_len)
    for name, width in fields:
        raw_name = name.encode("ascii")[:11]
        header += raw_name + b"\x00" * (11 - len(raw_name))
        header += b"C"
        header += b"\x00" * 4
        header += struct.pack("<BB", width, 0)
        header += b"\x00" * 14
    header += b"\x1d"

    body = bytearray()
    for row in rows:
        body += b" "
        for name, width in fields:
            body += _gbk_bytes(row.get(name, ""), width)
    body += b"\x1a"
    return bytes(header + body)


def _bbox_coords(coords):
    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    return min(xs), min(ys), max(xs), max(ys)


def build_shp_polyline(lines):
    """lines: [[(x,y),...], ...] 每条至少 2 点。返回 (shp, shx, bbox)。"""
    records = []
    all_coords = []
    for coords in lines:
        coords = [(float(x), float(y)) for x, y in coords]
        all_coords += coords
        xmin, ymin, xmax, ymax = _bbox_coords(coords)
        content = bytearray()
        content += struct.pack("<i", 3)
        content += struct.pack("<4d", xmin, ymin, xmax, ymax)
        content += struct.pack("<ii", 1, len(coords))
        content += struct.pack("<i", 0)
        for x, y in coords:
            content += struct.pack("<2d", x, y)
        records.append(bytes(content))
    return _pack_shape_records(3, records, all_coords)


def build_shp_points(points):
    """points: [(x,y), ...]。返回 (shp, shx, bbox)。"""
    records = []
    for x, y in points:
        records.append(struct.pack("<i2d", 1, float(x), float(y)))
    return _pack_shape_records(1, records, [(float(x), float(y)) for x, y in points])


def _pack_shape_records(shape_type, contents, all_coords):
    if all_coords:
        xs = [c[0] for c in all_coords]
        ys = [c[1] for c in all_coords]
        bbox = (min(xs), min(ys), max(xs), max(ys))
    else:
        bbox = (0.0, 0.0, 0.0, 0.0)

    def header(total_words):
        data = bytearray()
        data += struct.pack(">i", 9994)
        data += b"\x00" * 20
        data += struct.pack(">i", total_words)
        data += struct.pack("<ii", 1000, shape_type)
        data += struct.pack("<8d", bbox[0], bbox[1], bbox[2], bbox[3], 0.0, 0.0, 0.0, 0.0)
        return bytes(data)

    body = bytearray()
    shx_body = bytearray()
    offset_words = 50  # 100 字节头 = 50 个 16-bit word
    for index, content in enumerate(contents, start=1):
        content_words = len(content) // 2
        body += struct.pack(">ii", index, content_words)
        body += content
        shx_body += struct.pack(">ii", offset_words, content_words)
        offset_words += 4 + content_words
    total_words = offset_words
    shp = header(total_words) + bytes(body)
    shx = header(50 + len(contents) * 4) + bytes(shx_body)
    return shp, shx, bbox


def _valid_points(points):
    valid = []
    for point in points or []:
        try:
            lat, lng = float(point["lat"]), float(point["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            valid.append({"lat": lat, "lng": lng, "timestamp": point.get("timestamp")})
    return valid


def _row_attrs(record):
    kf = record.get("key_fields") or {}
    attrs = {
        "UID": record.get("uid", ""),
        "XBH": kf.get("number", ""),
        "XIAN": kf.get("county", ""),
        "XIANG": kf.get("township", ""),
        "CUN": kf.get("village", ""),
        "ZU": kf.get("group", ""),
        "XZDL": kf.get("land_type", ""),
        "QIYUAN": kf.get("origin", ""),
        "LMLX": kf.get("stand_type", ""),
        "YSSZ": kf.get("dominant_species", ""),
        "SZZC": kf.get("composition", ""),
        "LINGZU": kf.get("age_group", ""),
        "PJSH": kf.get("avg_height", ""),
        "PJXJ": kf.get("avg_dbh", ""),
        "YBD": kf.get("canopy", ""),
        "HMZZS": kf.get("per_ha_count", ""),
        "HMZXJ": kf.get("per_ha_volume", ""),
        "PHOTOS": record.get("photo_count", 0),
        "TRKPNT": len(record.get("track") or []),
        "TRKLEN": round(float(record.get("track_distance", 0.0)) / 1000.0, 3),
        "UPDATED": record.get("updated_at", "") or record.get("track_updated_at", ""),
        "UPDBY": record.get("updated_by", ""),
    }
    return attrs


def build_shp_zip(project_name, records):
    """records: [{uid, key_fields, track, photos:[{lat,lng}], track_distance, ...}]
    → (zip_bytes, stats)。"""
    point_rows, point_coords, skipped = [], [], []
    track_rows, track_lines = [], []
    for record in records:
        attrs = _row_attrs(record)
        track = _valid_points(record.get("track"))
        photo_points = _valid_points(record.get("photos"))
        rep = centroid(track) or centroid(photo_points)
        if rep is None:
            skipped.append(f"{attrs['UID']}（小班号 {attrs['XBH'] or '—'}）")
        else:
            rep_lat, rep_lng = rep
            attrs["SRCPT"] = "轨迹" if track else "照片"
            point_rows.append(attrs)
            point_coords.append((rep_lng, rep_lat))
        if len(track) >= 2:
            t_attrs = {
                "UID": attrs["UID"], "XBH": attrs["XBH"], "TRKPNT": len(track),
                "TRKLEN": round(haversine_distance(track) / 1000.0, 3),
                "START": _fmt_ts(track[0].get("timestamp")),
                "END": _fmt_ts(track[-1].get("timestamp")),
            }
            track_rows.append(t_attrs)
            track_lines.append([(p["lng"], p["lat"]) for p in track])

    shp, shx, _bbox = build_shp_points(point_coords)
    tshp, tshx, _tbbox = build_shp_polyline(track_lines)

    lines = [
        f"林地外业调查 SHP 导出 — {project_name}",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "坐标系统：WGS-84（GCS_WGS_1984），x=经度、y=纬度；DBF 编码 GBK（.cpg=GBK）。",
        "",
        "图层：",
        f"  xiaoban_points.shp  点图层：{len(point_rows)} 个小班调查点",
        f"  xiaoban_tracks.shp  线图层：{len(track_rows)} 条小班轨迹（≥2 个定位点）",
        "",
        "代表点口径：有轨迹的小班取轨迹点经纬度均值（SRCPT=轨迹）；无轨迹取照片坐标均值（SRCPT=照片）；",
        "两者都没有的小班无法生成几何，不写入点图层。",
        "",
        "点图层字段对照：",
    ]
    for name, label in FIELD_MAP:
        lines.append(f"  {name:<8} {label}")
    lines += ["", "线图层字段：UID 唯一ID / XBH 小班号 / TRKPNT 轨迹点数 / TRKLEN 轨迹长度(km) / START 起点时间 / END 终点时间"]
    if skipped:
        lines += ["", f"未生成几何的小班（{len(skipped)} 个，无轨迹也无照片坐标）："] + [f"  {item}" for item in skipped[:200]]
    else:
        lines += ["", "全部小班均生成了调查点。"]

    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xiaoban_points.shp", shp)
        zf.writestr("xiaoban_points.shx", shx)
        zf.writestr("xiaoban_points.dbf", build_dbf(POINT_FIELDS, point_rows))
        zf.writestr("xiaoban_points.prj", PRJ)
        zf.writestr("xiaoban_points.cpg", CPG)
        zf.writestr("xiaoban_tracks.shp", tshp)
        zf.writestr("xiaoban_tracks.shx", tshx)
        zf.writestr("xiaoban_tracks.dbf", build_dbf(TRACK_FIELDS, track_rows))
        zf.writestr("xiaoban_tracks.prj", PRJ)
        zf.writestr("xiaoban_tracks.cpg", CPG)
        zf.writestr("说明.txt", "\ufeff" + "\r\n".join(lines))
    stream.seek(0)
    return stream.getvalue(), {
        "points": len(point_rows), "tracks": len(track_rows), "skipped": len(skipped),
    }


def _fmt_ts(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number > 1e11:
        number /= 1000.0
    try:
        return datetime.fromtimestamp(number).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return ""
