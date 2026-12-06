# -*- coding: utf-8 -*-
"""
统一图元层：软件内所有图形都先生成 Scene（图元集合），
再由 DXF / 光栅(PNG,PDF) / Qt 三种渲染器消费，保证预览与 CAD 输出完全一致。

坐标系：纸面毫米(mm)，原点为图幅左上角，x 向右，y 向下。
深度 -> y 的换算统一由 layout.mm_per_m() 提供： y = depth * 1000 / 比例尺
所有图元都是"真实可编辑"的线、圆、弧、文字，不依赖任何外部图块或字体文件。
"""
from dataclasses import dataclass, field
from typing import List, Tuple, Iterable, Optional
import math
import os

# 图层名（同时用于 DXF 图层与光栅渲染的线宽/颜色映射）
# 注意：图层名一律用 ASCII —— MapGIS / 老版 CAD 导入 DXF 时中文图层名
# 常因代码页识别不一致而乱码，用英文名可彻底避免（中文只出现在文字内容里）。
L_FRAME = "01_FRAME"
L_TABLE = "02_TABLE"
L_TEXT = "03_TEXT"
L_PATTERN = "04_PATTERN"
L_DATA = "05_DATA"
L_TITLE = "06_TITLE"

LAYER_WIDTH = {
    L_FRAME: 0.50,
    L_TABLE: 0.25,
    L_PATTERN: 0.13,
    L_DATA: 0.25,
    L_TEXT: 0.18,
    L_TITLE: 0.25,
}


@dataclass
class Line:
    x1: float
    y1: float
    x2: float
    y2: float
    layer: str = L_TABLE
    width: float = 0.0
    dashed: bool = False
    # mapgis=False：只画在 DXF / PNG / PDF 里，不进 MapGIS 导出
    # （RQD 剖面的斜线填充就是这样：图上要斜线，MapGIS 的区里不填任何图案）
    mapgis: bool = True


@dataclass
class Poly:
    points: List[Tuple[float, float]]
    layer: str = L_TABLE
    width: float = 0.0
    closed: bool = False
    dashed: bool = False
    mapgis: bool = True


@dataclass
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float
    layer: str = L_TABLE
    width: float = 0.0


@dataclass
class Circle:
    cx: float
    cy: float
    r: float
    layer: str = L_PATTERN
    width: float = 0.0


@dataclass
class Arc:
    cx: float
    cy: float
    r: float
    start: float   # 角度，度，数学坐标系(逆时针)
    end: float
    layer: str = L_PATTERN
    width: float = 0.0


