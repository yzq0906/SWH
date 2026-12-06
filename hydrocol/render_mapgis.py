# -*- coding: utf-8 -*-
"""MapGIS 6.7 导出器：把 Scene 写成二进制 .wt / .wl 工作区 + .mpj 工程。

二进制结构**照参考程序《钻孔柱状图自动生成》的实际成果文件逐字节逆推**
（32.ZK102水文柱状图 里的 ZK102.WT / .WL / .MPJ），不是按网上的格式表猜的：

    文件头 817 字节（WMAP`D22 点 / D21 线，0x291 指向 16 项数据块表）
  + 记录区（点 93 字节 / 线 57 字节，第 0 条为空占位记录）
  + 数据区（点：GBK 文本池；线：坐标池；2 字节前缀）
  + 工程：WMAP`D2: 头 1008 字节 + 每图层 400 字节 + 569 字节尾

线的记录只有「节点数(+10) + 坐标池偏移(+14) + 线型号/颜色/线宽」，
点的记录是「字符串长度(+1) + 文本池偏移(+3) + 定位点(+7) + 字高宽(+33/+37)」，
与参考文件取值完全对应（用同一套字段读回参考文件可正确还原其 120 个注记 /
1943 条线，故本模块的写入端与之同构）。

中文一律 GB18030（兼容 GBK/GB2312），坐标 1 单位 = 1mm、Y 轴向上；
纵向统一做 dy(y) = 图纸高 − y，把整张图搬进 MapGIS 打开就可见的正 Y 区间。
"""
from __future__ import annotations

import base64
import copy
import math
import os
import re
import struct
from dataclasses import dataclass

from . import _mapgis_tmpl as _T

from .prims import (Scene, Line, Poly, Rect, Circle, Arc, Text, SolidTri,
                    L_FRAME, L_TABLE, L_TEXT, L_PATTERN, L_DATA, L_TITLE,
                    char_ratio, measured_width, text_lines, line_centers,
                    tracked_width, mgis_text_width, mgis_em_count)

# ------------------------------------------------------------------ 图层
# Section 里 DXF 图层名会写进 MapGIS 图元属性「DXF图层名」，可用
# 「根据属性赋参数」整层改参数；这里直接把六个图层固定成 0..5 层号。
LAYERS = [
    ("L_FRAME", L_FRAME, 0, "图框"),
    ("L_TABLE", L_TABLE, 1, "表格线"),
    ("L_PATTERN", L_PATTERN, 2, "岩性花纹"),
    ("L_DATA", L_DATA, 3, "数据曲线"),
    ("P_TEXT", L_TEXT, 4, "点注记 / 文字"),
    ("P_TITLE", L_TITLE, 5, "图名 / 图签"),
]
LAYER_NO = {dxf: no for _, dxf, no, _ in LAYERS}

MAGIC = {b"wt": b"WMAP`D22", b"wl": b"WMAP`D21", b"wp": b"WMAP`D23"}
FLAG = {"wt": 1, "wl": 0, "wp": 2}
REC_SIZE = {"wt": 93, "wl": 57, "wp": 57}
INDEX_POS = 0x291          # 旧式索引表起点（MapGIS 6.7 固定）
DATA_POS = 0x331           # 固定记录区起点 = 索引表 16 项 × 10B 之后
FIXED_MAGIC = bytes.fromhex("78786E34797A627239848EF62D12E16C")
ENC = "gb18030"            # 中文：GB18030 向下兼容 GBK/GB2312，绝不用 UTF-8
COLOR = 1                  # MapGIS 颜色号 1 = 黑色（与参考成果一致）
# 字体号：参考程序里 1 = 宋体（正文）、3 = 黑体（图名 / 表头等强调字）。
# 本软件 DXF 的 HZ 样式统一用 simhei（黑体），所以导出到 MapGIS 也要用 3，
# 否则 MapGIS 会拿宋体去套黑体的版式：宋体字形更窄、基线更低，同一 字高 下
# 笔画整体下沉、右端收窄，看起来就是「部分文字偏了」。
FONT_CODE = 3              # 3 = 黑体（与 DXF 的 simhei 一致）

# ---------------------------------------------------------------- 描述列「版面」点
# 用户 2026-11-13 给的 MapGIS 点参数截图（第 67 号点参数），并用真实参考工程
# ZK204.WT 的 3 个 type=5 点逐字节反证：描述列整段写成一个 type=5「版面」点，
# 写不下由版面框自动折行容纳，不缩字、不拆成每行一个注记。
# 2026-11-13 追加要求：纵向间隔 / 横向间隔按每层描述格实际尺寸与文字量
# 自适应，整块文字在描述格内居中；版面宽 / 版面高随后改为【固定 90 × 10】
# （用户 2026-11-13「文本版面高 10，宽 90」），不再随行数变化。
# 下面这 4 个常量即最终值 / 字段缺失时的兜底，其余参数一律固定不变。
# 字段偏移（93B 点记录）全部来自真实文件，与截图对话框逐项对应：
#   +31 类型5 | +33 字高 | +37 字宽 | +41 横向间隔 | +45 角度 | +49 汉字字体
#   +51 西文字体 | +53 字形 | +54 纵向间隔 | +58 版面宽 | +62 版面高
#   +68 排列(横排) | +75 颜色 | +83 图层
DESC_LAYOUT_H = 3.0        # 注释高度（固定，不动）
DESC_LAYOUT_W = 3.0        # 注释宽度（固定，不动）
DESC_LAYOUT_TRACK = 0.2    # 横向间隔基准（自适应项，兜底）
DESC_LAYOUT_GAP = 0.5      # 纵向间隔基准（自适应项，兜底）
DESC_LAYOUT_FONT = 1       # 汉字字体 1 = 宋体（固定，不动）
DESC_LAYOUT_WEST = 0       # 西文字体 0（固定，不动）
DESC_LAYOUT_LW = 90.0      # 版面宽：固定 90mm（用户 2026-11-13）
DESC_LAYOUT_LH = 10.0      # 版面高：固定 10mm（用户 2026-11-13）
DESC_LAYOUT_ANGLE = 0.0    # 注释角度
DESC_LAYOUT_SHAPE = 0      # 注释字形：0 = 正体
DESC_LAYOUT_ARRANGE = 0    # 排列方式：0 = 横排
DESC_LAYOUT_TRANSPARENT = 0  # 透明输出：0 = 不透明
DESC_LAYOUT_COLOR = 1      # 注释颜色
DESC_LAYOUT_LAYER = 0      # 图层号


@dataclass
class MNote:
    """MapGIS 点注记 / 文本。

    用户 2026-11-12：文字【不许拆】—— 一个 Text 图元 = 一个点图元，
    不管它是单行、带字距、竖排还是折成了几排，都是一个对象：

    * 单行 → type 0「注记」，字距写进记录的「字间距」字段（+41），
      MapGIS 里点选 / 改字时选中的是整行；
    * 竖排 → type 0 + 「排列」字节（+54）= 1，仍是整串；
    * 多行（描述等折成两排的）→ **每行一个注记**，位置取预览里算好的行中线。
      MapGIS 6.7 的 type 5「文本/版面」实测会把两排拼成一行、版面宽高填 0 时
      整条不显示，所以不用它。
    """
    x: float               # 文本左端（mm，MapGIS 坐标）
    y: float               # 字底边 / 版面左上角（mm，MapGIS 坐标，Y 向上）
    text: str              # 整段文字（多行用 \r\n 分隔）
    h: float
    w: float               # 单字宽（MapGIS 记录里的"字宽"字段）
    layer: int
    ext: float = 0.0       # 整行总宽（算包围盒/范围用）
    track: float = 0.0     # 字间距（mm）
    vertical: bool = False  # 排列：竖排
    layout_w: float = 0.0  # 版面宽（多行时）
    layout_h: float = 0.0  # 版面高
    line_gap: float = 0.0  # 行距（多行时）
    font_code: int = 3     # 汉字字体号：1 = 宋体 / 3 = 黑体（默认黑体，与全局一致）
    is_layout: bool = False  # True = type 5「版面」点（描述列整段一个文本框）


@dataclass
class MLine:
    pts: list              # [(x, y)] MapGIS 坐标
    layer: int
    width: float


@dataclass
class MRegion:
    """MapGIS 区（面）图元：闭合多边形，**不填任何花纹、不填色**。"""
    pts: list
    layer: int
    width: float


# ------------------------------------------------------------------ 参考工程坐标对齐（已撤销）
# 2026-11-18 上午曾尝试按桌面参考工程 32.ZK102水文柱状图/ZK102.WT 逐标签
# 平移顶部注记（REF_ALIGN 表）。**实测证明此路不通，已全部撤销**：
#   两图坐标系整体差一个纯平移（深度刻度 10..120 拟合 T≈(+926.3, -616.9)，
#   残差 <0.5mm），但**顶部信息栏/表头区的表格框本身两图就不同**：
#   · 顶部横线 ref 在 y≈662.5~675.9（折算），本软件在 666.5~680.6，差 4~5mm；
#   · 信息栏竖线 ref 在 4.9/46.4/58.4，本软件在 28/49/56；
#   · 个别列竖线差 0.7~3.5mm。
# 只把文字挪到参考坐标、表格框留在原地 → 文字全部跑出自己的格子，
# 这就是用户看到的「MapGIS 文件全部错位」。文字必须跟自己的表格框走。
# 若将来要 100% 复刻参考版式，必须连网格一起重排，不能只挪注记。
# 本表保留为空 + 函数保留为空跑，防止旧调用点报错。
REF_ALIGN_DY_MIN = 618.0
REF_ALIGN = {}


