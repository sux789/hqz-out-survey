# -*- coding: utf-8 -*-
"""轨迹统计（与 exp-survey 同一口径：Haversine，地球半径 6371000m）。"""
import math


def haversine_distance(points):
    """points: [{lat, lng, timestamp, ...}] → 总距离（米）。坏点跳过。"""
    total = 0.0
    previous = None
    for point in points or []:
        try:
            lat, lng = float(point["lat"]), float(point["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        if previous is not None:
            lat1, lng1 = math.radians(previous[0]), math.radians(previous[1])
            lat2, lng2 = math.radians(lat), math.radians(lng)
            dlat, dlng = lat2 - lat1, lng2 - lng1
            value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
            total += 6371000 * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))
        previous = (lat, lng)
    return total


def centroid(points):
    """有效点经纬度均值；没有有效点返回 None。"""
    valid = []
    for point in points or []:
        try:
            valid.append((float(point["lat"]), float(point["lng"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not valid:
        return None
    return (sum(p[0] for p in valid) / len(valid), sum(p[1] for p in valid) / len(valid))
