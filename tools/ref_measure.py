# -*- coding: utf-8 -*-
"""在参考工程 MapGIS 截图里量：表格竖线位置 + 关键文字墨迹范围。

用途：确认 MapGIS 把 "/A/B/" 渲染成【上下分数】而不是一行字符串，
      并据此反推每条注记的实际外廓宽度。
"""
from __future__ import annotations

import os

from PIL import Image
import numpy as np

Image.MAX_IMAGE_PIXELS = None

REF = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图\32.ZK102水文柱状图.JPG"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "output")


def load_gray_scale(max_w=2400):
    im = Image.open(REF).convert("L")
    w, h = im.size
    k = max_w / float(w)
    im2 = im.resize((int(w * k), int(h * k)))
    return im2, k


def main():
    im, k = load_gray_scale()
    a = np.asarray(im)
    print("缩略图尺寸", im.size, "比例 k =", k)
    H, W = a.shape
    dark = a < 128

    # 1) 找出最长的水平线（表头顶线 / 图框线）
    rowsum = dark.sum(axis=1)
    order = np.argsort(rowsum)[::-1][:14]
    print("\n最长的 14 条水平线（y 缩略图坐标 → 原图 px）:")
    for y in sorted(order):
        print(f"  y_th={y:6d} y_px={int(y/k):7d} 长度={rowsum[y]:6d}")

    # 2) 表头带内的竖线：在“标题线以下、表体以上”找
    #    先定位标题线（最上面那条长横线）
    top_rows = [y for y in order if rowsum[y] > W * 0.5]
    top_line = min(top_rows) if top_rows else 0
    print("\n顶部横线缩略图 y =", top_line)
    band = dark[top_line + 8: top_line + 60]
    colsum = band.sum(axis=0)
    print("\n表头带内竖线（x 缩略图 → 原图 px）:")
    for x in range(W):
        if colsum[x] > band.shape[0] * 0.7:
            print(f"  x_th={x:6d} x_px={int(x/k):7d} 计数={colsum[x]}")

    os.makedirs(OUT, exist_ok=True)
    im.crop((0, max(0, top_line - 30), im.size[0],
             min(im.size[1], top_line + 70))).save(
        os.path.join(OUT, "_ref_headband.png"))
    print("\n已裁剪表头带 -> output/_ref_headband.png")


if __name__ == "__main__":
    main()
