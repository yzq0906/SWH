# -*- coding: utf-8 -*-
"""核对 MapGIS 导出后的注记**水平位置**：标题 / 分数 / 各列是否落在列心。

用户 2026-11-19 的四条反馈都出在水平定位上：
  ① 标题没在方框正上方居中；
  ② /深度/标高/ 要往右移，确保在第三列中间；
  ③ 第三列的 /xxx/xxxx/ 必须落在第三列，不能跑到别的列；
  ④ /含水层/岩组划分/ 以及该列下的文本都要在这一列中间（当时往左偏）。

本脚本按【MapGIS 真实渲染规则】复算每条注记的实际外廓：
  · 汉字 = 字宽，ASCII = 字宽/2，字间距加在相邻字符之间；
  · "/分子/分母/" 渲染成上下真分数，块宽 = max(分子宽, 分母宽)；
再把外廓中心与目标中心比对，偏差超 0.5mm 即报告。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hydrocol import layout, render_mapgis
from hydrocol.model import demo_project
from hydrocol.prims import mgis_text_width

TOL = 0.5


def _block_width(note):
    """注记在 MapGIS 里的实际外廓宽（mm）。"""
    t = str(note.text)
    if t.startswith("/") and t.endswith("/") and t.count("/") >= 2:
        body = t[1:-1]
        a, _, b = body.partition("/")
        return max(mgis_text_width(a, note.h, note.w, note.track),
                   mgis_text_width(b, note.h, note.w, note.track))
    return mgis_text_width(t, note.h, note.w, note.track)


def main():
    p = demo_project()
    sc = layout.build(p)
    notes, _lines, _regs = render_mapgis.flatten(sc)

    cxs = layout.col_x()
    centers = {k: (a + b) / 2.0 for k, (a, b) in cxs.items()}
    frame_c = (layout.M_FRAME + (sc.width - layout.M_RIGHT)) / 2.0

    print(f"图纸 {sc.width:.2f} x {sc.height:.2f} mm   "
          f"图框中心 x={frame_c:.2f}")
    for k, c in centers.items():
        print(f"  列 {k:<8} {cxs[k][0]:7.2f}~{cxs[k][1]:7.2f}  心 {c:7.2f}")

    bad = []

    # ---- ① 标题：外廓中心 = 图框中心 ----
    titles = [n for n in notes if n.text == p.title]
    if not titles:
        print("\n标题：找不到 FAIL")
        bad.append("标题缺失")
    else:
        for n in titles:
            w = _block_width(n)
            c = n.x + w / 2.0
            d = c - frame_c
            ok = abs(d) <= TOL
            print(f"\n标题「{n.text}」外廓宽 {w:.2f}mm  中心 {c:.2f}  "
                  f"图框中心 {frame_c:.2f}  偏差 {d:+.2f}mm  "
                  f"{'OK' if ok else 'FAIL'}")
            if not ok:
                bad.append(f"标题偏 {d:+.2f}mm")

    # ---- ②③④ 分数 / 含水层列 ----
    groups = [
        ("第三列表头 /深度/标高/", "/深度/标高/", centers["delev"]),
        ("含水层列表头 /含水层/岩组划分/", "/含水层/岩组划分/", centers["aqg"]),
    ]
    for label, key, colc in groups:
        hit = [n for n in notes if n.text == key]
        if not hit:
            print(f"\n{label}：找不到 FAIL")
            bad.append(f"{label} 缺失")
        for n in hit:
            w = _block_width(n)
            c = n.x + w / 2.0
            d = c - colc
            ok = abs(d) <= TOL
            print(f"\n{label} 外廓宽 {w:.2f}mm  中心 {c:.2f}  "
                  f"列心 {colc:.2f}  偏差 {d:+.2f}mm  {'OK' if ok else 'FAIL'}")
            if not ok:
                bad.append(f"{label} 偏 {d:+.2f}mm")

    # 第三列表体分数：/数字/数字/
    n_del = 0
    for n in notes:
        t = str(n.text)
        if t.startswith("/") and t.endswith("/") and t.count("/") == 3:
            body = t[1:-1]
            a, _, b = body.partition("/")
            if not (a.replace(".", "").isdigit()
                    and b.replace(".", "").isdigit()):
                continue
            n_del += 1
            w = _block_width(n)
            c = n.x + w / 2.0
            d = c - centers["delev"]
            ok = abs(d) <= TOL
            lo, hi = cxs["delev"]
            inside = (c - w / 2.0) >= lo - 0.05 and (c + w / 2.0) <= hi + 0.05
            print(f"  第三列表体 {t:<22} 宽 {w:6.2f}  中心 {c:7.2f}  "
                  f"列心 {centers['delev']:7.2f}  偏差 {d:+.2f}mm  "
                  f"{'在列内' if inside else '越列!'}  "
                  f"{'OK' if ok and inside else 'FAIL'}")
            if not ok:
                bad.append(f"第三列表体 {t} 偏 {d:+.2f}mm")
            if not inside:
                bad.append(f"第三列表体 {t} 越出本列")

    # 含水层列表体（两行合并成 /行1/行2/）
    n_aq = 0
    for n in notes:
        t = str(n.text)
        if t.startswith("/") and t.endswith("/") and t.count("/") == 3:
            body = t[1:-1]
            a, _, b = body.partition("/")
            if a.replace(".", "").isdigit():
                continue
            if t in ("/深度/标高/", "/含水层/岩组划分/"):
                continue          # 表头那两个，上面已单独核过
            n_aq += 1
            w = _block_width(n)
            c = n.x + w / 2.0
            d = c - centers["aqg"]
            ok = abs(d) <= TOL
            print(f"  含水层列表体 {t:<34} 宽 {w:6.2f}  中心 {c:7.2f}  "
                  f"列心 {centers['aqg']:7.2f}  偏差 {d:+.2f}mm  "
                  f"{'OK' if ok else 'FAIL'}")
            if not ok:
                bad.append(f"含水层列表体 {t} 偏 {d:+.2f}mm")

    print(f"\n第三列表体分数 {n_del} 条 / 含水层列表体 {n_aq} 条")
    if bad:
        print("\n=== 未通过 ===")
        for b in bad:
            print("  ·", b)
        return 1
    print("\n=== 全部通过 ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
