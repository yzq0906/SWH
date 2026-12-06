# -*- coding: utf-8 -*-
"""对比参考工程与本软件输出：表头竖线（列边界）与关键注记的相对位置。

用法：python tools/cmp_cols.py
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from hydrocol import render_mapgis  # noqa: E402

REF_DIR = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图"
REF_WT = os.path.join(REF_DIR, "ZK102.WT")
REF_WL = os.path.join(REF_DIR, "ZK102.WL")
OUR = os.path.join(BASE, "output", "ZK102_MapGIS", "ZK102.wt")
OUR_WL = os.path.join(BASE, "output", "ZK102_MapGIS", "ZK102.wl")

HEAD_Y_MAX = 70.0     # 表头带以上（MapGIS 坐标）


def vlines(path, ymin=None, ymax=1e9):
    """返回竖线 x 列表（按 x 聚类）。允许多点折线。"""
    lines, _ext = render_mapgis.read_back("wl", path)
    xs = []
    for (m, _t) in lines:
        pts = m.pts
        if len(pts) < 2:
            continue
        for i in range(len(pts) - 1):
            (x1, y1), (x2, y2) = pts[i], pts[i + 1]
            if abs(x1 - x2) > 0.01:
                continue                      # 非竖线
            if max(y1, y2) > ymax or min(y1, y2) < (ymin if ymin is not None else -1e9):
                continue
            xs.append(round((x1 + x2) / 2.0, 2))
    xs.sort()
    out = []
    for x in xs:
        if out and abs(x - out[-1]) < 0.8:
            continue
        out.append(x)
    return out


def hlines(path, xmin=None, xmax=1e9):
    lines, _ext = render_mapgis.read_back("wl", path)
    ys = []
    for (m, _t) in lines:
        pts = m.pts
        if len(pts) < 2:
            continue
        for i in range(len(pts) - 1):
            (x1, y1), (x2, y2) = pts[i], pts[i + 1]
            if abs(y1 - y2) > 0.01:
                continue
            if max(x1, x2) > xmax or min(x1, x2) < (xmin if xmin is not None else -1e9):
                continue
            ys.append(round((y1 + y2) / 2.0, 2))
    ys.sort()
    out = []
    for y in ys:
        if out and abs(y - out[-1]) < 0.8:
            continue
        out.append(y)
    return out


def notes(path):
    ns, _e = render_mapgis.read_back("wt", path)
    return [(m, m.text.replace("\n", "/")) for (m, _t) in ns]


def width(m):
    n = len(m.text.replace("\n", ""))
    return m.w * n + m.track * max(0, n - 1)


def report(tag, wt, wl, ymax=70.0):
    vs = vlines(wl, ymin=-1e9, ymax=ymax)
    ys = hlines(wl, xmin=-1e9, xmax=1e9)
    print(f"\n===== {tag} =====")
    print("竖线 x（该高度带内）：", " ".join(f"{v:.2f}" for v in vs))
    print("横线 y（全图，唯一）：", " ".join(f"{v:.2f}" for v in ys[:14]), "...")
    cols = [(vs[i], vs[i + 1]) for i in range(len(vs) - 1)]
    ns = notes(wt)
    keys = ("柱状图", "深度", "标高", "含水层", "岩组", "含隔水层", "地层柱状")
    for (m, t) in ns:
        if not any(k in t for k in keys):
            continue
        if m.y < -100:
            continue
        w = width(m)
        c = m.x + w / 2.0
        hit = ""
        for i, (a, b) in enumerate(cols):
            if a - 0.5 <= c <= b + 0.5:
                hit = f"列{i+1}[{a:.1f},{b:.1f}] 中心{(a+b)/2:.2f} 偏差{c-(a+b)/2:+.2f}"
                break
        else:
            hit = "（不在任何列内）"
        print(f"  x={m.x:9.2f} y={m.y:8.2f} w={w:7.2f} 中心={c:9.2f} "
              f"| {t[:34]:<34} {hit}")


if __name__ == "__main__":
    report("参考工程 ZK102", REF_WT, REF_WL)
    report("本软件输出", OUR, OUR_WL)
