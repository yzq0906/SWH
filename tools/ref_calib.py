# -*- coding: utf-8 -*-
"""校准 MapGIS 里 ASCII（半角）字符的宽度基准：字高/2 还是 字宽/2？

唯一 h≠w 的纯 ASCII 样本（参考工程 ZK102.WT 图签内）：
    '1:200'  h=3.2 w=3.0 track=0.3   x=1295.76
    全角模型     5×3.0 + 4×0.3 = 16.2
    ASCII=字高/2 5×1.6 + 4×0.3 =  9.2
    ASCII=字宽/2 5×1.5 + 4×0.3 =  8.7

另外复核 '比例尺1:200'（h=4.5 w=4.5 track=3）实测 45.42
    全角 8×4.5+7×3 = 57 ；半角 3×4.5+5×2.25+7×3 = 45.75 ✓
"""
from __future__ import annotations

import os

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

REF = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图\32.ZK102水文柱状图.JPG"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

K = 23.625
X0_PX, X0_MM = 118.0, 931.17
Y0_PX, Y0_MM = 2172.0, 5.6

im = Image.open(REF).convert("L")
A = np.asarray(im)
DARK = A < 150


def X(mm):
    return X0_PX + (mm - X0_MM) * K


def Y(y):
    return Y0_PX - (y - Y0_MM) * K


def bbox(x0, x1, y0, y1):
    px0, px1 = int(X(x0)), int(X(x1))
    py0, py1 = int(Y(y1)), int(Y(y0))
    seg = DARK[py0:py1, px0:px1].copy()
    cf = seg.sum(axis=0) / max(1, seg.shape[0])
    seg[:, cf > 0.85] = False
    ys, xs = np.where(seg)
    if len(xs) == 0:
        return None
    a = (px0 + xs.min() - X0_PX) / K + X0_MM
    b = (px0 + xs.max() - X0_PX) / K + X0_MM
    c = Y0_MM - (py0 + ys.max() - Y0_PX) / K
    d = Y0_MM - (py0 + ys.min() - Y0_PX) / K
    return a, b, c, d


print("=== 图签 '1:200'（h=3.2 w=3.0 trk=0.3 x=1295.76）===")
r = bbox(1293, 1305, -595, -589)
if r:
    print(f"  墨迹 x {r[0]:.2f}~{r[1]:.2f} 宽 {r[1]-r[0]:.2f}  "
          f"y {r[2]:.2f}~{r[3]:.2f}")
    print("  模型：全角 16.20 / ASCII=字高/2 9.20 / ASCII=字宽/2 8.70")

print("\n=== 图签 '32'（h=3.2 w=3.0 trk=0.3 x=1298.30）===")
r = bbox(1295, 1303, -588, -583)
if r:
    print(f"  墨迹 x {r[0]:.2f}~{r[1]:.2f} 宽 {r[1]-r[0]:.2f}")
    print("  模型：全角 6.30 / ASCII=字高/2 3.50 / ASCII=字宽/2 3.30")

print("\n=== 比例尺 '比例尺1:200'（h=4.5 w=4.5 trk=3 x=1058.37）===")
r = bbox(1045, 1115, 64.5, 71.5)
if r:
    print(f"  墨迹 x {r[0]:.2f}~{r[1]:.2f} 宽 {r[1]-r[0]:.2f}")
    print("  模型：全角 57.00 / ASCII=字高/2 45.75 / ASCII=字宽/2 45.75")

print("\n=== 第三列栏名 '地层深'（h=3.5 w=3.5 trk=1 x=955.19）===")
r = bbox(953, 970, 34, 38.5)
if r:
    print(f"  墨迹 x {r[0]:.2f}~{r[1]:.2f} 宽 {r[1]-r[0]:.2f}")
    print("  模型：3×3.5+2×1 = 12.50")

print("\n=== '高 (米)'（h=3.5 w=3.5 trk=0 x=955.55）===")
r = bbox(953, 970, 19.5, 24)
if r:
    print(f"  墨迹 x {r[0]:.2f}~{r[1]:.2f} 宽 {r[1]-r[0]:.2f}")
    print("  模型：全角 17.50 / ASCII=1.75 → 2×3.5+3×1.75 = 12.25")
