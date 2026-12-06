# -*- coding: utf-8 -*-
"""测定 MapGIS 里 "/A/B/" 分数的【纵向锚点语义】（标定块上下沿相对注记 y 的偏移）。

数据源：参考工程 ZK102.WT（注记参数）+ 同工程 JPG（MapGIS 实际渲染像素）。
标定公式：X(mm) = 931.17 + (px - 118) / 23.625
          Y(mm) =   5.6 - (py - 2172) / 23.625
输出：每条分数注记的「块上沿 - 注记y」「块下沿 - 注记y」「块高」，
      据此拟合 drop(h)，供 layout 反算分数块位置。

用法：python tools/ref_frac_v.py
"""
from __future__ import annotations

import os
import sys

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from hydrocol import render_mapgis  # noqa: E402

REF_DIR = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图"
REF_JPG = os.path.join(REF_DIR, "32.ZK102水文柱状图.JPG")
REF_WT = os.path.join(REF_DIR, "ZK102.WT")

K = 23.625
X0_PX, X0_MM = 118.0, 931.17
Y0_PX, Y0_MM = 2172.0, 5.6

im = Image.open(REF_JPG).convert("L")
A = np.asarray(im)
DARK = A < 150
IMG_H, IMG_W = A.shape


def X(mm):
    return X0_PX + (mm - X0_MM) * K


def Y(y):
    return Y0_PX - (y - Y0_MM) * K


def ink_box(x0, x1, y0, y1):
    """区域墨迹包围盒（mm）。自动裁到图像内，剔除贯穿全高的表格竖线。"""
    px0, px1 = int(X(x0)), int(X(x1))
    py0, py1 = int(Y(y1)), int(Y(y0))
    px0 = max(0, px0)
    py0 = max(0, py0)
    px1 = min(IMG_W, px1)
    py1 = min(IMG_H, py1)
    if px1 <= px0 or py1 <= py0:
        return None
    seg = DARK[py0:py1, px0:px1].copy()
    colfrac = seg.sum(axis=0) / max(1, seg.shape[0])
    seg[:, colfrac > 0.80] = False
    ys, xs = np.where(seg)
    if len(xs) == 0:
        return None
    return (X0_MM + (px0 + xs.min() - X0_PX) / K,
            X0_MM + (px0 + xs.max() - X0_PX) / K,
            Y0_MM - (py0 + ys.max() - Y0_PX) / K,
            Y0_MM - (py0 + ys.min() - Y0_PX) / K)


def main():
    notes, _ = render_mapgis.read_back("wt", REF_WT)
    fracs = []
    for m, _ in notes:
        s = str(m.text).strip()
        if s.startswith("/") and s.endswith("/") and s.count("/") == 3:
            fracs.append(m)
    print("参考工程分数注记 %d 条\n" % len(fracs))
    print("%-30s %7s %6s %8s %8s %8s"
          % ("文本", "记录y", "字高", "上沿Δ", "下沿Δ", "块高"))
    rows = []
    for m in fracs:
        s = str(m.text).strip()
        blk = 26.0                       # 横向搜索窗口放宽
        win = max(9.0, m.h * 3.2)        # 纵向搜索窗口
        box = ink_box(m.x - 1.0, m.x + blk, m.y - win, m.y + win)
        if not box:
            print("%-30s %7.2f %6.2f   (无墨迹)" % (s[:30], m.y, m.h))
            continue
        _bx0, _bx1, by0, by1 = box
        hgt = by1 - by0
        flag = "" if hgt < 12.0 else "  <== 异常(混入表格线)"
        print("%-30s %7.2f %6.2f %+8.2f %+8.2f %8.2f%s"
              % (s[:30], m.y, m.h, by1 - m.y, by0 - m.y, hgt, flag))
        if hgt < 12.0:
            rows.append((m.h, by1 - m.y, by0 - m.y, hgt))

    print("\n--- 按字高归组 ---")
    byh = {}
    for h, top, bot, hgt in rows:
        byh.setdefault(h, []).append((top, bot, hgt))
    for h in sorted(byh):
        v = byh[h]
        print("字高 %.2f : n=%d  上沿Δ 均 %.2f  下沿Δ 均 %.2f  块高 均 %.2f"
              % (h, len(v), np.mean([a for a, _, _ in v]),
                 np.mean([b for _, b, _ in v]),
                 np.mean([c for _, _, c in v])))


if __name__ == "__main__":
    main()