@dataclass
class Text:
    x: float
    y: float
    text: str
    height: float = 2.5
    layer: str = L_TEXT
    align: str = "left"     # left | center | right
    valign: str = "top"     # top | middle | bottom （y 的基准）
    vertical: bool = False  # 竖排：每个汉字正立、逐字向下排列
    line_gap: float = 1.18  # 竖排字距系数 / 横排行距系数
    bold: bool = False
    width_factor: float = 1.0
    # 字距（mm）：>0 时同一行字被拉开，但**仍然是一个文字对象**。
    # 2026-11-12 用户要求：图签里的名字 / 图名下的说明不许被拆成一个个单字，
    # 而排版又必须保持「两端对齐 / 均匀铺满」的观感 —— 靠字距而不是拆图元实现。
    track: float = 0.0
    # MapGIS 专用：汉字字体号（1 = 宋体 / 3 = 黑体）。None → 用全局 FONT_CODE。
    # 用户 2026-11-13 指定图签里不同格子用不同字体（如抬头图名用黑体、其余用宋体）。
    font_code: int = None
    # MapGIS 专用：字宽（mm），直接写进 MapGIS 点记录的「字宽」字段。
    # None → 沿用旧逻辑按实测平均字宽填（字形不被拉宽）；指定后字符按该宽度排。
    char_w: float = None
    # MapGIS 专用：True 表示这段文字导出成 type=5「版面」点（整段一个文本框）。
    # 用户 2026-11-13：描述列「仍用原来的版面输入格式」——不折行、不缩字、
    # 不拆注记，把原始整段交给 MapGIS 版面框，按版面宽自动排，写不下由版面容纳。
    # 仅 MapGIS 导出读取；DXF / PDF / PNG 一律忽略，排版完全不受影响。
    mgis_layout: bool = False
    # 版面点用的【原始整段文字】（未经自动折行/缩字）。None → 用 text。
    mgis_raw: str = None
    # 版面点【左上角】定位（图面 mm，y 向下）；render_mapgis 会转成 MapGIS 的 Y 向上。
    # 2026-11-13 起左上角按「整块文字在描述格内上下左右居中」算出，不再是格顶左。
    # None → 退回到 t.x / t.y。
    mgis_lx: float = None
    mgis_ly: float = None
    # 版面点【自适应四项】：横向间隔 / 纵向间隔 / 版面宽 / 版面高。
    # 用户 2026-11-13：这四项按每层描述格实际尺寸与文字行数算，不再固定
    # 0.2 / 0.5 / 80 / 10；其余参数（字高3 字宽3 字体1 西文0 角度0 正体
    # 横排 颜色1 图层0 整段 type=5）一律不动。
    # None → render_mapgis 用截图基准值兜底。
    mgis_lw: float = None      # 版面宽
    mgis_lh: float = None      # 版面高
    mgis_track: float = None   # 横向间隔（字间距）
    mgis_gap: float = None     # 纵向间隔（行距）
    mgis_rows: int = None      # 按版面宽折出的行数（自检复核用）
    # 描述格中心（图面 mm，y 向下）：自检用来验证文字块确实在格内居中。
    mgis_cx: float = None
    mgis_cy: float = None
    # MapGIS 专用：普通注记点的「横向间隔 / 字间距」覆盖值（写进 .wt +41）。
    # 用户 2026-11-13：图签里两个字的文字间隔改为 10，且只在 MapGIS 文件里
    # 生效；预览 / DXF / PDF / PNG 仍按 track 原值排版，不受影响。
    mgis_note_track: float = None
    # MapGIS 专用：点注记字高覆盖（写进 .wt 的「字高」字段）。None → 用 height。
    # 用户 2026-11-16：MapGIS 表头文字按桌面参考工程统一成 3.5mm，只在 .wt
    # 生效；预览 / DXF / PDF / PNG 仍按 height 原值排版，不受影响。
    mgis_h: float = None
    # MapGIS 专用：点注记在 MapGIS 坐标系里的纵向微调（mm，正=上移）。
    # 用户 2026-11-17：表头文字要对齐桌面参考工程《32.ZK102水文柱状图》的
    # 相对位置 —— 我们的表头带比参考矮（44mm vs ~62mm），居中排版后表头字
    # 整体偏低 6~13mm。这里只改 .wt 的注记定位点；预览 / DXF / PDF / PNG
    # 完全忽略，排版不变。None → 不偏移。
    mgis_dy: float = None


@dataclass
class SolidTri:
    """实心三角形，用于力学样标记、箭头等"""
    p1: Tuple[float, float]
    p2: Tuple[float, float]
    p3: Tuple[float, float]
    layer: str = L_DATA


Primitive = object


@dataclass
class Region:
    """面要素（区）：只用于 MapGIS 导出。

    DXF / PNG / PDF 照旧由各自的线图元出图（轮廓线在 Scene.prims 里本来就画了），
    这里额外记一份闭合多边形，让 MapGIS 的 .wp 区文件拿到真正的"面"。
    约定：不填任何花纹、不填色，只有轮廓线（与用户 2026-11-12 的要求一致）。
    """
    points: List[Tuple[float, float]]
    layer: str = L_DATA
    width: float = 0.2


