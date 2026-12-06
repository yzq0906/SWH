# -*- coding: utf-8 -*-
"""参考工程第三列：层界横线位置 vs 分数墨迹上下沿，看参考图本身留了多大余量。"""
from __future__ import annotations
import os, sys
import numpy as np
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from hydrocol import render_mapgis

REF_DIR = r"C:/Users/82235/OneDrive/Desktop/32.ZK102水文柱状图"
im = Image.open(os.path.join(REF_DIR, "32.ZK102水文柱状图.JPG")).convert("L")
A = np.asarray(im); DARK = A < 150
K = 23.625; X0_PX, X0_MM = 118.0, 931.17; Y0_PX, Y0_MM = 2172.0, 5.6
IMG_H, IMG_W = A.shape
def X(mm): return X0_PX + (mm - X0_MM) * K
def Y(y): return Y0_PX - (y - Y0_MM) * K

def vlines(x0, x1, y0, y1):
    px0, px1 = int(X(x0)), int(X(x1)); py0, py1 = int(Y(y1)), int(Y(y0))
    seg = DARK[max(0,py0):min(IMG_H,py1), max(0,px0):min(IMG_W,px1)]
    out = []
    for c in range(seg.shape[1]):
        if seg[:, c].sum() > 0.7 * seg.shape[0]:
            out.append(X0_MM + (px0 + c - X0_PX) / K)
    return out

def hlines(x0, x1, y0, y1, thr=0.45):
    px0, px1 = int(X(x0)), int(X(x1)); py0, py1 = int(Y(y1)), int(Y(y0))
    seg = DARK[max(0,py0):min(IMG_H,py1), max(0,px0):min(IMG_W,px1)]
    out = []
    for r in range(seg.shape[0]):
        if seg[r].sum() > thr * seg.shape[1]:
            out.append(Y0_MM - (py0 + r - Y0_PX) / K)
    # 归并相近
    res = []
    for v in out:
        if res and abs(v - res[-1]) < 0.35: continue
        res.append(v)
    return res

notes, _ = render_mapgis.read_back("wt", os.path.join(REF_DIR, "ZK102.WT"))
fracs = [m for m, _ in notes if str(m.text).strip().startswith("/")
         and str(m.text).strip().endswith("/") and str(m.text).strip().count("/") == 3]
dele = [m for m in fracs if 950 < m.x < 975 and m.y < 0]
print("第三列表体分数：")
for m in dele:
    print("  %-18s y=%.2f h=%.2f" % (str(m.text).strip('/'), m.y, m.h))
    ls = hlines(950.0, 972.0, m.y - 22.0, m.y + 22.0)
    print("      附近横线:", ", ".join("%.2f" % v for v in sorted(ls)))
print("\n第三列竖线:", ", ".join("%.2f" % v for v in vlines(940, 980, -700, 30)))
