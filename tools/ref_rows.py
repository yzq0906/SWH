# -*- coding: utf-8 -*-
"""逐行分析参考工程第三列首层分数区：每行墨迹覆盖比例 + 横向范围。"""
from __future__ import annotations
import numpy as np
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
im = Image.open(r"C:/Users/82235/OneDrive/Desktop/32.ZK102水文柱状图/32.ZK102水文柱状图.JPG").convert("L")
A=np.asarray(im); DARK=A<150
K=23.625; X0P,X0M=118.0,931.17; Y0P,Y0M=2172.0,5.6
def X(mm): return X0P+(mm-X0M)*K
def Y(y): return Y0P-(y-Y0M)*K
px0,px1=int(X(955)),int(X(968.6))
py0,py1=int(Y(2)),int(Y(-22))
seg=DARK[py0:py1,px0:px1]
print("列像素宽", seg.shape[1], " 行范围 py", py0, py1)
for r in range(seg.shape[0]):
    row=seg[r]; cov=row.sum()/row.shape[0]
    if cov<=0: continue
    xs=np.where(row)[0]
    y_mm=Y0M-(py0+r-Y0P)/K
    print("y=%+8.2f  覆盖 %5.1f%%  x %.2f~%.2f mm"%(
        y_mm, cov*100, X0M+(px0+xs.min()-X0P)/K, X0M+(px0+xs.max()-X0P)/K))