@dataclass
class Scene:
    width: float = 0.0     # 图幅宽 mm
    height: float = 0.0    # 图幅高 mm
    prims: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    regions: list = field(default_factory=list)   # 面要素（MapGIS 区文件用）

    def add(self, *items):
        for it in items:
            self.prims.append(it)
        return self

    def line(self, x1, y1, x2, y2, layer=L_TABLE, width=0.0, dashed=False,
             mapgis=True):
        # 返回新建的 Line 图元本身（2026-11-18：分数结构要在线上打组标签）
        it = Line(x1, y1, x2, y2, layer, width, dashed, mapgis)
        self.prims.append(it)
        return it

    def rect(self, x0, y0, x1, y1, layer=L_TABLE, width=0.0):
        return self.add(Rect(x0, y0, x1, y1, layer, width))

    def text(self, x, y, s, height=2.5, layer=L_TEXT, align="left",
             valign="top", vertical=False, bold=False, width_factor=1.0,
             line_gap=1.18, track=0.0, font_code=None, char_w=None,
             mgis_layout=False, mgis_raw=None, mgis_lx=None, mgis_ly=None,
             mgis_lw=None, mgis_lh=None, mgis_track=None, mgis_gap=None,
                             mgis_rows=None, mgis_cx=None, mgis_cy=None,
                             mgis_note_track=None, mgis_h=None, mgis_dy=None):
        # 返回新建的 Text 图元本身（2026-11-18：分数分子/分母要在其上打组标签）
        it = Text(x, y, str(s), height, layer, align, valign,
                  vertical, line_gap, bold, width_factor, track,
                  font_code, char_w, mgis_layout, mgis_raw,
                  mgis_lx, mgis_ly, mgis_lw, mgis_lh,
                  mgis_track, mgis_gap, mgis_rows, mgis_cx,
                  mgis_cy, mgis_note_track, mgis_h, mgis_dy)
        self.prims.append(it)
        return it

    def poly(self, points, layer=L_TABLE, width=0.0, closed=False, dashed=False,
             mapgis=True):
        return self.add(Poly(list(points), layer, width, closed, dashed, mapgis))

    def circle(self, cx, cy, r, layer=L_PATTERN, width=0.0):
        return self.add(Circle(cx, cy, r, layer, width))

    def arc(self, cx, cy, r, a0, a1, layer=L_PATTERN, width=0.0):
        return self.add(Arc(cx, cy, r, a0, a1, layer, width))

    def tri(self, p1, p2, p3, layer=L_DATA):
        return self.add(SolidTri(p1, p2, p3, layer))

    def region(self, points, layer=L_DATA, width=0.2):
        """登记一个面（区）：只影响 MapGIS 导出，不改变 DXF / 预览。"""
        pts = [(float(x), float(y)) for x, y in points]
        if len(pts) >= 3:
            if pts[0] != pts[-1]:
                pts.append(pts[0])
            self.regions.append(Region(pts, layer, width))
        return self


# ---------------------------------------------------------------- 文本度量
def is_wide(ch: str) -> bool:
    """CJK / 全角字符按一个字宽计"""
    o = ord(ch)
    return (0x1100 <= o <= 0x115F or 0x2E80 <= o <= 0xA4CF
            or 0xAC00 <= o <= 0xD7A3 or 0xF900 <= o <= 0xFAFF
            or 0xFE10 <= o <= 0xFE19 or 0xFE30 <= o <= 0xFE6F
            or 0xFF00 <= o <= 0xFF60 or 0xFFE0 <= o <= 0xFFE6)


def char_width(ch: str, h: float, wf: float = 1.0) -> float:
    return h * wf * (1.0 if is_wide(ch) else 0.55)


def text_width(s: str, h: float, wf: float = 1.0) -> float:
    return sum(char_width(c, h, wf) for c in s)


# ------------------------------------------------------- 真实出图字宽度量
# 出图字体是黑体 simhei.ttf（光栅渲染与 DXF 的 HZ 样式共用同一套字形）。
# 它的西文字形宽 0.5em，但 φ/α/γ/℃/…/±/×/°/①/‰ 等地质描述常用符号
# 在黑体里其实是【全角 1em】。老的粗模型「CJK=1.0、其余=0.55」把这些
# 符号低估近一半，按估算宽度折行后实际画出来就会顶出描述列。
# 这里直接按真实字体测量每个字符的宽度比例，结果缓存，折行/截断都用它。
_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)
_RATIO_CACHE: dict = {}
_FONT_1000 = None
_FONT_TRIED = False


