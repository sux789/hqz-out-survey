#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「林地外业调查」应用头像（可复现）。

用法：/usr/bin/python3 tools/make_icon.py
产物：
  assets/icon-1024.png / icon-512.png / icon-192.png / icon.svg 说明图
  static/icon-192.png / static/favicon.png
  android/app/src/main/res/mipmap-*/ic_launcher*.png（按各密度尺寸覆盖）
设计：深林绿渐变底 + 等高线纹理 + 米白「林」字 + 金色调查样线（三节点），
      表达「林地 + 外业轨迹 + 定位调查」。
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
STATIC = ROOT / "static"
FONT_CANDIDATES = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
]

SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#327f58"/><stop offset="1" stop-color="#123726"/>
    </linearGradient>
    <radialGradient id="glow" cx="0.5" cy="0.34" r="0.62">
      <stop offset="0" stop-color="#7fc497" stop-opacity="0.35"/><stop offset="1" stop-color="#7fc497" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect x="0" y="0" width="1024" height="1024" rx="224" fill="url(#bg)"/>
  <rect x="0" y="0" width="1024" height="1024" rx="224" fill="url(#glow)"/>
  <!-- 等高线 -->
  <g fill="none" stroke="#ffffff" stroke-opacity="0.10" stroke-width="10">
    <path d="M60 720 C 220 610, 380 660, 520 600 S 820 520, 980 590"/>
    <path d="M70 800 C 240 700, 400 740, 540 680 S 840 600, 990 660"/>
    <path d="M90 880 C 250 790, 420 820, 560 770 S 850 690, 990 740"/>
  </g>
  <!-- 林 -->
  <text x="512" y="650" text-anchor="middle" font-family="PingFang SC, STHeiti, Microsoft YaHei, sans-serif"
        font-size="560" font-weight="700" fill="#f6f3e6">林</text>
  <!-- 金色调查样线 + 节点 -->
  <path d="M212 826 L 412 760 L 616 818 L 812 724" fill="none" stroke="#e2ad4b" stroke-width="26"
        stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="64 34"/>
  <g fill="#f6f3e6" stroke="#e2ad4b" stroke-width="16">
    <circle cx="212" cy="826" r="34"/><circle cx="412" cy="760" r="34"/>
    <circle cx="616" cy="818" r="34"/><circle cx="812" cy="724" r="34"/>
  </g>
  <circle cx="812" cy="724" r="72" fill="none" stroke="#e2ad4b" stroke-opacity="0.45" stroke-width="10"/>
