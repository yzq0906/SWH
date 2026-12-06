# -*- coding: utf-8 -*-
"""在参考工程 MapGIS 截图里量「分数注记」的墨迹位置，反推 MapGIS 的排版规则。

要点：
  * 建立 mm ↔ 原图像素 的映射（用图框顶线 + 表格顶线两个已知横线）；
  * 在第三列（地层深度及标高）、含水层列的表头带内，找每一行墨迹的 y 范围；
  * 与 .WT 里注记记录的 y（字底边）对上，推出 MapGIS 分数的锚点语义。
"""
from __future__ import annotations

import os

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

REF = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图\32.ZK102水文柱状图.JPG"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "output")

# 已知（MapGIS mm）→ 用于标定
FRAME_TOP_MM = 4.5        # 图框上边线
TABLE_TOP_MM = 51.5       # 表格顶线（= 4.5 + 20 + 27）
BAND_BOT_MM = 5.6         # 表头带下沿（MapGIS 坐标，y 向上）
BAND_TOP_MM = 45.6        # 表头带上沿

COLS = {
    "depth":  (934.17, 944.17),
    "code":   (944.17, 954.17),
    "delev":  (954.17, 969.17),
    "struct": (969.17, 989.17),
    "lith":   (989.17, 1008.55),
    "desc":   (1008.55, 1109.17),
    "rqd":    (1109.17, 1129.17),
    "rqdavg": (1129.17, 1139.17),
    "aq":     (1139.17, 1154.17),
    "aqg":    (1154.17, 1184.17),
    "smp":    (1184.17, 1194.17),
    "rmk":    (1194.17, 1214.17),
}


def main():
    im = Image.open(REF).convert("L")
    W, H = im.size
    a = np.asarray(im)
    dark = a < 140

    # --- 标定 y：找两条长横线
    rowsum = dark.sum(axis=1)
    long_rows = [y for y in range(H) if rowsum[y] > W * 0.5]
    # 归并成组
    groups = []
    for y in long_rows:
        if groups and y - groups[-1][-1] <= 2:
            groups[-1].append(y)
        else:
            groups.append([y])
    centers = [sum(g) / len(g) for g in groups]
    print("长横线（原图 px）:", " ".join(f"{c:.0f}" for c in centers[:10]))

    # 已知：图框顶 = 4.5mm，表格顶 = 51.5mm。取前两条
    y_px_frame, y_px_table = centers[0], centers[1]
    k = (y_px_table - y_px_frame) / (TABLE_TOP_MM - FRAME_TOP_MM)
    print(f"\n标定：px/mm = {k:.4f}   (图框顶 y_px={y_px_frame:.0f}, "
          f"表格顶 y_px={y_px_table:.0f})")

    def mm_to_px_x(x_mm):
        # x：表格左沿 = 934.17mm（深度标尺列左线），需要 x 原点。
        # 先用竖线找表格左沿 px
        return None

    # --- 标定 x：找表格左沿（934.17mm）对应 px
    # 在表头带内统计竖线
    band = dark[int(y_px_table) - 30:int(y_px_table) + 30]
    colsum = band.sum(axis=0)
    cand = [x for x in range(W) if colsum[x] > band.shape[0] * 0.6]
    cg = []
    for x in cand:
        if cg and x - cg[-1][-1] <= 3:
            cg[-1].append(x)
        else:
            cg.append([x])
    vpx = [sum(g) / len(g) for g in cg]
    print("表头带竖线 px:", " ".join(f"{v:.0f}" for v in vpx[:20]))
    x0_mm, x0_px = COLS["depth"][0], vpx[0]
    kx = (vpx[1] - vpx[0]) / (COLS["code"][0] - COLS["depth"][0])
    print(f"标定：px/mm(x) = {kx:.4f}  (表左沿 {x0_mm}mm ↔ px {x0_px:.0f})")

    def X(mm):
        return x0_px + (mm - x0_mm) * kx

    def Y_top(mm_from_top):
        """纸面自上而下的 mm → px"""
        return y_px_frame + (mm_from_top - FRAME_TOP_MM) * k

    # 表头带在 MapGIS 坐标 y=5.6~45.6 → 纸面自上而下 = H_mm - y
    # 纸面总高未知，用表格顶线=51.5mm 作参考：MapGIS y = 51.5 - 纸面y
    band_top_paper = TABLE_TOP_MM - BAND_TOP_MM      # 5.9
    band_bot_paper = TABLE_TOP_MM - BAND_BOT_MM      # 45.9
    y_top_px = Y_top(band_top_paper)
    y_bot_px = Y_top(band_bot_paper)
    print(f"\n表头带：纸面 {band_top_paper:.1f}~{band_bot_paper:.1f}mm "
          f"→ px {y_top_px:.0f}~{y_bot_px:.0f}")

    for name in ("delev", "aqg"):
        a0, a1 = COLS[name]
        px0, px1 = int(X(a0)), int(X(a1))
        seg = dark[int(y_top_px):int(y_bot_px), px0:px1]
        rows = seg.sum(axis=1)
        print(f"\n--- 列 {name}（{a0}~{a1}mm，px {px0}~{px1}）墨迹行 ---")
        groups = []
        for i, v in enumerate(rows):
            if v > 0:
                if groups and i - groups[-1][-1] <= 2:
                    groups[-1].append(i)
                else:
                    groups.append([i])
        for g in groups:
            y0 = int(y_top_px) + g[0]
            y1 = int(y_top_px) + g[-1]
            paper = FRAME_TOP_MM + (y0 - y_px_frame) / k
            mg = TABLE_TOP_MM - paper
            print(f"  墨迹 px {y0:6d}~{y1:6d}  纸面 {paper:6.2f}~"
                  f"{paper + (y1 - y0) / k:6.2f}mm  MapGIS y {mg:7.2f}"
                  f"~{mg - (y1 - y0) / k:7.2f}")

        crop = im.crop((px0 - 8, int(y_top_px) - 8, px1 + 8, int(y_bot_px) + 8))
        crop = crop.resize((crop.width * 3, crop.height * 3), Image.LANCZOS)
        crop.save(os.path.join(OUT, f"_ref_col_{name}.png"))
        print(f"  已裁剪 -> output/_ref_col_{name}.png")


if __name__ == "__main__":
    main()
