# -*- coding: utf-8 -*-
"""精确定位参考图里的标题墨迹，区分 ASCII 半角基准（字宽/2 还是 字高/2）。

标题 .WT：x=940.17 y=76.03 h=12 w=11 trk=0
文字：谢汝映建筑用花岗岩矿ZK102水文地质工程地质柱状图
     = 21 汉字 + 5 ASCII(ZK102)
模型 A（ASCII=字宽/2=5.5）：宽 21×11 + 5×5.5 = 258.5 → 右端 1198.7
模型 B（ASCII=字高/2=6.0）  ：宽 21×11 + 5×6.0 = 261.0 → 右端 1201.2
模型 C（ASCII=字宽 11 全角） ：宽 26×11 = 286 → 右端 1226.2
图框 931.17~1217.17，中心 1074.17
"""
from __future__ import annotations

import os

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

REF = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图\32.ZK102水文柱状图.JPG"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "output")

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


# 标题区：x 930~1230mm，y 74~90mm
px0, px1 = int(X(930)), int(X(1230))
py0, py1 = int(Y(90)), int(Y(74))
print("标题区 px x", px0, px1, " y", py0, py1)
seg = DARK[py0:py1, px0:px1]
rowsum = seg.sum(axis=1)
groups = []
for i, v in enumerate(rowsum):
    if v > 0:
        if groups and i - groups[-1][-1] <= 3:
            groups[-1].append(i)
        else:
            groups.append([i])
print("墨迹行组:", len(groups))
for g in groups:
    ya, yb = py0 + g[0], py0 + g[-1]
    sub = seg[g[0]:g[-1] + 1]
    xs = np.where(sub.any(axis=0))[0]
    if len(xs) == 0:
        continue
    mx0 = (px0 + xs.min() - X0_PX) / K + X0_MM
    mx1 = (px0 + xs.max() - X0_PX) / K + X0_MM
    y_a = Y0_MM - (yb - Y0_PX) / K
    y_b = Y0_MM - (ya - Y0_PX) / K
    print(f"  y {y_a:7.2f}~{y_b:7.2f} (高 {y_b-y_a:5.2f})  "
          f"x {mx0:8.2f}~{mx1:8.2f} (宽 {mx1-mx0:7.2f})")

im.crop((px0, py0, px1, py1)).save(os.path.join(OUT, "_ref_title.png"))
print("已裁剪 -> output/_ref_title.png")

print("\n模型对照（起点 940.17）：")
for name, wdt in (("A 字宽/2", 21 * 11 + 5 * 5.5),
                  ("B 字高/2", 21 * 11 + 5 * 6.0),
                  ("C 全角", 26 * 11.0)):
    print(f"  {name}: 宽 {wdt:7.2f} → 右端 {940.17 + wdt:8.2f}  "
          f"中心 {940.17 + wdt / 2:8.2f}")
print("  图框中心 1074.17")
