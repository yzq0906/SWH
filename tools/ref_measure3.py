# -*- coding: utf-8 -*-
"""像素级标定参考工程 MapGIS 截图，确认 "/A/B/" 的渲染方式（分数？一行？）。

标定：
  y 方向 —— 表头带上下沿两条长横线之间 = 40mm（参考工程 HEAD_H）；
  x 方向 —— 表头带内的竖线序列与已知列宽匹配（10/10/15/20/20/100/.../20）。
输出：各列裁剪图 + 分数墨迹的行/列范围。
"""
from __future__ import annotations

import os

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

REF = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图\32.ZK102水文柱状图.JPG"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "output")

# 参考工程列边界（MapGIS x，来自 ZK102.WL 实测）
COL_LEFTS = [934.17, 944.17, 954.17, 969.17, 989.17, 1009.17,
             1109.17, 1129.17, 1139.17, 1154.17, 1184.17, 1194.17, 1214.17]
COL_NAMES = ["depth", "code", "delev", "struct", "lith", "desc",
             "rqd", "rqdavg", "aq", "aqg", "smp", "rmk"]
BAND_H = 40.0          # 表头带高 mm


def groups_of(idx, gap=3):
    out = []
    for i in idx:
        if out and i - out[-1][-1] <= gap:
            out[-1].append(i)
        else:
            out.append([i])
    return out


def main():
    im = Image.open(REF).convert("L")
    W, H = im.size
    a = np.asarray(im)
    dark = a < 140

    rowsum = dark.sum(axis=1)
    hr = [y for y in range(H) if rowsum[y] > W * 0.5]
    hg = groups_of(hr, 3)
    hc = [sum(g) / len(g) for g in hg]
    print("长横线 px:", " ".join(f"{c:.0f}" for c in hc[:10]))

    # 找表头带：两条相邻长横线间高约 40mm
    best = None
    for i in range(len(hc) - 1):
        d = hc[i + 1] - hc[i]
        if best is None or abs(d - 940) < abs(best[1] - 940):
            best = (i, d)
    i, d = best
    k = d / BAND_H
    y_top, y_bot = hc[i], hc[i + 1]
    print(f"\n表头带：px {y_top:.0f}~{y_bot:.0f}（高 {d:.0f}px）→ {k:.3f} px/mm")

    # x：表头带内的竖线
    band = dark[int(y_top) + 6:int(y_bot) - 6]
    colsum = band.sum(axis=0)
    thr = band.shape[0] * 0.55
    vidx = [x for x in range(W) if colsum[x] > thr]
    vg = groups_of(vidx, 3)
    vc = [sum(g) / len(g) for g in vg]
    print("表头带竖线 px:", " ".join(f"{v:.0f}" for v in vc))

    # 与已知列边界匹配：列宽序列 10,10,15,20,20,100,20,10,15,30,10,20
    widths = np.diff(COL_LEFTS)
    print("\n已知列宽 mm:", " ".join(f"{w:g}" for w in widths))
    n = len(widths)
    bestfit = None
    for s in range(len(vc) - n):
        seg = np.array(vc[s:s + n + 1])
        fit = np.abs(np.diff(seg) / k - widths).sum()
        if bestfit is None or fit < bestfit[0]:
            bestfit = (fit, s)
    fit, s = bestfit
    xs = np.array(vc[s:s + n + 1])
    kx = float(np.sum((xs - xs[0]) * (np.array(COL_LEFTS) - COL_LEFTS[0]))
              / np.sum((xs - xs[0]) ** 2))
    x0_px = float(xs[0] - (COL_LEFTS[0] - COL_LEFTS[0]) * kx)
    print(f"\n最佳匹配起点 idx={s} 残差={fit:.2f}mm  kx={kx:.4f} px/mm")

    def X(mm):
        return x0_px + (mm - COL_LEFTS[0]) * kx

    def Y(mm_y_mapgis):
        """MapGIS y（向上）→ px"""
        return y_bot - (mm_y_mapgis - 5.6) * k

    for name, c0, c1 in zip(COL_NAMES,
                             COL_LEFTS[:-1], COL_LEFTS[1:]):
        if name not in ("delev", "aqg", "lith", "aq"):
            continue
        px0, px1 = int(X(c0)), int(X(c1))
        py0, py1 = int(Y(45.6)), int(Y(5.6))
        crop = im.crop((px0, py0, px1, py1)).resize(
            ((px1 - px0) * 3, (py1 - py0) * 3), Image.LANCZOS)
        crop.save(os.path.join(OUT, f"_ref_col_{name}.png"))
        print(f"\n列 {name}: x {c0}~{c1}mm → px {px0}~{px1}, "
              f"表头带 py {py0}~{py1}  → output/_ref_col_{name}.png")
        seg = dark[py0:py1, px0:px1]
        rr = seg.sum(axis=1)
        print("  墨迹行组:")
        for g in groups_of([i for i, v in enumerate(rr) if v > 0], 2):
            ya, yb = py0 + g[0], py0 + g[-1]
            print(f"    py {ya:5d}~{yb:5d}  "
                  f"MapGIS y {Y(yb):7.2f}~{Y(ya):7.2f}  "
                  f"中心 {Y((ya + yb) / 2):7.2f}")


if __name__ == "__main__":
    main()
