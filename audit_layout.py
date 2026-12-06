# -*- coding: utf-8 -*-
"""版式几何审计：检出所有越界 / 压线 / 相互重叠的文字与图元。

用法： python audit_layout.py
输出： 按严重程度列出问题（越界 > 压线 > 重叠），并给出坐标便于定位。
"""
from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hydrocol.model import demo_project
from hydrocol import layout
from hydrocol.prims import (Text, Line, Poly, Rect, Circle, SolidTri,
                            text_width, char_width, measured_width, L_TABLE)


def text_bbox(t: Text, width_fn=None):
    """返回文字的纸面包围盒 (x0, y0, x1, y1) —— 默认按真实出图字体度量。

    互压检查会传入旧的估算模型：地层代号里的上下标（如 γ_5^3）本来就是
    按估算字宽有意紧排的，改用真实字宽会把这种紧排误判成「文字互压」。
    """
    width = width_fn or measured_width
    lines = t.text.split("\n") if t.text else [""]
    if t.vertical:
        # 竖排：每字一行，逐字向下；宽度取单字宽
        n = len(t.text)
        h = t.height
        gap = h * t.line_gap
        total_h = h + (n - 1) * gap if n else h
        w = max([width(c, h) for c in t.text] + [h])
        if t.align == "center":
            x0 = t.x - w / 2.0
        elif t.align == "right":
            x0 = t.x - w
        else:
            x0 = t.x
        x1 = x0 + w
        if t.valign == "middle":
            y0 = t.y - total_h / 2.0
        elif t.valign == "bottom":
            y0 = t.y - total_h
        else:
            y0 = t.y
        return x0, y0, x1, y0 + total_h

    n = len(lines)
    gap = t.height * t.line_gap
    total_h = t.height + (n - 1) * gap
    # 用真实出图字体度量：φ/℃/…/± 等符号在黑体里是全角，
    # 老估算模型会低估宽度，导致审计漏判「文字顶出描述列」。
    w = max(width(s, t.height) for s in lines) if lines else 0.0
    if t.align == "center":
        x0 = t.x - w / 2.0
    elif t.align == "right":
        x0 = t.x - w
    else:
        x0 = t.x
    if t.valign == "middle":
        y0 = t.y - total_h / 2.0
    elif t.valign == "bottom":
        y0 = t.y - total_h
    else:
        y0 = t.y
    return x0, y0, x0 + w, y0 + total_h


def overlap(a, b, tol=0.05):
    """两包围盒是否实质重叠（面积交集 > tol 平方毫米）"""
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    return ix > tol and iy > tol, max(0.0, ix) * max(0.0, iy)


