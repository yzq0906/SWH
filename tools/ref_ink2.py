# -*- coding: utf-8 -*-
"""干净像素验证：排除表格竖线干扰，量 MapGIS 分数/标题的真实墨迹宽度。

验证三件事：
  ① MapGIS 把 "/A/B/" 渲染成【真分数】（分子在上 / 分母在下 + 分数线）；
  ② 分数注记的记录 x = 【分数块左端】，块宽 = max(分子宽, 分母宽)；
  ③ ASCII（数字/字母）在 MapGIS 里是【半角】＝汉字的一半。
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


def measure(x0, x1, y0, y1, label, drop_vline=True):
    """量区域墨迹包围盒；drop_vline 会剔除贯穿全高的表格竖线列。"""
    px0, px1 = int(X(x0)), int(X(x1))
    py0, py1 = int(Y(y1)), int(Y(y0))
    seg = DARK[py0:py1, px0:px1].copy()
    if drop_vline:
        # 贯穿整个区域高度的竖线（表格框线）：该列几乎全高有墨
        colfrac = seg.sum(axis=0) / max(1, seg.shape[0])
        kill = colfrac > 0.85
        seg[:, kill] = False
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
    print(f"  {label}: 墨迹 x {mm0:8.2f}~{mm1:8.2f} (宽 {mm1-mm0:6.2f})  "
          f"y {ym0:7.2f}~{ym1:7.2f} (高 {ym1-ym0:5.2f})")
    return mm0, mm1, ym0, ym1


def rows(x0, x1, y0, y1, label, gap=3):
    """列出每行墨迹（判断上下两行 = 真分数）。"""
    px0, px1 = int(X(x0)), int(X(x1))
    py0, py1 = int(Y(y1)), int(Y(y0))
    seg = DARK[py0:py1, px0:px1].copy()
    colfrac = seg.sum(axis=0) / max(1, seg.shape[0])
    seg[:, colfrac > 0.85] = False
    rr = seg.sum(axis=1)
    groups = []
    for i, v in enumerate(rr):
        if v > 0:
            if groups and i - groups[-1][-1] <= gap:
                groups[-1].append(i)
            else:
                groups.append([i])
    print(f"  {label}: {len(groups)} 行")
    for g in groups:
        ya, yb = py0 + g[0], py0 + g[-1]
        y_a = Y0_MM - (yb - Y0_PX) / K
        y_b = Y0_MM - (ya - Y0_PX) / K
        sub = seg[g[0]:g[-1] + 1]
        xs = np.where(sub.any(axis=0))[0]
        mx0 = (px0 + xs.min() - X0_PX) / K + X0_MM
        mx1 = (px0 + xs.max() - X0_PX) / K + X0_MM
        print(f"      y {y_a:7.2f}~{y_b:7.2f} (高 {y_b-y_a:5.2f})  "
              f"x {mx0:8.2f}~{mx1:8.2f} (宽 {mx1-mx0:6.2f})")


print("列边界：delev 954.17~969.17（中心 961.67）  "
      "aqg 1154.17~1184.17（中心 1169.17）")

print("\n① 第三列表头分数  .WT x=956.73 y=13.73 h3.5 w3.5 trk0 "
      "'/深 度/标 高/'")
rows(953, 970, 8, 19, "第三列表头分数")
print("② 含水层列表头分数 .WT x=1159.97 y=24.90 h3.5 w3.5 trk1 "
      "'/含水层/岩组划分/'")
rows(1153, 1196, 21, 30, "含水层列表头分数")
print("③ 含水层表体分数 .WT x=1155.52 y=-8.44 h3 w3 trk0 "
      "'/松散岩类孔隙含水层/松散软弱岩组/'")
rows(1150, 1196, -13, -4, "含水层表体分数")
print("④ 第三列表体分数 .WT x=956.19 y=-602.38 h3.5 w3.5 trk0 "
      "'/122.6/884.32/'")
rows(953, 970, -606, -600, "第三列表体分数")

print("\n⑤ 数字半角验证：第三列末层 '122.60' .WT x=954.85 y=48.80 "
      "h4.23 w4.23 trk0")
measure(950, 975, 46.5, 51, "122.60 墨迹")
print("   若全角：宽 6×4.23=25.38 → 中心 967.5（超出列右界 969.17 附近）")
print("   若半角：宽 6×2.115=12.69 → 中心 961.2 ≈ 列心 961.67 ✓")

print("\n⑥ 深度标尺数字 '10' .WT x=938.96 y=-45.89 h3 w3 trk0")
measure(932, 948, -49, -43, "10 墨迹")

print("\n⑦ 标题 .WT x=940.17 y=76.03 h12 w11 trk0 "
      "'谢汝映建筑用花岗岩矿ZK102水文地质工程地质柱状图'（21汉字+5ASCII）")
measure(925, 1240, 74.5, 89, "标题墨迹")
print("   全角：26×11=286 → 中心 1083.2")
print("   ASCII半角：21×11+5×5.5=258.5 → 中心 1069.4")
print("   图框 931.17~1217.17 中心 1074.17")

print("\n⑧ 比例尺 '比例尺1:200' .WT x=1058.37 y=66.66 h4.5 w4.5 trk3")
measure(1040, 1120, 64.5, 71.5, "比例尺墨迹")
print("   全角：8×4.5+7×3=57")
print("   ASCII半角：3×4.5+5×2.25+7×3=45.75")

print("\n⑨ '高 (米)' .WT x=955.55 y=21.30 h3.5 w3.5 trk0")
measure(953, 970, 19.5, 24, "高(米) 墨迹")

print("\n⑩ 图签单位名 '普洱东汇矿业科技开发有限公司' 16汉字 "
      ".WT x=1231.86 y=-564.05 h3.5 w3.5 trk2")
measure(1228, 1295, -568, -560, "单位名墨迹")
print("   全角：16×3.5+15×2=86")
print("   实际若 62 → 约 3.4/字")
