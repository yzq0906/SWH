# -*- coding: utf-8 -*-
"""把 DXF 按 CAD（TrueType 字体）的方式渲染成 PNG，与软件预览对比。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("EZDXF_DISABLE_C_EXT", "1")

import ezdxf
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DXF = os.path.join(ROOT, "output", "ZK102_柱状图.dxf")
OUT = os.path.join(ROOT, "output", "_dxf_as_cad.png")

from ezdxf import recover
doc, auditor = recover.readfile(DXF)
msp = doc.modelspace()

fig = plt.figure()
ax = fig.add_axes([0, 0, 1, 1])
ctx = RenderContext(doc)
backend = MatplotlibBackend(ax)
Frontend(ctx, backend).draw_layout(msp, finalize=True)
# 1mm = 1绘图单位；dpi 固定，得到与 PNG 相同 mm 比例
W, H = doc.header["$EXTMAX"][0], abs(doc.header["$EXTMIN"][1])
fig.set_size_inches(W / 25.4, H / 25.4)
# matplotlib 竖排文字会旋转90度？不旋转 —— 逐字TEXT无旋转
# y 轴翻转：DXF 里 y 向上为正（我们是 -y），前端已处理
ax.set_xlim(-2, W + 2)
ax.set_ylim(-H - 2, 2)
ax.axis("off")
fig.savefig(OUT, dpi=203, facecolor="white")
print("saved:", OUT, W, H)
