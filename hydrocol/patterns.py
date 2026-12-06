# -*- coding: utf-8 -*-
"""岩性花纹库：在给定矩形内程序化生成真实线条/圆/弧图元（CAD 可编辑）。
所有花纹以 mm 为密度基准，与图纸比例无关，缩放后观感稳定。
"""
import math
import random

from .prims import (Scene, clip_line, L_PATTERN, L_DATA)


def _rng(x0, y0, seed=0):
    return random.Random(int(x0 * 137) * 7919 + int(y0 * 149) * 104729 + seed * 31)


def _dots(sc, x0, y0, x1, y1, spacing=2.4, r=0.26, jitter=0.5, layer=L_PATTERN):
    rnd = _rng(x0, y0, 1)
    ny = max(0, int((y1 - y0) / spacing))
    nx = max(0, int((x1 - x0) / spacing))
    for j in range(ny + 1):
        for i in range(nx + 1):
            x = x0 + (i + 0.5) * spacing + rnd.uniform(-jitter, jitter)
            y = y0 + (j + 0.5) * spacing + rnd.uniform(-jitter, jitter)
            if x0 + 0.4 < x < x1 - 0.4 and y0 + 0.4 < y < y1 - 0.4:
                sc.circle(x, y, r, layer=layer)


def _hatch(sc, x0, y0, x1, y1, angle=45.0, spacing=4.0, layer=L_PATTERN, width=0.0):
    """平行斜线填充，自动裁剪到矩形内"""
    a = math.radians(angle)
    dx, dy = math.cos(a), math.sin(a)
    nx, ny = -dy, dx  # 法向
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    half = math.hypot(x1 - x0, y1 - y0) / 2.0 + abs(spacing)
    k = -int(half / spacing) - 1
    while k * spacing <= half:
        off = k * spacing
        px, py = cx + nx * off, cy + ny * off
        seg = clip_line(px - dx * (half + 2), py - dy * (half + 2),
                        px + dx * (half + 2), py + dy * (half + 2),
                        x0, y0, x1, y1)
        if seg:
            sc.line(seg[0], seg[1], seg[2], seg[3], layer=layer, width=width)
        k += 1


def _dash_rows(sc, x0, y0, x1, y1, row_gap=3.2, dash=2.2, gap=1.6,
               layer=L_PATTERN, offset_alt=True, width=0.0):
    y = y0 + row_gap * 0.5
    row = 0
    while y < y1 - 0.3:
        x = x0 + (dash * 0.5 if (offset_alt and row % 2) else 0.0) + 0.4
        while x < x1 - 0.4:
            xe = min(x + dash, x1 - 0.3)
            if xe - x > 0.35:
                sc.line(x, y, xe, y, layer=layer, width=width)
            x += dash + gap
        y += row_gap
        row += 1


def _crosses(sc, x0, y0, x1, y1, spacing=6.0, arm=0.75, layer=L_PATTERN):
    """稀疏小十字（照参考图风化花岗岩花纹：短横 + 点 + 零星十字）"""
    rnd = _rng(x0, y0, 11)
    ny, nx = max(1, int((y1 - y0) / spacing)), max(1, int((x1 - x0) / spacing))
    for j in range(ny + 1):
        for i in range(nx + 1):
            cx = x0 + (i + 0.5) * spacing + rnd.uniform(-1.3, 1.3)
            cy = y0 + (j + 0.5) * spacing + rnd.uniform(-1.3, 1.3)
            if x0 + arm < cx < x1 - arm and y0 + arm < cy < y1 - arm:
                sc.line(cx - arm, cy, cx + arm, cy, layer=layer)
                sc.line(cx, cy - arm, cx, cy + arm, layer=layer)


def _bricks(sc, x0, y0, x1, y1, row_h=4.0, brick_w=5.0, layer=L_PATTERN):
    y = y0 + row_h
    row = 0
    while y < y1:
        sc.line(x0, y, x1, y, layer=layer)
        y += row_h
        row += 1
    # 竖缝
    y = y0
    row = 0
    while y < y1:
        ye = min(y + row_h, y1)
        off = 0.0 if row % 2 == 0 else brick_w / 2.0
        x = x0 + off
        while x < x1:
            if x > x0 + 0.4:
                sc.line(x, y, x, ye, layer=layer)
            x += brick_w
        y = ye
        row += 1