</svg>
'''


def font(size):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def lerp(a, b, t):
    return int(round(a + (b - a) * t))


def make_icon(size=1024):
    S = size * 2  # 2x 超采样
    scale = S / 1024.0
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 圆角底板
    radius = int(224 * scale)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=radius, fill=255)

    # 垂直渐变
    top, bottom = (50, 127, 88), (17, 53, 37)
    grad = Image.new("RGB", (1, S))
    for y in range(S):
        t = y / max(1, S - 1)
        grad.putpixel((0, y), (lerp(top[0], bottom[0], t), lerp(top[1], bottom[1], t), lerp(top[2], bottom[2], t)))
    grad = grad.resize((S, S))

    # 中心柔光
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy, gr = S * 0.5, S * 0.35, S * 0.55
    for i in range(40, 0, -1):
        r = gr * i / 40
        alpha = int(26 * (1 - i / 40))
        gd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(130, 200, 158, alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(S * 0.03))

    base = grad.convert("RGBA")
    base = Image.alpha_composite(base, glow)

    # 等高线纹理
    lines = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lines)
    for idx in range(3):
        pts = []
        base_y = (720 + idx * 80) * scale
        for step in range(0, 101):
            x = step / 100 * S
            y = base_y + math.sin(step / 100 * math.pi * 2 + idx * 0.9) * 46 * scale - (step / 100) * 46 * scale
            pts.append((x, y))
        ld.line(pts, fill=(255, 255, 255, 30), width=max(4, int(10 * scale)), joint="curve")
    base = Image.alpha_composite(base, lines)

    # 「林」字 + 柔影
    f = font(int(560 * scale))
    text = "林"
    bbox = draw.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (S - tw) / 2 - bbox[0]
    ty = int(392 * scale) - bbox[1]
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text((tx, ty + int(14 * scale)), text, font=f, fill=(6, 28, 18, 120))
    shadow = shadow.filter(ImageFilter.GaussianBlur(int(12 * scale)))
    base = Image.alpha_composite(base, shadow)
    ImageDraw.Draw(base).text((tx, ty), text, font=f, fill=(246, 243, 230, 255))

    # 金色调查样线 + 节点
    nodes = [(212, 826), (412, 760), (616, 818), (812, 724)]
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ld2 = ImageDraw.Draw(layer)
    gold = (226, 173, 75, 255)
    width = max(8, int(26 * scale))
    for (x1, y1), (x2, y2) in zip(nodes, nodes[1:]):
        p1, p2 = (x1 * scale, y1 * scale), (x2 * scale, y2 * scale)
        # 虚线
        dist = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        dash, gap = 64 * scale, 34 * scale
        pos = 0.0
        while pos < dist:
            end = min(dist, pos + dash)
            ax = p1[0] + (p2[0] - p1[0]) * pos / dist
            ay = p1[1] + (p2[1] - p1[1]) * pos / dist
            bx = p1[0] + (p2[0] - p1[0]) * end / dist
            by = p1[1] + (p2[1] - p1[1]) * end / dist
            ld2.line([(ax, ay), (bx, by)], fill=gold, width=width)
            pos += dash + gap
    # 末节点外圈
    lx, ly = nodes[-1][0] * scale, nodes[-1][1] * scale
    rr = 72 * scale
    ld2.ellipse([lx - rr, ly - rr, lx + rr, ly + rr], outline=(226, 173, 75, 115), width=max(4, int(10 * scale)))
    for (x, y) in nodes:
        px, py = x * scale, y * scale
        r = 34 * scale
        ld2.ellipse([px - r, py - r, px + r, py + r], fill=(246, 243, 230, 255), outline=gold, width=max(6, int(16 * scale)))
    base = Image.alpha_composite(base, layer)

    # 应用圆角并缩放
    base.putalpha(mask)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    resized = base.resize((size, size), Image.LANCZOS)
    out.paste(resized, (0, 0), resized)
    return out


def main():
    ASSETS.mkdir(exist_ok=True)
    STATIC.mkdir(exist_ok=True)
    (ASSETS / "icon.svg").write_text(SVG, encoding="utf-8")
    icon = make_icon(1024)
    icon.save(ASSETS / "icon-1024.png")
    for size in (512, 192):
        icon.resize((size, size), Image.LANCZOS).save(ASSETS / f"icon-{size}.png")
    icon.resize((192, 192), Image.LANCZOS).save(STATIC / "icon-192.png")
    icon.resize((64, 64), Image.LANCZOS).save(STATIC / "favicon.png")
    icon.resize((180, 180), Image.LANCZOS).save(ASSETS / "icon-180.png")

    # Android 各密度图标（legacy + round + adaptive foreground）
    res = ROOT / "android" / "app" / "src" / "main" / "res"
    densities = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for folder, px in densities.items():
        target = res / f"mipmap-{folder}"
        if not target.is_dir():
            continue
        legacy = icon.resize((px, px), Image.LANCZOS)
        legacy.save(target / "ic_launcher.png")
        round_mask = Image.new("L", (px * 4, px * 4), 0)
        ImageDraw.Draw(round_mask).ellipse([0, 0, px * 4 - 1, px * 4 - 1], fill=255)
        round_mask = round_mask.resize((px, px), Image.LANCZOS)
        round_img = legacy.copy()
        round_img.putalpha(round_mask)
        round_img.save(target / "ic_launcher_round.png")
        fg_px = int(px * 108 / 48)
        fg = icon.resize((fg_px, fg_px), Image.LANCZOS)
        fg.save(target / "ic_launcher_foreground.png")
    print("已生成应用头像：assets/icon-*.png、static/icon-192.png、static/favicon.png、android mipmaps")


if __name__ == "__main__":
    main()