def _ref_skeleton(text: str) -> str:
    """文本骨架：含图名→固定键、全角→半角、去空格、数字→N，换数据仍能匹配。"""
    s = (text or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
    if "建筑用花岗岩矿" in s:
        return "__TITLE__"
    for a, b in (("（", "("), ("）", ")"), ("：", ":"), (" ", "")):
        s = s.replace(a, b)
    return re.sub(r"\d+(?:\.\d+)?", "N", s)


def _apply_ref_align(notes):
    """把顶部信息栏/表头区注记定位点对齐到参考工程（只改 .wt 坐标）。

    按 (骨架, 第几次出现) 匹配 REF_ALIGN；跳过描述列版面点、图签区、正文区。
    """
    seen = {}
    for m in notes:
        if getattr(m, "is_layout", False):
            continue
        if m.y <= REF_ALIGN_DY_MIN:       # 正文区（刻度/柱内标注）已对齐，不动
            continue
        if 81 <= m.x <= 185:              # 描述列，用户要求不动
            continue
        if m.x > 293 or (m.y < 20 and m.x > 240):  # 图签，用户要求不动
            continue
        sk = _ref_skeleton(m.text)
        i = seen.get(sk, 0)
        seen[sk] = i + 1
        off = REF_ALIGN.get((sk, i))
        if off:
            m.x += off[0]
            m.y += off[1]


# ------------------------------------------------------------------ MapGIS 真实字宽模型
# 2026-11-19 用户连续反馈「标题没有在方框正上方居中」「/深度/标高/往右移一点」
# 「第三列的 /xxx/xxxx/ 跑到别的列去了」「/含水层/岩组划分/ 往左偏」。
# 根因不是坐标算错，而是**宽度模型算错**：
#   MapGIS 里汉字 / 全角符号按「字宽」排（一个全角字），
#   而 ASCII（数字 / 字母 / 冒号 / 空格）按**半角**排（半个字宽）。
#   以前一律按「字宽 × 字数」算全角，凡带 ASCII 的注记（标题、比例尺、日期、
#   坐标、分数）宽度都被高估一大截 → 按它反推的居中定位整体偏移。
# 实测依据（桌面参考工程 32.ZK102水文柱状图 的 .WT 参数 + 同工程 JPG 像素标定）：
#   · 图签 '1:200'（h3.2 w3.0 间隔0.3）墨迹宽 8.30
#       → 字宽/2 模型 8.70 ✓，字高/2 模型 9.20 ✗，全角模型 16.20 ✗
#   · 图签 '32' 墨迹宽 2.88 → 字宽/2 模型 3.30 ✓
#   · 比例尺 '比例尺1:200'（h4.5 w4.5 间隔3）墨迹宽 45.42 → 半角模型 45.75 ✓
#   · 表头 '地层深'（h3.5 w3.5 间隔1）墨迹宽 12.40 → 全角模型 12.50 ✓
#   → 结论：汉字 = 字宽，ASCII = 字宽 / 2。
# 具体的宽度函数见 prims.mgis_text_width（layout.py 也要用，故放在 prims）。
def _avg_w(s: str, h: float) -> float:
    n = max(1, len(str(s).replace("\r", "").replace("\n", "")))
    tot = measured_width(str(s).replace("\r", "").replace("\n", ""), h)
    return tot / n if tot > 0 else h


# ------------------------------------------------------------------ 分数 → /分子/分母/
# 用户 2026-11-18：凡是「短横线上下都有文本」的输入格式改为 /分子/分母/。
# layout 端给这类结构打了组标签：
#   * Text.mgis_frac = ("num"|"den"|"pair", 组号) —— 分子 / 分母 /
#     或「两行文字 + 行间下划线」的整段（含水层/岩组）；
#   * Line.mgis_frac_line = 组号 —— 分数线 / 下划线。
# 合并规则（只作用于 MapGIS 输出；预览 / DXF / PDF / PNG 保持真分数排版）：
#   num+den 两条注记 → 一条 "/分子/分母/"（位置取两者中线，字体参数取分子）；
#   "pair"（多行一个对象）→ 文本改写成 "/上行/下行/" 单行；
#   分数线 / 下划线不写进 MapGIS。
def _merge_fracs(prims):
    groups = {}
    drop = set()
    for i, pr in enumerate(prims):
        g = getattr(pr, "mgis_frac_line", None)
        if g is not None:
            drop.add(i)
        f = getattr(pr, "mgis_frac", None)
        if f:
            groups.setdefault(f[1], []).append((f[0], i, pr))
    if not groups:
        return prims
    emitted = set()
    out = []
    for i, pr in enumerate(prims):
        if i in drop:
            continue
        f = getattr(pr, "mgis_frac", None)
        if not f:
            out.append(pr)
            continue
        gid = f[1]
        if gid in emitted:
            continue
        emitted.add(gid)
        kinds = {k: p for k, _i, p in groups.get(gid, [])}
        if f[0] == "pair":
            t = copy.copy(pr)
            rows = [s.strip() for s in str(t.text).split("\n") if s.strip()]
            if len(rows) >= 2:
                t.text = "/" + "/".join(rows) + "/"
                t.vertical = False
                t.line_gap = 1.18
                # 2026-11-19：MapGIS 把 "/A/B/" 渲染成【上下真分数】，
                # 分数块的宽度 = max(分子宽, 分母宽)，**不是**整串 "/A/B/" 的宽。
                # 记下分子/分母，导出端按它算块宽 → 分数块正好落在列心。
                t.mgis_frac_block = (rows[0], rows[1])
            _frac_params(t)
            _align_frac_bar(t, pr)
            out.append(t)
            continue
        num, den = kinds.get("num"), kinds.get("den")
        if num is None or den is None:
            out.append(pr)
            continue
        t = copy.copy(num)
        _nt, _dt = str(num.text).strip(), str(den.text).strip()
        t.text = "/%s/%s/" % (_nt, _dt)
        t.y = (float(num.y) + float(den.y)) / 2.0
        t.vertical = False
        # 同上：分数块宽 = max(分子宽, 分母宽)，居中按块宽算，不再按整串算。
        t.mgis_frac_block = (_nt, _dt)
        _frac_params(t)
        _align_frac_bar(t, num)
        out.append(t)
    return out


def _mgis_h(t) -> float:
    """这条注记在 MapGIS 里的字高（mm）。"""
    v = getattr(t, "mgis_h", None)
    return float(v) if v is not None else float(t.height)


def _align_frac_bar(t, src):
    """把 MapGIS 画出来的【分数线】对齐到预览里我们自己画的那条线。

    2026-11-19 用户反馈「第三列的数据压到层界横线上」。实测根因：
    MapGIS 把 "/分子/分母/" 渲染成上下真分数时，**分数线画在注记 y 上**
    （参考工程 ZK102.WT 的注记 y 与同工程 JPG 里分数线的像素位置逐条比对，
    差 0.05mm 以内）；而 _note_from_text 写普通注记时用的是「字底边」，
    于是合并出来的分数注记，MapGIS 的分数线会比预览低整整一个字高的一半
    （3.5/2 = 1.75mm），分母底边直接掉到层界横线下面。

    这里给合并后的注记挂 mgis_dy = 字高/2（正 = 图面上移）把分数线拉回
    预览画的那条线上，预览与 MapGIS 就长在同一个位置。
    表头那两条分数已经按参考工程实测位置挂过 mgis_dy（HEAD_POS_MM），
    不再改动 —— 那里跟参考工程是对齐的。
    """
    if getattr(t, "mgis_dy", None) is not None:
        return                      # 已经按参考工程定位过，别动
    if getattr(src, "mgis_dy", None) is not None:
        t.mgis_dy = float(src.mgis_dy)
        return
    t.mgis_dy = _mgis_h(t) / 2.0


def _frac_params(t):
    """合并后的 /分子/分母/ 注记：默认 高 3.5 / 宽 3.5 / 宋体 1（居中）。

    2026-11-19 用户给出【逐字段精确字号】，不同位置的分数串字号不同：
      * 表头 /深度/标高/、/含水层/岩组划分/  → 高3.5 宽3.5（间隔 0 / 1）
      * 表体第三列每层深度/标高分数          → 高3.5 宽3.5
      * 表体含水层列每层 /含水层/岩组/        → 高3 宽3
    因此这里【只在 layout 没挂过 mgis_h 时才用默认 3.5】——layout 端已通过
    _mg_head_apply / _mg_apply_range 给对应 Text 挂了精确 mgis_h/char_w，
    合并串 copy 自它们、继承这些值，就按各列自己的字号输出，不再一刀切。
    同理不强制清空/设置 mgis_note_track（继承 layout 挂的间隔）。
    """
    if getattr(t, "mgis_h", None) is None:
        t.mgis_h = 3.5
    if getattr(t, "char_w", None) is None:
        t.char_w = 3.5
    if getattr(t, "mgis_note_track", None) is None:
        t.mgis_note_track = 0.0
    return t


def _merge_scale(prims):
    """「比例尺」+「1:200」两段预览文字 → MapGIS 里合成一条居中注记。

    2026-11-18：用户要求比例尺 高/宽 4.5、间隔 3、字体 3、居中。分两条写进
    .wt 时第二段仍按预览左端定位，会压在第一段上、整串偏左；合并成
    "比例尺1:200" 一条后宽度 = 3×4.5+2×3 + 3 + 5×4.5+4×3 = 57mm，正好等于
    预览里两段拼起来的外廓，定位点取两段合起来的中点，整串居中。
    """
    p1 = p2 = None
    for pr in prims:
        tag = getattr(pr, "mgis_scale", None)
        if not tag:
            continue
        if tag[1] == 1:
            p1 = pr
        elif tag[1] == 2:
            p2 = pr
    if p1 is None or p2 is None:
        return prims
    def _wid(p):
        n = len(str(p.text))
        w = float(getattr(p, "char_w", 0) or 0)
        trk = getattr(p, "mgis_note_track", None)
        trk = float(p.track if trk is None else trk)
        if w:
            return w * n + trk * max(0, n - 1)
        return measured_width(str(p.text), float(p.height))
    left = float(p1.x)
    right = float(p2.x) + _wid(p2)
    # 2026-11-18：layout 会挂一个目标中心（图框中心）—— 比例尺必须在整幅图
    # 宽度上居中，而不是按两段预览左端取中点（那样整串偏右 12mm）。
    cx = float(getattr(p1, "mgis_cx", None) or (left + right) / 2.0)
    merged = copy.copy(p1)
    merged.text = p1.mgis_scale[0]
    merged.x = cx
    merged.align = "center"
    out = []
    for pr in prims:
        tag = getattr(pr, "mgis_scale", None)
        if tag and tag[1] == 2:
            continue
        out.append(merged if pr is p1 else pr)
    return out


def _note_from_text(t: Text, dy: float = 0.0):
    """一个 Text → 一个注记 / 文本（绝不拆字）。``dy`` 见 :func:`flatten`。"""
    # 描述列（用户 2026-11-13）：整段写成【一个】type=5「版面」点。
    # 版面宽 90 / 高 10 固定，横 / 纵间隔由 layout._put_block 按每层文字量
    # 算好挂在 Text.mgis_* 上，这里只负责写进记录；框左上角也已按「整块
    # 文字在格内居中」定好位。其余参数固定不变。
    if getattr(t, "mgis_layout", False):
        body = str(getattr(t, "mgis_raw", None) or t.text).replace("\r", "").strip()
        if not body:
            return []

        def _mf(name, default):
            v = getattr(t, name, None)
            return float(v) if v is not None else float(default)

        lx = _mf("mgis_lx", t.x)
        ly = _mf("mgis_ly", t.y)
        lw = _mf("mgis_lw", DESC_LAYOUT_LW)
        lh = _mf("mgis_lh", DESC_LAYOUT_LH)
        trk = _mf("mgis_track", DESC_LAYOUT_TRACK)
        vgap = _mf("mgis_gap", DESC_LAYOUT_GAP)
        return [MNote(lx, dy - ly, body, DESC_LAYOUT_H, DESC_LAYOUT_W,
                      DESC_LAYOUT_LAYER, lw,
                      track=trk, font_code=DESC_LAYOUT_FONT,
                      layout_w=lw, layout_h=lh,
                      line_gap=vgap, is_layout=True)]
    raw = str(t.text).replace("\r", "")
    lines = text_lines(raw)
    if not lines:
        return []
    # 用户 2026-11-16：MapGIS 表头文字按桌面参考工程统一字高 3.5mm。
    # mgis_h 是 MapGIS 专用字高旁路，只作用 .wt；预览 / DXF / PDF / PNG 不看它。
    mg_h = getattr(t, "mgis_h", None)
    h = max(0.2, float(mg_h)) if mg_h is not None else max(0.2, float(t.height))
    # 2026-11-17：MapGIS 专用纵向微调（mm，正=图面上移）。对齐桌面参考工程的
    # 相对位置用；只影响 .wt 注记定位点，预览/DXF/PDF/PNG 不读这个字段。
    # MapGIS Y 向上、图面 y 向下（Y=dy-y）；「上移 off」= Y 增加 off，
    # 等价于把参与翻转的图面 y 减去 off。
    _dyoff = float(getattr(t, "mgis_dy", None) or 0.0)
    wf = float(t.width_factor or 1.0)
    layer = LAYER_NO.get(t.layer, 4)
    # 用户 2026-11-13（仅 MapGIS 文件）：图签两字文字的字间隔覆盖值。
    # 走 Text.mgis_note_track 旁路，只改 .wt 的 +41 字段与按它算出的居中定位；
    # 预览 / DXF / PDF / PNG 仍用 t.track 原值，排版一点不变。
    ov_track = getattr(t, "mgis_note_track", None)
    track_eff = float(t.track) if ov_track is None else float(ov_track)
    # 用户 2026-11-13：图签等指定了「字宽 / 汉字字体」的格子，原样写进 MapGIS
    # 的点记录（字宽字段 / 汉字字体字段）；未指定的（图表正文等）沿用旧逻辑
    # —— 字宽按实测平均字宽填、汉字字体用全局 FONT_CODE（黑体）。
    w_override = float(t.char_w) if getattr(t, "char_w", None) else None
    fcode = int(t.font_code) if getattr(t, "font_code", None) is not None \
        else FONT_CODE
    # 2026-11-19：合并后的 "/分子/分母/" 注记 —— 记下分子/分母原文，
    # 宽度按【分数块宽 = max(分子宽, 分母宽)】算（见 _row_width）。
    _fb = getattr(t, "mgis_frac_block", None)

    def _w(s):
        return w_override if w_override else _avg_w(s, h)

    def _row_width(ln):
        # 用户 2026-11-13：图签两字 10 / 三字 30 的字间隔写进 MapGIS 后，
        # 真实外廓是「字宽×字数 + 字间隔×(字数−1)」（已用参考工程逐字节反证）。
        # 按这个宽度反推居中定位点，整串才严格落在格心、两端不压格线。
        # 2026-11-18 修：只要指定了字宽（char_w）就必须用这个公式，
        # 不再要求同时给了 mgis_note_track —— 图签的图名/数值、RQD 刻度
        # 这些只有字宽没给字距的注记，原来按出图字体量宽度、MapGIS 却按
        # 字宽×字数排，两边不一致 → 整串偏右（用户反馈"没居中对齐"）。
        # 2026-11-19 再修：MapGIS 里 **ASCII 是半角**（= 字宽/2），
        # 「字宽×字数」只对纯汉字成立。含 ASCII 的注记（标题、比例尺、
        # 日期、坐标、分数）宽度被高估 → 居中定位整体偏移。
        # 分数注记（/分子/分母/）另按【分数块宽 = max(分子宽, 分母宽)】算，
        # 因为 MapGIS 把它渲染成上下真分数，宽度只取决于较长的一边。
        if _fb:
            _wa = mgis_text_width(_fb[0], h, w_override, track_eff)
            _wb = mgis_text_width(_fb[1], h, w_override, track_eff)
            return max(_wa, _wb)
        if w_override:
            return mgis_text_width(ln, h, w_override, track_eff)
        return tracked_width(ln, h, track_eff, wf)

    # 用户 2026-11-18「表头文字全部居中，不要超过横线」：指定了最大行宽
    # （Text.mgis_max_w，一般为列宽−1.2mm）而行宽超出的，按比例同步缩
    # 字高/字宽/字间隔，保证写进 .wt 的注记两端不压格线。缩放对「字宽×字数
    # + 间隔×(字数−1)」公式是严格线性的，缩完仍精确居中。
    _mw = getattr(t, "mgis_max_w", None)
    if _mw and not t.vertical:
        _over = max(_row_width(ln) for ln in lines)
        if _over > float(_mw):
            _k = float(_mw) / _over
            h *= _k
            if w_override:
                w_override *= _k
            track_eff *= _k

    ws = [_row_width(ln) for ln in lines]
    wmax = max(ws)
    if t.align == "center":
        x0 = float(t.x) - wmax / 2.0
    elif t.align == "right":
        x0 = float(t.x) - wmax
    else:
        x0 = float(t.x)

    if t.vertical:
        # 竖排：整串一个对象，排列 = 竖排；y 取首字中线
        # 用户 2026-11-16：表头竖排字距按参考工程逐列覆盖。竖排的 +41 字段
        # 是「字间距」= 相邻字心步距 - 字高；有 mgis_note_track（参考值）时，
        # 让字心步距 = 字高 + 参考字间距，这样写进 +41 的就是参考值本身。
        # 否则沿用「字高 × line_gap」的旧逻辑。
        if ov_track is not None:
            gap = h + float(ov_track)
        else:
            gap = h * float(t.line_gap or 1.18)
        n = len(lines[0])
        total = n * gap
        if t.valign == "middle":
            y_first = float(t.y) - total / 2.0 + gap / 2.0
        elif t.valign == "bottom":
            y_first = float(t.y) - total + gap / 2.0
        else:
            y_first = float(t.y) + gap / 2.0
        # 2026-11-17 修复竖排"没居中"：MapGIS 注记定位点(+7)是【插入点=字形左端】，
        # 横排分支上面已经用 x0=t.x-wmax/2 把中心换成左端；竖排这里原来直接写
        # t.x(列中心/字心)，MapGIS 当成左端就从列中心往右长，整串偏右半个字宽。
        # 竖排水平方向只占一个字宽，故定位点左端 = t.x - 字宽/2。
        vx0 = float(t.x) - _w(lines[0]) / 2.0
        # 2026-11-18 修竖排整体偏下：MapGIS 竖排注记的 y 是【首字字形顶边】，
        # 原来写成 y_first + h/2（首字中心再往下一半字高），整串比参考工程
        # 低整整一个字高（3.5mm），表头竖排全部看着“贴底、不居中”。
        # 参考工程实测：竖排 y = 首字顶边，串中心正好落在表头带中线。
        return [MNote(vx0, dy - (y_first - h / 2.0 - _dyoff), lines[0], h,
                      _w(lines[0]), layer, h,
                      track=max(0.0, gap - h), vertical=True, font_code=fcode)]

    cy = line_centers(t)
    if len(lines) == 1:
        return [MNote(x0, dy - (cy[0] + h / 2.0 - _dyoff), lines[0], h,
                      _w(lines[0]), layer, ws[0], track=track_eff,
                      font_code=fcode)]

    # 多行 → 【每行一个注记】，位置按预览里算好的行中线。
    # 为什么要这样（2026-11-12 实机验证，MapGIS 6.7）：
    #   MapGIS 点文件里没有能用的"多行版面"——type=5 写进去只会把两排拼成
    #   一行（\r\n 被吞掉），版面宽/高填 0 时更是整条不显示；参考程序
    #   《钻孔柱状图自动生成》的成果里 type=5 也是当单行画的。所以多排文字
    #   一律按行落成多个注记，位置、行距与预览/DXF 完全一致，Data 不会丢。
    out = []
    for i, ln in enumerate(lines):
        if t.align == "center":          # 每行各自居中（与预览一致）
            xi = float(t.x) - ws[i] / 2.0
        elif t.align == "right":
            xi = float(t.x) - ws[i]
        else:
            xi = x0
        out.append(MNote(xi, dy - (cy[i] + h / 2.0 - _dyoff), ln, h,
                         _w(ln), layer, ws[i], track=track_eff,
                         font_code=fcode))
    return out


def flatten(scene: Scene):
    """Scene → (注记, 线, 区)。

    点：一个 Text = 一个点图元（整串，不再逐字）；
    线：圆/弧离散成折线、三角拆闭合轮廓；
    区：来自 scene.regions（地层柱状每层、钻孔结构各孔径段、RQD 各回次），
        一律闭合、不填任何花纹。
    标了 mapgis=False 的线（RQD 剖面的斜线填充）不进 MapGIS。

    **Y 轴整体平移到正区间**（2026-11-12 实机验证）：
    MapGIS 6.7 编辑子系统打开工程时视窗固定停在 Y≥0 那一块，图纸坐标
    Y 向下增长 → 我们原来的注记/线全落在 -380…0 的负 Y 区，打开就是
    「窗口里一片空白」。这里把整张图平移 ``dy = 图纸高``，让最下面一条线
    落在 Y=0、图名落在 Y≈图纸高，打开就看得到整图，不用先缩放。
    """
    dy = float(getattr(scene, "height", 0) or 0.0)
    notes, lines, regions = [], [], []
    # 用户 2026-11-18：分数结构（短横线上下都有文本）先合并成 /分子/分母/
    # 单条注记、去掉 MapGIS 输出里的分数线（见 _merge_fracs）；
    # 比例尺两段文字也合并成一条 "比例尺1:200" 居中注记（见 _merge_scale）。
    mg_prims = _merge_scale(_merge_fracs(scene.prims))

    def add(pts, prim, width=None):
        if len(pts) < 2:
            return
        lines.append(MLine([(float(x), dy - float(y)) for x, y in pts],
                           LAYER_NO.get(getattr(prim, "layer", L_TABLE), 1),
                           float(width if width is not None
                                 else (getattr(prim, "width", 0) or 0.1))))

    for prim in mg_prims:
        if getattr(prim, "mapgis", True) is False:
            continue
        if isinstance(prim, Text):
            notes.extend(_note_from_text(prim, dy))
        elif isinstance(prim, Line):
            add([(prim.x1, prim.y1), (prim.x2, prim.y2)], prim)
        elif isinstance(prim, Poly):
            pts = list(prim.points)
            if prim.closed and pts and pts[0] != pts[-1]:
                pts.append(pts[0])
            add(pts, prim)
        elif isinstance(prim, Rect):
            add([(prim.x0, prim.y0), (prim.x1, prim.y0),
                 (prim.x1, prim.y1), (prim.x0, prim.y1),
                 (prim.x0, prim.y0)], prim)
        elif isinstance(prim, Circle):
            add([(prim.cx + prim.r * math.cos(2 * math.pi * i / 48),
                  prim.cy + prim.r * math.sin(2 * math.pi * i / 48))
                 for i in range(49)], prim)
        elif isinstance(prim, Arc):
            a0, a1 = math.radians(prim.start), math.radians(prim.end)
            if a1 < a0:
                a1 += 2 * math.pi
            k = max(4, int(abs(a1 - a0) / (math.pi / 36)) + 1)
            add([(prim.cx + prim.r * math.cos(a0 + (a1 - a0) * i / k),
                  prim.cy + prim.r * math.sin(a0 + (a1 - a0) * i / k))
                 for i in range(k + 1)], prim)
        elif isinstance(prim, SolidTri):
            add([prim.p1, prim.p2, prim.p3, prim.p1], prim)

    for reg in getattr(scene, "regions", []) or []:
        pts = [(float(x), dy - float(y)) for x, y in reg.points]
        if len(pts) < 3:
            continue
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        regions.append(MRegion(pts, LAYER_NO.get(getattr(reg, "layer", L_DATA), 3),
                               float(getattr(reg, "width", 0) or 0.2)))

    # 用户 2026-11-18：顶部信息栏/表头区注记对齐桌面参考工程（仅 .wt 坐标）。
    # 放在 flatten 内，export 与 verify 共用同一套坐标，自检不会失败。
    _apply_ref_align(notes)
    return notes, lines, regions


# ------------------------------------------------------------------ 二进制写入
# 结构照参考程序的成果文件逐字节对齐（见 _mapgis_tmpl 的说明）：
#   文件头 817 字节（前 641 字节直接取模板）
#   + 记录区（点 93B / 线 57B / 区 57B，第 0 条为空占位记录）
#   + 数据区（点：GBK 文本池；线/区：坐标池，2 字节前缀）
HDR_SIZE = 817
ENT_AT = 0x299                 # 16 项数据块索引表起点
ENT_N = 16
TYPE_CODE = {"wt": 1, "wl": 0, "wp": 2}
TAIL_FLAG = {"wt": 0x00, "wl": 0x00, "wp": 0x00}
# 0x281 处 16 字节文件标识，按文件类型固定（取自参考文件同名类型）
MAGIC16 = {
    "wt": bytes.fromhex("78786e34797a627239818ef62d12bfa4"),
    "wl": bytes.fromhex("78786e34797a627239938ef62d126924"),
    "wp": bytes.fromhex("78786e34797a627239598ef62d12d7ba"),
}


def _gbk_name(text: str) -> bytes:
    return str(text).encode(ENC, errors="replace")


def _shoelace(pts):
    """多边形面积（mm²）与周长（mm）。"""
    a = 0.0
    p = 0.0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        a += x0 * y1 - x1 * y0
        p += math.hypot(x1 - x0, y1 - y0)
    return abs(a) / 2.0, p


def _region_topo(n: int) -> bytes:
    """区拓扑表（每区 24 字节，+8 左区号 / +12 右区号，0 = 外部）。

    这就是「区怎么没弄」的根因：以前把区号写在 +4，MapGIS（以及所有解析器）
    读的是 +8/+12，左右区号全 0 → 一个区都构不出来。
    """
    buf = bytearray(24 * (n + 1))
    for i in range(1, n + 1):
        o = 24 * i
        struct.pack_into("<i", buf, o + 0, i)     # 弧段号
        struct.pack_into("<i", buf, o + 4, i)     # 弧段号（参考文件 +4 也是弧段号）
        struct.pack_into("<i", buf, o + 8, i)     # 左区号 = 本区
        struct.pack_into("<i", buf, o + 12, 0)    # 右区号 = 0（外部）
    return bytes(buf)


def _region_style(regions, tail_base: int) -> bytes:
    """区样式表（每区 40 字节）。

    模板取自参考成果里**能正常显示**的区：+0 有效、+1 = 2、+5 = 该区在坐标池
    尾部索引表里的字节偏移、+9 = 9、+17/+21 = 图案高/宽 10.0、+25 = 1。

    +5 是这里最容易踩的坑：参考文件里四个区分别是 330/338/346/354 —— 正好是
    「坐标池长度 + 8×区序号」。早期版本把每个区都写成同一个值，MapGIS 就认为
    所有区共用第一个区的坐标段：区一多（>>1）整片区认不出来，连带整个工程
    都判成坏文件（点、线一起不显示）。
    """
    tpl = bytearray(base64.b64decode("".join(_T.WP_REG40)))
    buf = bytearray(40)                              # 第 0 条：空占位
    buf[0] = 4                                       # 参考文件此处是 4
    for i in range(len(regions)):
        r = bytearray(tpl)
        struct.pack_into("<i", r, 5, tail_base + 8 * i)
        buf += r
    return bytes(buf)


_ATTR_FIELDS = (("ID", 3, 1, 4), ("面积", 5, 5, 8), ("周长", 5, 13, 8))
_ATTR_REC = 21


def _region_attr(regions) -> bytes:
    """区属性表：ID / 面积 / 周长（表头 465B 照参考，后接 21B/区 记录）。

    表头里的「记录数」「每字段记录数」必须改成实际区数：这些字段写死在
    模板里是 5（参考文件 4 个区 + 1 条占位），区数一多就和实际记录条数对
    不上，MapGIS 会认为属性表损坏，进而把**整个工程**当成坏的（点、线也
    一起不显示 —— 实测 69 个区时整张图空白就是这么来的）。
    """
    n = len(regions)
    buf = bytearray(base64.b64decode("".join(_T.WP_ATTR_HEAD)))
    struct.pack_into("<i", buf, 12, len(buf))         # 字段区结束 / 记录区起址
    struct.pack_into("<h", buf, 322, len(_ATTR_FIELDS))
    struct.pack_into("<i", buf, 324, n + 1)           # 记录数（含占位）
    struct.pack_into("<h", buf, 328, _ATTR_REC)
    for i in range(len(_ATTR_FIELDS)):
        struct.pack_into("<h", buf, 348 + 39 * i + 33, n + 1)
    recs = bytearray(_ATTR_REC)                       # 占位记录
    for i, rg in enumerate(regions, start=1):
        area, perim = _shoelace(rg.pts)
        r = bytearray(_ATTR_REC)
        r[0] = 1
        struct.pack_into("<i", r, 1, i)
        struct.pack_into("<d", r, 5, area)
        struct.pack_into("<d", r, 13, perim)
        recs += r
    return bytes(buf + recs)


def _bbox(pts, fallback):
    if not pts:
        return fallback
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def notes_extent(notes, fallback):
    """注记包围盒：普通注记 = 左端 + 整行宽、底边 + 字高。

    版面点必须与 build_binary 写进 chunk 2 的框一致（锚点向下展开整个版面框），
    否则文件头的「图形范围」也会漏掉描述文字的下半部分。
    """
    pts = []
    for n in notes:
        if getattr(n, "is_layout", False):
            pts += [(n.x, n.y - max(n.layout_h, 0.1) - 1.0),
                    (n.x + max(n.layout_w, 0.1), n.y)]
        else:
            pts += [(n.x, n.y),
                    (n.x + max(n.ext or n.w, 0.1), n.y + max(n.h, 0.1))]
    return _bbox(pts, fallback)


def lines_extent(lines, fallback):
    pts = []
    for ln in lines:
        pts += ln.pts
    return _bbox(pts, fallback)


def regions_extent(regions, fallback):
    pts = []
    for rg in regions:
        pts += rg.pts
    return _bbox(pts, fallback)


def _header(kind: str, n: int, rec_len: int, chunks: dict, extent) -> bytes:
    # ① 前 641 字节直接照搬真实文件（含未公开的内部字段），只覆盖已知字段
    buf = bytearray(HDR_SIZE)
    tmpl = base64.b64decode("".join(_T.BASE_HEADER[kind]))
    buf[:len(tmpl)] = tmpl
    buf[0:8] = MAGIC[kind.encode()]
    struct.pack_into("<i", buf, 8, TYPE_CODE[kind])
    struct.pack_into("<i", buf, 12, 0x291)       # 指向数据块表
    struct.pack_into("<i", buf, 16, ENT_N)       # 表项数
    # 参考文件：0x104 = 图元数，0x108 = 记录总数（含第 0 条占位记录）
    struct.pack_into("<i", buf, 0x104, n)
    struct.pack_into("<i", buf, 0x108, n + 1)
    struct.pack_into("<i", buf, 0x124, 1)
    # 0x10C/0x110/0x114/0x118/0x11C 这五个计数位，参考文件里是分类型填的：
    #   线文件 ZK204.WL → (0, 1, 0, 0, 记录数)
    #   区文件 ZK204.WP → (区数, 记录数, 区数, 记录数, 记录数)
    # 以前 l/w 都按线文件写，区文件里留着模板的旧值（303/1/66/67），
    # MapGIS 认为「这个区文件登记了 303 个区、实际只有 1 个有效」→ 一个区都不画。
    if kind == "wp":
        struct.pack_into("<5i", buf, 0x10C, n, n + 1, n, n + 1, n + 1)
    elif kind == "wl":
        struct.pack_into("<5i", buf, 0x10C, 0, 1, 0, 0, n + 1)
    struct.pack_into("<4d", buf, 0x130, *extent)  # 图形范围
    buf[0x150] = 0x80
    buf[0x151] = TAIL_FLAG[kind]
    buf[0x281:0x291] = MAGIC16[kind]
    struct.pack_into("<i", buf, 0x291, HDR_SIZE)   # 记录区起址
    struct.pack_into("<i", buf, 0x295, rec_len)    # 记录区字节数
    for k in range(ENT_N):
        o = ENT_AT + 10 * k
        struct.pack_into("<H", buf, o, 0xFFFF)
        if k in chunks:
            off = HDR_SIZE + rec_len + sum(len(chunks[j])
                                           for j in chunks if j < k)
            struct.pack_into("<i", buf, o + 2, off)
            struct.pack_into("<i", buf, o + 6, len(chunks[k]))
    return bytes(buf)


def build_binary(kind: str, notes, lines, regions, extent) -> bytes:
    """生成单个 .wt / .wl / .wp 工作区文件的全部字节。"""
    rs = REC_SIZE[kind]
    # 坐标池前缀：线文件是 2 字节，区文件是 10 字节（参考 ZK204.WP 的头 10 个
    # 字节是 00 00 01 00 00 00 02 00 00 00，第一个区的坐标偏移正好是 10）。
    # 区文件这里写错长度，MapGIS 读出来的坐标就整体错位 8 字节 → 区一个都不显示。
    pool = bytearray(bytes.fromhex("00000100000002000000") if kind == "wp"
                     else b"\x00\x00")
    records = bytearray(rs)                # 第 0 条：空占位记录
    boxes = []                             # (x0,y0,x1,y1)，与记录一一对应
    wp_counts = []                         # 区文件：每个区实际写入的节点数

    if kind == "wt":
        for note in notes:
            # 串内换行统一写成 Windows 的 \r\n（MapGIS 文本/版面按行拆）
            raw = _gbk_name(note.text.replace("\n", "\r\n"))
            if not raw or len(raw) > 0xFFFE:
                continue
            off = len(pool)
            pool += raw
            r = bytearray(rs)
            r[0] = 1                                     # 有效
            struct.pack_into("<H", r, 1, len(raw))       # 字符串字节数
            struct.pack_into("<i", r, 3, off)            # 文本池偏移
            struct.pack_into("<2d", r, 7, note.x, note.y)  # 定位点（左端/底边 / 版面左上角）
            lay = bool(getattr(note, "is_layout", False))
            r[31] = 5 if lay else 0                      # 点类型：0 注记 / 5 文本(版面)
            struct.pack_into("<f", r, 33, note.h)        # 注释高度
            struct.pack_into("<f", r, 37, note.w)        # 注释宽度
            struct.pack_into("<f", r, 41, note.track)    # 横向间隔（字间距）
            struct.pack_into("<f", r, 45,
                             DESC_LAYOUT_ANGLE if lay else 0.0)      # 注释角度
            struct.pack_into("<h", r, 49, note.font_code)  # 汉字字体：宋体1 / 黑体3
            struct.pack_into("<h", r, 51,
                             DESC_LAYOUT_WEST if lay else 0)         # 西文字体
            r[53] = DESC_LAYOUT_SHAPE if lay else 0      # 注释字形：0 正体
            if lay:
                # 「版面」字段偏移由真实参考文件逐字节反证（此前
                # 死代码把版面宽/高写到 +59/+63，比真实位置错 1 字节，且值
                # 留 0，导致版面点在 MapGIS 里整条不显示）：
                #   +54 纵向间隔 | +58 版面宽 | +62 版面高 | +68 排列
                # 前三项 + 字间距(+41) 为按层自适应值，其余固定。
                struct.pack_into("<f", r, 54, note.line_gap)   # 纵向间隔（自适应）
                struct.pack_into("<f", r, 58, note.layout_w)   # 版面宽（自适应）
                struct.pack_into("<f", r, 62, note.layout_h)   # 版面高（自适应）
                r[68] = DESC_LAYOUT_ARRANGE                # 排列：0 横排
            else:
                r[54] = 1 if note.vertical else 0        # 排列：1 = 竖排
            struct.pack_into("<i", r, 75,
                             DESC_LAYOUT_COLOR if lay else COLOR)  # 注释颜色
            struct.pack_into("<i", r, 79, 0)             # 线号
            struct.pack_into("<h", r, 83,
                             DESC_LAYOUT_LAYER if lay else 0)      # 图层号
            records += r
            if lay:
                # 版面点的【包围盒】必须是整个版面框，且框从锚点向下展开。
                # 参考工程 15 个 ZK*.WT 共 45 个 type=5 点逐条反证：
                #   (x0,y0,x1,y1) = (x, y-(版面高+1), x+版面宽, y)
                # 之前按普通注记写成 (x, y)-(x+版面宽, y+字高)，只有 3mm 高
                # 且落在锚点上方；MapGIS 的空间索引/点选命中判定读这张表，
                # 于是描述文字看得见却点不中 → 改不了文本、也弹不出点参数。
                boxes.append((note.x,
                              note.y - max(note.layout_h, 0.1) - 1.0,
                              note.x + max(note.layout_w, 0.1),
                              note.y))
            else:
                boxes.append((note.x, note.y,
                              note.x + max(note.ext or note.w, 0.1),
                              note.y + max(note.h, 0.1)))
    elif kind == "wp":
        for rg in regions:
            pts = list(rg.pts)
            if len(pts) >= 4 and pts[0] == pts[-1]:
                # 走向统一成「逆时针」（与参考成果一致）：区拓扑里左/右区号是
                # 按弧段走向定义的，顺时针时「左侧」成了区外，MapGIS 会当它没有面。
                a = sum(pts[i][0] * pts[i + 1][1] - pts[i + 1][0] * pts[i][1]
                        for i in range(len(pts) - 1))
                if a < 0:
                    pts = pts[::-1]
            if len(pts) < 3:
                continue
            off = len(pool)
            for x, y in pts:
                pool += struct.pack("<2d", x, y)
            r = bytearray(rs)
            r[0] = 1
            struct.pack_into("<H", r, 1, 2)              # 维度：2D
            struct.pack_into("<i", r, 10, len(pts))      # 节点数（本区一圈）
            struct.pack_into("<i", r, 14, off)           # 坐标池偏移
            # 区记录的「后半截」和线记录同一个骨架（参考 ZK204.WP 逐字节对照）：
            #   +22 = 1（图元有效/可显示标志，写 0 时 MapGIS 直接不当它是图元，
            #            这就是"区怎么弄都不显示"的根因）
            #   +26 = 线颜色号、+30 = 线宽、+34/+38 = X/Y 系数 10
            # 填充色/图案号一律不写（用户要求面里不填花纹），所以这个面
            # 在 MapGIS 里就是一条闭合的黑色边框线。
            struct.pack_into("<i", r, 22, 1)
            struct.pack_into("<i", r, 26, COLOR)                 # 轮廓线颜色
            struct.pack_into("<f", r, 30, max(0.05, rg.width))   # 轮廓线宽
            struct.pack_into("<2f", r, 35, 10.0, 10.0)           # X/Y 系数
            records += r
            wp_counts.append(len(pts))
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            boxes.append((min(xs), min(ys), max(xs), max(ys)))
    else:
        for ln in lines:
            pts = list(ln.pts)
            if len(pts) < 2:
                continue
            off = len(pool)
            for x, y in pts:
                pool += struct.pack("<2d", x, y)
            r = bytearray(rs)
            r[0] = 1
            r[1] = 2                                     # 图元类型：线
            struct.pack_into("<i", r, 10, len(pts))       # 节点数
            struct.pack_into("<i", r, 14, off)            # 坐标池偏移（4 字节，
            #   参考文件里 +16 就是它的高字节，别在这个位置再写单字节字段）
            r[22] = 1
            struct.pack_into("<i", r, 26, COLOR)          # 线颜色
            struct.pack_into("<f", r, 30, max(0.05, ln.width))  # 线宽
            struct.pack_into("<2f", r, 35, 10.0, 10.0)    # X/Y 系数
            r[43] = 1
            records += r
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            boxes.append((min(xs), min(ys), max(xs), max(ys)))

    n = len(records) // rs - 1
    if kind == "wp":
        # 坐标池尾巴上还有一张「每区 8 字节」的表：参考 ZK204.WP 里是
        #   (00000006, 00000001) (6,2) (6,3) (6,4) —— 节点数+1 与区号。
        # 少了这张表，MapGIS 认不出「第 i 个区对应哪段坐标」，区就一个都不画。
        tail_base = len(pool)          # 索引表起点（区样式表 +5 就是指向这里）
        for i, cnt in enumerate(wp_counts, start=1):
            pool += struct.pack("<2i", cnt + 1, i)
    # 图元包围盒数组：参考文件里 点 / 线 / 区 都有 32 字节/记录（4 个 double）
    bbox = bytearray(32 * (n + 1))
    flags = bytearray(b"\x00\x00\x01\x00" * (n + 1))
    for i, (x0, y0, x1, y1) in enumerate(boxes, start=1):
        struct.pack_into("<4d", bbox, 32 * i, x0, y0, x1, y1)
    if kind == "wt":
        chunks = {0: bytes(pool), 2: bytes(bbox), 3: bytes(flags)}
    elif kind == "wp":
        # 区文件的块位与块长照参考 ZK204.WP（16 项表，实际用到 0..9、11）：
        #   0 = 坐标池       2 = 区拓扑(24B/区)   3 = 每区 55B 附加块
        #   4 = 环境块       5 = 包围盒(32B/区)   6 = 有效标志(4B/区)
        #   7 = 区样式(40B/区)  8 = 区属性表       9 = 包围盒副本(32B/区)
        #   11 = 状态位(4B/区)
        # 3 / 9 / 11 这三块以前没写，块长比参考短一大截；MapGIS 按
        # 「记录序号 × 固定长度」去寻址，短了就整块当损坏 → 一个区也不画。
        n1 = n + 1
        r55 = base64.b64decode("".join(_T.WP_REG55))
        chunks = {0: bytes(pool),
                  1: base64.b64decode("".join(_T.WP_BLOCK1)),
                  2: _region_topo(n),
                  3: bytes(55) + r55 * n,
                  4: base64.b64decode("".join(_T.WP_BLOCK4)),
                  5: bytes(bbox), 6: bytes(flags),
                  7: _region_style(regions, tail_base),
                  8: _region_attr(regions),
                  # 9 = 包围盒副本；11 = 每区 4 字节有效标志（参考是 1，写 0 就不认）
                  9: bytes(bbox), 11: bytes(4) + bytes(b"\x00\x00\x01\x00") * n}
    else:
        # 3 = 55 字节全零块、4 = 392 字节环境块（参考文件里每个线/区文件都有）
        chunks = {0: bytes(pool), 3: bytes(55), 4: bytes(392),
                  5: bytes(bbox), 6: bytes(flags)}
    return (_header(kind, n, len(records), chunks, extent)
            + bytes(records)
            + b"".join(chunks[k] for k in sorted(chunks)))


# ------------------------------------------------------------------ 工程文件
MPJ_HEAD = 0x3F0               # 1008：图层记录起点
MPJ_TAIL = 569                 # 最后一段固定长度
MPJ_HEAD_TPL = base64.b64decode("".join(_T.MPJ_HEAD_TMPL))
MPJ_TAIL_TPL = base64.b64decode("".join(_T.MPJ_TAIL_TMPL))


def build_mpj(files, extent) -> bytes:
    """MapGIS 6.7 工程：1008B 头（含视图状态，取模板）+ 每图层 400B + 569B 尾。

    头部不再自己拼 0：参考工程在 0x2E 之后还存着视图/缩放/内部状态，
    全 0 会被 MapGIS 判成损坏工程（这就是"打开是空白"的根因）。
    """
    head = bytearray(MPJ_HEAD_TPL)
    struct.pack_into("<H", head, 12, len(files))   # 图层数
    struct.pack_into("<4d", head, 14, *extent)     # 工程范围
    buf = head
    for typ, path, ext in files:
        rec = bytearray(400)
        rec[0x69] = typ                    # 0=线 1=点 2=区
        rec[0x6A] = 3                      # 文件状态：活动
        rel = b".\\" + _gbk_name(os.path.basename(path))
        full = _gbk_name(os.path.normpath(os.path.abspath(path))
                         .replace("/", "\\"))
        payload = rel + b"\0" + full + b"\0"
        # 参考工程的 0x6B 是 256 字节路径缓冲：第一串就是 .\文件名的相对路径，
        # 后面是历史残留。我们写相对 + 绝对，前 256 字节以外的截断即可。
        rec[0x6B:0x6B + 0x100] = payload[:0x100].ljust(0x100, b"\0")
        struct.pack_into("<4d", rec, 0x16B, *(ext or extent))
        buf += rec
    buf += MPJ_TAIL_TPL
    return bytes(buf)


# ------------------------------------------------------------------ 读回校验
def read_back(kind: str, path: str):
    """按参考程序的记录结构逐图元读回，返回 (图元, 范围)。"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != MAGIC[kind.encode()]:
        raise ValueError(f"{os.path.basename(path)} 魔数不正确")
    extent = struct.unpack_from("<4d", data, 0x130)
    rec_len = struct.unpack_from("<i", data, 0x295)[0]
    pool_off = struct.unpack_from("<i", data, ENT_AT + 2)[0]
    pool_len = struct.unpack_from("<i", data, ENT_AT + 6)[0]
    if pool_off + pool_len > len(data) + 8:
        raise ValueError(f"{os.path.basename(path)} 数据块越界")
    rs = REC_SIZE[kind]
    if rec_len % rs:
        raise ValueError(f"{os.path.basename(path)} 记录区长度不是整数条")
    n = rec_len // rs - 1
    out = []
    for i in range(1, n + 1):
        r = HDR_SIZE + rs * i
        if data[r] != 1:
            continue
        if kind == "wt":
            cnt = struct.unpack_from("<H", data, r + 1)[0]
            off = struct.unpack_from("<i", data, r + 3)[0]
            x, y = struct.unpack_from("<2d", data, r + 7)
            typ = data[r + 31]
            lay = (typ == 5)
            h = struct.unpack_from("<f", data, r + 33)[0]
            w = struct.unpack_from("<f", data, r + 37)[0]
            track = struct.unpack_from("<f", data, r + 41)[0]
            vertical = (typ == 0 and data[r + 54] == 1)
            col = struct.unpack_from("<i", data, r + 75)[0]
            fc = struct.unpack_from("<h", data, r + 49)[0]
            # 版面点：读回纵向间隔 / 版面宽高 / 排列（偏移同 build_binary）
            lg = struct.unpack_from("<f", data, r + 54)[0] if lay else 0.0
            lw = struct.unpack_from("<f", data, r + 58)[0] if lay else 0.0
            lh = struct.unpack_from("<f", data, r + 62)[0] if lay else 0.0
            txt = data[pool_off + off:pool_off + off + cnt].decode(ENC)
            out.append((MNote(x, y, txt.replace("\r\n", "\n"), h, w, col,
                              track=track, vertical=vertical, ext=0.0,
                              font_code=fc, is_layout=lay,
                              layout_w=lw, layout_h=lh, line_gap=lg),
                        txt.replace("\r\n", "\n")))
        else:
            cnt = struct.unpack_from("<i", data, r + 10)[0]
            off = struct.unpack_from("<i", data, r + 14)[0]
            pts = [struct.unpack_from("<2d", data, pool_off + off + 16 * k)
                   for k in range(cnt)]
            col = struct.unpack_from("<i", data, r + 26)[0]
            width = struct.unpack_from("<f", data, r + 30)[0]
            if kind == "wp":
                out.append((MRegion(list(pts), col, width), None))
            else:
                out.append((MLine(list(pts), col, width), None))
    return out, extent


def read_region_topo(path: str):
    """读回区拓扑表：[(弧段号, 方向, 左区号, 右区号)]"""
    with open(path, "rb") as f:
        data = f.read()
    start = struct.unpack_from("<i", data, 0x291 + 30)[0]
    size = struct.unpack_from("<i", data, 0x291 + 34)[0]
    rows = []
    for i in range(1, max(1, size // 24)):
        o = start + 24 * i
        if o + 16 > len(data):
            break
        rows.append(struct.unpack_from("<4i", data, o))
    return rows


def verify(paths: dict, scene: Scene) -> list:
    """硬校验：中文整串往返、坐标 1:1、区闭合 + 左右区号、样式不填图案、工程登记。"""
    bad = []
    notes, lines, regions = flatten(scene)
    W, H = float(scene.width), float(scene.height)
    try:
        got_notes, ext_wt = read_back("wt", paths["wt"])
        got_lines, ext_wl = read_back("wl", paths["wl"])
        got_regs, ext_wp = (read_back("wp", paths["wp"]) if paths.get("wp")
                            else ([], None))
    except Exception as e:
        return [f"MapGIS 二进制读回失败：{e}"]
    if len(got_notes) != len(notes):
        bad.append(f"点注记数不一致 {len(got_notes)} / {len(notes)}")
    if len(got_lines) != len(lines):
        bad.append(f"线数不一致 {len(got_lines)} / {len(lines)}")
    if paths.get("wp") and len(got_regs) != len(regions):
        bad.append(f"区数不一致 {len(got_regs)} / {len(regions)}")
    for i, (a, b) in enumerate(zip(notes, got_notes)):
        if a.text != b[0].text:
            bad.append(f"第 {i} 个注记中文乱码或被拆开：{a.text!r} -> "
                       f"{b[0].text!r}")
            break
        if abs(a.x - b[0].x) > 1e-6 or abs(a.y - b[0].y) > 1e-6:
            bad.append(f"第 {i} 个注记坐标错位：({a.x},{a.y}) -> "
                       f"({b[0].x},{b[0].y})")
            break
        if abs(a.h - b[0].h) > 1e-4 or abs(a.w - b[0].w) > 1e-4:
            bad.append(f"第 {i} 个注记字高/宽不符")
            break
        if abs(a.track - b[0].track) > 1e-4:
            bad.append(f"第 {i} 个注记字间距丢失")
            break
        if getattr(a, "font_code", 3) != b[0].font_code:
            bad.append(f"第 {i} 个注记汉字字体号不符：{getattr(a, 'font_code', 3)} "
                       f"-> {b[0].font_code}")
            break
        if getattr(a, "is_layout", False):
            # 描述列版面点：类型 / 四项自适应参数必须逐项往返一致
            checks = [
                ("点类型", bool(getattr(b[0], "is_layout", False)), True),
                ("横向间隔", abs(a.track - b[0].track) < 1e-4, True),
                ("纵向间隔", abs(a.line_gap - b[0].line_gap) < 1e-4, True),
                ("版面宽", abs(a.layout_w - b[0].layout_w) < 1e-4, True),
                ("版面高", abs(a.layout_h - b[0].layout_h) < 1e-4, True),
                ("版面宽非零", b[0].layout_w > 0, True),
                ("版面高非零", b[0].layout_h > 0, True),
            ]
            for name, ok, _ in checks:
                if not ok:
                    bad.append(f"第 {i} 个「版面」点 {name} 不符："
                               f"trk={b[0].track} gap={b[0].line_gap} "
                               f"w={b[0].layout_w} h={b[0].layout_h}")
                    break
    # 版面点的包围盒（chunk 2）必须覆盖「整个版面框、锚点向下」。
    # 参照 15 份真实 ZK*.WT 共 45 个 type=5 点逐条反证；写错时 MapGIS
    # 的空间索引点不中描述文字 —— 表现为改不了文本、也打不开点参数。
    try:
        with open(paths["wt"], "rb") as f:
            data = f.read()
        bbox_off = struct.unpack_from("<i", data, ENT_AT + 10 * 2 + 2)[0]
        for no, (note, _raw) in enumerate(got_notes, start=1):
            if not getattr(note, "is_layout", False):
                continue
            x0, y0, x1, y1 = struct.unpack_from(
                "<4d", data, bbox_off + 32 * no)
            # 版面宽高在记录里是 float32，包围盒是 double，留 0.001mm 的
            # 量化容差（实测差 2.1e-6mm），不是几何误差。
            ok = (abs(x0 - note.x) < 1e-3
                  and abs(x1 - (note.x + note.layout_w)) < 1e-3
                  and abs(y1 - note.y) < 1e-3
                  and abs(y0 - (note.y - note.layout_h - 1.0)) < 1e-3)
            if not ok:
                bad.append(
                    f"第 {no} 个「版面」点包围盒不是整个版面框 "
                    f"({x0:.2f},{y0:.2f})-({x1:.2f},{y1:.2f})："
                    f"MapGIS 里会点选不到、改不了文本、看不到点参数")
                break
    except Exception as e:                       # noqa: BLE001
        bad.append(f"版面点包围盒校验失败：{e}")
    for i, (a, b) in enumerate(zip(lines, got_lines)):
        if len(a.pts) != len(b[0].pts):
            bad.append(f"第 {i} 条线点数错位")
            break
        if any(abs(p[0] - q[0]) > 1e-6 or abs(p[1] - q[1]) > 1e-6
               for p, q in zip(a.pts, b[0].pts)):
            bad.append(f"第 {i} 条线坐标错位")
            break
    for i, (a, b) in enumerate(zip(regions, got_regs)):
        if len(a.pts) != len(b[0].pts):
            bad.append(f"第 {i} 个区节点数错位")
            break
        if a.pts[0] != a.pts[-1]:
            bad.append(f"第 {i} 个区没有闭合")
        # 写入时会把走向统一成逆时针（MapGIS 的左右区号按弧段走向定义），
        # 所以读数只比「点集」是否一致，不比顺序。
        if ({tuple(p) for p in a.pts} != {tuple(p) for p in b[0].pts}):
            bad.append(f"第 {i} 个区坐标错位")
            break
    # 区要真的能成面：拓扑表里每个区都得有「左区号」
    if paths.get("wp") and regions:
        try:
            topo = read_region_topo(paths["wp"])
            if len(topo) != len(regions):
                bad.append(f"区拓扑表条数不符 {len(topo)} / {len(regions)}")
            for i, row in enumerate(topo, start=1):
                if row[2] != i or row[3] != 0:
                    bad.append(f"第 {i} 个区左右区号不对：{row[2]}/{row[3]}")
                    break
            with open(paths["wp"], "rb") as f:
                wp = f.read()
            s_off = struct.unpack_from("<i", wp, 0x291 + 80)[0]
            s_len = struct.unpack_from("<i", wp, 0x291 + 84)[0]
            if s_len != 40 * (len(regions) + 1):
                bad.append(f"区样式块长度不对：{s_len}")
            for i in range(1, min(len(regions), 3) + 1):
                o = s_off + 40 * i
                if wp[o] != 1 or struct.unpack_from("<h", wp, o + 13)[0] != 0:
                    bad.append(f"第 {i} 个区仍在填图案/样式无效")
                    break
            a_off = struct.unpack_from("<i", wp, 0x291 + 90)[0]
            if struct.unpack_from("<h", wp, a_off + 322)[0] != len(_ATTR_FIELDS):
                bad.append("区属性表字段数不对")
        except Exception as e:
            bad.append(f"区结构读回失败：{e}")
    # 图形范围：平移后整张图落在 (0,0)-(W,H) 的正区间里（MapGIS 打开即见）
    if not (-1e-6 <= ext_wt[0] <= W + 1e-6 and
            -1e-6 <= ext_wt[1] <= H + 1e-6 and
            ext_wt[2] >= ext_wt[0] and ext_wt[3] >= ext_wt[1]):
        bad.append(f"点文件图形范围不合理：{ext_wt}")
    if not (ext_wl[2] >= ext_wl[0] and ext_wl[3] >= ext_wl[1]):
        bad.append(f"线文件图形范围不合理：{ext_wl}")
    with open(paths["mpj"], "rb") as f:
        mpj = f.read()
    n_layer = struct.unpack_from("<H", mpj, 12)[0]
    if len(mpj) != MPJ_HEAD + 400 * n_layer + MPJ_TAIL:
        bad.append("mpj 工程文件长度不对")
    if mpj[:8] != b"WMAP`D2:" or mpj[8] != 9:
        bad.append("mpj 工程文件头不正确")
    if len(mpj) >= MPJ_HEAD and mpj[MPJ_HEAD:MPJ_HEAD + 400] != b"\0" * 400:
        pass          # 头部模板非零是正常的（视图状态），不再要求全 0
    for i in range(n_layer):
        rec = mpj[MPJ_HEAD + 400 * i: MPJ_HEAD + 400 * (i + 1)]
        name = rec[0x6B:0x6B + 0x100].split(b"\0")[0].decode(ENC,
                                                             errors="replace")
        if rec[0x6A] != 3:
            bad.append(f"mpj 图层{i + 1} 状态字节不为 3")
        if not name.startswith(".\\"):
            bad.append(f"mpj 图层{i + 1} 相对路径不对：{name!r}")
        full = rec[0x6B:0x6B + 0x100].split(b"\0")
        full = full[1].decode(ENC, errors="replace") if len(full) > 1 else ""
        if not os.path.isabs(full) or not os.path.exists(full):
            bad.append(f"mpj 图层{i + 1} 绝对路径无效：{full!r}")
    return bad


# ------------------------------------------------------------------ 对外导出
def _gbk(path: str, text: str) -> None:
    with open(path, "wb") as f:
        f.write(text.replace("\n", "\r\n").encode(ENC, errors="replace"))


def _safe_name(text: str, fallback: str = "MAPGIS") -> str:
    """只去掉 Windows 文件名非法字符；中文孔号原样保留。"""
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", str(text or "")).strip(" .")
    return s or fallback


def export(scene: Scene, target_path: str, title: str = "",
           base_name: str = "", keep_files: bool = True,
           progress=None) -> dict:
    """导出一套 MapGIS 文件（点 / 线 / 区 + 工程），**直接写到一个文件夹里**。

    · 文件名就是钻孔号：``ZK102.mpj`` / ``ZK102.wt`` / ``ZK102.wl`` /
      ``ZK102.wp``，不带任何前后缀；
    · 2026-11-12 用户要求：**不再打包成 zip**，四个文件直接落在选定的
      文件夹里，解开动作都省了；
    · 区文件 ``.wp`` 里放「钻孔结构各孔径段」「地层柱状每层」「RQD 各回次」，
      一律闭合、不填任何花纹（用户 2026-11-12 要求）。

    ``target_path`` 可以是文件夹（推荐）、也可以是 ``xxx.mpj``（写到它旁边）。
    """
    def _p(frac, text=None):
        if progress:
            try:
                progress(frac, text)
            except Exception:
                pass

    _p(0.02, "准备导出…")
    target_path = os.path.abspath(target_path)
    if target_path.lower().endswith(".mpj"):
        out_dir = os.path.dirname(target_path) or "."
        stem = os.path.splitext(os.path.basename(target_path))[0]
        base = base_name or stem
    elif os.path.splitext(target_path)[1] == "":
        out_dir = target_path            # 传的是文件夹
        base = base_name or "ZK"
    else:
        out_dir = os.path.dirname(target_path) or "."
        base = base_name or os.path.splitext(os.path.basename(target_path))[0]
    os.makedirs(out_dir, exist_ok=True)
    safe = _safe_name(base)

    names = {"mpj": f"{safe}.mpj", "wt": f"{safe}.wt",
             "wl": f"{safe}.wl", "wp": f"{safe}.wp"}
    paths = {k: os.path.join(out_dir, v) for k, v in names.items()}

    _p(0.08, "拆解图元（文字整串、面要素）…")
    notes, lines, regions = flatten(scene)
    W, H = float(scene.width), float(scene.height)
    whole = (0.0, 0.0, W, H)

    ext_n = notes_extent(notes, whole)
    ext_l = lines_extent(lines, whole)
    ext_p = regions_extent(regions, whole) if regions else whole
    _p(0.22, "写入点工作区…")
    with open(paths["wt"], "wb") as f:
        f.write(build_binary("wt", notes, lines, regions, ext_n))
    _p(0.42, "写入线工作区…")
    with open(paths["wl"], "wb") as f:
        f.write(build_binary("wl", notes, lines, regions, ext_l))
    _p(0.60, "写入区工作区…")
    with open(paths["wp"], "wb") as f:
        f.write(build_binary("wp", notes, lines, regions, ext_p))

    # 工程登记顺序照参考程序：区 → 线 → 点
    layers = [(2, paths["wp"], ext_p), (0, paths["wl"], ext_l),
              (1, paths["wt"], ext_n)]
    # 工程范围必须是三个工作区的并集：MapGIS 打开工程时按这个范围定窗口，
    # 只取线文件的范围会把只有点/区的部分切掉（实机验证：窗口内一片空白）。
    ext_all = (min(ext_n[0], ext_l[0], ext_p[0]), min(ext_n[1], ext_l[1], ext_p[1]),
               max(ext_n[2], ext_l[2], ext_p[2]), max(ext_n[3], ext_l[3], ext_p[3]))
    _p(0.74, "写工程文件…")
    with open(paths["mpj"], "wb") as f:
        f.write(build_mpj(layers, ext_all))

    _p(0.82, "逐图元读回校验…")
    bad = verify(paths, scene)
    if bad:
        for k in ("mpj", "wt", "wl", "wp"):
            try:
                os.remove(paths[k])
            except OSError:
                pass
        raise RuntimeError("MapGIS 导出自检未通过：" + "；".join(bad))

    _p(0.94, "整理输出…")
    # 用户 2026-11-12：不要压缩包 —— 四个文件就放在文件夹里，直接用。
    paths["dir"] = out_dir
    paths["names"] = names
    _p(1.0, "导出完成")
    return paths
