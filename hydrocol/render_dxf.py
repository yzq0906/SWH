# -*- coding: utf-8 -*-
"""DXF 渲染器：把 Scene 写成 AutoCAD 可直接打开、可编辑的 DXF（R2000 / GBK）。

* 模型空间 1 单位 = 1mm，图幅即真实纸面尺寸，按 1:1 打印即为给定比例尺的图纸；
* 所有花纹都是真实 LINE / CIRCLE / ARC / SOLID，不是图片、不是块，可在 CAD 中随意修改；
* 中文使用黑体（simhei.ttf）文字样式，CAD 中文字样式名为 HZ —— 与参考图字型一致。
"""
from __future__ import annotations

import math
import os
from typing import Optional

# ezdxf 的 Cython 加速模块依赖 numpy（打包时被排除），必须在 import ezdxf
# 之前禁用 C 扩展，让它走纯 Python 实现 —— 与 main.py 顶部同一道保险。
os.environ.setdefault("EZDXF_DISABLE_C_EXT", "1")

import ezdxf
from ezdxf.enums import TextEntityAlignment

from .prims import (Scene, Line, Poly, Rect, Circle, Arc, Text, SolidTri,
                    LAYER_WIDTH, L_FRAME, L_TABLE, L_TEXT, L_PATTERN, L_DATA,
                    L_TITLE, dashed_segments, text_lines, line_centers,
                    tracked_width, tracked_chars, CAD_V_GROW)

LAYER_COLOR = {
    1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7,
}

# DXF 合法线宽（1/100 mm）
_LW = [0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90,
       100, 106, 120, 140, 158, 200]


def _lw(mm: float) -> int:
    v = int(round(mm * 100))
    if v <= 0:
        return -1  # BYLAYER
    return min(_LW, key=lambda a: abs(a - v))


def _ensure_style(doc):
    name = "HZ"
    if name in doc.styles:
        return name
    st = doc.styles.add(name, font="simhei.ttf")
    st.dxf.bigfont = ""
    st.dxf.width = 1.0
    return name


def _ensure_layers(doc):
    for lname, lw in LAYER_WIDTH.items():
        if lname not in doc.layers:
            lay = doc.layers.add(lname)
            lay.color = 7
            lay.dxf.lineweight = _lw(lw)
        else:
            doc.layers.get(lname).dxf.lineweight = _lw(lw)


def _ensure_linetypes(doc):
    need = {"DASHED": ([0.5, -0.25], "Dashed __ __ __")}
    for name, (pat, desc) in need.items():
        if name in doc.linetypes:
            continue
        try:
            doc.linetypes.add(name, pattern=pat, description=desc)
        except Exception:
            pass


def _clean_doc(doc) -> None:
    """把与出图无关、只会在 MapGIS / CAD 里制造麻烦的东西删掉。

    * ezdxf 默认模板带十几种 OpenSans / Liberation 字体样式，导入 MapGIS 时
      会逐个弹「字体不存在」，也可能被替换成乱码字形 —— 只留 Standard + HZ；
    * Standard 挂上国内最通用的中文组合 txt + gbcbig.shx，兜住漏用样式的文字；
    * Defpoints 是 CAD 内部图层，MapGIS 里没意义，删掉；
    * 空的自定义块一并清理。
    """
    # 先清标注样式：它们内部按名字引用了 OpenSans 等字体样式，
    # 若先删字体样式，存盘时会抛 DXFTableEntryError。
    for ds in list(doc.dimstyles):
        if ds.dxf.name.upper() != "STANDARD":
            try:
                doc.dimstyles.remove(ds.dxf.name)
            except Exception:
                pass
    for st in list(doc.styles):
        if st.dxf.name not in ("Standard", "HZ"):
            try:
                doc.styles.remove(st.dxf.name)
            except Exception:
                pass
    try:
        std = doc.styles.get("Standard")
        std.dxf.font = "txt"
        std.dxf.bigfont = "gbcbig.shx"
    except Exception:
        pass
    for lname in ("Defpoints",):
        try:
            if doc.layers.has_entry(lname):
                doc.layers.remove(lname)
        except Exception:
            pass
    for blk in list(doc.blocks):
        if blk.name.startswith("*"):
            continue
        if len(blk) == 0:
            try:
                doc.blocks.delete_block(blk.name, safe=False)
            except Exception:
                pass


