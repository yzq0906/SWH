# -*- coding: utf-8 -*-
"""参考工程表头带第三列（x 955~968.6, y 45.6~5.6）逐行墨迹：定位表头分数的分数线。"""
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
py0,py1=int(Y(45)),int(Y(6))
seg=DARK[py0:py1,px0:px1]
runs=[]
for r in range(seg.shape[0]):
    row=seg[r]; cov=row.sum()/row.shape[0]
    y_mm=Y0M-(py0+r-Y0P)/K
    if cov>0:
        xs=np.where(row)[0]
        runs.append((y_mm, cov, X0M+(px0+xs.min()-X0P)/K, X0M+(px0+xs.max()-X0P)/K))
prev=None
for y,cov,a,b in runs:
    if cov>0.55 or (prev is not None and abs(y-prev)>0.6):
        print("y=%+7.2f 覆盖 %5.1f%%  x %.2f~%.2f (宽 %.2f)"%(y,cov*100,a,b,b-a))
    prev=y
