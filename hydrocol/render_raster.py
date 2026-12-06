# -*- coding: utf-8 -*-
"""光栅渲染器：把 Scene 画成 PIL 图像，用于软件内预览、导出 PNG 与 PDF。
与 DXF 共用同一套图元，所以预览所见即导出所得。
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from .prims import (Scene, Line, Poly, Rect, Circle, Arc, Text, SolidTri,
                    dashed_segments, text_lines, line_centers,
                    tracked_width, tracked_chars, mgis_char_width)

_BLACK = (0, 0, 0)
_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\simhei.ttf",     # 黑体 —— 与参考图字型一致，优先
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simkai.ttf",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]
_font_path: Optional[str] = None
_font_cache: Dict[int, ImageFont.FreeTypeFont] = {}


def _get_font_path() -> Optional[str]:
    global _font_path
    if _font_path is not None:
        return _font_path
    for p in _FONT_CANDIDATES:
        if os.path.exists(p):
            _font_path = p
            return p
    _font_path = ""
    return None


def _font(px: int):
    px = max(1, int(round(px)))
    if px in _font_cache:
        return _font_cache[px]
    p = _get_font_path()
    if p:
        try:
            f = ImageFont.truetype(p, px)
        except Exception:
            f = ImageFont.load_default()
    else:
        f = ImageFont.load_default()
    _font_cache[px] = f
    return f


def render_image(scene: Scene, px_per_mm: float = 2.4, supersample: int = 2,
                 margin_mm: float = 0.0, progress=None) -> Image.Image:
    """渲染为 PIL 图像（白底黑线）。supersample 越大越平滑但越慢。"""
    ss = max(1, int(supersample))
    s = px_per_mm * ss
    W = int(round((scene.width + 2 * margin_mm) * s))
    H = int(round((scene.height + 2 * margin_mm) * s))
    img = Image.new("RGB", (max(1, W), max(1, H)), "white")
    d = ImageDraw.Draw(img)
    off = margin_mm * s

    def X(x):
        return off + x * s

    def Y(y):
        return off + y * s

    def lw(mm):
        return max(1, int(round((mm or 0.18) * s)))

    n_prim = max(1, len(scene.prims))
    for i_prim, prim in enumerate(scene.prims):
        if progress and i_prim % 80 == 0:
            try:
                progress(i_prim / n_prim)
            except Exception:
                pass
        if isinstance(prim, Line):
            w = lw(prim.width)
            if prim.dashed:
                for a, b, c, e in dashed_segments(prim.x1, prim.y1, prim.x2,
                                                  prim.y2, dash=1.8, gap=1.1):
                    d.line([X(a), Y(b), X(c), Y(e)], fill=_BLACK, width=w)
            else:
                d.line([X(prim.x1), Y(prim.y1), X(prim.x2), Y(prim.y2)],
                       fill=_BLACK, width=w)

        elif isinstance(prim, Poly):
            pts = [(X(x), Y(y)) for x, y in prim.points]
            if len(pts) < 2:
                continue
            w = lw(prim.width)
            if prim.dashed:
                for i in range(len(pts) - 1):
                    for a, b, c, e in dashed_segments(pts[i][0] / s, pts[i][1] / s,
                                                      pts[i + 1][0] / s,
                                                      pts[i + 1][1] / s):
                        d.line([X(a), Y(b), X(c), Y(e)], fill=_BLACK, width=w)
            else:
                if prim.closed and len(pts) > 2:
                    pts = pts + [pts[0]]
                d.line(pts, fill=_BLACK, width=w, joint="curve")

        elif isinstance(prim, Rect):
            d.rectangle([X(prim.x0), Y(prim.y0), X(prim.x1), Y(prim.y1)],
                        outline=_BLACK, width=lw(prim.width))

        elif isinstance(prim, Circle):
            r = prim.r * s
            d.ellipse([X(prim.cx) - r, Y(prim.cy) - r,
                       X(prim.cx) + r, Y(prim.cy) + r],
                      outline=_BLACK, width=lw(prim.width))

        elif isinstance(prim, Arc):
            box = [X(prim.cx - prim.r), Y(prim.cy - prim.r),
                   X(prim.cx + prim.r), Y(prim.cy + prim.r)]
            d.arc(box, start=-prim.end, end=-prim.start, fill=_BLACK,
                  width=lw(prim.width))

        elif isinstance(prim, SolidTri):
            d.polygon([(X(prim.p1[0]), Y(prim.p1[1])),
                       (X(prim.p2[0]), Y(prim.p2[1])),
                       (X(prim.p3[0]), Y(prim.p3[1]))], fill=_BLACK)

        elif isinstance(prim, Text):
            _draw_text(d, prim, X, Y, s)

    if ss > 1:
        img = img.resize((max(1, W // ss), max(1, H // ss)), Image.LANCZOS)
    return img


def _draw_text(d: ImageDraw.ImageDraw, t: Text, X, Y, s):
    txt = str(t.text)
    if not txt.strip():
        return
    # 向下取整：像素字号绝不能向上舍入，否则实际字高会超过标称字高。
    # 界面缩到最小倍率（ppm≈0.38、s≈0.76）时，h=2.5mm 只有 1.9px，
    # 若强制下限 2px 就等于把字放大到 2.63mm，自动排好的描述会顶出列线。
    # 宁可画成 1px 的细字（该倍率下本就只看整体布局），也不能越界。
    px = max(1, int(t.height * s))
    font = _font(px)
    # 参考图里的图名是粗黑体。PIL 没有中文粗体文件时，用描边加粗笔画，
    # 字心位置与排版宽度都不变，DXF 里仍由 simhei 黑体兜底。
    ink = {"fill": _BLACK}
    if t.bold:
        ink = {"fill": _BLACK,
               # 中文笔画密，描边最多 2px；再粗就糊成一团（照参考图只需略加重）
               "stroke_width": max(1, min(2, int(round(px * 0.035)))),
               "stroke_fill": _BLACK}
    # 2026-11-18 用户反复反馈「导出的 MapGIS 与预览不一致 / 某些文本错位」。
    # 根因：MapGIS 点注记按【字宽字段 char_w】排字，而预览一直按雅黑真实
    # 字形宽度排。信息栏是「标签+值」横向拼接，标签两边字宽不同会累积偏移，
    # 值就整体错位。这里对显式指定了 char_w 的横排文字，预览也按
    # MapGIS 的字宽规则落字，做到预览所见 = MapGIS 所得。
    # 未指定 char_w 的（描述正文等）保持原真实字宽渲染不变。
    #
    # 2026-11-19：MapGIS 里 **ASCII 是半角**（= 字宽/2），汉字才是整个字宽。
    # 以前预览把 ASCII 也按整个字宽排，第三列的「/122.6/884.32/」这类
    # 数字串按 14 个全角字宽算（49mm），整串冲出 15mm 宽的列、压到邻列去
    # （用户反馈「第三列的 /xxx/xxxx/ 跑到其他位置」）。现在按半角排，
    # 与 MapGIS 完全一致，数字串宽 10.5mm，稳稳落在本列内。
    _cw = getattr(t, "char_w", None)
    if _cw and not t.vertical and t.align in ("left", "center", "right"):
        cw = float(_cw)
        trk = float(t.mgis_note_track if getattr(t, "mgis_note_track", None) is not None
                    else (t.track or 0.0))
        widths = [mgis_char_width(ch, cw) for ch in txt]
        total = sum(widths) + trk * max(0, len(txt) - 1)
        if t.align == "center":
            x_left = t.x - total / 2.0
        elif t.align == "right":
            x_left = t.x - total
        else:
            x_left = t.x
        for ch, wch in zip(txt, widths):
            if ch.strip():
                d.text((X(x_left + wch / 2.0), Y(t.y)), ch, font=font,
                       anchor="mm", **ink)
            x_left += wch + trk
        return
    if t.vertical:
        gap = t.height * t.line_gap
        n = len(txt)
        total = n * gap
        y = t.y
        if t.valign == "middle":
            y = t.y - total / 2.0 + gap / 2.0
        elif t.valign == "bottom":
            y = t.y - total + gap / 2.0
        else:
            y = t.y + gap / 2.0
        for i, ch in enumerate(txt):
            if not ch.strip():
                continue
            d.text((X(t.x), Y(y + i * gap)), ch, font=font, anchor="mm", **ink)
        return

    anchor_l = {"left": "l", "center": "m", "right": "r"}[t.align]
    anchor = anchor_l + {"top": "a", "middle": "m", "bottom": "d"}[t.valign]
    lines = text_lines(txt)

    # 单行、无字距：一次画完（与原来完全一致）
    if len(lines) <= 1 and not t.track:
        d.text((X(t.x), Y(t.y)), lines[0] if lines else txt, font=font,
               anchor=anchor, **ink)
        return

    # 多行（整段文字用 \n 分行）/ 带字距：逐行、逐字落点
    for ln, cy in zip(lines, line_centers(t)):
        if t.track:
            w = tracked_width(ln, t.height, t.track, t.width_factor)
            x0 = {"left": t.x, "center": t.x - w / 2.0,
                  "right": t.x - w}[t.align]
            for ch, off, _cw in tracked_chars(ln, t.height, t.track,
                                              t.width_factor):
                if not ch.strip():
                    continue
                d.text((X(x0 + off), Y(cy)), ch, font=font, anchor="lm",
                       **ink)
        else:
            d.text((X(t.x), Y(cy)), ln, font=font, anchor=anchor_l + "m",
                   **ink)


def _ss_for(scene: Scene, px_per_mm: float) -> int:
    """大图不做超采样，避免几十兆像素的中间位图"""
    return 1 if px_per_mm * max(scene.height, scene.width) > 6000 else 2


def to_png(scene: Scene, path: str, px_per_mm: float = 10.0,
           progress=None) -> str:
    """导出 PNG：写入真实分辨率(DPI)，保证 1:1 打印时 10mm 就是 2m"""
    img = render_image(scene, px_per_mm=px_per_mm,
                       supersample=_ss_for(scene, px_per_mm), margin_mm=0.0,
                       progress=progress)
    if progress:
        try:
            progress(0.95)
        except Exception:
            pass
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    dpi = px_per_mm * 25.4
    img.save(path, "PNG", dpi=(dpi, dpi))
    return path


def to_pdf(scene: Scene, path: str, px_per_mm: float = 10.0,
           progress=None) -> str:
    """导出单页 PDF，页面尺寸 = 图幅真实尺寸（mm），1:1 打印即得图纸比例"""
    img = render_image(scene, px_per_mm=px_per_mm,
                       supersample=_ss_for(scene, px_per_mm), margin_mm=0.0,
                       progress=progress)
    if progress:
        try:
            progress(0.95)
        except Exception:
            pass
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    dpi = px_per_mm * 25.4
    img.save(path, "PDF", resolution=float(dpi))
    return path