def fill(sc: Scene, pattern: str, x0, y0, x1, y1, layer=L_PATTERN):
    """在矩形内绘制指定岩性花纹"""
    x0, y0, x1, y1 = min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
    w, h = x1 - x0, y1 - y0
    if w <= 0.3 or h <= 0.3:
        return
    p = pattern or "blank"

    if p == "blank":
        return
    if p == "soil":
        _hatch(sc, x0, y0, x1, y1, angle=50, spacing=4.2)
        _dots(sc, x0, y0, x1, y1, spacing=6.0, r=0.22)
    elif p == "clay":
        _dash_rows(sc, x0, y0, x1, y1, row_gap=3.4, dash=2.4, gap=1.8)
    elif p == "silty_clay":
        _dash_rows(sc, x0, y0, x1, y1, row_gap=3.6, dash=2.0, gap=2.2)
        _dots(sc, x0 + 1.0, y0 + 0.8, x1, y1, spacing=4.6, r=0.2)
    elif p == "sand":
        _dots(sc, x0, y0, x1, y1, spacing=2.6, r=0.25)
    elif p == "gravel":
        rnd = _rng(x0, y0, 7)
        ny, nx = max(1, int(h / 5.0)), max(1, int(w / 5.0))
        for j in range(ny + 1):
            for i in range(nx + 1):
                cx = x0 + (i + 0.5) * 5.0 + rnd.uniform(-1.2, 1.2)
                cy = y0 + (j + 0.5) * 5.0 + rnd.uniform(-1.2, 1.2)
                if x0 + 1.2 < cx < x1 - 1.2 and y0 + 1.2 < cy < y1 - 1.2:
                    sc.circle(cx, cy, rnd.uniform(0.7, 1.3), layer=layer)
        _dots(sc, x0, y0, x1, y1, spacing=5.0, r=0.2)
    elif p == "eluvium":
        _dots(sc, x0, y0, x1, y1, spacing=3.4, r=0.22)
        _hatch(sc, x0, y0, x1, y1, angle=135, spacing=6.5)
    elif p == "weathered_fully":
        _dots(sc, x0, y0, x1, y1, spacing=1.9, r=0.22, jitter=0.35)
    elif p == "weathered_strong":
        # 照参考图：水平短横 + 点，细密（不是大交叉网格）
        _dash_rows(sc, x0, y0, x1, y1, row_gap=3.0, dash=1.8, gap=2.0)
        _dots(sc, x0, y0, x1, y1, spacing=4.2, r=0.18)
    elif p == "weathered_mid":
        # 照参考图：短横 + 点 + 零星小十字
        _dash_rows(sc, x0, y0, x1, y1, row_gap=3.4, dash=2.2, gap=2.2)
        _dots(sc, x0, y0, x1, y1, spacing=5.0, r=0.18)
        _crosses(sc, x0, y0, x1, y1, spacing=7.0, arm=0.7)
    elif p == "weathered_slight":
        _hatch(sc, x0, y0, x1, y1, angle=45, spacing=9.0)
        _hatch(sc, x0, y0, x1, y1, angle=135, spacing=9.0)
    elif p == "granite":
        _hatch(sc, x0, y0, x1, y1, angle=45, spacing=7.0)
        _hatch(sc, x0, y0, x1, y1, angle=135, spacing=7.0)
        _dots(sc, x0, y0, x1, y1, spacing=4.6, r=0.24)
    elif p == "limestone":
        _bricks(sc, x0, y0, x1, y1, row_h=4.2, brick_w=6.0)
    elif p == "sandstone":
        _dash_rows(sc, x0, y0, x1, y1, row_gap=3.0, dash=1.2, gap=1.2)
    elif p == "mudstone":
        _dash_rows(sc, x0, y0, x1, y1, row_gap=2.6, dash=3.0, gap=2.4)
    elif p == "phyllite":
        _hatch(sc, x0, y0, x1, y1, angle=60, spacing=2.4)
    elif p == "ore":
        _hatch(sc, x0, y0, x1, y1, angle=45, spacing=6.0)
        _hatch(sc, x0, y0, x1, y1, angle=135, spacing=6.0)
        rnd = _rng(x0, y0, 3)
        ny, nx = max(1, int(h / 6.0)), max(1, int(w / 6.0))
        for j in range(ny + 1):
            for i in range(nx + 1):
                cx = x0 + (i + 0.5) * 6.0 + rnd.uniform(-0.8, 0.8)
                cy = y0 + (j + 0.5) * 6.0 + rnd.uniform(-0.8, 0.8)
                if x0 + 0.8 < cx < x1 - 0.8 and y0 + 0.8 < cy < y1 - 0.8:
                    sc.circle(cx, cy, 0.45, layer=layer)
    elif p == "hatch45":
        _hatch(sc, x0, y0, x1, y1, angle=45, spacing=4.0)
    elif p == "cross":
        _hatch(sc, x0, y0, x1, y1, angle=45, spacing=6.0)
        _hatch(sc, x0, y0, x1, y1, angle=135, spacing=6.0)
    else:
        _hatch(sc, x0, y0, x1, y1, angle=45, spacing=5.0)