def _fix_extents(path: str, W: float, H: float) -> None:
    """把 $EXTMIN/$EXTMAX、$LIMMIN/$LIMMAX 改回真实图幅。

    ezdxf 存盘时会重新计算图形范围，而它算不出结果就把头写成
    1e+20 / -1e+20 —— AutoCAD 会自动忽略，但 MapGIS 等软件会因此
    把视图缩放成一片空白；同时它会把图纸界限 $LIMMIN/$LIMMAX 重置成
    默认 A3（420x297），与真实图幅不符。这里按文本行直接写回真实范围。
    """
    with open(path, "rb") as f:
        data = f.read()
    lines = data.decode("gbk").split("\n")

    def set_var(name: str, vals) -> None:
        for i in range(1, len(lines)):
            if lines[i].strip() != name or lines[i - 1].strip() != "9":
                continue
            j = i + 1
            for v in vals:
                if j + 1 >= len(lines) or lines[j].strip() not in ("10", "20", "30"):
                    break
                tail = "\r" if lines[j + 1].endswith("\r") else ""
                lines[j + 1] = f"{v:.4f}{tail}"
                j += 2
            return

    set_var("$EXTMIN", (0.0, -H, 0.0))
    set_var("$EXTMAX", (W, 0.0, 0.0))
    # ezdxf 无视 doc.header 里对 LIM 的赋值，存盘时一律写回默认 A3，
    # 只能在文件头层面改，否则 CAD 里的图纸界限与实际图幅对不上。
    set_var("$LIMMIN", (0.0, -H))
    set_var("$LIMMAX", (W, 0.0))
    out = "\n".join(lines).encode("gbk")
    if out != data:
        with open(path, "wb") as f:
            f.write(out)


def _fix_codepage(path: str) -> None:
    """把文件头里的代号页标成 ANSI_936。

    ezdxf 存盘时会按内部默认把 $DWGCODEPAGE 写回 ANSI_1252，
    但字节实际是 GBK —— 头部与内容不一致，中文 CAD 就会显示乱码。
    这里直接按字节改掉（两者等长，不影响文件结构）。
    """
    with open(path, "rb") as f:
        raw = f.read()
    if b"ANSI_936" in raw:
        return
    fixed = raw.replace(b"ANSI_1252", b"ANSI_936", 1)
    if fixed != raw:
        with open(path, "wb") as f:
            f.write(fixed)