def _measure_font():
    """取 1000px 的出图字体，只加载一次；没有 Pillow / 字体时返回 None。"""
    global _FONT_1000, _FONT_TRIED
    if _FONT_TRIED:
        return _FONT_1000
    _FONT_TRIED = True
    try:
        from PIL import ImageFont
        for p in _FONT_CANDIDATES:
            if os.path.exists(p):
                _FONT_1000 = ImageFont.truetype(p, 1000)
                break
    except Exception:
        _FONT_1000 = None
    return _FONT_1000


def char_ratio(ch: str) -> float:
    """单个字符在真实出图字体里的宽度 ÷ 字高（带缓存）。"""
    r = _RATIO_CACHE.get(ch)
    if r is not None:
        return r
    f = _measure_font()
    if f is None:
        r = 1.0 if is_wide(ch) else 0.55
    else:
        try:
            r = max(0.0, f.getlength(ch) / 1000.0)
        except Exception:
            r = 1.0 if is_wide(ch) else 0.55
    _RATIO_CACHE[ch] = r
    return r


def measured_width(s: str, h: float, wf: float = 1.0) -> float:
    """按真实出图字体算文字宽度（mm），用于自动折行与截断判定。"""
    return sum(char_ratio(c) * h * wf for c in str(s))


# ------------------------------------------------------- 整段文字（字距 / 多行）
# 2026-11-12 用户反复强调：「不管文本被改成几排，它仍然和前面是一个整体」，
# 「图签里的名字不许被打段」。所以一个 Text 就是**一个文字对象**：
#   · 字距用 track 表达（MapGIS 的注记本来就有「字间距」字段，不用拆字）；
#   · 换行用 \n 表达（MapGIS 写成 type=5 的「文本/版面」，整段仍然选得中）。
# 三个渲染器都从这里取同一套几何，保证预览 = DXF = MapGIS。
_INK_RATIO = 0.93          # 黑体以 middle 锚点绘制时 墨迹高 / 字高
# 竖排字距在 DXF 里的系数。曾经设 1.22（CAD 换字体后字身撑大、预留防叠字）；
# 2026-11-19 起 DXF 字高改按 cap height（CAD_TTF_CAP=0.688）写入，CAD 里的
# 墨迹本来就比布局字高小 30%，再放大字距只会把 8 字竖排串撑到 43.9mm——
# 顶出 44mm 的表头带（用户实机反馈「力学样位置及编号超出框」）。
# 现在归一为 1.0：DXF 竖排字心步距 = 布局步距，与预览 / MapGIS 一致；
# 最小步距 4.5mm 仍大于替换字体后的墨迹高（0.688×1.25≈0.86×字高），
# 不会叠字。三个渲染器共用：render_dxf 按它放字距，layout 按它给竖排块占位。
CAD_V_GROW = 1.0


def text_lines(s) -> List[str]:
    """按 \\n 拆行（忽略 \\r、去掉纯空行）。"""
    return [ln for ln in str(s or "").replace("\r", "").split("\n")
            if ln.strip()]


def line_step(t: "Text") -> float:
    """行距（mm）= 字高 × 行距系数。"""
    return max(0.2, float(t.height)) * float(t.line_gap or 1.18)


def line_centers(t: "Text") -> List[float]:
    """每行文字的**垂直中线** y（图面 mm，y 向下），按 align/valign 语义定位。"""
    lines = text_lines(t.text)
    n = max(1, len(lines))
    h = max(0.2, float(t.height))
    step = line_step(t)
    ink = h * _INK_RATIO
    total = (n - 1) * step + ink
    if t.valign == "middle":
        y0 = float(t.y) - total / 2.0 + ink / 2.0
    elif t.valign == "bottom":
        y0 = float(t.y) - total + ink / 2.0
    else:                                     # top
        y0 = float(t.y) + ink / 2.0
    return [y0 + i * step for i in range(n)]


