# -*- coding: utf-8 -*-
"""校验第三列（地层深度及标高）分数在 MapGIS 里【不压层界横线】。

原理（2026-11-19 用参考工程实测标定）：
  MapGIS 把 "/分子/分母/" 画成上下真分数，**分数线落在注记 y 上**，
  分母底边 ≈ 分数线下方 2.92mm（字高 3.5）。
本脚本：
  1) 取出 .wt 里的分数注记，换算回图面坐标得到「分数线位置」；
  2) 找出第三列的层界横线；
  3) 算出分母底边到横线的净距，负数 = 越线。

用法：python tools/check_frac_v.py
"""
from __future__ import annotations

import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from hydrocol import layout, render_mapgis          # noqa: E402
from hydrocol.model import demo_project             # noqa: E402
from hydrocol.prims import Line                     # noqa: E402

WT = os.path.join(BASE, "output", "ZK102_MapGIS", "ZK102.wt")

MG_FRAC_DOWN = layout.MG_FRAC_DOWN


def main():
    notes, _ext = render_mapgis.read_back("wt", WT)
    sc = layout.build(demo_project())
    dy = float(sc.height)

    # 第三列的层界横线（图面 y）
    x0, x1 = layout.col_x()["delev"]
    lines = []
    for pr in sc.prims:
        if not isinstance(pr, Line):
            continue
        if abs(pr.y1 - pr.y2) > 1e-6:
            continue                                   # 只要横线
        if pr.layer != layout.L_TABLE:
            continue                                   # 只要表格线（层界线）
        # 要贯穿第三列整列的（层界线），分数线那种只跨一部分的不算
        if not (min(pr.x1, pr.x2) <= x0 + 0.01
                and max(pr.x1, pr.x2) >= x1 - 0.01):
            continue
        lines.append(round(pr.y1, 3))
    lines = sorted(set(lines))

    # 第三列的分数注记（MapGIS）
    got = []
    for m, _t in notes:
        s = str(m.text).strip()
        if not (s.startswith("/") and s.endswith("/") and s.count("/") == 3):
            continue
        body = s[1:-1]
        a, _, b = body.partition("/")
        if not re.fullmatch(r"-?\d+(\.\d+)?", a.strip()):
            continue                                  # 只看第三列（纯数字）
        # 注记 y（MapGIS，向上为正）→ 分数线在图面上的位置
        bar = dy - float(m.y)
        got.append((a.strip(), b.strip(), bar, float(m.h)))

    print("第三列分数注记 %d 条；层界横线 %d 条\n" % (len(got), len(lines)))
    print("%-10s %-10s %8s %8s %10s %10s"
          % ("深度", "标高", "分数线", "分母底", "最近横线", "净距"))
    worst = 99.0
    for a, b, bar, h in got:
        den_bot = bar + MG_FRAC_DOWN
        near = min(lines, key=lambda v: abs(v - den_bot)) if lines else 0.0
        gap = near - den_bot                      # >0 = 在横线上方
        worst = min(worst, gap)
        print("%-10s %-10s %8.2f %8.2f %10.2f %+10.2f"
              % (a, b, bar, den_bot, near, gap))
    print("\n最小净距 %+.2f mm（负数 = 压线）" % worst)
    if worst < 0:
        print("!! 有分数压到层界横线")
        return 1
    print("OK：所有第三列分数都在层界横线上方")
    return 0


if __name__ == "__main__":
    sys.exit(main())