def render(scene: Scene, path: str, title: str = "") -> str:
    # R2000 + GBK(GB2312) 编码：中文 CAD（AutoCAD / 中望 / 浩辰 / 天正）通吃。
    # 之前写 R2010(UTF-8) 时，部分国产 CAD 按 $DWGCODEPAGE 解码，中文全成乱码；
    # R2000 + ANSI_936 是最稳的组合（与国内设计院常用 dwg 一致）。
    doc = ezdxf.new("R2000", setup=False)   # 不加载 ezdxf 自带的十几种缺字体样式
    doc.header["$DWGCODEPAGE"] = "ANSI_936"
    doc.header["$INSUNITS"] = 4        # 毫米
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LUNITS"] = 2
    doc.header["$LTSCALE"] = 1.0
    style = _ensure_style(doc)
    _ensure_layers(doc)
    _ensure_linetypes(doc)
    msp = doc.modelspace()

    W, H = scene.width, scene.height
    # 【不再画整张纸的外框线】
    # 早期为让 CAD 打开时能 ZOOM E，这里沿 (0,0)~(W,H) 画过一圈纸边线。
    # 但图签按用户要求放在外围图框【外面】的右下角：纸边线一画，图签就又被
    # 圈进一个「外框」里，DXF 与 PNG / PDF / 软件预览的观感就不一致了。
    # 现在图纸范围只由文件头的 $EXTMIN/$EXTMAX、$LIMMIN/$LIMMAX 表达
    # （见 _fix_extents），图面上唯一的外框就是 Scene 里那条只框表格区的
    # 图框线，图签稳稳地待在框外。

    def dy(y):
        return -y

    for prim in scene.prims:
        if isinstance(prim, Line):
            lw = _lw(prim.width) if prim.width else -1
            attribs = {"layer": prim.layer, "lineweight": lw}
            if prim.dashed:
                attribs["linetype"] = "DASHED"
            msp.add_line((prim.x1, dy(prim.y1)), (prim.x2, dy(prim.y2)),
                         dxfattribs=attribs)

        elif isinstance(prim, Poly):
            pts = [(x, dy(y)) for x, y in prim.points]
            if len(pts) < 2:
                continue
            attribs = {"layer": prim.layer,
                       "lineweight": _lw(prim.width) if prim.width else -1}
            if prim.dashed:
                attribs["linetype"] = "DASHED"
            if len(pts) == 2:
                msp.add_line(pts[0], pts[1], dxfattribs=attribs)
            else:
                # 拆成逐段 LINE（MapGIS 对 LWPOLYLINE 支持不全）
                seq = list(pts) + ([pts[0]] if prim.closed else [])
                for k in range(len(seq) - 1):
                    msp.add_line(seq[k], seq[k + 1], dxfattribs=attribs)

        elif isinstance(prim, Rect):
            pts = [(prim.x0, dy(prim.y0)), (prim.x1, dy(prim.y0)),
                   (prim.x1, dy(prim.y1)), (prim.x0, dy(prim.y1))]
            attribs = {"layer": prim.layer,
                       "lineweight": _lw(prim.width) if prim.width else -1}
            for k in range(4):
                msp.add_line(pts[k], pts[(k + 1) % 4], dxfattribs=attribs)

        elif isinstance(prim, Circle):
            msp.add_circle((prim.cx, dy(prim.cy)), prim.r,
                           dxfattribs={"layer": prim.layer,
                                       "lineweight": _lw(prim.width) if prim.width else -1})

        elif isinstance(prim, Arc):
            msp.add_arc((prim.cx, dy(prim.cy)), prim.r,
                        start_angle=-prim.end, end_angle=-prim.start,
                        dxfattribs={"layer": prim.layer})

        elif isinstance(prim, SolidTri):
            p = [(prim.p1[0], dy(prim.p1[1])), (prim.p2[0], dy(prim.p2[1])),
                 (prim.p3[0], dy(prim.p3[1])), (prim.p3[0], dy(prim.p3[1]))]
            msp.add_solid(p, dxfattribs={"layer": prim.layer})

        elif isinstance(prim, Text):
            _add_text(msp, prim, dy, style)

    if title:
        doc.header["$PROJECTNAME"] = title
    # 图形范围（部分软件靠它决定打开时的缩放范围）
    doc.header["$EXTMIN"] = (0.0, -H, 0.0)
    doc.header["$EXTMAX"] = (W, 0.0, 0.0)
    # 不画纸边线：图签在外围图框外，再画一圈纸边线会把图签框进去
    _clean_doc(doc)          # 只留中文字体样式，避免 MapGIS 缺字体提示
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    doc.saveas(path, encoding="gbk")   # R2000 允许按 ANSI_936 存盘
    _fix_codepage(path)
    _fix_extents(path, W, H)
    return path


# CAD 的 TrueType「文字高度」按【大写字母高度（cap height）】解释，而软件
# 内部 / 预览 / MapGIS 的字高按【全字高（em）】给定。simhei 的
# capHeight = 176 / unitsPerEm 256 = 0.688。字高直接写进 DXF 会让 CAD 里：
#   · 汉字显示成 1 / 0.688 ≈ 1.45 倍大 —— 「有些地方字太大」；
#   · 整串长度同样拉宽 1.45 倍 —— 居中的字两边压格线、逐字排的字互相
#     叠字 —— 「有些地方错位」。
# 导出时统一乘这个系数：CAD 里的视觉字高 / 串长才与软件预览、
# 格子适配假定一致。注意只缩「字形大小」，文字的定位、步进、串宽
# 计算仍按 scene 原始字高（em 语义）—— 布局数据一处不改。
CAD_TTF_CAP = 176 / 256.0