def tracked_width(s: str, h: float, track: float = 0.0,
                  wf: float = 1.0) -> float:
    """整行宽度 = 各字宽度之和 + 字距 × (字数 − 1)"""
    s = str(s or "")
    if not s:
        return 0.0
    return measured_width(s, h, wf) + float(track or 0.0) * (len(s) - 1)


# ------------------------------------------------------------------ MapGIS 字宽模型
# 2026-11-19：MapGIS 里汉字 / 全角符号按【字宽】排（一个全角字），
# ASCII（数字 / 字母 / 冒号 / 空格 / 半角符号）按**半角**排（半个字宽）。
# 以前一律按「字宽 × 字数」算全角，凡带 ASCII 的注记（标题、比例尺、日期、
# 坐标、分数）宽度都被高估一大截 → 按它反推的居中定位整体偏移。
# 实测依据见 render_mapgis.py 顶部的说明（参考工程 .WT + JPG 像素标定）。
def is_fullwidth(ch: str) -> bool:
    """这个字符在 MapGIS 里是否按全角（= 字宽）排。"""
    o = ord(ch)
    if o < 0x1100:
        return False
    return (0x1100 <= o <= 0x115F or 0x2E80 <= o <= 0x303E
            or 0x3041 <= o <= 0x33FF or 0x3400 <= o <= 0x4DBF
            or 0x4E00 <= o <= 0x9FFF or 0xA000 <= o <= 0xA4CF
            or 0xAC00 <= o <= 0xD7A3 or 0xF900 <= o <= 0xFAFF
            or 0xFE10 <= o <= 0xFE19 or 0xFE30 <= o <= 0xFE6F
            or 0xFF00 <= o <= 0xFF60 or 0xFFE0 <= o <= 0xFFE6)


def mgis_text_width(s: str, h: float, w=None, track: float = 0.0) -> float:
    """一条注记在 MapGIS 里的**实际外廓宽**（mm）。

    汉字 / 全角符号 = 字宽 w；ASCII = 字宽的一半 w/2；相邻字符之间加字间距。
    ``w`` 缺省时用字高当基准（MapGIS 的字宽字段缺省等于字高）。
    """
    s = str(s or "")
    if not s:
        return 0.0
    ww = float(w) if w else float(h)
    tot = 0.0
    for ch in s:
        tot += ww if is_fullwidth(ch) else ww / 2.0
    return tot + float(track or 0.0) * (len(s) - 1)


def mgis_em_count(s: str) -> float:
    """一行文字占多少个「全角字位」（ASCII 记 0.5 个）。"""
    t = 0.0
    for ch in str(s or ""):
        t += 1.0 if is_fullwidth(ch) else 0.5
    return t


def mgis_char_width(ch: str, w: float) -> float:
    """单个字符在 MapGIS「字宽」体系里占的宽度（ASCII 记半个字宽）。"""
    return float(w) if is_fullwidth(ch) else float(w) / 2.0


def tracked_chars(s: str, h: float, track: float = 0.0,
                  wf: float = 1.0) -> List[Tuple[str, float, float]]:
    """逐字 (字, 左端相对偏移, 字宽)：DXF / PNG 用它在**不拆图元**的前提下
    还原字距（CAD 的 TEXT 没有字距属性，只能按算好的位置放一个字串；
    真正"一个对象"的诉求由 MapGIS 的注记字间距字段满足）。"""
    out: List[Tuple[str, float, float]] = []
    x = 0.0
    for ch in str(s or ""):
        w = measured_width(ch, h, wf)
        out.append((ch, x, w))
        x += w + float(track or 0.0)
    return out


