# -*- coding: utf-8 -*-
"""端到端自检：示例数据 -> 版式 -> DXF / PNG / PDF / Excel 模板"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hydrocol.model import demo_project
from hydrocol import layout, render_dxf, render_raster, excel_io

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
os.makedirs(OUT, exist_ok=True)


def scale_check(sc, p) -> bool:
    """直接量深度标尺上 10m 与 20m 两个数字的坐标，验算 10mm 是否等于 2m"""
    from hydrocol.prims import Text
    ys = {}
    for t in sc.prims:
        if isinstance(t, Text) and t.x < 25 and t.text.strip() in (
                "10", "20", "30", "40", "50"):
            ys[t.text.strip()] = t.y
    if "10" not in ys or "20" not in ys:
        print("比例尺校验：找不到标尺数字")
        return False
    d = ys["20"] - ys["10"]
    ok = abs(d - 50.0) < 1e-6          # 10m 应等于 50mm，即 10mm = 2m
    print(f"比例尺校验：标尺 10m 间距 = {d:.2f} mm （10mm=2m 要求 50.00mm） "
          f"{'OK' if ok else 'FAIL'}")
    print(f"     整孔 {p.final_depth} m = {p.final_depth * d / 10.0:.1f} mm，"
          f"表体宽 {layout.TABLE_W:.0f} mm（列宽固定）")
    return ok


def title_block_check(sc, p=None) -> bool:
    """图签第二行（图名）硬校验：一排、一个文字对象、格心居中、不压行线。

    2026-11-13：用户把图名规格定为「字高 4 / 字宽 3.6 / 字间距 0 /
    黑体(3)」，字距 0 是指定值，不再套旧版「字距 ≥ 0.6mm」的判定。
    同时图名已不再 bold —— 原先按 ``t.bold`` 找会漏检（一直打印
    「找不到第二行文字」），故改为按图签第二行的 y 区间定位。

    图名按出图字宽的外廓超出 88mm 图签宽是已知待定项（是否缩字由用户
    决定），这里只提示、不判失败，避免把用户指定的参数误报成缺陷。
    """
    from hydrocol.prims import Text, tracked_width
    # 图签底边与外框底边（frame_b+2.5）对齐（用户 2026-11-19），
    # 图签尺寸随比例尺等比缩放（k=100/比例尺）
    k = layout.tb_scale(sc.meta.get("scale", 200))
    x1 = sc.width - layout.M_RIGHT
    bx = x1 - layout.BLOCK_W * k
    y_top = sc.height - layout.M_FRAME + 2.5 - layout.BLOCK_H * k
    e1 = y_top + layout.BLOCK_ROW_H[0] * k
    e2 = e1 + layout.BLOCK_ROW_H[1] * k
    items = [t for t in sc.prims if isinstance(t, Text)
             and e1 - 0.01 <= t.y <= e2 + 0.01 and bx - k <= t.x <= x1 + k]
    if not items:
        print("图签图名：找不到第二行文字 FAIL")
        return False
    ok = True
    if len(items) != 1:
        print(f"  图名被拆成了 {len(items)} 个文字对象 FAIL（要求 1 个）")
        ok = False
    t = items[0]
    h = t.height
    w = tracked_width(t.text, h, t.track, t.width_factor)
    left = t.x - w / 2.0 if t.align == "center" else t.x
    cx = left + w / 2.0
    top, bot = t.y - h / 2.0, t.y + h / 2.0
    v_ok = top >= e1 + 0.3 * k and bot <= e2 - 0.3 * k
    c_ok = abs(cx - (bx + x1) / 2.0) <= 0.3 * k
    good = v_ok and c_ok
    ok &= good
    print(f"  图名「{t.text}」：{len(t.text)} 字 / 字高 {h:.2f}mm / "
          f"字距 {t.track:.2f}mm / 格心偏差 {cx - (bx + x1) / 2.0:+.3f}mm / "
          f"行内上下留白 {top - e1:.2f}/{e2 - bot:.2f}mm "
          f"{'OK' if good else 'FAIL'}")
    over = max(0.0, bx - left, left + w - x1)
    if over > 0.01:
        print(f"  提示：按出图字宽外廓超出图签 {over:.1f}mm"
              f"（字宽 3.6 / 字距 0 为用户指定，是否缩字待定）")
    if p is not None and t.text != str(p.title or "").strip():
        print("  图名文字不完整 FAIL")
        ok = False
    print(f"图签图名：1 排 1 对象 / 居中 / 不压行线 "
          f"{'OK' if ok else 'FAIL'}")
    return ok


def title_cells_check(sc) -> bool:
    """图签签署栏硬校验：**每一格文字都必须落在格心**、不越格、字号统一。

    用户 2026-11-12：「CAD 格式里的图签里的文字要居中」。原来标签列 / 项目名列
    是两端对齐（首字贴左线、末字贴右线），在 CAD 里换字体后长标签会压到竖线上；
    现在四列一律按格心水平居中，这里逐格核对：
      ① 文字外廓中心 = 格心，偏差 ≤ 0.3mm；
      ② 外廓左右不越格线（按 CAD 换字体的膨胀系数复核，留 0.2mm 余量）；
      ③ 标签 / 人名 / 项目名三列的字号必须一致（整块统一才整齐）。
    """
    from hydrocol.prims import Text, text_extent, L_TEXT
    # 图签底边与外框底边对齐（+2.5），尺寸随比例尺等比缩放（k=100/比例尺）
    k = layout.tb_scale(sc.meta.get("scale", 200))
    x1 = sc.width - layout.M_RIGHT
    x0 = x1 - layout.BLOCK_W * k
    y_top = sc.height - layout.M_FRAME + 2.5 - layout.BLOCK_H * k
    ya = y_top + sum(layout.BLOCK_ROW_H[:2]) * k
    cw = [c * k for c in layout.BLOCK_CW]
    xa, xb, xc = x0 + cw[0], x0 + cw[0] + cw[1], x0 + cw[0] + cw[1] + cw[2]
    cells = [(x0, xa), (xa, xb), (xb, xc), (xc, x1)]
    texts = [t for t in sc.prims if isinstance(t, Text)
             and t.layer == L_TEXT and t.x >= x0 - 0.5 * k and t.x <= x1 + 0.5 * k
             and t.y >= ya - 0.5 * k and t.y <= y_top + layout.BLOCK_H * k + 0.5 * k]
    bad = []
    hs = set()
    for t in texts:
        col = min(range(4), key=lambda i: abs((cells[i][0] + cells[i][1]) / 2.0 - t.x))
        l, r = cells[col]
        ex0, ex1 = text_extent(t)[0], text_extent(t)[2]
        c = (ex0 + ex1) / 2.0
        if abs(c - t.x) > 0.3:
            bad.append(f"「{t.text}」不在格心（偏 {c - t.x:+.2f}mm）")
        if ex0 - 0.2 < l or ex1 + 0.2 > r:
            bad.append(f"「{t.text}」越出第 {col + 1} 格的格线")
        if col < 3:
            hs.add(round(t.height, 2))
    if len(hs) > 1:
        bad.append(f"标签 / 人名 / 项目名三列字号不统一：{sorted(hs)}")
    print(f"CAD 图签 {len(texts)} 格：居中 / 不越线 / 字号统一 "
          f"{'OK' if not bad else 'FAIL ' + '；'.join(bad[:3])}")
    return not bad


def structure_check(p) -> bool:
    """钻孔结构「换径孔深」硬校验。

    ① 不填换径孔深 → 台阶落在各层层顶；
    ② 中途填一个换径孔深（落在地层中间）→ 该深度必须真的成为分段点，
       而且上面那一层在换径点之前仍画上一段孔径；
    ③ 段宽严格按孔径比例（最大孔径 = STRUCT_HALF，最小 ≥ 0.34 倍）。
    """
    from hydrocol.model import demo_project
    ok = True

    segs = layout._struct_segments(p)
    tops = [round(s["top"], 2) for s in segs]
    print(f"  换径[随层顶]：{len(segs)} 段，段顶 {tops}，"
          f"段宽 {[round(s['hw']*2, 2) for s in segs]}mm "
          f"{'OK' if tops == [0.0, 4.5, 14.0] else 'FAIL'}",
          end="")
    print()
    ok &= tops == [0.0, 4.5, 14.0]

    p2 = demo_project()
    p2.layers[2].dia_from = "18.50"       # 强风化层 14.00~26.50，换径写在地层中间
    segs2 = layout._struct_segments(p2)
    tops2 = [round(s["top"], 2) for s in segs2]
    mid_ok = tops2 == [0.0, 4.5, 18.5] and abs(segs2[-1]["bot"] - p2.final_depth) < 1e-6
    print(f"  换径[落在地层中间]：段顶 {tops2}，末段到 "
          f"{segs2[-1]['bot']:.2f}m {'OK' if mid_ok else 'FAIL'}（14.00~18.50 仍用上一段孔径）")
    ok &= mid_ok

    dia = [s["dia"] for s in segs2]
    hw = [s["hw"] for s in segs2]
    ratio_ok = (abs(max(hw) - layout.STRUCT_HALF) < 1e-6
                and all(abs(h / layout.STRUCT_HALF - d / max(dia)) < 1e-6
                        for h, d in zip(hw, dia))
                and min(hw) >= layout.STRUCT_HALF * 0.34 - 1e-6)
    print(f"  换径[段宽按孔径]：{list(zip(dia, [round(x*2, 2) for x in hw]))} "
          f"{'OK' if ratio_ok else 'FAIL'}")
    ok &= ratio_ok
    return ok


def rqd_scale_check(p) -> bool:
    """RQD 比例尺硬校验：上限随数值走（最大值占满列宽 ≥65%），刻度不叠字。

    同时用几组「最大值差别很大」的合成数据验证自动比例尺不会退化成
    「永远 0~100」或「挤在左边一条缝」。
    """
    from hydrocol.model import Project, RQDItem
    from hydrocol.prims import measured_width
    col_w = layout.col_x()["rqd"][1] - layout.col_x()["rqd"][0]
    ok = True
    cases = [("本孔实测", p)]
    for vmax in (3, 8, 30, 60, 100):
        q = Project()
        q.rqd = [RQDItem(depth_from=i * 2.0, depth_to=i * 2.0 + 2.0,
                         value=round(vmax * k, 1))
                 for i, k in enumerate((1.0, 0.8, 0.55, 0.3))]
        q.prepare()
        cases.append((f"合成 max={vmax}", q))
    for tag, q in cases:
        vals = [r.value for r in q.rqd if r.value is not None]
        if not vals:
            continue
        top, ticks = q.rqd_axis(col_w)
        vmax = max(vals)
        c_ok = (top >= vmax - 1e-9 and vmax / top >= 0.65
                and len(ticks) >= 3
                and all(b > a for a, b in zip(ticks, ticks[1:]))
                and abs(ticks[-1] - top) < 1e-6)
        # 表头内刻度数字之间的净空 ≥0.5mm
        labs = [(t, f"{t:g}") for t in ticks if 0 < t < top]
        for (a, la), (b, lb) in zip(labs, labs[1:]):
            xa = col_w * a / top
            xb = col_w * b / top
            if xb - xa < (measured_width(la, 2.5) + measured_width(lb, 2.5)) / 2 \
                    + 0.5:
                c_ok = False
        ok &= c_ok
        print(f"RQD 比例尺[{tag}]：0~{top:g}（满幅 {vmax / top * 100:.0f}%），"
              f"刻度 {[f'{t:g}' for t in ticks]} {'OK' if c_ok else 'FAIL'}")
    return ok


def delev_header_check(sc) -> bool:
    """表头「地层深度及标高（米）」列（用户 2026-11-13 照参考图改）：

    上半 = 三行折行的栏名「地层深 / 度及标 / 高（米）」；
    下半 = 【深度 / 标高】真分数，中间一条短线；
    所有文字都以列中线居中 —— 用户要求「这一行的所有文字居中」。
    """
    from hydrocol.prims import Text
    x0, x1 = layout.col_x()["delev"]
    cx = (x0 + x1) / 2.0
    y0 = layout.M_FRAME + layout.TITLE_H + layout.INFO_H
    y1 = y0 + layout.HEAD_H
    texts = [t for t in sc.prims if isinstance(t, Text)
             and y0 - 0.05 <= t.y <= y1 + 0.05
             and x0 - 0.05 <= t.x <= x1 + 0.05]
    ok = True
    # 2026-11-19 用户要求「表头第三列拆开写，横排文字」：三行栏名现在是
    # 【三个独立横排 Text】（地层深/度及标/高（米）），不再是多行块。
    all_text = [str(t.text).strip() for t in texts]
    for want in ("地层深", "度及标", "高（米）"):
        if want not in all_text:
            ok = False
            print(f"  表头第三列缺少横排行「{want}」，实为 {all_text}")
    # 分数上下：分子「深度」在 y 小（上），分母「标高」在 y 大（下）
    single = [str(t.text).strip() for t in texts
              if str(t.text).strip() in ("深度", "标高")]
    # 上下顺序要真对：分数线上方（y 小）必须是「深度」，下方才是「标高」。
    # 不能对字串 sorted() 比 —— 汉字 Unicode 序会把「标高」排到「深度」前，
    # 渲染明明正确却误报 FAIL（2026-11-16 修）。
    single.sort(key=lambda s: next((t.y for t in texts
                                    if str(t.text).strip() == s), 0.0))
    if single != ["深度", "标高"]:
        ok = False
        print(f"  表头第二列分数应为「深度 / 标高」（上/下），实为 {single}")
    off = [t for t in texts if abs(t.x - cx) > 0.05]
    if off:
        ok = False
        print(f"  表头第二列有 {len(off)} 个文字块没落在列中线")
    bars = [pr for pr in sc.prims if type(pr).__name__ == "Line"
            and abs(pr.y1 - pr.y2) < 1e-6 and y0 - 0.05 <= pr.y1 <= y1 + 0.05
            and pr.x1 < cx < pr.x2 and pr.x1 >= x0 - 0.01 and pr.x2 <= x1 + 0.01]
    if len(bars) != 1:
        ok = False
        print(f"  表头第二列分数线应有 1 条，实为 {len(bars)} 条")
    print("表头第二列（地层深度及标高）：3 行栏名 + 深度/标高 分数，"
          "全部列中线居中 " + ("OK" if ok else "FAIL"))
    return ok


def rqd_avg_check(sc, p) -> bool:
    """RQD 平均值列（用户 2026-11-13「下划线呢，标在对应的深度」）：

    每组一条通栏下划线，落点 = 该组【末条回次底深】；均值数字贴在线上方居中。
    """
    from hydrocol.prims import Text
    x0, x1 = layout.col_x()["rqdavg"]
    cxm = (x0 + x1) / 2.0
    y_h1 = layout.M_FRAME + layout.TITLE_H + layout.INFO_H + layout.HEAD_H
    mp = layout.mm_per_m(p.scale)

    def Y(d):
        return y_h1 + d * mp

    groups = {}
    for r in p.rqd:
        groups.setdefault(r.group_index, []).append(r)
    want = []
    for gi in sorted(groups):
        g = groups[gi][-1]
        if g.group_avg is None:
            continue
        d = g.depth_to if g.depth_to else g.depth_from
        want.append((Y(d), f"{g.group_avg:.2f}", d))
    bars = [pr for pr in sc.prims if type(pr).__name__ == "Line"
            and abs(pr.y1 - pr.y2) < 1e-6
            and abs(pr.x1 - x0) < 1e-6 and abs(pr.x2 - x1) < 1e-6]
    texts = [t for t in sc.prims if isinstance(t, Text)
             and abs(t.x - cxm) < 0.05 and x0 <= t.x <= x1]
    ok = bool(want) and len(bars) == len(want)
    worst = 0.0
    for y, txt, d in want:
        if not any(abs(b.y1 - y) < 1e-3 for b in bars):
            ok = False
            print(f"  RQD 平均值：{txt}（底深 {d:g}m）没有对应深度的下划线")
        hit = [t for t in texts if str(t.text).strip() == txt
               and 0 < y - t.y <= t.height / 2.0 + 1.0]
        if not hit:
            ok = False
            print(f"  RQD 平均值：{txt} 没贴在线上方")
        else:
            worst = max(worst, y - hit[0].y)
    print(f"RQD 平均值列：{len(want)} 组各一条下划线（组底深度）＋均值贴线上方，"
          f"最大贴线距离 {worst:.2f}mm " + ("OK" if ok else "FAIL"))
    return ok


def dxf_header_check(dxf: str, sc) -> bool:
    """CAD（DXF）里表头竖排文字必须居中：字串中心 = 块中心。

    2026-11-12 修的真 bug：`_add_text` 里 valign 先被映射成 "TOP"/"MIDDLE"/
    "BOTTOM"（大写），竖排分支却拿它去比小写 "middle" —— 条件永远不成立，
    于是竖排一律按「顶端」排，整串在 CAD 里下移半个串长（「地层代号」「备注」
    明显偏下、甚至跑出格子）。PNG/PDF 用的是 t.valign，所以只有 CAD 错。
    这里把 DXF 读回来，逐串核对中心偏差，偏差 >1mm 就算失败，防止回归。
    """
    from hydrocol.prims import Text
    try:
        import ezdxf
    except Exception as e:
        print("CAD 表头居中：跳过（%s）" % e)
        return True
    doc = ezdxf.readfile(dxf)
    ents = [e for e in doc.modelspace().query("TEXT")]
    y_h0 = layout.M_FRAME + layout.TITLE_H + layout.INFO_H
    y_h1 = y_h0 + layout.HEAD_H
    ok, worst, checked = True, 0.0, 0
    for t in sc.prims:
        if not (isinstance(t, Text) and t.vertical and len(t.text) >= 2):
            continue
        if not (y_h0 <= t.y <= y_h1):
            continue
        gap = max(0.2, t.height) * t.line_gap * 1.22   # 与 render_dxf 的 CAD 预留一致
        total = len(t.text) * gap
        first = -(t.y - total / 2.0 + gap / 2.0)
        last = -(t.y + total / 2.0 - gap / 2.0)
        lo, hi = min(first, last) - 1.2, max(first, last) + 1.2
        pool = {ch for ch in t.text if ch.strip()}
        ys = [e.dxf.insert.y for e in ents
              if e.dxf.text in pool and abs(e.dxf.insert.x - t.x) < 0.05
              and lo <= e.dxf.insert.y <= hi]
        checked += 1
        if len(ys) < len([c for c in t.text if c.strip()]):
            ok = False
            print(f"  CAD 表头竖排「{t.text}」：只找到 {len(ys)} 个字 FAIL")
            continue
        dev = abs((min(ys) + max(ys)) / 2.0 + t.y)
        worst = max(worst, dev)
        if dev > 1.0:
            ok = False
            print(f"  CAD 表头竖排「{t.text}」中心偏差 {dev:.2f}mm FAIL")
    print(f"CAD 表头竖排居中：{checked} 串，最大偏差 {worst:.2f}mm "
          + ("OK" if ok else "FAIL"))
    return ok


def main():
    t0 = time.time()
    p = demo_project()
    print(f"数据：{len(p.layers)} 层, {len(p.rqd)} 条 RQD, {len(p.samples)} 个样, "
          f"孔深 {p.final_depth} m, 比例尺 1:{p.scale}")
    print("RQD 横轴：", p.rqd_axis())
    print("分组均值：", [(r.group_index + 1, r.group_avg) for r in p.rqd
                        if r.is_group_last])

    t1 = time.time()
    sc = layout.build(p)
    print(f"图幅：{sc.width:.1f} x {sc.height:.1f} mm，图元 {len(sc.prims)} 个 "
          f"({time.time()-t1:.2f}s)")

    # ---- 比例尺硬校验：10mm 必须代表 2m ----
    from hydrocol.prims import Text, measured_width
    if not scale_check(sc, p):
        print("比例尺校验：失败（10mm ≠ 2m）")

    # ---- 描述列排版硬校验：按真实出图字宽，任何一行都不得越出列线/层界线 ----
    def desc_blocks(scene, proj):
        """描述列里的文字对象：必须是整段一个对象（多排用换行符）。"""
        dx0, dx1 = layout.col_x()["desc"]
        mp = layout.mm_per_m(proj.scale)
        y0 = layout.M_FRAME + layout.TITLE_H + layout.INFO_H + layout.HEAD_H
        bands, prev = [], 0.0
        for lay in proj.layers:
            bands.append((y0 + prev * mp, y0 + lay.bottom_depth * mp))
            prev = lay.bottom_depth
        return dx0, dx1, y0, bands, [
            q for q in scene.prims
            if isinstance(q, Text) and q.align in ("left", "center")
            and dx0 - 1 <= q.x <= dx1 + 1 and q.y >= y0 - 1]

    from hydrocol.prims import text_extent, text_lines, tracked_width
    dx0, dx1, y0, bands, dtexts = desc_blocks(sc, p)
    bad = 0
    # 光栅渲染把字高取整成整数像素，界面各缩放倍率下实际字高略有差异。
    # 逐一模拟最坏情况（含缩到最小的 0.38 倍预览），都不能越界。
    pixel_scales = (20.0, 16.0, 8.4, 3.8, 2.0, 0.76)
    for q in dtexts:
        band = next((b for b in bands if b[0] - 0.01 <= q.y <= b[1] + 0.01), None)
        x0q, yt, x1q, yb = text_extent(q)
        for s_ in pixel_scales:
            h = max(1, int(q.height * s_)) / s_      # 与 render_raster 一致
            wid = max(tracked_width(ln, h, q.track, q.width_factor)
                      for ln in text_lines(q.text))
            wid *= layout.DESC_CAD_TOL
            cxi = q.x if q.align == "left" else q.x - wid / 2.0
            if cxi < dx0 - 0.1 or cxi + wid > dx1 + 0.1:
                bad += 1
                break
            if band and (yt < band[0] - 0.1 or yb > band[1] + 0.1):
                bad += 1
                break
    n_bad = bad
    print("描述列排版：", f"通过（全倍率 + CAD 换字体 {layout.DESC_CAD_TOL:.2f}x，0 处越界）"
          if not n_bad else f"发现 {n_bad} 处越界")

    # 写不下就折成两排/多排：常规描述必须完整显示，不能缩字后截断丢内容
    src_chars = sum(len(str(l.description or "").strip()) for l in p.layers)
    shown_chars = sum(len(q.text.replace("\n", "").replace("\r", ""))
                      for q in dtexts)
    cuts = sum("…" in q.text for q in dtexts)
    multi = [q for q in dtexts if "\n" in q.text]
    print("描述列完整显示：", f"通过（{shown_chars}/{src_chars} 字，0 截断，"
          f"{len(dtexts)} 个整段对象，其中 {len(multi)} 个折成多排）"
          if shown_chars == src_chars and not cuts
          else f"注意（显示 {shown_chars}/{src_chars} 字，截断 {cuts} 处）")

    # 描述列必须【整段居中】：每个对象的中心 = 列中心
    cx_col = (dx0 + dx1) / 2.0
    off_c = [q for q in dtexts if abs(q.x - cx_col) > 0.05]
    print("描述列居中：", f"通过（{len(dtexts)} 段全部与列中心对齐，偏差 <0.05mm）"
          if not off_c else f"有 {len(off_c)} 段没居中")

    # ---- 图签第二行：必须一排 + 换字体放大后不叠字、不顶框 ----
    # 2026-11-19 用户「暂时先去掉图签这个模块」→ 图签相关校验一并跳过。
    if getattr(layout, "SHOW_TITLE_BLOCK", True):
        title_block_check(sc, p)
        # ---- 图签签署栏：四列文字一律格心居中、不越格、字号统一 ----
        title_cells_check(sc)
    else:
        print("图签模块已隐藏（用户 2026-11-19 要求），跳过图签校验。")

    # ---- 钻孔结构「换径孔深」：能落在地层中间、段宽按孔径比例 ----
    structure_check(p)

    # ---- RQD 比例尺：跟着数值大小 + 列宽自动设计 ----
    rqd_scale_check(p)

    # ---- 表头第二列：3 行栏名 + 深度/标高 分数、整列居中（2026-11-13）----
    try:
        delev_header_check(sc)
    except Exception as e:
        print("表头第二列检查异常：", e)

    # ---- RQD 平均值列：组底深度的下划线 + 均值贴线上方（2026-11-13）----
    try:
        rqd_avg_check(sc, p)
    except Exception as e:
        print("RQD 平均值检查异常：", e)

    dxf = os.path.join(OUT, "ZK102_柱状图.dxf")
    render_dxf.render(sc, dxf, p.title)
    print("DXF ->", dxf, os.path.getsize(dxf) // 1024, "KB")
    try:
        issues = render_dxf.audit(dxf)
        print("DXF 审计：", "通过" if not issues else issues[:5])
    except Exception as e:
        print("DXF 审计异常：", e)

    # CAD 里表头竖排必须真的居中（2026-11-12：竖排曾整体下移半个串长）
    try:
        dxf_header_check(dxf, sc)
    except Exception as e:
        print("CAD 表头居中检查异常：", e)

    # MapGIS 兼容性审计（编码 / 图层名 / 实体类型 / 图形范围）
    try:
        from audit_mapgis import audit as mapgis_audit
        ok_mg, lines_mg = mapgis_audit(dxf)
        fails = [ln.strip() for ln in lines_mg if "[FAIL]" in ln]
        print("MapGIS 兼容性：", "通过" if ok_mg else fails[:3])
    except Exception as e:
        print("MapGIS 兼容性审计异常：", e)

    # ---- 导出 MAPGIS 二进制文件：逐图元读回，中文不乱码、坐标不错位 ----
    try:
        from hydrocol import render_mapgis
        mg_dir = os.path.join(OUT, "ZK102_MapGIS")
        # 2026-11-12：不再打包，四个文件直接写到文件夹里
        mg = render_mapgis.export(
            sc, mg_dir, p.title, base_name=p.hole_id)
        bad = render_mapgis.verify(mg, sc)
        mg_notes, mg_lines, mg_regs = render_mapgis.flatten(sc)
        # 工程头必须与真实工程同构：0x2E 之后（视图状态）不能是全 0，
        # 否则 MapGIS / Section 会判成"损坏 / 空白"（用户 2026-11-12 报的问题）
        mpj = open(mg["mpj"], "rb").read()
        hdr_view = mpj[0x2E:0x3F0]
        if not any(hdr_view):
            bad.append("mpj 工程头 0x2E 之后全为 0（会被判为损坏工程）")
        if len(mpj) != 1008 + 400 * 3 + 569:
            bad.append(f"mpj 长度不对：{len(mpj)}")
        # 逐行文字必须是【整串】注记，不能一个字一条
        multi = [n for n in mg_notes if len(str(n.text)) > 1]
        # 描述列「版面」点（用户 2026-11-13）：整段一个 type=5 版面点。
        # 版面宽 90 / 高 10 固定，横向 / 纵向间隔按每层文字量自适应，
        # 整块文字与版面框在描述格内居中、不越格；其余参数固定。
        # 逐项读回核对，防止偏移写错 / 版面宽高留 0 / 参数被改回旧值。
        got_mg, _ = render_mapgis.read_back("wt", mg["wt"])
        lay = [n for n, _ in got_mg if getattr(n, "is_layout", False)]
        src = [t for t in sc.prims if getattr(t, "mgis_layout", False)]
        lay_ok = (len(lay) == len(p.layers) == len(src))
        if len(lay) != len(p.layers):
            bad.append(f"描述版面点数 {len(lay)} != 层数 {len(p.layers)}")
        if len(src) != len(p.layers):
            bad.append(f"描述版面 Text 数 {len(src)} != 层数 {len(p.layers)}")
        # 固定项：字高 / 字宽 / 汉字字体，一律不随层变化
        fixed = (
            ("字高", render_mapgis.DESC_LAYOUT_H, [n.h for n in lay]),
            ("字宽", render_mapgis.DESC_LAYOUT_W, [n.w for n in lay]),
            ("汉字字体", render_mapgis.DESC_LAYOUT_FONT,
             [n.font_code for n in lay]),
            ("版面宽", render_mapgis.DESC_LAYOUT_LW,
             [n.layout_w for n in lay]),
            ("版面高", render_mapgis.DESC_LAYOUT_LH,
             [n.layout_h for n in lay]),
        )
        for k, w, vals in fixed:
            if not all(abs(v - w) < 1e-4 for v in vals):
                lay_ok = False
                bad.append(f"描述版面点固定项 {k} 不符：{vals} 期望 {w}")
        # 自适应四项 + 版面高公式 + 文字居中，逐层核对
        for i, (n, t) in enumerate(zip(lay, src), 1):
            for k, got, want in (
                    ("横向间隔", n.track, t.mgis_track),
                    ("纵向间隔", n.line_gap, t.mgis_gap),
                    ("版面宽", n.layout_w, t.mgis_lw),
                    ("版面高", n.layout_h, t.mgis_lh)):
                if want is None or abs(got - want) > 1e-4:
                    lay_ok = False
                    bad.append(f"第{i}层描述版面点 {k} 读回 {got} != 期望 {want}")
            # 版面尺寸固定 90×10，不随文字行数变化（固定项已逐层核对）
            # 框中心（转回图面 y 向下）必须落在描述格中心
            cx_got = n.x + n.layout_w / 2.0
            cy_got = (sc.height - n.y) + n.layout_h / 2.0
            if (abs(cx_got - t.mgis_cx) > 1e-4
                    or abs(cy_got - t.mgis_cy) > 1e-4):
                lay_ok = False
                bad.append(f"第{i}层文字未居中：({cx_got:.2f},{cy_got:.2f}) "
                           f"!= 格中心 ({t.mgis_cx:.2f},{t.mgis_cy:.2f})")
        # 压力验证：文字再长，版面仍固定 90×10，靠收紧横 / 纵间隔容纳
        from hydrocol.prims import Scene as _Scene
        from hydrocol.layout import _put_block as _pb
        s2 = _Scene(width=400.0, height=800.0)
        _pb(s2, 0.0, 0.0, 100.0, 60.0,
            "中粗粒花岗结构块状构造岩质新鲜坚硬裂隙不发育岩芯呈长柱状" * 8,
            h=2.5, align="center", no_truncate=True, mgis_layout=True)
        t2 = [t for t in s2.prims if getattr(t, "mgis_layout", False)]
        adapt_ok = (bool(t2)
                    and abs(t2[0].mgis_lw - render_mapgis.DESC_LAYOUT_LW) < 1e-4
                    and abs(t2[0].mgis_lh - render_mapgis.DESC_LAYOUT_LH) < 1e-4
                    and t2[0].mgis_track <= 0.2
                    and t2[0].mgis_gap <= 0.5)
        if not adapt_ok:
            lay_ok = False
            bad.append("长文字压力测试：版面未保持 90×10 / 间隔未收紧")
        if lay:
            ws = [n.layout_w for n in lay]
            hs = [n.layout_h for n in lay]
            print(f"描述列版面点：{len(lay)} 个整段 type=5 版面点，"
                  f"字高3/宽3/字体1 固定；版面 {min(ws):.1f}~{max(ws):.1f}"
                  f"×{min(hs):.1f}~{max(hs):.1f}mm（固定 90×10）"
                  f" / 横 {lay[0].track:.2f} / 纵 {lay[0].line_gap:.2f}（自适应）"
                  f"，文字块格内居中，长文字压力 "
                  f"{t2[0].mgis_lw:.0f}×{t2[0].mgis_lh:.0f}mm "
                  + ("OK" if lay_ok else "FAIL"))
        # ---- 图签两字文字（用户 2026-11-13）：间隔 10mm、按 MapGIS 真实
        #      外廓（字宽×2 + 间隔）居中、两端不越格线，逐条读回核对 ----
        # 2026-11-19 用户「暂时先去掉图签这个模块」→ 图签整体不画，
        # 这一组校验（含图幅右侧让位）一并跳过。
        if not getattr(layout, "SHOW_TITLE_BLOCK", True):
            print("图签模块已隐藏（用户 2026-11-19 要求），跳过图签文字校验。")
        else:
          # 图签尺寸随比例尺等比缩放（kk = 100/比例尺）
          kk = layout.tb_scale(sc.meta.get("scale", 200))
          x_r = sc.width - layout.M_RIGHT
          x_l = x_r - layout.BLOCK_W * kk
          e = [x_l]
          for _cw in layout.BLOCK_CW:
              e.append(e[-1] + _cw * kk)
          cells = [(e[j], e[j + 1]) for j in range(4)]
          y_top = sc.height - layout.M_FRAME + 2.5 - layout.BLOCK_H * kk
          y_sign = y_top + sum(layout.BLOCK_ROW_H[:2]) * kk
          ym_lo = sc.height - (y_top + layout.BLOCK_H * kk) - 3.0 * kk
          ym_hi = sc.height - y_sign + 3.0 * kk
          two_ok, cnt = True, {2: 0, 3: 0, 4: 0}
          # 署名栏参数基准值（再乘 kk）：高3.5 宽3.5；文字列（标签/人名/
          # 项目名，col 0/1/2）按【撑满方框】取间隔：两端各留 TB_FILL_PAD、
          # 间隔上限 TB_FILL_GAP_MAX×字宽（用户 2026-11-19「填满方框、
          # 间隔要适中」）；数值列（数字）/单字保持原间隔。
          for n, _ in got_mg:
              s = str(n.text).strip()
              nc = len(s)
              if (getattr(n, "is_layout", False) or nc not in (2, 3, 4)
                      or not all(("\u4e00" <= c <= "\u9fff") or c.isalpha() for c in s)
                      or not (x_l - 0.5 * kk <= n.x <= x_r + 0.5 * kk)
                      or not (ym_lo <= n.y <= ym_hi)):
                  continue
              sc_cy = sc.height - n.y - n.h / 2.0
              # MapGIS 真实外廓：汉字/全角 = 字宽，ASCII = 半个字宽（见
              # prims.mgis_text_width）。"xxx" 这类半角姓名按真实字宽算中心。
              from hydrocol.prims import mgis_text_width
              _body = mgis_text_width(s, n.h, n.w, 0.0)
              cx = n.x + (_body + n.track * (nc - 1)) / 2.0   # 真实外廓中心
              if y_top - 0.01 <= sc_cy <= y_top + layout.BLOCK_ROW_H[0] * kk + 0.01:
                  continue    # 单位名称行（通栏），非签署栏字数规则
              col = min(range(4), key=lambda j: abs((e[j] + e[j + 1]) / 2.0 - cx))
              cl, cr = cells[col]
              if col == 3:
                  continue        # 数值列（数字）：原精确间隔，不校验撑满
              want_trk = min(((cr - cl) - 2 * layout.TB_FILL_PAD * kk
                              - nc * n.w) / (nc - 1),
                             layout.TB_FILL_GAP_MAX * n.w)
              # 极端长串按格宽夹过的，允许实际间隔 <= 期望值
              room = max(nc * n.w, (cr - cl) - 2 * layout.TB_CELL_PAD * kk)
              cap = max(0.0, (room - nc * n.w) / max(1, nc - 1))
              want_trk = min(want_trk, cap)
              where = f"第 {col + 1} 格"
              cnt[nc] = cnt.get(nc, 0) + 1
              if abs(n.track - want_trk) > 1e-3:
                  two_ok = False
                  bad.append(f"图签「{s}」间隔 {n.track:.2f} != {want_trk:.2f}")
              if abs(n.h - 3.5 * kk) > 0.05 * kk + 0.01 or abs(n.w - 3.5 * kk) > 0.05 * kk + 0.01:
                  two_ok = False
                  bad.append(f"图签「{s}」字号 {n.h:.2f}/{n.w:.2f} != {3.5*kk:.2f}/{3.5*kk:.2f}")
              if abs(cx - (cl + cr) / 2.0) > 0.3 * kk:
                  two_ok = False
                  bad.append(f"图签「{s}」不在{where}居中（偏 "
                             f"{cx - (cl + cr) / 2:+.2f}mm）")
              if n.x < cl - 0.01 or n.x + (_body + n.track * (nc - 1)) > cr + 0.01:
                  two_ok = False
                  bad.append(f"图签「{s}」越出{where}的格线")
          if cnt[2] == 0 or cnt[3] == 0:
              two_ok = False
              bad.append(f"图签文字：两字 {cnt[2]} / 三字 {cnt[3]} 条，有一类没读到")
          print(f"图签规格(2字{cnt[2]}/3字{cnt[3]}/4字{cnt[4]})："
                f"高宽3.5 + 文字撑满方框(两端留{layout.TB_FILL_PAD}、"
                f"间隔≤{layout.TB_FILL_GAP_MAX}×字宽) + 格心居中 "
                + ("OK" if two_ok else "FAIL"))
          print(f"MapGIS 四文件：{len(mg_notes)} 个注记（其中整串 {len(multi)} 个）/ "
              f"{len(mg_lines)} 条线 / {len(mg_regs)} 个区 -> "
              f"{os.path.basename(mg_dir)} "
              + ("（中文 / 坐标 / 区闭合 / 工程头逐项读回一致）OK"
                 if not bad else "FAIL " + str(bad[:3])))
    except Exception as e:
        print("MapGIS 导出异常：", e)

    t2 = time.time()
    png = os.path.join(OUT, "ZK102_柱状图.png")
    render_raster.to_png(sc, png, px_per_mm=8.0)
    from PIL import Image
    im = Image.open(png)
    dpi = im.info.get("dpi", (0, 0))[0]
    print(f"PNG -> {png} ({time.time()-t2:.2f}s)  {im.size[0]}x{im.size[1]}px "
          f"@{dpi:.0f}dpi = {im.size[0]/dpi*25.4:.1f}x"
          f"{im.size[1]/dpi*25.4:.1f}mm")
    print(f"     PNG 打印校验：10mm 图上长度 = "
          f"{10.0*dpi/25.4:.1f}px @ {dpi:.0f}dpi = 10.0mm")

    pdf = os.path.join(OUT, "ZK102_柱状图.pdf")
    render_raster.to_pdf(sc, pdf, px_per_mm=10.0)
    import re
    raw = open(pdf, "rb").read()
    box = re.findall(rb"/MediaBox\s*\[([^\]]*)\]", raw)
    if box:
        v = [float(i) for i in box[0].split()]
        print(f"PDF -> {pdf}  页面 {v[2]*25.4/72:.1f} x {v[3]*25.4/72:.1f} mm")

    xlsx = os.path.join(OUT, excel_io.TEMPLATE_NAME)
    tmp_xlsx = None
    try:
        excel_io.write_template(xlsx)
        print("模板 ->", xlsx)
    except PermissionError:
        # 主模板可能被 Excel/WPS 独占。此时仍要覆盖「写入 -> 解析」链路，
        # 但改写到系统临时文件，output 目录里只保留一份干净的模板文件名。
        fd, tmp_xlsx = tempfile.mkstemp(prefix="HydroColumnCAD_", suffix=".xlsx")
        os.close(fd)
        excel_io.write_template(tmp_xlsx)
        xlsx = tmp_xlsx
        print("模板 -> 主文件被 Excel/WPS 占用，已用临时文件完成校验",
              "（关闭占用程序后重跑即可覆盖主文件）")
    p2 = excel_io.load(xlsx)
    print(f"模板回读：{len(p2.layers)} 层, {len(p2.rqd)} 条 RQD, "
          f"{len(p2.samples)} 个样, 孔深 {p2.final_depth}, 比例尺 {p2.scale}, "
          f"图幅宽度 {p2.paper_width:g}")

    # ---- 开孔信息 / 坐标信息识别：数字格与日期格不能再变科学计数法 ----
    # （用户报的「识别模板的开孔信息和坐标信息有误」就是这个：坐标按数字
    #   录入时旧代码 %g 出 2.42283e+06，日期格 str() 出 2026-04-17 00:00:00）
    import datetime as _dt
    from openpyxl import load_workbook as _lw
    probe = os.path.join(OUT, "_info_probe.xlsx")
    wb = _lw(xlsx)
    ws = wb.worksheets[0]
    cells = {}
    for r in range(1, ws.max_row + 1):
        key = excel_io._info_key(ws.cell(r, 1).value)
        if key:
            cells[key] = f"B{r}"
    ws[cells["x"]] = 1234567.89
    ws[cells["y"]] = 2345678.90
    ws[cells["h"]] = 456.78
    ws[cells["start_date"]] = _dt.datetime(2026, 4, 17)
    ws[cells["end_date"]] = _dt.date(2026, 4, 22)
    wb.save(probe)
    p3 = excel_io.load(probe)
    want = {"x": "1234567.89", "y": "2345678.90", "h": "456.78",
            "start_date": "2026年4月17日", "end_date": "2026年4月22日"}
    bad3 = [f"{k}: {getattr(p3, k)!r} != {v!r}" for k, v in want.items()
            if getattr(p3, k) != v]
    print("开孔信息 / 坐标识别：" + ("通过（数字格、日期格均按图面格式）" if not bad3
                                  else "FAIL " + "；".join(bad3)))
    try:
        os.remove(probe)
    except OSError:
        pass
    if tmp_xlsx:
        try:
            os.remove(tmp_xlsx)
        except OSError:
            pass
    print(f"总耗时 {time.time()-t0:.2f}s")


if __name__ == "__main__":
    main()