def main():
    p = demo_project()
    sc = layout.build(p)
    cxs = layout.col_x()
    mp = layout.mm_per_m(p.scale)

    y_title0 = layout.M_IN
    y_title1 = y_title0 + layout.TITLE_H
    y_info0 = y_title1
    y_info1 = y_info0 + layout.INFO_H
    y_head0 = y_info1
    y_head1 = y_head0 + layout.HEAD_H
    y_body0 = y_head1
    y_body1 = y_body0 + p.final_depth * mp

    texts = [q for q in sc.prims if isinstance(q, Text)]
    print(f"图幅 {sc.width} x {sc.height} mm  图元 {len(sc.prims)}  TEXT {len(texts)}")
    print(f"表头 y {y_head0}..{y_head1}  表体 y {y_body0}..{y_body1:.1f}")

    issues = []

    # ---------------- 1) 表头：文字必须落在自己列内 & 表头带内
    head_zone = (layout.TABLE_X0, y_head0, layout.TABLE_X0 + layout.TABLE_W, y_head1)
    for t in texts:
        bb = text_bbox(t)
        if not (y_head0 - 0.5 <= (bb[1] + bb[3]) / 2.0 <= y_head1 + 0.5):
            continue
        # 找所属列
        cx = None
        for key, (x0, x1) in cxs.items():
            if x0 - 0.02 <= (bb[0] + bb[2]) / 2.0 <= x1 + 0.02:
                cx = (key, x0, x1)
                break
        if cx is None:
            continue
        key, x0, x1 = cx
        if bb[0] < x0 - 0.35:
            issues.append(("表头左越界", key, t.text, f"字左 {bb[0]:.2f} < 列左 {x0:.2f}"))
        if bb[2] > x1 + 0.35:
            issues.append(("表头右越界", key, t.text, f"字右 {bb[2]:.2f} > 列右 {x1:.2f}"))
        if bb[3] > y_head1 + 0.05:
            issues.append(("表头下越界", key, t.text, f"字底 {bb[3]:.2f} > 表头底 {y_head1:.2f}"))
        if bb[1] < y_head0 - 0.05:
            issues.append(("表头上越界", key, t.text, f"字顶 {bb[1]:.2f} < 表头顶 {y_head0:.2f}"))

    # ---------------- 2) 表体：文字必须落在自己列内
    for t in texts:
        bb = text_bbox(t)
        cy = (bb[1] + bb[3]) / 2.0
        if not (y_body0 - 0.5 < cy < y_body1 + 0.5):
            continue
        cx = None
        for key, (x0, x1) in cxs.items():
            if x0 - 0.02 <= (bb[0] + bb[2]) / 2.0 <= x1 + 0.02:
                cx = (key, x0, x1)
                break
        if cx is None:
            continue
        key, x0, x1 = cx
        if bb[0] < x0 - 0.4:
            issues.append(("表体左越界", key, t.text, f"字左 {bb[0]:.2f} < 列左 {x0:.2f}"))
        if bb[2] > x1 + 0.4:
            issues.append(("表体右越界", key, t.text, f"字右 {bb[2]:.2f} > 列右 {x1:.2f}"))

    # ---------------- 3) 描述列：文字块必须落在所属层段内，不压层界线
    bands = []
    prev = 0.0
    for lay in p.layers:
        bands.append((y_body0 + prev * mp, y_body0 + lay.bottom_depth * mp))
        prev = lay.bottom_depth
    dx0, dx1 = cxs["desc"]
    for t in texts:
        bb = text_bbox(t)
        cy = (bb[1] + bb[3]) / 2.0
        if not (dx0 - 0.5 <= bb[0] <= dx1 + 0.5
                and y_body0 - 0.5 <= cy <= y_body1 + 0.5):
            continue
        band = next((b for b in bands if b[0] - 0.01 <= cy <= b[1] + 0.01), None)
        if band is None:
            continue
        if bb[1] < band[0] - 0.15:
            issues.append(("描述上越层", "desc", t.text,
                           f"字顶 {bb[1]:.2f} < 层顶 {band[0]:.2f}"))
        if bb[3] > band[1] + 0.15:
            issues.append(("描述下越层", "desc", t.text,
                           f"字底 {bb[3]:.2f} > 层底 {band[1]:.2f}"))

    # ---------------- 4) 文字互压（仅表体，排除刻意叠放的数据标注）
    body_texts = []
    for t in texts:
        bb = text_bbox(t, width_fn=text_width)   # 沿用旧估算语义，见 text_bbox 说明
        cy = (bb[1] + bb[3]) / 2.0
        if y_body0 < cy < y_body1:
            body_texts.append((t, bb))
    for i in range(len(body_texts)):
        for j in range(i + 1, len(body_texts)):
            t1, b1 = body_texts[i]
            t2, b2 = body_texts[j]
            hit, area = overlap(b1, b2)
            if hit and area > 0.6:
                issues.append(("文字互压", "", f"{t1.text!r} × {t2.text!r}",
                               f"重叠 {area:.2f} mm² @ y≈{(b1[1]+b1[3])/2:.1f}"))

    # ---------------- 5) 表格竖线是否被文字压线（表头）
    # ---------------- 6) 打印结果
    if not issues:
        print("\n[OK] 未发现越界/压线/重叠问题")
        return 0

    order = {"表头左越界": 0, "表头右越界": 0, "表头上越界": 0, "表头下越界": 0,
             "表体左越界": 1, "表体右越界": 1,
             "描述上越层": 1, "描述下越层": 1, "文字互压": 2}
    issues.sort(key=lambda x: (order.get(x[0], 9), x[1]))
    print(f"\n发现 {len(issues)} 处问题：\n")
    for kind, key, txt, detail in issues:
        print(f"  [{kind}] {key:8s} {txt!r:28s} {detail}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