def _add_text(msp, t: Text, dy, style: str):
    if not str(t.text).strip():
        return
    h_attr = max(0.15, t.height * CAD_TTF_CAP)   # 写进 DXF 的字高（cap 语义）
    h = t.height                                  # 布局语义（em），定位/步进用
    attribs = {"layer": t.layer, "style": style, "width": t.width_factor,
               "height": h_attr}
    halign = {"left": "LEFT", "center": "CENTER", "right": "RIGHT"}[t.align]
    valign = {"top": "TOP", "middle": "MIDDLE", "bottom": "BOTTOM"}[t.valign]

    if t.vertical:
        # 竖排字心步距 = 布局步距（CAD_V_GROW 已归一为 1.0）。原先乘 1.22
        # 防「CAD 换字体叠字」，但 DXF 字高改按 cap height 写入后墨迹本身
        # 已缩小 30%，再放大步距会把「力学样位置及编号」8 字串撑到 43.9mm、
        # 顶出表头带（2026-11-19 用户实机反馈）。表头块堆叠的高度在
        # layout._head_block_h 按同一系数算，两边保持同步。
        gap = h * t.line_gap * CAD_V_GROW
        n = len(t.text)
        total = n * gap
        y = t.y
        # 注意：上面 valign 已经映射成 "TOP"/"MIDDLE"/"BOTTOM"（大写），
        # 这里必须用 t.valign 判断 —— 2026-11-12 修：原来拿映射后的 valign
        # 去比小写 "middle"，永远不成立，竖排表头一律按「顶端」排，
        # 整串因此下移半个串长（CAD 里「地层代号」等明显偏下、跑出格子）。
        if t.valign == "middle":
            y = t.y - total / 2.0 + gap / 2.0
        elif t.valign == "bottom":
            y = t.y - total + gap / 2.0
        else:
            y = t.y + gap / 2.0
        for i, ch in enumerate(t.text):
            if ch.strip() == "":
                continue
            e = msp.add_text(ch, dxfattribs=attribs)
            e.set_placement((t.x, dy(y + i * gap)), align=TextEntityAlignment.MIDDLE_CENTER)
        return

    align_map = {
        ("left", "top"): TextEntityAlignment.TOP_LEFT,
        ("left", "middle"): TextEntityAlignment.MIDDLE_LEFT,
        ("left", "bottom"): TextEntityAlignment.BOTTOM_LEFT,
        ("center", "top"): TextEntityAlignment.TOP_CENTER,
        ("center", "middle"): TextEntityAlignment.MIDDLE_CENTER,
        ("center", "bottom"): TextEntityAlignment.BOTTOM_CENTER,
        ("right", "top"): TextEntityAlignment.TOP_RIGHT,
        ("right", "middle"): TextEntityAlignment.MIDDLE_RIGHT,
        ("right", "bottom"): TextEntityAlignment.BOTTOM_RIGHT,
    }
    lines = text_lines(t.text)

    # 单行、无字距：沿用原来的对齐写法（保证老图的位置一点都不动）
    if len(lines) <= 1 and not t.track:
        s = lines[0] if lines else ""
        e = msp.add_text(s, dxfattribs=attribs)
        y = t.y
        if valign == "top":
            y = t.y + h * 0.5          # 以字高中线为基准，视觉更稳
        elif valign == "bottom":
            y = t.y - h * 0.5
        key = (t.align, "middle" if t.valign == "middle" else
               ("top" if t.valign == "top" else "bottom"))
        e.set_placement((t.x, dy(y)), align=align_map[key])
        return

    # 多行（整段文字用 \n 分行）/ 带字距（图签、图名下的说明等）：
    # 每行仍然按自己的中线放，align 语义不变；带字距的行按算好的位置放单字，
    # 视觉与「字距摊开」完全一致（CAD 的 TEXT 没有字距属性）。
    for ln, cy in zip(lines, line_centers(t)):
        if t.track:
            w = tracked_width(ln, h, t.track, t.width_factor)
            x0 = {"left": t.x, "center": t.x - w / 2.0,
                  "right": t.x - w}[t.align]
            for ch, off, _cw in tracked_chars(ln, h, t.track, t.width_factor):
                if not ch.strip():
                    continue
                e = msp.add_text(ch, dxfattribs=attribs)
                e.set_placement((x0 + off, dy(cy)),
                                align=TextEntityAlignment.MIDDLE_LEFT)
        else:
            e = msp.add_text(ln, dxfattribs=attribs)
            e.set_placement((t.x, dy(cy)),
                            align=align_map[(t.align, "middle")])


def audit(path: str) -> list:
    """读回 DXF 并做一次审计，返回问题列表（空=通过）"""
    from ezdxf import recover
    doc, auditor = recover.readfile(path)
    return [str(e) for e in auditor.errors] + [str(f) for f in auditor.fixes]
