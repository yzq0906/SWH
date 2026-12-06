# -*- coding: utf-8 -*-
"""像素级反推 MapGIS 注记的实际渲染规则（参考工程 ZK102.JPG ↔ ZK102.WT）。

标定：
  x：px = 118 + (mm - 931.17) * 23.625      （931.17 = 图框左边线）
  y：py = 2172 - (y_mapgis - 5.6) * 23.625   （表头带下沿 y=5.6 ↔ py 2172）

量出若干注记的**墨迹包围盒**，与 .WT 记录（x=左端, y=字底边, w=字宽,
track=字间距）对照，反推：
  ① ASCII（数字/字母/空格）在 MapGIS 里是半角还是全角；
  ② "/A/B/" 是否被渲染成上下真分数（墨迹两行）而不是一行字符串。
"""
from __future__ import annotations

import os

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

REF = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图\32.ZK102水文柱状图.JPG"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "output")

K = 23.625            # px/mm
X0_PX, X0_MM = 118.0, 931.17
Y0_PX, Y0_MM = 2172.0, 5.6     # py = Y0_PX - (y - Y0_MM)*K


def X(mm):
    return X0_PX + (mm - X0_MM) * K


def Y(y):
    return Y0_PX - (y - Y0_MM) * K


im = Image.open(REF).convert("L")
A = np.asarray(im)
DARK = A < 150
print("图像", im.size)


def ink_bbox(x0, x1, y0, y1, label):
    """在 MapGIS 坐标矩形 (x0..x1, y0..y1) 内量墨迹包围盒。"""
    px0, px1 = int(X(x0)), int(X(x1))
    py0, py1 = int(Y(y1)), int(Y(y0))       # y 向上 → py 反向
    seg = DARK[py0:py1, px0:px1]
    ys, xs = np.where(seg)
    if len(xs) == 0:
        print(f"  {label}: 无墨迹")
        return None
    bx0, bx1 = px0 + xs.min(), px0 + xs.max()
    by0, by1 = py0 + ys.min(), py0 + ys.max()
    mm0 = (bx0 - X0_PX) / K + X0_MM
    mm1 = (bx1 - X0_PX) / K + X0_MM
    ym0 = Y0_MM - (by1 - Y0_PX) / K
    ym1 = Y0_MM - (by0 - Y0_PX) / K
    print(f"  {label}: x {mm0:8.2f}~{mm1:8.2f} (宽 {mm1-mm0:6.2f})  "
          f"y {ym0:7.2f}~{ym1:7.2f} (高 {ym1-ym0:5.2f})  "
          f"px x {bx0}~{bx1} y {by0}~{by1}")
    return mm0, mm1, ym0, ym1


def ink_rows(x0, x1, y0, y1, label, gap=2):
    """列出区域内每一行墨迹的 y 范围（判断是否上下两行 = 真分数）。"""
    px0, px1 = int(X(x0)), int(X(x1))
    py0, py1 = int(Y(y1)), int(Y(y0))
    seg = DARK[py0:py1, px0:px1]
    rows = seg.sum(axis=1)
    groups = []
    for i, v in enumerate(rows):
        if v > 0:
            if groups and i - groups[-1][-1] <= gap:
                groups[-1].append(i)
            else:
                groups.append([i])
    print(f"  {label}: 墨迹行组 {len(groups)}")
    for g in groups:
        ya, yb = py0 + g[0], py0 + g[-1]
        y_a = Y0_MM - (yb - Y0_PX) / K
        y_b = Y0_MM - (ya - Y0_PX) / K
        xs = np.where(seg[g[0]:g[-1] + 1].any(axis=0))[0]
        mx0 = (px0 + xs.min() - X0_PX) / K + X0_MM
        mx1 = (px0 + xs.max() - X0_PX) / K + X0_MM
        print(f"      y {y_a:7.2f}~{y_b:7.2f} (高 {y_b-y_a:5.2f})  "
              f"x {mx0:8.2f}~{mx1:8.2f} (宽 {mx1-mx0:6.2f})")


print("\n=== 标题（.WT: x=940.17 y=76.03 h=12 w=11 trk=0, 26字）===")
ink_bbox(925, 1245, 74, 90, "标题墨迹")
ink_rows(925, 1245, 74, 90, "标题")

print("\n=== 第三列表头分数（.WT: x=956.73 y=13.73 h=3.5 w=3.5 trk=0, "
      "'/深 度/标 高/'）===")
ink_bbox(952, 972, 10, 18, "分数墨迹")
ink_rows(952, 972, 10, 18, "分数")

print("\n=== 第三列栏名三行（.WT: 地层深 x=955.19 y=35.50 / 度及标 954.94 y=28.40 "
      "/ 高 (米) 955.55 y=21.30）===")
for lbl, ya, yb in (("地层深", 34, 38), ("度及标", 27, 31), ("高(米)", 20, 24)):
    ink_bbox(952, 972, ya, yb, lbl)

print("\n=== 含水层列表头分数（.WT: x=1159.97 y=24.90 h=3.5 w=3.5 trk=1.0, "
      "'/含水层/岩组划分/'）===")
ink_bbox(1152, 1200, 22, 29, "分数墨迹")
ink_rows(1152, 1200, 22, 29, "分数")

print("\n=== 含水层列表体（.WT: x=1155.52 y=-8.44 h=3 w=3 trk=0, "
      "'/松散岩类孔隙含水层/松散软弱岩组/'）===")
ink_bbox(1150, 1210, -12, -5, "表体分数墨迹")
ink_rows(1150, 1210, -12, -5, "表体分数")

print("\n=== 比例尺（.WT: x=1058.37 y=66.66 h=4.5 w=4.5 trk=3.0, "
      "'比例尺1:200'）===")
ink_bbox(1020, 1110, 64, 72, "比例尺墨迹")

print("\n=== 深度标尺数字 10（.WT: x=938.96 y=-45.89 h=3 w=3）===")
ink_bbox(934, 946, -48, -44, "数字10")

print("\n=== 孔口坐标 X 值 2422833.40（.WT: x=1180.22 y=59.03 h=4.23 w=4.23 "
      "trk=0）===")
ink_bbox(1176, 1212, 57, 61, "X值墨迹")

print("\n=== RQD 刻度 25（.WT: x=1112.37 y=7.52 h=3.5 w=3.5）===")
ink_bbox(1108, 1120, 5, 9, "25墨迹")

print("\n=== 图签单位名（.WT: x=1231.86 y=-564.05 h=3.5 w=3.5 trk=2.0, "
      "'普洱东汇矿业科技开发有限公司' 16字）===")
ink_bbox(1228, 1290, -568, -561, "单位名墨迹")
