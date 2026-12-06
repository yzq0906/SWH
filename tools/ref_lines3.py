# -*- coding: utf-8 -*-
"""参考工程第三列（x 954~969）内的横线位置（细线：覆盖列宽 60% 以上的行）。"""
from __future__ import annotations
import os
import numpy as np
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
im = Image.open(r"C:/Users/82235/OneDrive/Desktop/32.ZK102水文柱状图/32.ZK102水文柱状图.JPG").convert("L")
A = np.asarray(im); DARK = A < 150
K=23.625; X0P,X0M=118.0,931.17; Y0P,Y0M=2172.0,5.6
IMG_H,IMG_W=A.shape
def X(mm): return X0P+(mm-X0M)*K
def Y(y): return Y0P-(y-Y0M)*K
px0,px1=int(X(955)),int(X(968.5))
for y in [12,-5,-16,-20,-30,-45,-70]:
    py0,py1=int(Y(y+1)),int(Y(y-1))
    seg=DARK[max(0,py0):min(IMG_H,py1), px0:px1]
    rows=[]
    for r in range(seg.shape[0]):
        f=seg[r].sum()/seg.shape[1]
        if f>0.55: rows.append((Y0M-(py0+r-Y0P)/K, f))
    # 归并
    res=[]
    for v,f in rows:
        if res and abs(v-res[-1][0])<0.3:
            res[-1]=(res[-1][0], max(res[-1][1],f)); continue
        res.append((v,f))
    print("窗口 y≈%+.0f :"%y, ", ".join("%.2f(%.0f%%)"%(v,f*100) for v,f in res))