def text_extent(t: "Text") -> Tuple[float, float, float, float]:
    """整段文字的包围盒 (x0, y0, x1, y1)（图面 mm，y 向下）。"""
    lines = text_lines(t.text)
    h = max(0.2, float(t.height))
    ys = line_centers(t)
    if not lines:
        return (float(t.x), float(t.y), float(t.x), float(t.y))
    ws = [tracked_width(ln, h, t.track, t.width_factor) for ln in lines]
    wmax = max(ws) if ws else 0.0
    if t.align == "center":
        x0 = float(t.x) - wmax / 2.0
    elif t.align == "right":
        x0 = float(t.x) - wmax
    else:
        x0 = float(t.x)
    return (x0, ys[0] - h / 2.0, x0 + wmax, ys[-1] + h / 2.0)



# 不可拆分的字符：数字、拉丁字母、常见单位符号。
# 连续出现时当作一个整体（token），换行时不从中间劈开，
# 避免出现 "φ110" 被拆成 "φ" / "110"、"RQD" 被拆成 "RQ" / "D" 这类错误。
_NOWRAP = set("0123456789"
              "abcdefghijklmnopqrstuvwxyz"
              "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
              ".-+%/°%‰φΦ℃()（）[]")


def _tokenize(s: str) -> List[str]:
    """把一行文字切成不可再拆的单元：连续 ASCII/符号成组，中文逐字。"""
    out: List[str] = []
    buf = ""
    for ch in s:
        if ch in _NOWRAP:
            buf += ch
        else:
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
    if buf:
        out.append(buf)
    return out


def wrap_text(s: str, max_w: float, h: float, wf: float = 1.0,
              measure=None) -> List[str]:
    """按字宽自动折行：中文逐字断行，数字/英文/单位整体不拆开。

    measure(txt, h, wf) 可注入真实字体度量（见 measured_width）；
    不传时沿用原来的估算模型，保证其它模块的既有排法不受影响。
    """
    if not s:
        return []
    width = measure or text_width
    out: List[str] = []
    for raw in str(s).replace("\r", "").split("\n"):
        if raw == "":
            out.append("")
            continue
        cur, cur_w = "", 0.0
        for tok in _tokenize(raw):
            tw = width(tok, h, wf)
            if tw > max_w:                       # 单词本身比整行还宽 -> 退化为逐字
                for ch in tok:
                    w = width(ch, h, wf)
                    if cur_w + w > max_w and cur:
                        out.append(cur.rstrip())
                        cur, cur_w = ch, w
                    else:
                        cur += ch
                        cur_w += w
                continue
            if cur_w + tw > max_w and cur.strip():
                out.append(cur.rstrip())
                # 行首空格丢弃
                cur = tok.lstrip(" ") if tok.strip() == "" else tok
                cur_w = width(cur, h, wf)
            else:
                cur += tok
                cur_w += tw
        if cur.strip():
            out.append(cur.rstrip())
    return out


def clip_line(x1, y1, x2, y2, x0, y0, x3, y3):
    """Liang-Barsky 线段矩形裁剪，返回 (ax,ay,bx,by) 或 None。"""
    dx, dy = x2 - x1, y2 - y1
    p = [-dx, dx, -dy, dy]
    q = [x1 - x0, x3 - x1, y1 - y0, y3 - y1]
    t0, t1 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-12:
            if qi < 0:
                return None
            continue
        r = qi / pi
        if pi < 0:
            if r > t1:
                return None
            t0 = max(t0, r)
        else:
            if r < t0:
                return None
            t1 = min(t1, r)
    if t0 > t1:
        return None
    return (x1 + t0 * dx, y1 + t0 * dy, x1 + t1 * dx, y1 + t1 * dy)


def dashed_segments(x1, y1, x2, y2, dash=2.0, gap=1.2):
    """把线段拆成虚线段（用于光栅渲染与不依赖线型的 CAD 兼容输出）"""
    L = math.hypot(x2 - x1, y2 - y1)
    if L < 1e-9:
        return []
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    segs, t = [], 0.0
    while t < L:
        e = min(t + dash, L)
        segs.append((x1 + ux * t, y1 + uy * t, x1 + ux * e, y1 + uy * e))
        t = e + gap
    return segs
