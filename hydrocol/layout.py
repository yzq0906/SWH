# -*- coding: utf-8 -*-
"""版式引擎：把 Project 数据编译成 Scene（纸面 mm 图元）。

固定规矩
--------
* 列宽固定（COLUMNS 常量），不随数据量变化；
* 表格纵向长度 = 终孔深度 × 1000/比例尺，1:200 即 5mm/m；
* 深度标尺、层界线、RQD 条、力学样标记全部按同一比例尺定位；
* RQD 横轴按实测最大值自动取整（自动比例尺），每 10 条一组标平均值。
"""
from __future__ import annotations

import math
from typing import List, Tuple

from .prims import (Scene, text_width, char_width, char_ratio, wrap_text,
                    measured_width, tracked_width, text_lines, line_centers,
                    mgis_text_width, mgis_em_count,
                    Text as PText, CAD_V_GROW,
                    L_FRAME, L_TABLE, L_TEXT, L_PATTERN, L_DATA, L_TITLE)
from .model import Project, Layer, RQDItem, Sample, _f
from . import patterns

# ------------------------------------------------------------------ 版式常量
# 列宽来源：参考图像素实测（原图列界 x = 33,73,113,174,255,336,742,823,863,
# 924,1046,1086,1167），按 1px = 0.2465mm 换算，取整到 0.5mm。
# 共 12 列：深度标尺与地层代号是两个 10mm 窄列；地层柱状花纹带是独立 20mm 列，
# 与右侧描述列之间有竖线分隔（参考图如此）。
COLUMNS: List[Tuple[str, str, float]] = [
    ("depth",  "深度标尺(米)",          10.0),
    ("code",   "地层代号",              10.0),
    ("delev",  "地层深度及标高(米)",    15.0),
    ("struct", "钻孔结构",              20.0),
    ("lith",   "地层柱状",              20.0),
    ("desc",   "水文地质及工程地质特征", 100.0),
    ("rqd",    "RQD值(%)",              20.0),
    ("rqdavg", "RQD平均值",             10.0),
    ("aq",     "含隔水层判断",          15.0),
    ("aqg",    "含水层岩组划分",        30.0),
    ("smp",    "力学样位置及编号",      10.0),
    ("rmk",    "备注",                  20.0),
]
TABLE_W = sum(c[2] for c in COLUMNS)          # 280.0 mm —— 固定，不随数据变化

M_FRAME = 4.5      # 图框（单线）到纸边的距离（照图 19px ≈ 4.7mm）
M_IN = 5.0         # 兼容旧常量
M_OUT = 4.0        # 兼容旧常量
# 2026-11-23 用户要求：外边框线宽 0.5mm、外框相对内框外扩间隔 1.5mm
OUT_FRAME_W = 0.5   # 外边框线宽（原 0.2）
OUT_FRAME_GAP = 1.5 # 外边框相对图框基准线的外扩间隔（原 2.5）
TITLE_H = 20.0     # 图名栏高（照图：图名 + 下方比例尺）
INFO_H = 27.0      # 信息栏高（照图：左三行 / 中方位角·倾角 / 右孔口坐标三行）
# 2026-11-18 实测参考工程 ZK102.WT/WL：表头带 y=5.6~45.6，高【40.0】mm。
# 之前取 44 让整张图的表体相对图框顶往下 4mm，深度刻度、表头文字全部跟着偏，
# 用图框顶做基准对比时表头差 4mm、表体差 4mm 互相矛盾，就是这里来的。
HEAD_H = 40.0
TABLE_X0 = 8.0     # 表格左边界
GAP_FRAME = 5.0    # 表格下边到图框底内线的间距（用户要求 5mm）
FRAME_PAD_R = 5.0  # 表格右边界 → 图框右边线的间距

# 图签：88.0 x 52.5 mm，放在【外围图框外面】的右下角。
# 用户要求：底边与图框底边齐平（底边对底边），图框右边线 → 图签左边之间
# 留一条细缝（隔一丢丢距离），右边贴纸边不留白。
# 2026-11-19 用户给出参考工程 E:\图签\图签.WL/.WT：外框实测 88.0 x 52.5mm，
# 七行等高各 7.5mm（横线 y = -565.52 / -573.02 / -580.52 / -588.02 /
# -595.52 / -603.02，行距 7.5），四列宽 19.88 / 24.12 / 19.88 / 24.12mm。
BLOCK_W = 88.0     # 图签宽（参考实测 88.0）
BLOCK_ROW_H = (7.5,) * 7                       # 七行等高，各 7.5mm（参考实测）
BLOCK_H = sum(BLOCK_ROW_H)                      # 52.5mm
BLOCK_GAP = 5.0    # 图框右边线 → 图签左边的间距（图签在框外，"隔一丢丢"）
BLOCK_PAD = 5.0    # 兼容旧常量（图签已在框外，不再用于定位）
M_RIGHT = 0.25     # 右侧纸边：不留白，仅留 0.25mm 让图签外框线不被裁掉
BLOCK_ROWS = len(BLOCK_ROW_H)   # 7 行
# 参考图签 E:\图签\ 是按【1:100】图纸量的尺寸。图幅比例尺分母变化时，
# 图签（外框 / 行列 / 字号 / 字距 / 线宽 / 与图框的缝）整体按同一系数缩放：
#   1:100 → k=1.0，88×52.5mm（参考原尺寸）
#   1:200 → k=0.5，44×26.25mm
TB_REF_SCALE = 100


def tb_scale(scale: int) -> float:
    """图签缩放系数 = 100 / 图幅比例尺分母（比例尺分母越大，图签越小）。"""
    return TB_REF_SCALE / float(scale or TB_REF_SCALE)
# 2026-11-19 用户曾要求「暂时先去掉图签这个模块」，现按用户新要求恢复：
# 图签重新画在图框外右下角，位置/参数照参考工程 E:\图签\ 还原。
SHOW_TITLE_BLOCK = True
# 2026-11-19 用户：图签署名栏四列宽改为 20 / 24 / 20 / 24（合计 88mm）。
BLOCK_CW = [20.0, 24.0, 20.0, 24.0]   # 签署栏四列宽：标签 / 人名 / 项目名 / 数值
# 图签四列文字【居中】，可用宽按 CAD 换字体的膨胀留余量：CAD 的文字高度是
# **大写字母高**，simhei 的汉字实际是 1.0 个 em、约 1.48 倍字高，换字体后
# 还可能再宽一点。「总工程师」「法人代表」「资料来源」这四个字放进 20mm 的列，
# 不留余量就会在 CAD 里顶到竖线上（用户 2026-11-12「图签里的文字要居中」）。
# 这里取 1.30：预览里字号只缩两成，CAD 里最多轻微贴线，不至于压线。
TB_CAD_SAFE = 1.30
# 2026-11-19 用户重新给出【图签精确字距规格】（覆盖 11-13 的 10/30mm）：
#   两个字            → 高3.5 宽3.5 间隔1
#   三个字（第二列除外）→ 高3.5 宽3.5 间隔0.5
#   第二列（人名列）   → 高3.5 宽3.5 间隔3（不论字数）
#   四个字            → 高3.5 宽3.5 间隔1
TB_TWO_TRACK = 1.0
TB_THREE_TRACK = 0.5
TB_FOUR_TRACK = 1.0
TB_NAME_COL_TRACK = 3.0    # 第二列（人名）：间隔3
TB_CELL_PAD = 0.5          # 文字两端到格线的最小留白（mm）
TB_FILL_PAD = 1.5          # 签署栏文字撑满方框时，两端各留的空隙（mm）
TB_FILL_GAP_MAX = 2.0      # 撑满时间隔上限（×字宽）——「间隔要适中」
# 描述列 type=5「版面」点的版面宽 / 高：用户 2026-11-13 指定固定值，
# 不再随每层文字行数变化。描述格净宽 100mm，90mm 框居中后左右各留 5mm。
MGIS_DESC_LW = 90.0
MGIS_DESC_LH = 10.0

# 图签第二行（图名）排版：用户 2026-11-12「改为一排，调整合适的间隔」，
# 随后「文字高度高一点，要适中，不要太小也不要太大」。
# 一排 26 字 + CAD 换字体放大 25% 是硬约束：字距必须 >0.25 倍字高才不叠字。
# 上一版字距留到 0.36 倍、两端各留 2.5mm，字高只有 2.38mm，明显偏小；
# 2.64mm 仍比上一行（单位名称 3.5mm）小一截，看不出「图名」的分量。
# 这一版在【不叠字】的前提下把可用宽度用满：字距 0.30 倍字高（换字体后仍留
# 0.13mm 净缝）、两端留白收到 1.2mm、整行铺到 99%，字高提到约 2.72mm
# （7mm 行高的 39%）。这是 26 字 / 88mm 图签的几何上限——再高就只能压缩字距
# 到叠字，或把图签加宽 / 图名拆两排，均与当前版式冲突。短图名封顶 3.0mm，
# 不会显得过大。
# 注意这里是【逐字 TEXT】：换字体后字心不动，中间字的膨胀被字距吸收，
# 整行外廓只多出首尾各半个字。
TB_TITLE_PAD = 1.2        # 图名两端到图签内框的最小留白（mm）
TB_TITLE_H_MAX = 3.0      # 图名字高上限：短图名也不放大过头（适中）
TB_TITLE_H_MIN = 1.6      # 字高下限（极端超长图名的可读底线）
TB_TITLE_H_STEP = 0.02    # 字高取整步长，保证反推结果绝不越界
TB_TITLE_CAD_TOL = 1.25   # CAD 换字体后字身放大容差
TB_TITLE_TRACK = 0.30     # 字距系数（>0.25 膨胀下限，留出可见字缝）
TB_TITLE_TRACK_CAP = 0.62 # 字距上限，避免拉得稀稀拉拉
TB_TITLE_FILL = 0.99      # 换字体后整行外廓最多占可用宽的比例（其余留白）
TB_TITLE_NET_MIN = 0.12   # 换字体后相邻两字的最小净缝（mm），缩字时保底

# ------------------------------------------------------------------ 表头尺寸
# 参考设计稿上标注的小数字就是【毫米】尺寸（用户 2026-11-11 确认「单位是 mm」）。
# 这组常量逐项对应设计稿的尺寸链，只作用于「图名下面的钻孔参数栏」，
# 不动图名、列头、图签。单位一律 mm。
# 未启用项（用户 2026-11-11 明确「比例尺不要加方框」）：
#   INFO_TITLE_TO_BOX / INFO_SCALE_BOX_H —— 比例尺保持散排文字，不画框；
#   INFO_SEG_W / INFO_LABEL_GAP —— 日期仍整串填写（此前要求「终孔深度
#   下划线和上面的线一样长」），不拆三段方框。
# INFO_ROWS_H = 20mm 是设计稿标注的三行区高度，散排比例尺下实测约
# 20.8mm 已符合，故行距保持 5.25mm，不再按「框底起算」重算。其余尺寸均已生效。
INFO_TITLE_TO_BOX = 5.5          # 图名基线 → 比例尺框顶
INFO_SCALE_BOX_H = 4.5           # 比例尺框高
INFO_LABEL_GAP = 2.0             # 标签 → 填写线
INFO_SEG_W = (15.0, 10.0, 10.0)  # 年 / 月 / 日 三段填写宽度
INFO_TIGHT = 0.5                # 字与线之间的紧间隙（设计稿多处标 0.5）
# 用户 2026-11-11：「X、Y、H 往前挪一小丢丢」——字母原来紧贴数值（只差 0.9mm），
# 现在把字母整体左移 1mm，与右侧数值拉开一个明显但克制的空档。
INFO_LTR_GAP = 1.5              # X/Y/H 字母右缘 → 填写线左端的间隙
INFO_COORD_GAP = 2.5            # 「孔口坐标」末字 → X/Y/H 字母
INFO_EDGE = 3.5                # 行末（「米」）→ 表格右边界留白
INFO_DEPTH_GAP = 2.4            # 「终孔深度」标签 → 填写框
INFO_FIELD_W = 15.0             # 开孔方位角 / 开孔倾角 填写线长
INFO_COORD_W = 30.0             # 孔口坐标 X/Y/H 填写线长
INFO_ROWS_H = 20.0              # 参数三行区总高（含上下留白，设计稿标注 20）

# 字号：全部由参考图像素实测换算（1px = 0.2465mm）
# 2026-11-19 用户「字体太大的改小一点，小的改大一点，适中就行」：
# 只调整预览 / DXF / PDF / PNG 一侧的字号，MapGIS 的 mgis_h 旁路不动
# （标题 12 / 力学样 1.5 是用户逐项给过的精确规格，改了就对不上参考工程）。
#   图名  11.0 → 9.0   原来一张图上"图名"比表头大三倍多，压得其它字很小；
#   力学样 1.5 → 2.0   原来 1.5mm 在手机上基本看不清，与 3.5 的表头反差过大；
#   其余（表头 3.45 / 正文 2.7 / 描述 2.5）本来就在中间，保持原样。
F_TITLE = 9.0      # 图名字高（DXF/预览侧）；MapGIS 侧由 mgis_h=12 单独指定
TITLE_PAD = 6.0    # 图名两端到图框线的最小留白（mm）
F_HEAD = 3.45      # 表头字高（照图 14px）
F_BODY = 2.7       # 表体正文（照图 11px）
F_DESC = 2.5       # 地层描述正文：照图实测 2.46mm、行距 2.88mm（1.18 倍）
F_SMALL = 2.5      # 表体次级文字
F_TINY = 2.0       # 标注小字

# 力学样标记（照参考图实测）：通栏小格，格高约 7px、编号字高约 6px
# 2026-11-19：原来的格高 1.75 / 编号 1.5 在 CAD 和手机上都太小，
# 放大到 2.4 / 2.0，字在格内上下各留 0.2mm，不顶格线。
# MapGIS 侧编号仍用用户指定的 1.5（见 _draw_samples 的 mgis_h）。
SMP_BOX_H = 2.4    # 样品小格高度（mm）
F_SMP = 1.55       # 样品编号字高（mm）

# 表头文字块高度：参考图各列竖排文字块高都在 88~103px（约 23mm），
# 与字数无关 —— 字少的列把字距拉开，字多的列收紧。
HEAD_BLOCK_H = 23.0
HEAD_GAP_H = 1.32      # 表头各块之间的间距
# 竖排字距在 DXF 里的系数，来自 prims.CAD_V_GROW（与 render_dxf 共用）；
# DXF 字高改按 cap height 写入后已归一为 1.0（2026-11-19），
# 表头块堆叠按它给竖排块占位，见 _head_block_h。
HEAD_V_CAD = CAD_V_GROW
FRAC_GAP = 2.00        # 真分数：分子/分母到分数线的净空（MapGIS 汉字墨迹近乎满格，
                       # 1.4mm 时字底会贴到线上，留到 2.0mm 才清爽）

# ------------------------------------------------------------------ 第三列纵向规格
# 2026-11-19 用户：「第三列的数据往上移一丢丢，不要越过横线」。
# 下面这一组数字不是拍脑袋，是用桌面参考工程《32.ZK102水文柱状图》的
# .WT 注记参数 + 同工程 JPG 的逐行像素反算出来的（tools/ref_rows.py、
# tools/ref_frac_v.py）：
#   MapGIS 把 "/分子/分母/" 画成【上下真分数】，规则是
#     · 分数线落在【注记 y】上；
#     · 分母（标高）底边 ≈ 分数线下方 2.92mm（字高 3.5 时实测）；
#     · 分子（深度）顶边 ≈ 分数线上方 3.85mm（字高 3.5 时实测）。
#   预览里我们自己画分数线：分子/分母各高 2.5mm、离线 0.55mm，
#   于是分子顶 = 线上方 3.05mm、分母底 = 线下方 3.05mm。
#   导出端（render_mapgis._merge_fracs）把 MapGIS 的分数线对齐到预览的
#   分数线，两边就长在同一处；再用 DEL_EV_CLEAR 留出到层界横线的安全缝。
MG_FRAC_H = 3.50       # 第三列分数在 MapGIS 里的字高（用户规格）
MG_FRAC_DOWN = 2.92    # MapGIS：分母底边在分数线下方多少
MG_FRAC_UP = 3.85      # MapGIS：分子顶边在分数线上方多少
DEL_EV_H = 2.50        # 预览里第三列数字的字高
DEL_EV_GAP = 0.55      # 预览里数字到分数线的净距
DEL_EV_CLEAR = 1.20    # 分数块底边到层界横线的安全缝

# ------------------------------------------------------------------ 表头排法
# 2026-11-12 用户要求：**表头文字一律在格内居中**（原来照参考图各列偏上，
# 视觉上整排字都顶着格子上沿），且「深度 / 标尺」之间要有一条【分数线】。
# 现在改成「块堆叠」：每列若干块自上而下紧排，整列再在表头格里垂直居中。
#   ("v", 文字, 字距mm)     竖排，字距 = 相邻两字中心距
#   ("h", 文字)             横排（字高 F_HEAD）
#   ("s", 文字)             横排小字（F_SMALL）
#   ("x", 文字, 铺开宽mm)    横排、字距拉开铺满
#   ("m", 多行文字, 行距系数) 横排折行，每行都以列中线居中
#   ("frac", 分子, 分母)     真分数：分子在上、分数线居中、分母在下
HEAD_LAYOUT = {
    # 2026-11-18 用户（照参考工程 ZK102.WT 实测）：各竖排列的字心步距
    # = 字高 3.5 + 参考工程里的「字间距」。原来 备注 只排 7.5、含隔水层
    # 只排 4.2，字挤在格子中段，跟参考图"上下撑满"的样子对不上。
    "depth":  [("v", "深度标尺", 5.5), ("s", "(米)")],       # 参考字间距 2.0
    "code":   [("v", "地层代号", 7.5)],                        # 4.0
    # 2026-11-12 用户曾要求「地层深度 / 及标高」用真分数；2026-11-13 照参考图
    # 改为「栏名折行 + 深度/标高分数」，见下面的 "delev"。
    # 2026-11-13 用户（照参考图改）：列头上半是**整串折行**的栏名
    # 「地层深 / 度及标 / 高（米）」，下半才是【深度 / 标高】真分数
    # —— 分数正好对应表体每层写「深度在上、标高在下」的写法。
    # 原来是 ("frac","地层深度","及标高")，把一句栏名硬拆成分子分母，
    # 语义和参考图都不对。
    # 2026-11-19 用户：「表头第三列拆开写，横排文字」——把原来的多行块
    # ("m","地层深\n度及标\n高（米）") 拆成【三个独立的横排块】，每块在
    # MapGIS .wt 里是一条单独注记，各自带自己的字高/字宽/字间距：
    #   地层深 h3.5 w3.5 间隔1 / 度及标 h3.5 w3.5 间隔1 /
    #   高（米）h3.5 w3.5 间隔0；下面 /深度/标高/ h3.5 w3.5 间隔0。
    # 预览/DXF/PDF 也按这三个横排块排（每块以列中线居中），与 MapGIS 一致。
    "delev":  [("h", "地层深"), ("h", "度及标"), ("h", "高（米）"),
               ("frac", "深度", "标高")],
    "struct": [("v", "钻孔结构", 7.5)],                        # 4.0
    "lith":   [("x", "地层柱状", 20.0), ("s", "1:200")],
    "desc":   [("x", "水文地质及工程地质特征", 84.0)],
    "rqd":    [("h", "RQD值"), ("s", "(%)")],   # 格底另画 25/50/75 刻度
    "rqdavg": [("v", "RQD平均值", 4.5)],                       # 1.0
    "aq":     [("v", "含隔水层判断", 5.0)],                     # 1.5
    "aqg":    [("frac", "含水层", "岩组划分")],
    "smp":    [("v", "力学样位置及编号", 4.5)],                 # 1.0
    "rmk":    [("v", "备注", 18.5)],                           # 15.0
}

# 参考图 RQD 值列：25/50/75 刻度数字中心距表头格的相对位置
RQD_TICK_FRAC = 0.848

# ------------------------------------------------------------------ 表头 MapGIS 覆盖
# 用户 2026-11-16：MapGIS 文件里表头文字要与桌面参考工程《32.ZK102水文柱状图》
# 一致 —— 宋体（字体号 1）、字高 3.5mm、字宽 3.5mm、字距按列照参考 WT 实测。
# 这些参数只通过 Text 的 mgis_* 旁路写进 .wt；预览 / DXF / PDF / PNG 一律忽略，
# 版式一点不变。字距 = 参考 WT 的「字间距」字段（相邻字心步距 - 字高）。
MG_HEAD_FONT = 1       # 1 = 宋体（参考工程表头全用宋体）
MG_HEAD_H = 3.5        # 参考工程表头字高 3.5mm
MG_HEAD_W = 3.5        # 参考工程表头字宽 3.5mm
# 每列各块的字距（mm），按 HEAD_LAYOUT 的块顺序；frac 块分子/分母共用一个值。
# 2026-11-17 用户规格：表头文字全部居中、间隔 0、不要超过横线。旧版的
# 2.0/4.0/15.0 等大间隔把字拉宽越过格线，这里统一改成 0：字心步距=字高，
# 字紧贴不越线，配合 _mg_head_apply 的 3.5 高 / 3.5 宽 / 宋体1 / 居中。
MG_HEAD_TRACK = {
    "depth":  (2.0, 0.0),     # 深度标尺、(米)          —— 参考工程实测
    "code":   (4.0,),         # 地层代号
    "delev":  (1.0, 1.0, 0.0, 0.0),  # 地层深 t1 / 度及标 t1 / 高（米） t0 / /深度/标高/ t0
    "struct": (4.0,),         # 钻孔结构
    "lith":   (1.5, 1.0),     # 地层柱状、1:200
    "desc":   (3.0,),         # 水文地质及工程地质特征
    "rqd":    (1.0, 0.0),     # RQD值、(%)
    "rqdavg": (1.0,),         # RQD平均值
    "aq":     (1.5,),         # 含隔水层判断
    "aqg":    (1.0, 1.0),     # /含水层/岩组划分/
    "smp":    (1.0,),         # 力学样位置及编号
    "rmk":    (15.0,),        # 备注
}

# 个别表头块的「字高 / 字宽」与表头默认值（3.5 / 3.5）不同，按参考工程覆盖：
#   lith 的第 2 块「1:200」在参考工程里是 3.0 / 3.0。
MG_HEAD_HW = {("lith", 1): (3.0, 3.0)}


# 2026-11-17 用户要求 MapGIS 表头文字「放在合适的位置」，对齐桌面参考工程
# 《32.ZK102水文柱状图》。以【表头格上沿】为共同基准逐列量得：参考里各列
# 表头字心距上沿约 2~9mm，而我们的表头带只有 44mm（参考约 62mm）+ 整列居中，
# 字心落到距上沿 12~22mm，整体偏低。差值（正值=在 .wt 里上移多少 mm）：
#   深度标尺 +10 / 地层代号 +12 / 钻孔结构 +12 / RQD值 +6 / RQD平均值 +7 /
#   含隔水层 +9 / 力学样 +9 / 备注 +13；横排栏名（水文特征列除外，本就吻合）
#   地层柱状 +8 / 1:200 -5 / 含水层-岩组划分 0。
# 只写 Text.mgis_dy（.wt 注记定位点），预览/DXF/PDF/PNG 完全不受影响。
# 描述列（desc）整列不动 —— 用户明确要求该列下的文字不移动。
# 2026-11-18 更正：表头/信息栏位置改由 render_mapgis.REF_ALIGN 统一按参考工程
# 坐标对齐（含横纵两向），本表全部置 0，避免与 REF_ALIGN 叠加把表头推过头。
# 之前的 +6~13mm 上移基于错误的归一化基准，实测方向/量值都不对，已废弃。
MG_HEAD_DY = {
    "depth":  (0.0, 0.0),
    "code":   (0.0,),
    "delev":  (0.0, 0.0, 0.0, 0.0),
    "struct": (0.0,),
    "lith":   (0.0, 0.0),
    "rqd":    (0.0, 0.0),
    "rqdavg": (0.0,),
    "aq":     (0.0,),
    "aqg":    (0.0, 0.0),
    "smp":    (0.0,),
    "rmk":    (0.0,),
}


def _mg_head_apply(sc, n0, bi, key):
    """把本块新增的 Text 挂上 MapGIS 表头覆盖（只影响 .wt）。

    n0 是调用前 ``len(sc.prims)``；只处理这段新增对象里的 Text，
    分数线等 Line 不受影响。bi 是块序号，用来从 MG_HEAD_TRACK / MG_HEAD_DY
    取该块字距与纵向微调。
    2026-11-18：同时挂 mgis_max_w = 列宽−1.2 —— 用户要求「表头文字全部
    居中，不要超过横线」，行宽超出时导出端自动按比例缩字。
    """
    trk = MG_HEAD_TRACK.get(key, ())
    mg_track = float(trk[bi]) if bi < len(trk) else 0.0
    dys = MG_HEAD_DY.get(key, ())
    mg_dy = float(dys[bi]) if bi < len(dys) else 0.0
    mg_h, mg_w = MG_HEAD_HW.get((key, bi), (MG_HEAD_H, MG_HEAD_W))
    # 2026-11-18：表头不再按列宽缩字。用户这一轮明确要求「表头/分数一律
    # 3.5」，参考工程 ZK102.WT 里 "高 (米)" 本身就有 17.5mm > 15mm 的列宽、
    # "/含水层/岩组划分/" 也是 39.5mm > 30mm —— 按参考工程原样写，
    # 缩字反而和参考图对不上。只有图签那种"绝对不能越格"的地方才挂上限。
    # 2026-11-18 用户：「地层深度及标高(米)/深度/标高/ 这一列的内容要在
    # 对应的列之间，/含水层/岩组划分/ 这一列也是」——表头的分数串合并后
    # 宽 24.5mm / 44mm，远超 delev 15mm / aqg 30mm 的列宽，越线压邻列。
    # 给分子/分母 Text 挂 max_w = 列宽−1.2，导出端合并时会继承它并按列宽
    # 等比缩字，使串落在列内且居中。非分数块（竖排表头、普通文字）不挂，
    # 保持参考工程的原始字高字距。
    # 2026-11-19 用户重新给出【逐字段精确字号】：/深度/标高/ 高3.5 宽3.5
    # 间隔0、/含水层/岩组划分/ 高3.5 宽3.5 间隔1，全部居中。这里要严格按
    # 3.5 输出（参考工程 ZK102.WT 实测这两条就是 3.5、宽 24.5/39.5mm，
    # 本身超出列宽但不缩字）。因此本轮【撤销】上一版的 mgis_max_w 缩字：
    # 一旦挂上限，导出端会把字缩到 <3.5，与用户给的精确字号冲突。
    _frac_mw = None
    for prim in sc.prims[n0:]:
        if isinstance(prim, PText):
            prim.font_code = MG_HEAD_FONT
            prim.char_w = mg_w
            prim.mgis_h = mg_h
            prim.mgis_note_track = mg_track
            if mg_dy:
                prim.mgis_dy = mg_dy
            if _frac_mw and getattr(prim, "mgis_frac", None):
                prim.mgis_max_w = _frac_mw


def _mg_set(prim, h=None, w=None, track=None, font=None, max_w=None):
    """给【一个】Text 挂 MapGIS 专用参数（只写进 .wt，不动预览/DXF/PDF/PNG）。

    2026-11-17 用户给出逐字段精确规格：不同文字用不同字高/字宽/字间距/
    汉字字体号。这里统一挂到 PText 的旁路字段，缺失的参数保持不变。
    2026-11-18 追加 max_w：该注记在 MapGIS 里的最大行宽（mm），超过时
    导出端按比例缩字（字高/字宽/间隔同步缩），保证「不要超过横线」。
    """
    if not isinstance(prim, PText):
        return
    if h is not None:
        prim.mgis_h = float(h)
    if w is not None:
        prim.char_w = float(w)
    if track is not None:
        prim.mgis_note_track = float(track)
    if font is not None:
        prim.font_code = int(font)
    if max_w is not None:
        prim.mgis_max_w = float(max_w)


def _mg_apply_range(sc, n0, h=None, w=None, track=None, font=None, max_w=None):
    """给 sc.prims[n0:] 里所有 Text 挂同一组 MapGIS 参数（见 _mg_set）。"""
    for prim in sc.prims[n0:]:
        _mg_set(prim, h, w, track, font, max_w)


def mm_per_m(scale: int) -> float:
    """比例尺 -> 每米对应纸面毫米。1:200 -> 5.0 mm/m"""
    return 1000.0 / float(scale or 200)


def col_x() -> dict:
    """返回 {key: (x0, x1)}"""
    out, x = {}, TABLE_X0
    for key, _t, w in COLUMNS:
        out[key] = (x, x + w)
        x += w
    return out


# ------------------------------------------------------------------ 小工具
def _fit_height(s: str, max_w: float, h: float, min_h=1.2, wf=1.0) -> float:
    """把字高缩到能放进 max_w"""
    w = text_width(s, h, wf)
    if w <= max_w or w <= 0:
        return h
    return max(min_h, h * max_w / w)


def _put_center(sc: Scene, x0, x1, y, s, h=F_BODY, valign="middle", **kw):
    sc.text((x0 + x1) / 2.0, y, s, height=h, align="center", valign=valign, **kw)



def _parse_rich(s: str):
    """解析地层代号里的上下标标记：Q_4^{es} / γ_5^3

    返回 [(文字, 类型)]，类型 n=正常、sub=下标、sup=上标。
    这样就不用依赖字体里的上下标字符（黑体没有 ᵉˢ 这类字形，会显示成方框）。
    """
    out, i, n = [], 0, len(s)
    while i < n:
        ch = s[i]
        if ch in "_^" and i + 1 < n:
            kind = "sub" if ch == "_" else "sup"
            if s[i + 1] == "{":
                j = s.find("}", i + 2)
                if j > 0:
                    out.append((s[i + 2:j], kind))
                    i = j + 1
                    continue
            out.append((s[i + 1], kind))
            i += 2
            continue
        buf = ch
        i += 1
        while i < n and s[i] not in "_^":
            buf += s[i]
            i += 1
        out.append((buf, "n"))
    return out


def _draw_code(sc: Scene, x0, x1, cy, s, h):
    """地层代号：普通字 + 上下标，整体在列内居中"""
    s = str(s or "").strip()
    if not s:
        return
    tokens = _parse_rich(s)
    hsub = h * 0.62

    def _widths(hh):
        hh2 = hh * 0.62
        return [(text_width(t, hh if k == "n" else hh2), k) for t, k in tokens]

    ws = _widths(h)
    total = sum(w for w, _k in ws)
    max_w = (x1 - x0) - 1.2
    if total > max_w:
        h = max(1.2, h * max_w / total)
        hsub = h * 0.62
        ws = _widths(h)
        total = sum(w for w, _k in ws)
    x = (x0 + x1) / 2.0 - total / 2.0
    for (text, kind), (w, _k) in zip(tokens, ws):
        if kind == "n":
            sc.text(x, cy, text, height=h, align="left", valign="middle")
        elif kind == "sub":
            sc.text(x, cy + h * 0.30, text, height=hsub,
                    align="left", valign="middle")
        else:
            sc.text(x, cy - h * 0.32, text, height=hsub,
                    align="left", valign="middle")
        x += w


def _hspread(sc: Scene, x0, x1, y, s, h=F_HEAD):
    """一行字按字距均匀拉开铺满 [x0,x1]（照图「地层柱状」「水文地质…」的画法）。

    2026-11-12：整行是**一个文字对象** —— 用字距（track）摊开，不再拆成单字。
    """
    s = str(s or "")
    n = len(s)
    if n == 0:
        return
    span = x1 - x0
    hh = min(h, span / (n * 0.62))       # 保证字与字之间有明显空隙
    step = span / n
    avg = measured_width(s, hh) / n
    if avg > step and avg > 0:           # 字比格还宽：整行缩到刚好不叠字
        hh *= step / avg
        avg = measured_width(s, hh) / n
    track = max(0.0, step - avg)
    # 2026-11-18 修「水文地质及工程地质特征」在 MapGIS 里偏左 5.6mm：
    # 原来用 align="left" + x=首字位置，导出时 MapGIS 按自己的字宽/字距
    # （3.5 / 3.0）排，串宽只有 68.5mm 而不是铺满列宽的 84mm，整串就贴着
    # 左端缩在左边。改成 align="center"、x=列中线 —— 预览渲染宽度不变
    # （tracked_width 对称展开），导出时按 MapGIS 串宽以列心居中，与参考一致。
    sc.text((x0 + x1) / 2.0, y, s, height=hh, align="center",
            valign="middle", track=track)


def _tb_edge_grow(s: str, size: float) -> float:
    """换字体后整行外廓多出来的宽度：只有首尾两个字各向外胀半个字。

    中间每个字的膨胀都落在程序排好的字距里（逐字 TEXT 的字心不动），
    所以外廓增量 ≠ 整行 × 容差，而只等于首尾两个半字的膨胀量。
    """
    if not s:
        return 0.0
    return (TB_TITLE_CAD_TOL - 1.0) * size * (
        char_ratio(s[0]) + char_ratio(s[-1])) / 2.0


def _tb_fit_size(s: str, span: float) -> float:
    """反推【一排】能放下、且 CAD 换字体后不叠字 / 不顶框的最大字高。

    整行外廓 = 字身总宽 + 字距×(字数-1) + 首尾膨胀；按「外廓 ≤ 可用宽
    × FILL」反解字高，向下取到 0.02mm 网格，宁可略小也绝不越界。
    字距系数 0.30 > 相邻两字的膨胀增量 0.25，故字间始终有净缝；
    字高上限 3.0mm 保证短图名不会大得突兀。
    """
    n = len(s)
    nat = sum(char_ratio(c) for c in s)
    edge = _tb_edge_grow(s, 1.0)     # 字高为 1 时的外廓增量
    coeff = nat + TB_TITLE_TRACK * max(0, n - 1) + edge
    if coeff <= 0:
        return TB_TITLE_H_MIN
    v = min(TB_TITLE_H_MAX, span * TB_TITLE_FILL / coeff)
    v = math.floor(v / TB_TITLE_H_STEP) * TB_TITLE_H_STEP
    return max(TB_TITLE_H_MIN, round(v, 3))


def _tb_draw_line(sc: Scene, x0, x1, y, line: str, size: float):
    """按真实字宽排一行图名：先保证 CAD 换字体不叠字、不顶框，再摊字距。

    整行是**一个文字对象**（字距 track 表达拉开量）。
    """
    n = len(line)
    if not n:
        return
    span = x1 - x0
    w = size * sum(char_ratio(c) for c in line)
    gap = TB_TITLE_TRACK * size
    edge = _tb_edge_grow(line, size)
    # 兜底：极端超长行按「换字体后外廓」整体缩一号，绝不越界。
    # 等比缩小会连字缝一起缩小，所以缩完要给字距留「相邻字膨胀 + 最小净缝」
    # 的保底；补字距会加宽一点，再迭代收敛，保证任何长度都不叠字。
    worst = w + edge + gap * (n - 1)
    if worst > span and worst > 0:
        k = span / worst
        size, w, gap, edge = size * k, w * k, gap * k, edge * k
        need = (TB_TITLE_CAD_TOL - 1.0) * size + TB_TITLE_NET_MIN
        if gap < need:
            gap = need
            for _ in range(3):
                worst = w + edge + gap * (n - 1)
                if worst <= span:
                    break
                k = span / worst
                size, w, edge = size * k, w * k, edge * k
                gap = max(gap * k,
                          (TB_TITLE_CAD_TOL - 1.0) * size + TB_TITLE_NET_MIN)
    if n > 1:
        # 余量摊到字距上（最多 0.62 倍字高），换字体后外廓仍留 6% 空白
        room = span * TB_TITLE_FILL - w - edge
        gap = min(TB_TITLE_TRACK_CAP * size,
                  max(gap, room / (n - 1)))
    total = measured_width(line, size) + gap * (n - 1)
    x = x0 + (span - total) / 2.0
    sc.text(x, y, line, height=size, align="left", valign="middle",
            bold=True, track=gap)


def _hfit_title_line(sc: Scene, x0, x1, y0, y1, s):
    """图签抬头第二行：图名永远排【一排】，字高与字距自动调到合适间隔。

    用户 2026-11-12：先「改为一排，调整合适的间隔」，随后「文字高度高一点，
    要适中，不要太小也不要太大」。现在字距 0.30 倍字高、两端留 1.2mm、
    整行铺到 99%，26 字字高反推到约 2.70mm（原 2.38mm，已达几何上限）；短图名封顶
    3.0mm。换字体放大 25% 后仍有 ≥0.12mm 净缝、两端留白 ≥2.4mm，
    绝不叠字或越框。极端超长图名仍是一排，由 _tb_draw_line 缩字兜底。
    """
    s = str(s or "").strip()
    if not s:
        return []
    size = _tb_fit_size(s, x1 - x0)
    _tb_draw_line(sc, x0, x1, (y0 + y1) / 2.0, s, size)
    return [s]


def _hdr_ls(sc: Scene, x, y, s, h, adv):
    """逐字左排：首字左边缘在 x，字心步距固定 adv（照参考图手工拉开的字距）。

    参考图「比 例 尺 1 : 2 0 0」「开 孔 方 位 角」「孔 口 坐 标」都是这种
    字身紧、字距大的排法。整串仍是**一个文字对象**，拉开量交给字距。
    """
    s = str(s).replace(" ", "")
    if not s:
        return x
    n = len(s)
    avg = measured_width(s, h) / n
    track = max(0.0, adv - avg)
    x_left = x + h / 2.0 - measured_width(s[0], h) / 2.0
    sc.text(x_left, y, s, height=h, align="left", valign="middle", track=track)
    return x_left + measured_width(s, h) + track * (n - 1)


# 描述正文自动排版的约束常量
# 行首禁则 / 行尾禁则：中文排版不允许标点孤零零挂在行首或行尾。
_NO_LINE_START = set("，。；、：！？）》」』】〕%,.;:!?)]}…°‰℃")
_NO_LINE_END = set("（《「『【〔([{")
_INK_RATIO = 0.95      # 黑体以 middle 锚点绘制时，墨迹高 / 字高（实测 0.91~0.93）
_BLOCK_PAD_V = 0.8     # 文字块上下最小留白，避免压到层界线

# 用户 2026-11-11 要求：描述「写不下就两排文字」——
# 一行放不下就自动折成两排（更长就更多排），不要缩成小字糊成一团、更不要丢内容。
DESC_MIN_H = 2.0        # 描述字号可读下限（原实现会一直缩到 1.5mm）
DESC_TIGHT_GAP = 1.06   # 层高吃紧时先收紧行距，字号与全文都保持不动
# DXF 的中文样式是 simhei.ttf；手机 / 部分 CAD 看图软件没有这个字体，
# 会替换成自带字体并把字距拉宽。按真字体排到「刚好放得下」时（右端只剩
# 4.7mm），换字体后文字就顶出描述列、压到 RQD 列竖线上。
# 因此描述每行只用到列宽的 80%：每行约 30 字、字数多就自动排成 3 排
# 以上，即使替换字体把字宽放大 25%，右端仍留在列内。
DESC_CAD_SAFE = 0.80    # 描述折行宽度系数（专门留给 CAD 字体替换的余量）
DESC_CAD_TOL = 1.25     # 自检按「替换字体放大 25%」校验不越界


def _clip_line_width(ln: str, max_w: float, size: float) -> str:
    """兜底：逐字削掉行尾，保证任何一行都不会越过列边界。"""
    while ln and measured_width(ln, size) > max_w:
        ln = ln[:-1]
    return ln


def _wrap_block(s: str, max_w: float, size: float) -> List[str]:
    """按真实出图字宽折行 + 标点禁则 + 孤字均衡。"""
    lines = wrap_text(s, max_w, size, measure=measured_width)
    # 行首禁则：把落在行首的标点挪回上一行（上一行放得下才挪）
    for i in range(1, len(lines)):
        while lines[i] and lines[i][0] in _NO_LINE_START:
            prev, ch = lines[i - 1], lines[i][0]
            if not prev or measured_width(prev + ch, size) > max_w:
                break
            lines[i - 1] = prev + ch
            lines[i] = lines[i][1:]
    # 行尾禁则：把落在行尾的开括号挪到下一行首
    for i in range(len(lines) - 1):
        cur, nxt = lines[i], lines[i + 1]
        if cur and cur[-1] in _NO_LINE_END and nxt:
            if measured_width(cur[-1] + nxt, size) <= max_w:
                lines[i] = cur[:-1]
                lines[i + 1] = cur[-1] + nxt
    lines = [ln for ln in lines if ln.strip()] or [""]
    # 均衡折行：末行只剩一个字（孤字）时，从上一行末尾借一个字符下来，
    # 避免出现「……套管护 / 壁」这种难看的孤行。
    if (len(lines) >= 2 and 0 < len(lines[-1].strip()) <= 1
            and len(lines[-2]) > 2):
        prev, last = lines[-2], lines[-1]
        moved = prev[-1] + last
        if (measured_width(moved, size) <= max_w
                and measured_width(prev[:-1], size) <= max_w):
            lines[-2] = prev[:-1].rstrip()
            lines[-1] = moved
    return [_clip_line_width(ln, max_w, size) for ln in lines]


def _put_block(sc: Scene, x0, y0, x1, y1, s, h=F_BODY, pad=1.4,
               align="left", vcenter=True, min_h=1.5, line_gap=1.25,
               tight_gap=None, width_ratio=1.0, no_truncate=False,
               hard_min_h=1.0, max_lines=None, mgis_layout=False):
    """在格内自动排描述文字：写不下就折成两排 / 多排，不缩成小字、不丢内容。

    策略按优先级：
      ① 标称字号按真实出图字宽折行，全文完整显示（两排、三排……由列宽决定）；
      ② 层高不够 → 先收紧行距（tight_gap），字号与内容都不动；
      ③ 仍不够 → 逐步缩字，但不低于 min_h 可读下限；
      ④ 实在放不下 → 按能容纳的行数截断加「…」；连一行都放不下则干脆不画。
         （描述列传 no_truncate=True：永远不截断，宁可再缩字号。）
    硬约束：每行墨迹不越过 x0/x1（左右至少留 pad），整块墨迹不越过
    y0/y1（上下至少留 0.8mm），绝不压到相邻层或列线。
    """
    if not s:
        return
    s = str(s).strip()
    if not s:
        return
    max_w = (x1 - x0) - 2 * pad
    max_h = (y1 - y0) - 2 * _BLOCK_PAD_V
    if max_w <= 0.5 or max_h <= 0.5:
        return
    # 3% 余量：光栅渲染把字高取整成整数像素，低倍率预览时会略放大；
    # width_ratio < 1 时另外给 CAD 字体替换留余量（仅描述列使用）。
    safe_w = max_w * 0.97 * width_ratio

    def _layout(size, gap):
        ls = _wrap_block(s, safe_w, size)
        return ls, (len(ls) - 1) * size * gap + _INK_RATIO * size

    size, gap = h, line_gap
    lines, need = _layout(size, gap)
    # ①' 优先排成不超过 max_lines 排（描述列=2 排）：字号还够大就一直缩，
    #     缩到可读下限 DESC_MIN_H 还排不下，就允许排第三排 —— 内容优先。
    while (max_lines and len(lines) > max_lines and size > min_h):
        size = max(min_h, size * 0.96)
        lines, need = _layout(size, gap)
    # ② 先收紧行距：这是「写不下就多排几行」最省代价的一步
    if need > max_h and tight_gap and tight_gap < gap:
        gap = tight_gap
        lines, need = _layout(size, gap)
    # ③ 再逐步缩字，守住可读下限（不再一路缩到 1.5mm）
    while need > max_h and size > min_h:
        size = max(min_h, size * 0.96)
        lines, need = _layout(size, gap)
    line_h = size * gap
    # ③' 不截断模式（描述列专用）：宁可继续缩字，也绝不把句子截成「…」
    while no_truncate and need > max_h and size > hard_min_h:
        size = max(hard_min_h, size * 0.94)
        lines, need = _layout(size, gap)
    # ④ 最后手段：按可容纳行数截断
    if need > max_h and not no_truncate:
        max_lines = int((max_h - _INK_RATIO * size) // line_h) + 1
        if max_lines < 1:
            return                      # 太薄的层：不画，也不越界
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            last = lines[-1]
            while last and measured_width(last + "…", size) > safe_w:
                last = last[:-1]
            lines[-1] = last + "…"
    # 2026-11-12：整段写成**一个文字对象**（行之间用换行符分隔），
    # 不拆成「一排一个注记」—— MapGIS 里点选 / 改字时选中的是整段。
    block = "\n".join(ln for ln in lines if ln.strip())
    if not block:
        return
    cx = {"left": x0 + pad, "center": (x0 + x1) / 2.0,
          "right": x1 - pad}[align]
    if vcenter:
        cy = (y0 + y1) / 2.0
    else:
        cy = y0 + _BLOCK_PAD_V + len(text_lines(block)) * line_h / 2.0
    # MapGIS 导出旁路（用户 2026-11-13）：描述列仍是「整段一个版面点」。
    # 这里只给文字对象挂上原始整段 + 版面框参数，DXF / PDF / PNG 完全不读
    # 这些字段，所以预览排版（自动折行 / 居中 / 缩字）一点不变。
    if mgis_layout:
        # ---- 版面点：宽 90 / 高 10 固定，间隔仍按实际情况自适应 ----
        # 用户 2026-11-13 指定「文本版面高 10、宽 90」，这两项不再随文字
        # 行数变化；横向 / 纵向间隔仍按本层文字量自动收紧，尽量把整段文字
        # 收进这个框。其余（字高3、字宽3、字体1、西文0、角度0、正体、
        # 横排、颜色1、图层0、整段 type=5）—— 全部不动。
        M_H, M_W = 3.0, 3.0             # MapGIS 固定字高 / 字宽
        m_trk, m_gap = 0.2, 0.5         # 点参数截图里的基准间隔
        m_lw, m_lh = MGIS_DESC_LW, MGIS_DESC_LH
        cell_h = y1 - y0                # 本层描述格高
        nchar = len(s)

        def _rows_of(trk):
            per = max(1, int((m_lw + trk) // (M_W + trk)))
            return max(1, math.ceil(nchar / per)), per

        def _height(rows, gap_):
            return rows * M_H + max(0, rows - 1) * gap_

        m_rows, _per = _rows_of(m_trk)
        # 目标：实际折行后的文字块高度尽量贴近固定框高 10mm。
        # 先压纵向间隔，再把横向间隔压到 0 让每行多排字、减少行数。
        avail_h = max(M_H, m_lh)
        if _height(m_rows, m_gap) > avail_h:
            m_gap = max(0.0, (avail_h - m_rows * M_H) / max(1, m_rows - 1))
        if _height(m_rows, m_gap) > avail_h:
            m_trk = 0.0
            m_rows, _per = _rows_of(m_trk)
            m_gap = min(0.5, max(0.0, (avail_h - m_rows * M_H)
                                 / max(1, m_rows - 1)))
        # 兜底：文字再长也不许顶出描述格（格高优先于框高）。
        cell_room = max(M_H, cell_h - 2 * _BLOCK_PAD_V)
        if _height(m_rows, m_gap) > cell_room:
            m_gap = max(0.0, (cell_room - m_rows * M_H)
                        / max(1, m_rows - 1))
        # 版面框与整块文字在描述格内上下左右居中：
        # 框左上角 = 格中心 - 框尺寸 / 2。90mm < 100mm 格净宽，绝不越格。
        m_cx, m_cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        m_lx, m_ly = m_cx - m_lw / 2.0, m_cy - m_lh / 2.0
        sc.text(cx, cy, block, height=size, align=align, valign="middle",
                line_gap=gap, mgis_layout=True, mgis_raw=s,
                mgis_lx=m_lx, mgis_ly=m_ly, mgis_lw=m_lw, mgis_lh=m_lh,
                mgis_track=m_trk, mgis_gap=m_gap, mgis_rows=m_rows,
                mgis_cx=m_cx, mgis_cy=m_cy)
    else:
        sc.text(cx, cy, block, height=size, align=align, valign="middle",
                line_gap=gap)


FRAC_MIN_H = 1.90      # 真分数缩字下限（「及标高」在 15mm 窄列里约缩到 2.7mm）
FRAC_CAD_SAFE = 1.25   # CAD / 手机看图软件换字体后字身约放大 25%，按此预留列宽


def _frac_font(num: str, den: str, x0: float, x1: float) -> float:
    """真分数上下两行【共用】字高：先按 F_HEAD，超出列宽时按比例缩字。

    第二列只有 15mm 宽，「地层深度 / 及标高」按 3.45mm 排会顶穿列线，
    缩字后分数线跟着收短，仍以列中线为轴。
    注意按 CAD 安全系数 1.25 预留：DXF 里的 TEXT 是 height×width=1 的写法，
    换字体后字身会撑宽约 25%，不预留就会在 CAD 里压到列线上
    （用户 2026-11-12「CAD 格式的表头文字要居中」的另一半原因）。
    """
    avail = max(1.0, (x1 - x0) - 1.6) / FRAC_CAD_SAFE
    w = max(measured_width(num, F_HEAD), measured_width(den, F_HEAD))
    if w <= avail or w <= 0:
        return F_HEAD
    return max(FRAC_MIN_H, F_HEAD * avail / w)


def _head_block_h(b, x0: float = 0.0, x1: float = 0.0) -> float:
    """一个表头块的高度（mm，取**在 DXF 里实际占的高度**）。

    竖排块按 `HEAD_V_CAD` 放大占位：`render_dxf` 把竖排字距乘
    `HEAD_V_CAD`。曾经是 1.22（防 CAD 换字体叠字）；DXF 字高改按
    cap height 写入后墨迹缩小 30%，2026-11-19 起归一为 1.0 ——
    否则「力学样位置及编号」8 字串占位 43.9mm，加上参考位置居中
    会顶出表头带（用户实机反馈）。单块列怎么算都是居中、位置不变；
    但像第一列「深度标尺（竖排）+ (米)」这种块堆叠，仍按 DXF 的实际
    高度占位，否则 (米) 会被「尺」压住。
    """
    kind = b[0]
    if kind == "v":
        n = len(b[1])
        if n <= 1:
            return F_HEAD
        return float(b[2]) * n * HEAD_V_CAD
    if kind == "s":
        return F_SMALL
    if kind == "m":
        # 折行块：墨迹高 = (行数−1)×行距 + 一个字高，行距 = 字高×行距系数
        n = len([ln for ln in str(b[1]).split("\n") if ln.strip()])
        gap = float(b[2]) if len(b) > 2 else 1.18
        return max(0, n - 1) * F_HEAD * gap + F_HEAD
    if kind == "frac":
        return _frac_font(b[1], b[2], x0, x1) * 2.0 + FRAC_GAP
    return F_HEAD                      # h / x


def _head_block(sc: Scene, b, cx, x0, x1, y0, hh, scale):
    """画一个表头块；y0 是块顶，hh 是块高，水平一律以 cx 居中。"""
    kind = b[0]
    yc = y0 + hh / 2.0
    if kind == "v":
        s, step = b[1], float(b[2])
        if len(s) == 1:
            sc.text(cx, yc, s, height=F_HEAD, align="center", valign="middle")
        else:
            # 竖排整串一个对象：字号 F_HEAD、字距 step-F_HEAD
            sc.text(cx, yc, s, height=F_HEAD, align="center", valign="middle",
                    vertical=True, line_gap=step / F_HEAD,
                    track=max(0.0, step - F_HEAD))
    elif kind == "h":
        sc.text(cx, yc, b[1], height=F_HEAD, align="center", valign="middle")
    elif kind == "s":
        # 2026-11-18：比例尺小字改成 "1:200"（不留空格），与参考工程
        # 一致：5 个字 × 3.0mm = 15mm，正好收在 20mm 列内。
        txt = f"1:{scale}" if b[1].startswith("1:") else b[1]
        sc.text(cx, yc, txt, height=F_SMALL, align="center", valign="middle")
    elif kind == "x":
        w = float(b[2]) if len(b) > 2 else (x1 - x0 - 0.6)
        w = min(w, (x1 - x0) - 1.0)
        _hspread(sc, cx - w / 2.0, cx + w / 2.0, yc, b[1], F_HEAD)
    elif kind == "m":
        # 折行栏名：整块一个多行文字对象，每行都以列中线居中
        gap = float(b[2]) if len(b) > 2 else 1.18
        sc.add(PText(cx, yc, str(b[1]).replace("\r", ""), height=F_HEAD,
                     layer=L_TEXT, align="center", valign="middle",
                     line_gap=gap))
    elif kind == "frac":
        num, den = b[1], b[2]
        hf = _frac_font(num, den, x0, x1)
        # 2026-11-18 用户：MapGIS 里「短横线上下都有文本」的输入格式改为
        # /分子/分母/ —— 给分子/分母/分数线打组标签，导出端把两条注记合并成
        # 一条 "/分子/分母/"，分数线在 MapGIS 输出中去除；预览/DXF/PDF/PNG
        # 仍按真分数排版。
        gid = getattr(sc, "_frac_seq", 0) + 1
        sc._frac_seq = gid
        t_num = sc.text(cx, y0 + hf / 2.0, num, height=hf,
                        align="center", valign="middle")
        t_den = sc.text(cx, y0 + hh - hf / 2.0, den, height=hf,
                        align="center", valign="middle")
        t_num.mgis_frac = ("num", gid)
        t_den.mgis_frac = ("den", gid)
        yl = y0 + hf + FRAC_GAP / 2.0
        # 分数线比文字略长：CAD 换字体后字会变宽，线按 1.15 倍留余量，
        # 仍以列中线为轴，两端不越过列线（最多到 列宽-1.6）。
        w = min((x1 - x0) - 1.6,
                max(measured_width(num, hf), measured_width(den, hf)) * 1.15 + 1.0)
        ln = sc.line(cx - w / 2.0, yl, cx + w / 2.0, yl, layer=L_TEXT, width=0.2)
        ln.mgis_frac_line = gid


# 2026-11-18：表头每列每块在 .wt 里的【块中心距表头带顶】的毫米数。
# 全部从参考工程 ZK102.WT 逐条实测反算（参考表头带 y=5.6~45.6，高 40；
# 横排注记的 wt y 是字底边，竖排 y 是首字顶边，都已换算成"块中心"）。
# 有了这张表，表头文字不再依赖"整组居中"的估算，直接落在参考的位置上。
HEAD_POS_MM = {
    "depth":  (16.65, 31.55),          # 深度标尺 / (米)
    "code":   (19.60,),                # 地层代号
    # 2026-11-19：第三列拆成三行独立横排 + /深度/标高/，四块中心距带顶。
    # 沿用原多行块三行的行心（8.45/15.45/22.45）与分数块心（30.15），
    # 保证拆开后视觉位置不变、MapGIS 里每块仍落在参考对应行。
    "delev":  (8.45, 15.45, 22.45, 30.15),
    "struct": (19.60,),                # 钻孔结构
    "lith":   (11.85, 29.40),          # 地层柱状 / 1:200
    "desc":   (19.45,),                # 水文地质及工程地质特征
    "rqd":    (14.15, 23.95),          # RQD值 / (%)
    "rqdavg": (21.00,),                # RQD平均值
    "aq":     (20.15,),                # 含隔水层判断
    "aqg":    (16.25,),                # 含水层/岩组划分
    "smp":    (19.95,),                # 力学样位置及编号
    "rmk":    (19.70,),                # 备注
}


def _mg_block_h(b) -> float:
    """该块在 MapGIS .wt 里的**实际字串高度**（mm）。

    和 ``_head_block_h`` 的区别：那个是给预览 / DXF 预留的占位高（竖排要
    乘 HEAD_V_CAD 1.22，因为 CAD 换字体后字身会撑大）；MapGIS 里竖排的高
    就是「一个字高 + (字数−1)×字心步距」，没有那 22%。用占位高去居中，
    竖排就会整体压低 1~3mm（用户反馈「表头没标在对应位置」）。
    """
    kind = b[0]
    MH = MG_HEAD_H
    if kind == "v":
        n = len(str(b[1]))
        if n <= 1:
            return MH
        step = float(b[2]) if len(b) > 2 else MH
        return MH + (n - 1) * max(MH, step)
    if kind == "s":
        return float(MG_HEAD_HW.get(("_small",), MH))
    if kind == "m":
        n = len([s for s in str(b[1]).split("\n") if s.strip()])
        gap = float(b[2]) if len(b) > 2 else 1.18
        return MH if n <= 1 else MH + (n - 1) * MH * gap
    return MH            # h / x / frac（分数在 MapGIS 里合并成一条）


def _draw_header_cells(sc: Scene, cxs: dict, y_top: float, y_bot: float,
                       scale: int = 200):
    """表头逐列排字：**每列各块自上而下紧排，整列在表头格内垂直居中**。

    2026-11-12 用户要求改法（原来照参考图各列偏上、整排字顶格子上沿）：
      * 每列拆成若干「块」（竖排 / 横排 / 小字 / 铺开 / 真分数），见 HEAD_LAYOUT；
      * 块与块之间留 HEAD_GAP_H，整列总高在表头格里上下居中；
      * 水平方向一律居中于列中线（铺开块也同样以列中线为轴）；
      * 「深度 / 标尺」上下两行分写、**不加分数线**；
        「地层深度 / 及标高(米)」「含水层 / 岩组划分」用真分数排法 —— 中间一条分数线。
    """
    H = y_bot - y_top
    for key, _title, _w in COLUMNS:
        x0, x1 = cxs[key]
        cx = (x0 + x1) / 2.0
        blocks = HEAD_LAYOUT.get(key) or []
        if not blocks:
            continue
        hs = [_head_block_h(b, x0, x1) for b in blocks]
        total = sum(hs) + HEAD_GAP_H * (len(blocks) - 1)
        # 2026-11-18：另外按【MapGIS 实际串长】算一遍整组高度与居中起点，
        # 用来给每块挂 mgis_dy（只影响 .wt，预览/DXF/PDF 仍用上面的占位高）。
        ms = [_mg_block_h(b) for b in blocks]
        total_m = sum(ms) + HEAD_GAP_H * (len(blocks) - 1)
        y_m = y_top + max(0.0, (H - total_m) / 2.0)
        y = y_top + max(0.0, (H - total) / 2.0)
        pos = HEAD_POS_MM.get(key)
        for bi, (b, hh) in enumerate(zip(blocks, hs)):
            n0 = len(sc.prims)
            # 2026-11-18：预览也走 HEAD_POS_MM 的绝对位置（块中心距带顶），
            # 这样软件里看到的表头 == MapGIS 里导出的表头 == 参考工程，
            # 不会出现"预览一套、导出另一套"。
            if pos and bi < len(pos):
                y = y_top + float(pos[bi]) - hh / 2.0
            _head_block(sc, b, cx, x0, x1, y, hh, scale)
            # 2026-11-16：MapGIS 表头按桌面参考工程统一字体/字高/字距；
            # 只写 Text 的 mgis_* 旁路，预览/DXF/PDF/PNG 排版不变。
            _mg_head_apply(sc, n0, bi, key)
            # 2026-11-18「深度标尺（米）等竖排表头要居中」：竖排块的字间距
            # 恢复为「版面步距 − 字高」（如 地层代号/钻孔结构 = 7.5−3.5 = 4.0，
            # 与参考工程 .wt 实测值 4.0 完全一致）。之前误置 0 会把竖排字
            # 挤成一团，字串只占块位上端一小段，看起来整列不居中、和 (米)
            # 之间空一大截。只改 .wt 的字间距字段，预览排版不变。
            if b[0] == "v" and len(str(b[1])) > 1:
                vstep = float(b[2]) if len(b) > 2 else F_HEAD
                for prim in sc.prims[n0:]:
                    if isinstance(prim, PText) and prim.vertical:
                        prim.mgis_note_track = max(0.0, vstep - MG_HEAD_H)
            # 2026-11-18：把这一块新增的 Text 在 .wt 里摆到参考工程实测的位置。
            # 优先用 HEAD_POS_MM 的绝对位置（块中心距带顶），没有就退回整组居中。
            pos = HEAD_POS_MM.get(key)
            if pos and bi < len(pos):
                mc = y_top + float(pos[bi])
            else:
                mc = y_m + ms[bi] / 2.0
            for prim in sc.prims[n0:]:
                if isinstance(prim, PText):
                    prim.mgis_dy = float(prim.y) - mc
            y_m += ms[bi] + HEAD_GAP_H
            y += hh + HEAD_GAP_H


def _put_ul_lines(sc: Scene, x0, y0, x1, y1, txt, h=F_BODY, line_gap=1.32):
    """表体两行文字 + 行间下划线（照图「松散岩类孔隙含水层 / 松散软弱岩组」）。

    两行仍然是**一个文字对象**（换行符分隔），下划线单独画，不影响整体性。
    """
    lines = [s.strip() for s in str(txt or "").split("\n") if s.strip()]
    if not lines:
        return
    lh = h * line_gap
    if lh * len(lines) > (y1 - y0):
        h = max(1.6, (y1 - y0) / len(lines) / line_gap)
        lh = h * line_gap
    cxm = (x0 + x1) / 2.0
    t = PText(cxm, (y0 + y1) / 2.0, "\n".join(lines), height=h,
              layer=L_TEXT, align="center", valign="middle",
              line_gap=line_gap)
    sc.add(t)
    # 2026-11-18 用户：短横线上下都有文本的，MapGIS 输入格式改为 /分子/分母/。
    # 两行文字（含水层在上、岩组在下，中间下划线）在 MapGIS 里合并成一条
    # "/含水层/岩组/"，下划线在 MapGIS 输出中去除；预览排版不变。
    if len(lines) >= 2:
        gid = getattr(sc, "_frac_seq", 0) + 1
        sc._frac_seq = gid
        t.mgis_frac = ("pair", gid)
    ys = line_centers(t)
    for i, ln in enumerate(lines):
        if i < len(lines) - 1:
            w = min(text_width(ln, h) + 1.2, (x1 - x0) - 1.2)
            yl = ys[i] + h * 0.62               # 落在字底下方，不压笔画
            ul = sc.line(cxm - w / 2.0, yl, cxm + w / 2.0, yl, layer=L_TEXT,
                         width=0.18)
            if len(lines) >= 2:
                ul.mgis_frac_line = gid


# ------------------------------------------------------------------ 主构建
def build(p: Project) -> Scene:
    p.prepare()
    mp = mm_per_m(p.scale)
    h_table = max(1.0, p.final_depth * mp)

    tb_x1 = TABLE_X0 + TABLE_W
    # 右侧布局：表格右 → 5mm → 图框右边线 → 缝 → 图签 → 0.25mm → 纸边。
    # 图签及其缝隙按比例尺等比缩放（k=100/比例尺）；无图签时纸宽为
    # 表格右 + 5mm(图框右边线) + 1.5mm(外边框) + 0.5mm(纸边)，
    # 给外边框留出位置（用户 2026-11-23：外边框与图框相隔 1.5mm）。
    tbk = tb_scale(p.scale)
    if SHOW_TITLE_BLOCK:
        W = tb_x1 + FRAME_PAD_R + (BLOCK_GAP + BLOCK_W) * tbk + M_RIGHT
    else:
        W = tb_x1 + FRAME_PAD_R + 2.0
    W = max(W, float(p.paper_width or 0))
    # 图纸高度：图框上边距 + 图名栏 + 信息栏 + 表头 + 表体 + 底部 5mm + 下纸边
    H = M_FRAME + TITLE_H + INFO_H + HEAD_H + h_table + GAP_FRAME + M_FRAME

    sc = Scene(width=W, height=H)
    sc.meta.update({
        "mm_per_m": mp, "table_h": h_table, "scale": p.scale,
        "table_x0": TABLE_X0, "table_x1": tb_x1,
    })
    cxs = dict(col_x())

    y_in_top = M_FRAME
    y_title0, y_title1 = y_in_top, y_in_top + TITLE_H
    y_info0, y_info1 = y_title1, y_title1 + INFO_H
    y_head0, y_head1 = y_info1, y_info1 + HEAD_H
    y_body0 = y_head1

    def Y(depth: float) -> float:
        return y_body0 + depth * mp

    # -------------------------------------------------------- 图框（只画一圈外边框）
    # 用户 2026-11-19：「外边框只要一个」「mapgis的外边框也是只要一个」——
    # 双框撤掉，DXF / MapGIS / 预览都只画外面那一圈（线宽 OUT_FRAME_W=0.5）。
    # 框线保持在外边框的位置（图框线外扩 OUT_FRAME_GAP=1.5mm），表格区到框线的距离
    # 相应多 1.5mm；内容定位全部沿用原内框基准，一律不动。
    # 右边特殊：图签占在框线右侧（缝隙 BLOCK_GAP 随比例尺缩），
    # 框线外扩 1.5 会吃掉一部分缝隙，所以右边取「缝隙的一半」封顶 1.5 ——
    # 任何比例尺都与图签至少隔开缝的一半，不撞线。
    if SHOW_TITLE_BLOCK:
        frame_r = W - M_RIGHT - (BLOCK_W + BLOCK_GAP) * tbk
    else:
        frame_r = W - M_RIGHT
    frame_b = H - M_FRAME
    if SHOW_TITLE_BLOCK:
        out_gap_r = min(OUT_FRAME_GAP, (BLOCK_GAP * tbk) / 2.0)
    else:
        out_gap_r = OUT_FRAME_GAP
    sc.rect(M_FRAME - OUT_FRAME_GAP, M_FRAME - OUT_FRAME_GAP,
            frame_r + out_gap_r, frame_b + OUT_FRAME_GAP,
            layer=L_FRAME, width=OUT_FRAME_W)

    # -------------------------------------------------------- 图名栏
    # 用户要求：图名字号收小，并放在【图框内的水平正中 + 图名栏的垂直正中】。
    # 上限用图框内宽（而不是表格宽），长图名由 _fit_height 自动缩字，
    # 保证任何标题都不会越过图框左右边线。比例尺仍在下一行，照参考图排布。
    title = p.title or f"{p.hole_id} 水文地质工程地质柱状图"
    avail_w = frame_r - M_FRAME - 2.0 * TITLE_PAD
    th = _fit_height(title, avail_w, F_TITLE, 3.0)
    n0 = len(sc.prims)
    sc.text((M_FRAME + frame_r) / 2.0, y_title0 + TITLE_H / 2.0, title,
            height=th, align="center", valign="middle", bold=True)
    # 2026-11-17 用户规格（MapGIS .wt）：标题 高12 宽11 间隔0 字体3 居中
    # 2026-11-18 用户第三次强调「标题还是没有居中」：字宽不再按 TITLE_PAD
    # 缩水（那样 26 字只排到 274mm，整串比图框窄 14mm，视觉上偏右、左右留白
    # 差 7mm）。改为「字宽 ≤11，且按【完整图框内宽】反算」，26 字正好 286mm，
    # 居中后左右各留 1.25mm，和参考工程的观感一致；超过 26 字才等比缩。
    # 2026-11-19 再修（用户「标题还是没有在方框的正上方」）：
    #   MapGIS 里 ASCII 是【半角】，"ZK102" 占 2.5 个全角字位而不是 5 个，
    #   串宽比"字宽×字数"小得多 → 宽度的上限必须按真实串宽反算，
    #   否则字宽被无谓地缩小、标题在框里显得又小又偏。
    #   现在：字宽先取用户给的 11mm，用【真实串宽】检查是否越框，
    #   越框才等比缩（ASCII 半角比例同步缩）。
    _inner_w = frame_r - M_FRAME
    _em = max(0.5, mgis_em_count(title))
    mg_tw = min(11.0, _inner_w / _em)
    _mg_apply_range(sc, n0, h=12, w=max(6.0, mg_tw), track=0, font=3)
    # 比例尺：用户明确要求【不要加方框】，保持原来的散排文字
    # （「比 例 尺」与「1:200」两行同基线、手工拉开的字距），不画任何框线。
    y_scl = y_info0 + 3.95
    # 2026-11-17 用户规格（MapGIS .wt）：比例尺 高/宽4.5 间隔3 字体3 居中
    # 2026-11-18：预览仍分两段排（汉字字距大、数字字距小，照参考图好看），
    # 但 MapGIS 里必须合成【一条】"比例尺1:200" 注记 —— 分两条时字宽/字距
    # 改成 4.5/3 后第二段仍按预览的左端定位，会压到第一段上、整串偏左。
    n0 = len(sc.prims)
    # 2026-11-18 修「比例尺不居中、两段还叠在一起」：原来 "比例尺" 从
    # TABLE_X0+124.3 起、"1:200" 从 +145.7 起，按各自字距算出来的宽度是
    # 26.4 / 39.8，第二段的起点落在第一段右端之内，两段重叠 5mm，整串还
    # 偏右 3.8mm。现在按「两段总宽 + 3mm 间隙」以图框中心为轴排。
    def _ls_w(s, h, adv):
        """与 _hdr_ls 一致的串宽（未把空格算进去）。"""
        n = max(1, len(s))
        base = measured_width(s, h)
        return base + max(0.0, adv - base / n) * (n - 1)

    _scl_s1, _scl_s2 = "比例尺", "1:" + str(p.scale)
    _scl_w1 = _ls_w(_scl_s1, 3.8, 7.5)
    _scl_w2 = _ls_w(_scl_s2, 3.8, 5.2)
    _scl_gap = 3.0
    _scl_x = (M_FRAME + frame_r) / 2.0 - (_scl_w1 + _scl_gap + _scl_w2) / 2.0
    _hdr_ls(sc, _scl_x, y_scl, _scl_s1, 3.8, 7.5)
    t_scl1 = sc.prims[-1]
    _hdr_ls(sc, _scl_x + _scl_w1 + _scl_gap, y_scl, _scl_s2, 3.8, 5.2)
    t_scl2 = sc.prims[-1]
    _mg_apply_range(sc, n0, h=4.5, w=4.5, track=3, font=3)
    # 2026-11-18 用户「比例尺1:200 居中」：合并后的 "比例尺1:200" 宽
    # 8×4.5+7×3 = 57mm，必须**以图框中心为轴**居中（原来按两段预览左端
    # 取中点，整串偏右 12mm，看着像没对齐）。把目标中心挂到第一段上，
    # 导出时 _merge_scale 直接用。
    try:
        t_scl1.mgis_cx = (M_FRAME + frame_r) / 2.0
    except Exception:
        pass
    try:
        merged = "比例尺1:" + str(p.scale)
        t_scl1.mgis_scale = (merged, 1)
        t_scl2.mgis_scale = (merged, 2)
    except Exception:
        pass

    # -------------------------------------------------------- 信息栏
    # 按参考设计稿的 mm 尺寸链排布（页面 mm 坐标，表格左边界 TABLE_X0=8）：
    #   左三行   标签→填写线 2.4、填写线长 26.6、线→「米」0.5
    #   中两组   开孔方位角 / 开孔倾角 填写线各 15（设计稿标注 15）
    #   右三行   X→线 0.5、线长 30、线→米 0.5、米→表边 3.5（均由右往左反推）
    #   三行区   设计稿标注高 20mm；散排比例尺下实测约 20.8mm 已符合，
    #            故沿用 5.25mm 行距，右侧三行照图比左侧低 1mm。
    sc.line(TABLE_X0, y_head0, tb_x1, y_head0, layer=L_TABLE, width=0.4)
    fi = 3.2                       # 信息行字高（照图标签 4 字宽 12.9mm）
    # 2026-11-12 用户：开孔日期 / 终孔日期「靠太近」。
    # 原行距 5.25mm（字高 3.2 的 1.64 倍）在 CAD 里换字体后墨迹近乎满格，
    # 行间净空只剩 2mm，两行日期看着贴在一起。左三行行距放到 6.2mm、
    # 右三行（X/Y/H）同步放到 6.0mm 并仍比左侧低 1mm，末行距表头线仍留 2.6 / 1.8mm。
    # 2026-11-12 用户：「开孔日期、终孔日期、终孔深度往前挪一丢丢，
    # 不要和后面的内容搁太近」。标签左移 2mm（13.5 → 11.5，离表左边界仍 3.5mm），
    # 填写线/数值起点同时右移 2.3mm（28.7 → 31.0），下划线长度仍是 26.6mm。
    # 为什么要两头让：CAD 的字高是「大写字母高」，simhei 的汉字实际约 1.48 倍
    # 字高（3.2mm 的「开孔日期」在 CAD 里要占 18.9mm 而不是 12.8mm），
    # 只把标签左移一点，CAD 里仍然压在日期上（用户上一轮就是这么看到的）。
    # 左三行的行距 6.2mm、右三行（X/Y/H）6.0mm 并仍比左侧低 1mm。
    y_l = (y_info0 + 10.4, y_info0 + 16.6, y_info0 + 22.8)
    y_r = (y_info0 + 11.4, y_info0 + 17.4, y_info0 + 23.4)
    x_lab = TABLE_X0 + 3.5                                      # 11.5
    x_val = TABLE_X0 + 23.0                                     # 31.0
    x_ul_l = x_val + 26.6                                       # 57.6

    # ---- 左侧三行
    # 2026-11-17 用户规格（MapGIS .wt）：
    #   「开孔日期/终孔日期/终孔深度」标签   高4 宽4    间隔0 字体1
    #   标签后面填写的值（日期/深度数字）    高4.23 宽4.23 间隔0 字体1
    #   （2026-11-18 更正：值的高、宽都是 4.23，不是高4 宽4.23）
    for yy, lab, val, ul in (
            (y_l[0], "开孔日期", p.start_date, True),
            (y_l[1], "终孔日期", p.end_date, True),
            (y_l[2], "终孔深度",
             (f"{p.final_depth:.2f}" if p.final_depth else ""), True)):
        n0 = len(sc.prims)
        _hdr_ls(sc, x_lab, yy, lab, fi, fi)          # 标签紧排（字距＝字宽）
        _mg_apply_range(sc, n0, h=4, w=4, track=0, font=1)
        if val not in (None, ""):
            n0 = len(sc.prims)
            sc.text(x_val, yy, str(val), height=fi,
                    align="left", valign="middle")
            _mg_apply_range(sc, n0, h=4.23, w=4.23, track=0, font=1)
        if ul:
            yl = yy + fi * 0.78
            sc.line(x_val, yl, x_ul_l, yl, layer=L_TABLE, width=0.2)
    # 2026-11-18：单位「米」按参考工程 ZK102.WT 统一 高4 / 宽4 / 宋体1
    n0 = len(sc.prims)
    sc.text(x_ul_l + INFO_TIGHT, y_l[2], "米", height=fi,
            align="left", valign="middle")
    _mg_apply_range(sc, n0, h=4, w=4, track=0, font=1)

    # ---- 中部：开孔方位角 / 开孔倾角（与终孔深度同一行，照图）
    # 2026-11-18：按参考工程 ZK102.WT 的参数 —— 标签 高/宽 3.5、间隔 1.5、
    # 汉字字体 3（黑体）；度数 高/宽 2.5、间隔 0.2、宋体。
    y_m = y_l[2]
    n0 = len(sc.prims)
    _hdr_ls(sc, TABLE_X0 + 103.1, y_m, "开孔方位角", fi, 4.98)   # 111.1
    _mg_apply_range(sc, n0, h=3.5, w=3.5, track=1.5, font=3)
    x_ul_a = TABLE_X0 + 128.5                                    # 136.5
    if p.azimuth not in (None, ""):
        n0 = len(sc.prims)
        sc.text(x_ul_a + 0.5, y_m, str(p.azimuth), height=fi,
                align="left", valign="middle")
        _mg_apply_range(sc, n0, h=2.5, w=2.5, track=0.2, font=1)
    sc.line(x_ul_a, y_m + fi * 0.78, x_ul_a + INFO_FIELD_W,
            y_m + fi * 0.78, layer=L_TABLE, width=0.2)

    n0 = len(sc.prims)
    _hdr_ls(sc, TABLE_X0 + 158.5, y_m, "开孔倾角", fi, 4.93)      # 166.5
    _mg_apply_range(sc, n0, h=3.5, w=3.5, track=1.5, font=3)
    x_ul_d = TABLE_X0 + 178.9                                    # 186.9
    dip = str(p.dip or "").strip().rstrip("°").strip()
    if dip:
        n0 = len(sc.prims)
        sc.text(x_ul_d + 7.55, y_m, f"{dip}°", height=fi,
                align="center", valign="middle")
        _mg_apply_range(sc, n0, h=2.5, w=2.5, track=0.2, font=1)
    sc.line(x_ul_d, y_m + fi * 0.78, x_ul_d + INFO_FIELD_W,
            y_m + fi * 0.78, layer=L_TABLE, width=0.2)

    # ---- 右侧：孔口坐标 X/Y/H
    # 照用户要求：X/Y/H 紧跟标签成一竖列，三行【等长填空线】左右两端都对齐，
    # 数值写在线之上、【左端对齐线的左端】，「米」在其右侧成一竖列。
    # 坐标一律由表格右边界按设计稿尺寸链【反推】，保证「米」到表边正好 3.5mm：
    #   表边 288 ← 3.5 → 「米」← 0.5 → 线右端 ← 30 → 线左端 ← 1.5 → X/Y/H
    w_mi = measured_width("米", fi)
    x_mi = tb_x1 - INFO_EDGE - w_mi                 # 「米」左端
    x_val_r = x_mi - INFO_TIGHT                     # 线右端
    x_l0 = x_val_r - INFO_COORD_W                   # 线左端（线长严格 30mm）
    w_ltr = max(measured_width(k, fi) for k in "XYH")
    x_ltr = x_l0 - INFO_LTR_GAP - w_ltr             # X/Y/H 字母左端（前移 1mm）
    lab_w = 3 * 4.1 + 3.4                           # 「孔口坐标」4 字、步距 4.1、字高 3.4
    x_lab_coord = x_ltr - INFO_COORD_GAP - lab_w
    # 2026-11-17 用户规格（MapGIS .wt）：
    #   「孔口坐标 / X / Y / H」标签       高4 宽4    间隔0 字体1
    #   标签后面的坐标值                  高4.23 宽4.23 间隔0 字体1
    #   （2026-11-18 更正：值的高、宽都是 4.23）
    n0 = len(sc.prims)
    _hdr_ls(sc, x_lab_coord, y_r[0], "孔口坐标", 3.4, 4.1)
    _mg_apply_range(sc, n0, h=4, w=4, track=0, font=1)
    yl_off = fi * 0.60                              # 线在行心下方，数字压线之上
    for yy, k, v in ((y_r[0], "X", p.x), (y_r[1], "Y", p.y), (y_r[2], "H", p.h)):
        n0 = len(sc.prims)
        sc.text(x_ltr, yy, k, height=fi, align="left", valign="middle")
        _mg_apply_range(sc, n0, h=4, w=4, track=0, font=1)
        yl = yy + yl_off
        sc.line(x_l0, yl, x_val_r, yl, layer=L_TABLE, width=0.2)
        sval = "" if v in (None, "") else str(v)
        if sval:
            n0 = len(sc.prims)
            sc.text(x_l0 + INFO_TIGHT * 0.8, yy, sval, height=fi,
                    align="left", valign="middle")
            _mg_apply_range(sc, n0, h=4.23, w=4.23, track=0, font=1)
        n0 = len(sc.prims)
        sc.text(x_mi, yy, "米", height=fi,
                align="left", valign="middle")
        # 2026-11-18：X/Y/H 后面那个「米」也是 高4 / 宽4 / 宋体1
        _mg_apply_range(sc, n0, h=4, w=4, track=0, font=1)

    # -------------------------------------------------------- 表头
    sc.line(TABLE_X0, y_head1, tb_x1, y_head1, layer=L_TABLE, width=0.4)
    for key, _t, _w in COLUMNS:
        x0, x1 = cxs[key]
        sc.line(x0, y_head0, x0, y_body0 + h_table, layer=L_TABLE, width=0.3)
    sc.line(tb_x1, y_head0, tb_x1, y_body0 + h_table, layer=L_TABLE, width=0.3)
    _draw_header_cells(sc, cxs, y_head0, y_head1, p.scale)

    # -------------------------------------------------------- 主体
    y_body1 = y_body0 + h_table
    sc.line(TABLE_X0, y_body1, tb_x1, y_body1, layer=L_TABLE, width=0.4)

    _draw_depth_ruler(sc, cxs["depth"], y_body0, y_body1, mp)
    _, _, rqd_yax = _draw_rqd_axis(sc, cxs["rqd"], y_head1)
    max_dia = max([_f(l.bore_dia, 0.0) for l in p.layers] + [1.0])
    _draw_structure_all(sc, p, cxs["struct"], Y)
    prev_y = y_body0
    _n_layers = len(p.layers)
    for _li, l in enumerate(p.layers):
        _draw_layer_band(sc, p, l, cxs, Y, mp, max_dia, room_top=prev_y,
                         is_last=(_li == _n_layers - 1))
        prev_y = Y(l.bottom_depth)
    _draw_layer_lines(sc, p, cxs, Y)
    _draw_rqd(sc, p, cxs["rqd"], Y, mp, rqd_yax)
    _draw_rqd_avg(sc, p, cxs["rqdavg"], Y)
    _draw_samples(sc, p, cxs["smp"], Y, mp)

    # -------------------------------------------------------- 图签
    # 图框【外面】右下角：左边距外框右边线一小缝（BLOCK_GAP，随比例尺缩）、
    # 底边与【外边框】的底边线齐平、右边缘贴纸边（右边不留白）。
    # 2026-11-19 用户「图签的底要和外框的底对齐，中间留有一点孔隙」：
    # 外边框底边在 frame_b+OUT_FRAME_GAP（外框比图框外扩 1.5mm），图签底边必须
    # 落在 同一条线上，原来停在 frame_b，比外框底高 1.5mm、没对齐。
    if SHOW_TITLE_BLOCK:
        _tb_bottom = frame_b + OUT_FRAME_GAP   # 外边框底边线
        _draw_title_block(sc, p, W - M_RIGHT,
                          _tb_bottom - BLOCK_H * tbk,
                          BLOCK_H * tbk, tbk)

    if p.extra_note:
        sc.text(TABLE_X0, y_body1 + 4, p.extra_note, height=F_SMALL,
                align="left", valign="top")
    return sc


# ------------------------------------------------------------------ 深度标尺
def _draw_depth_ruler(sc: Scene, cx, y0, y1, mp):
    """左侧深度标尺（照参考图实测重画）。

    参考图：刻度线【从列左边界向右伸出】约 15px≈3.7mm，
    数字写在刻度线右端、与刻度线同一高度居中；每 10m 一个数字，
    每 2m 一根刻度（1:200 下相邻刻度间距 10mm）。
    """
    x0, x1 = cx
    dmax = (y1 - y0) / mp
    tick = 3.6                      # 刻度线长（照图 15px）
    step = 2.0 if mp >= 3.0 else (5.0 if mp >= 1.5 else 10.0)

    def _num_width(d):
        return text_width(f"{d:g}", 3.0)

    d = 0.0
    while d <= dmax + 1e-6:
        y = y0 + d * mp
        major = abs(d % 10.0) < 1e-6
        if major and d > 0:
            # 长刻度从左边线向右，数字紧随其后
            sc.line(x0, y, x0 + tick, y, layer=L_DATA, width=0.3)
            hh = 3.0
            if x0 + tick + 0.6 + _num_width(d) > x1 - 0.2:
                hh = max(1.8, (x1 - 0.2 - x0 - tick - 0.6) / _num_width(d) * 3.0)
            n0 = len(sc.prims)
            sc.text(x0 + tick + 0.7, y, f"{d:g}", height=hh,
                    align="left", valign="middle")
            # 2026-11-18 用户规格：深度标尺上刻度旁边的数字 高 3 / 宽 3 /
            # 间隔 0 / 汉字字体 1（与参考工程 ZK102.WT 逐字段一致）
            _mg_apply_range(sc, n0, h=3, w=3, track=0, font=1)
        else:
            sc.line(x0, y, x0 + tick * 0.86, y, layer=L_DATA, width=0.2)
        d = round(d + step, 6)


# ------------------------------------------------------------------ 分层内容
def _draw_layer_band(sc: Scene, p: Project, l: Layer, cxs, Y, mp,
                     max_dia=100.0, room_top=None, is_last=False):
    yt, yb = Y(l.top_depth), Y(l.bottom_depth)
    if yb - yt < 0.2:
        return
    # 用户 2026-11-18：最后一层第三列（地层深度及标高：深度/标高）数据不标。
    _skip_delev = is_last

    # 地层代号（照图：横排居中层中，字号随层高略缩但不超过表头字高）
    x0, x1 = cxs["code"]
    if l.code:
        # 字号随层高收缩，最薄处不低于 1.5mm，也不超过层高的 62%（免得压线）
        h = min(F_HEAD, max(1.5, min((yb - yt) * 0.45, (yb - yt) * 0.62)))
        n0 = len(sc.prims)
        _draw_code(sc, x0, x1, (yt + yb) / 2.0, l.code, h)
        # 2026-11-17 规格：地层代号【列下数据】高3.5 宽3.5 间隔0 字体1
        _mg_apply_range(sc, n0, h=3.5, w=3.5, track=0, font=1,
                        max_w=(x1 - x0) - 1.2)

    # 地层深度及标高（用户要求：写成【真分数】—— 深度在上、分数线居中、
    # 标高在下。分数线是一条【只跨数字宽度】的独立短线，与层界线、与左右
    # 两列的线都不相连，也不和它们共线。）
    x0, x1 = cxs["delev"]
    cx_de = (x0 + x1) / 2.0
    h_de = DEL_EV_H            # 数字字高（照图 10px ≈ 2.46mm）
    g_f = DEL_EV_GAP           # 数字与分数线的净距（上下各一段）
    dep = f"{l.bottom_depth:g}"
    if _f(p.h) > 0:
        ele = f"{l.bottom_elev:.2f}"
    else:
        ele = ""
    # 2026-11-19 用户：「第三列的数据往上移一丢丢，不要越过横线」。
    # 纵向规格全部按 MapGIS 的真分数规则反算（参考工程 ZK102.WT 的注记
    # 参数 + 同工程 JPG 逐行像素标定，tools/ref_rows.py / tools/ref_frac_v.py）：
    #   MapGIS 把 "/分子/分母/" 画成上下真分数，
    #     · 分数线落在【注记 y】上；
    #     · 分母（标高）底边 ≈ 分数线下方 2.92mm（字高 3.5 时实测）；
    #     · 分子（深度）顶边 ≈ 分数线上方 3.85mm（字高 3.5 时实测）。
    #   导出端把 MapGIS 的分数线对齐到下面这条 y_f（见
    #   render_mapgis._merge_fracs），于是「块底到层界横线」的距离
    #   = y_f + 2.92 到 yb。这里留 DEL_EV_CLEAR 的安全缝，
    #   预览与 MapGIS 两边都不越线。
    y_f = yb - MG_FRAC_DOWN - DEL_EV_CLEAR      # 分数线
    y_ele = y_f + g_f + h_de / 2.0             # 分母（标高）
    y_dep = y_f - g_f - h_de / 2.0             # 分子（深度）
    top_lim = room_top if room_top is not None else (yb - 99.0)
    # 分数块整块（含 MapGIS 的分子顶边）要占的高度 + 安全缝
    need2 = MG_FRAC_DOWN + DEL_EV_CLEAR + MG_FRAC_UP
    need1 = h_de + DEL_EV_CLEAR + 0.45
    avail = min(yb - yt, yb - top_lim)
    if not _skip_delev and ele and avail >= need2:
        # 2026-11-18 用户：深度/标高这个「短横线上下都有文本」的结构，MapGIS
        # 输入格式改为 /深度/标高/（分子/分母）—— 打组标签，导出端合并成
        # 一条注记、分数线在 MapGIS 输出中去除；预览仍是真分数排法。
        gid = getattr(sc, "_frac_seq", 0) + 1
        sc._frac_seq = gid
        n0 = len(sc.prims)
        t_dep = sc.text(cx_de, y_dep, dep, height=h_de, align="center",
                        valign="middle")
        t_ele = sc.text(cx_de, y_ele, ele, height=h_de, align="center",
                        valign="middle")
        t_dep.mgis_frac = ("num", gid)
        t_ele.mgis_frac = ("den", gid)
        # 2026-11-19 规格：地层深度及标高【列下数据】高3.5 宽3.5 间隔0 居中
        # 用户给的是精确字号，不再按列宽缩字（本轮规格覆盖上一版"缩进列内"）。
        _mg_apply_range(sc, n0, h=3.5, w=3.5, track=0, font=1)
        # 分数线：长度＝较长那个数字的宽度 + 0.9，限制在列宽内，不碰左右竖线
        w_f = max(text_width(dep, h_de, 0.91), text_width(ele, h_de, 0.91)) + 0.9
        w_f = min(w_f, (x1 - x0) - 1.8)
        ln_f = sc.line(cx_de - w_f / 2.0, y_f, cx_de + w_f / 2.0, y_f,
                       layer=L_DATA, width=0.18)
        ln_f.mgis_frac_line = gid
    elif not _skip_delev and avail >= need1:
        # 层太薄：只写一层数字（优先深度），不画分数线。
        # MapGIS 里普通注记的定位点是【字底边】，所以中心要按「底边离横线
        # 0.9mm」来定，否则数字会正好压在层界线上。
        n0 = len(sc.prims)
        sc.text(cx_de, yb - 0.9 - MG_FRAC_H / 2.0, dep, height=h_de,
                align="center", valign="middle")
        _mg_apply_range(sc, n0, h=MG_FRAC_H, w=MG_FRAC_H, track=0, font=1)

    # 地层柱状花纹带（独立一列，照图与描述列之间有竖线）
    x0, x1 = cxs["lith"]
    patterns.fill(sc, l.pattern, x0 + 0.1, yt + 0.1, x1 - 0.1, yb - 0.1)
    # 每一层的【地层柱状】同时登记成一个面（MapGIS 区）：
    # 用户在 MapGIS 里可以直接给不同地层填色，或按岩性分组设图案。
    if yb - yt >= 0.3:
        sc.region([(x0 + 0.05, yt + 0.05), (x1 - 0.05, yt + 0.05),
                   (x1 - 0.05, yb - 0.05), (x0 + 0.05, yb - 0.05)],
                  layer=L_DATA, width=0.25)

    # 水文地质及工程地质特征（用户 2026-11-12 要求）：
    #   ① 整段描述是一个整体，【绝不截断、绝不丢字】；
    #   ② 整体在格内【上下左右都居中】；
    #   ③ 一行放不下就折成两排（更长再排三排），折行只在字与字之间，
    #      数字 / 单位 / 英文不劈开（wrap_text 的 token 规则）；
    #   ④ 绝不越过列线：每行只用列宽的 80%，给 CAD/MapGIS 换字体留余量。
    x0, x1 = cxs["desc"]
    _put_block(sc, x0 + 1.4, yt, x1 - 1.4, yb, l.description, h=F_DESC,
               align="center", line_gap=1.18, tight_gap=DESC_TIGHT_GAP,
               min_h=DESC_MIN_H, width_ratio=DESC_CAD_SAFE,
               no_truncate=True, hard_min_h=1.2, max_lines=2,
               mgis_layout=True)

    # 含隔水层判断
    x0, x1 = cxs["aq"]
    if l.aquifer:
        n0 = len(sc.prims)
        if len(l.aquifer) <= 4 and yb - yt > 4:
            _put_center(sc, x0, x1, (yt + yb) / 2.0, l.aquifer, h=F_BODY)
        else:
            _put_block(sc, x0, yt, x1, yb, l.aquifer, h=F_SMALL,
                       align="center", line_gap=1.2)
        # 2026-11-17 规格：含隔水层判断【列下数据】高3.5 宽3.5 间隔0 字体1
        _mg_apply_range(sc, n0, h=3.5, w=3.5, track=0, font=1,
                        max_w=(x1 - x0) - 1.2)

    # 含水层岩组划分（照图：两行居中、行间带下划线）
    # 2026-11-19 规格：含水层/岩组划分【列下数据】高3 宽3 间隔0 居中
    n0 = len(sc.prims)
    _put_ul_lines(sc, cxs["aqg"][0], yt, cxs["aqg"][1], yb,
                  l.aquifer_group, h=F_BODY)
    _mg_apply_range(sc, n0, h=3, w=3, track=0, font=1)

    # 备注：按用户要求此列留空，不写任何内容


STRUCT_HALF = 4.6        # 孔壁半宽（照图 37px 全宽 ≈ 9.1mm）


def _dia_of(l) -> float:
    """本层孔径（mm），去掉 φ / Φ / Ø 前缀；认不出返回 0。"""
    raw = str(getattr(l, "bore_dia", "") or "").strip().lstrip("φΦØø").strip()
    return _f(raw, 0.0) if raw else 0.0


def _struct_segments(p: Project):
    """钻孔结构分段：以【换径孔深】为准。

    2026-11-12 用户要求「底层逻辑加一个钻孔结构的换径孔深」：
      · 每层可以填「换径孔深」——本层孔径从这个深度开始生效（可落在地层中间，
        不必与地层界线对齐）；
      · 没填的层退回旧规矩：本层孔径从层顶（= 上一层底深）开始；
      · 同一深度重复换径时，后写的层生效；
      · 一段的终点 = 下一个换径深度，最后一段到终孔深度。

    返回 [{"top","bot","dia","hw","layers"}]，hw = 半宽（mm）。
    """
    changes = {}
    prev_dia = _f(p.dia_open, 0.0)
    for l in p.layers:
        dia = _dia_of(l) or prev_dia or _f(p.dia_open, 0.0)
        if dia <= 0:
            continue
        prev_dia = dia
        d0 = _f(getattr(l, "dia_from", ""), 0.0)
        depth = d0 if d0 > 0 else l.top_depth
        changes[round(max(0.0, depth), 3)] = dia

    if not changes:
        return []
    items = sorted(changes.items())
    final = max(_f(p.final_depth, 0.0),
                max((_f(l.bottom_depth, 0.0) for l in p.layers), default=0.0))
    if items[0][0] > 0:                     # 第一段必须从孔口 0 起
        items.insert(0, (0.0, items[0][1]))
    segs = []
    for i, (top, dia) in enumerate(items):
        if top >= final - 1e-9:
            break
        bot = items[i + 1][0] if i + 1 < len(items) else final
        bot = min(bot, final)
        if bot - top < 1e-6:
            continue
        # 与上一段孔径相同 → 合并成一段（MapGIS 里就是同一个面，
        # 台阶只在真换径处出现，孔径不变的层界线不会把面切断）
        if segs and abs(segs[-1]["dia"] - dia) < 1e-6:
            segs[-1]["bot"] = bot
        else:
            segs.append({"top": top, "bot": bot, "dia": dia, "layers": []})
    for s in segs:
        s["layers"] = [l for l in p.layers
                       if _f(l.top_depth, 0.0) < s["bot"] - 1e-9
                       and _f(l.bottom_depth, 0.0) > s["top"] + 1e-9]
    dmax = max((s["dia"] for s in segs), default=1.0) or 1.0
    for s in segs:
        s["hw"] = max(STRUCT_HALF * 0.34, STRUCT_HALF * s["dia"] / dmax)
    return segs


def _draw_structure_all(sc: Scene, p: Project, cx, Y):
    """钻孔结构列（照用户手绘的【台阶】画法）。

    规矩：
    * 按【换径孔深】分段，段宽与该段孔径成正比（最大孔径 = STRUCT_HALF，
      最小不小于其 0.34 倍）；没填换径孔深时退回「按地层孔径合并」；
    * 每段画两根贯通竖线；段与段之间在变径深度画【水平短线】把上下
      两段孔壁错开连起来 —— 形成台阶，不再画箭头、也不通画横线；
    * 孔口一条横线；段内按套管类型填充（水泥虚线纹 / 泥球小圆）。
    """
    x0, x1 = cx
    cxm = (x0 + x1) / 2.0
    y_top, y_bot = Y(0.0), Y(p.final_depth)
    if y_bot - y_top < 1.0:
        return

    # ---- ① 换径分段（见 _struct_segments）
    segs = _struct_segments(p)
    if not segs:
        return

    # ---- ② 孔壁：逐段竖线 + 变径处台阶横线
    #      2026-11-12：每一段孔径同时登记成一个【面（MapGIS 区）】，
    #      孔径不同 → 面宽不同，各段互不合并；区只画轮廓、不填花纹。
    for i, s in enumerate(segs):
        ya, yb = Y(s["top"]), Y(s["bot"])
        hw = s["hw"]
        sc.line(cxm - hw, ya, cxm - hw, yb, layer=L_DATA, width=0.35)
        sc.line(cxm + hw, ya, cxm + hw, yb, layer=L_DATA, width=0.35)
        if yb - ya >= 0.2:
            sc.region([(cxm - hw, ya), (cxm + hw, ya),
                       (cxm + hw, yb), (cxm - hw, yb)],
                      layer=L_DATA, width=0.35)
        if i == 0:
            # 孔口横线（封顶）
            sc.line(cxm - hw, ya, cxm + hw, ya, layer=L_DATA, width=0.35)
        else:
            hp = segs[i - 1]["hw"]
            if abs(hp - hw) > 0.02:
                # 台阶：左右各一段水平线，把上下两段孔壁错开连起来
                sc.line(cxm - hp, ya, cxm - hw, ya, layer=L_DATA, width=0.35)
                sc.line(cxm + hp, ya, cxm + hw, ya, layer=L_DATA, width=0.35)

    # ---- ③ 孔口孔径标注（写在孔口横线下方、柱内居中）
    dia0 = "φ" + f"{segs[0]['dia']:g}"
    hw0 = segs[0]["hw"]
    hh = max(1.3, min(2.2, (hw0 * 2 - 0.6) / max(1, len(dia0)) / 0.62))
    n0 = len(sc.prims)
    sc.text(cxm, y_top + 1.6, dia0, height=hh, align="center", valign="middle")
    # 2026-11-17 规格：钻孔结构【列下数据】汉字字体1（其余参数保持原样）
    _mg_apply_range(sc, n0, font=1, max_w=hw0 * 2 - 0.6)

    # ---- ④ 段内填充与说明文字（按层填，横向用该段孔壁宽度）
    #      2026-11-12：填充花纹要给文字「让位」——先算出说明文字占的竖带，
    #      填充在这一带里整行跳过，避免斜线/小圆压在字上（原来"水泥""φ130"
    #      都被花纹横线划穿）。
    for s in segs:
        hw = s["hw"]
        for l in s["layers"]:
            yt, yb = Y(l.top_depth), Y(l.bottom_depth)
            if yb - yt < 0.3:
                continue
            cs = str(l.casing or "").strip()
            if not cs:
                continue

            txt = cs
            for pre in ("φ", "Φ", "Ø", "ø"):
                txt = txt.replace(pre, "")
            txt = txt.strip(" ，,、")

            skip = []
            if s["top"] <= 0.01:            # 孔口段：让开孔径标注
                skip.append((y_top + 0.2, y_top + 3.2))

            # 说明文字（先算位置，交给填充去避让）
            note = None
            if txt:
                if len(txt) <= 2 and yb - yt >= 4.0:
                    hh = min(F_BODY, (hw * 2 - 0.8) / max(1, len(txt)))
                    cy = (yt + yb) / 2.0
                    note = (txt, hh, cy, "mid")
                    skip.append((cy - hh * 0.85, cy + hh * 0.85))
                else:
                    n = len(txt)
                    hh = min(F_SMALL, (yb - yt - 2.0) / max(1, n) / 1.3)
                    hh = min(hh, hw * 2 - 0.6)
                    if hh >= 1.0:
                        cy = (yt + yb) / 2.0
                        note = (txt, hh, cy - n * hh * 1.3 / 2.0, "top")
                        skip.append((cy - n * hh * 1.3 / 2.0 - 0.25,
                                     cy + n * hh * 1.3 / 2.0 + 0.25))

            if "水泥" in cs or "固井" in cs:
                _fill_cement(sc, cxm - hw + 0.15, yt, cxm + hw - 0.15, yb,
                             skip=skip)
            elif any(k in cs for k in ("泥球", "封孔", "粘土", "回填", "碎石")):
                _fill_balls(sc, cxm - hw + 0.15, yt, cxm + hw - 0.15, yb,
                            skip=skip)

            # 说明文字按上面算好的位置落字（与填充避让带完全一致）
            if note:
                t_, h_, y_, mode_ = note
                n0 = len(sc.prims)
                if mode_ == "mid":
                    sc.text(cxm, y_, t_, height=h_, align="center",
                            valign="middle")
                else:
                    sc.text(cxm, y_, t_, height=h_, align="center",
                            valign="top", vertical=True)
                # 2026-11-17 规格：钻孔结构【列下数据】汉字字体1
                _mg_apply_range(sc, n0, font=1, max_w=hw * 2 - 0.6)


def _in_skip(y: float, skip) -> bool:
    """y 是否落在要避让的文字带里（带内不画花纹）"""
    if not skip:
        return False
    for a, b in skip:
        if a - 0.05 <= y <= b + 0.05:
            return True
    return False


def _fill_cement(sc: Scene, x0, yt, x1, yb, step=3.0, skip=None):
    """水泥段：柱内画断续斜线 + 一条横向虚线（照图的水泥填充纹）

    skip：需要避让的竖向区间列表（文字所占的带），带内整行不画。
    """
    h = yb - yt
    if h < 1.2:
        return
    w = x1 - x0
    rows = max(1, int(h / step))
    for r in range(rows):
        y = yt + h * (r + 0.5) / rows
        if _in_skip(y, skip):
            continue
        # 一道横贯柱身的断续线
        sc.line(x0 + 0.25, y, x1 - 0.25, y, layer=L_PATTERN, width=0.12,
                dashed=True)
        # 两道短斜线，交错排布，模拟水泥的破碎纹
        for c in range(2):
            xa = x0 + 0.5 + (w - 1.9) * (c + (0.2 if r % 2 else 0.55)) / 2.0
            xa = min(max(x0 + 0.4, xa), x1 - 1.6)
            sc.line(xa, y - 0.45, xa + 1.2, y + 0.45,
                    layer=L_PATTERN, width=0.12)


def _fill_balls(sc: Scene, x0, yt, x1, yb, step=3.0, skip=None):
    """泥球封孔段：柱内满布小圆圈（照图的泥球）

    skip：需要避让的竖向区间列表（文字所占的带），带内不画圆。
    """
    h = yb - yt
    if h < 1.2:
        return
    w = x1 - x0
    nx = max(1, int(w / step))
    ny = max(1, int(h / step))
    for r in range(ny):
        y = yt + h * (r + 0.5) / ny
        if _in_skip(y, skip):
            continue
        for c in range(nx):
            x = x0 + w * (c + 0.5) / nx + (0.5 if r % 2 else 0.0)
            if x > x1 - 0.35:
                continue
            sc.circle(x, y, 0.33, layer=L_PATTERN, width=0.13)


def _draw_layer_lines(sc: Scene, p: Project, cxs, Y):
    """层界线（照参考图分两段画，互不相连）。

    参考图实测（y=662 一行）：横线只有两段 ——
      * 73..174px（地层代号 + 地层深度及标高，两列连成一条），
      * 255..1168px（地层柱状 → 备注）。
    钻孔结构列与深度标尺列没有横线，所以「地层代号 + 深度及标高」这一段
    只连自己两列，不与左右两列相连。
    深度、标高写成真分数，它们之间的分数线是另画的独立短线（只有数字宽），
    与这里的层界线不重合、不相连。
    """
    x_a0 = cxs["code"][0]
    x_a1 = cxs["delev"][1]
    x_b0 = cxs["lith"][0]
    x_b1 = TABLE_X0 + TABLE_W
    for l in p.layers:
        y = Y(l.bottom_depth)
        sc.line(x_a0, y, x_a1, y, layer=L_TABLE, width=0.35)
        sc.line(x_b0, y, x_b1, y, layer=L_TABLE, width=0.35)


# ------------------------------------------------------------------ RQD
def _rqd_pad(cx):
    """RQD 列：0 在列左边界、上限在列右边界（照参考图 742px / 823px）"""
    x0, x1 = cx
    return x0, x1


def _draw_rqd_axis(sc: Scene, cx, y_bottom):
    """RQD 横轴：直接借用表头底线，刻度数字写在表头格内、线的上方（照参考图）"""
    p_left, p_right = _rqd_pad(cx)
    return p_left, p_right, y_bottom


def _draw_rqd(sc: Scene, p: Project, cx, Y, mp, y_ax):
    """RQD 值列。

    * 0 就在列的左边界线、上限在右边界线，表头格底部写 25/50/75 三个刻度；
    * 整个孔是**一张连续的阶梯形剖面**：左边是列边界，右边按每个回次的 RQD
      值进退，回次之间只在宽度变化处"踏步"（2026-11-12 用户要求：
      线是连续的一条、区是一整个，不再是每回次一个碎矩形）；
    * 剖面内填【浅斜实线】（斜率 0.5、线距约 4.9mm），不写数值；
    * 数值只按组（每 10 条一个均值）写在右侧「RQD平均值」列。
    """
    p_left, p_right = _rqd_pad(cx)
    # 比例尺按【实测最大值 + 本列实际列宽】自动设计（用户 2026-11-11 要求）：
    # 数值大的孔上限就高、数值小的孔上限自动降下来，剖面始终用满列宽，
    # 等分数也按列宽反推，表头刻度数字不会挤在一起。
    axis_max, ticks = p.rqd_axis(p_right - p_left)
    span = p_right - p_left

    # 表头格内的刻度数字 + 其上短竖线（照参考图：数字中心在表头格 84.8% 高处）
    y_num = y_ax - HEAD_H * (1.0 - RQD_TICK_FRAC)
    lab_h = 2.5
    prev_r = -1e9
    for t in ticks:
        if t <= 0 or t >= axis_max:
            continue
        x = p_left + span * (t / float(axis_max))
        sc.line(x, y_ax, x, y_ax - 4.2, layer=L_DATA, width=0.18)
        lab = f"{t:g}"
        hw = measured_width(lab, lab_h) / 2.0
        if x - hw < prev_r + 0.6:        # 列很窄时刻度数字会让开，绝不叠字
            continue
        n0 = len(sc.prims)
        sc.text(x, y_num, lab, height=lab_h,
                align="center", valign="middle")
        # 表头格内刻度也按参考工程：宋体 / 3.5mm / 字距 0（只影响 .wt）
        _mg_head_apply(sc, n0, 0, "rqd_tick")
        prev_r = x + hw

    segs = []
    prev_yb = None
    for r in p.rqd:
        ya, yb = Y(r.depth_from), Y(r.depth_to)
        if yb - ya < 0.12:
            continue
        # 回次之间若断档，把本段上沿接到上一段下沿 —— 保证剖面是连续的一整块
        if prev_yb is not None and ya > prev_yb:
            ya = prev_yb
        prev_yb = yb if prev_yb is None else max(prev_yb, yb)
        L = (0.0 if r.value is None
             else span * max(0.0, min(1.0, float(r.value) / float(axis_max))))
        segs.append([ya, yb, L])
    if not segs:
        return
    segs.sort(key=lambda t: t[0])

    # 相邻同宽的回次合并成一段（少几个折点，线更"整"）
    merged = []
    for ya, yb, L in segs:
        if (merged and abs(merged[-1][2] - L) < 0.06
                and abs(merged[-1][1] - ya) < 0.25):
            merged[-1][1] = yb
        else:
            merged.append([ya, yb, L])

    # 2026-11-12 用户要求：RQD 的**线是一条连续的线**、**区是一个整区**。
    # 以前是「每个回次一个矩形区 + 每段各自的竖线/踏步」，在 MapGIS 里选中的
    # 是一堆碎面；现在整列铺成一张阶梯形闭合轮廓：一条折线 + 一个区。
    pts = [(p_left, merged[0][0])]
    for _ya, yb, L in merged:
        pts.append((p_left + L, _ya))                 # 台阶横段（与上一段底同高）
        pts.append((p_left + L, yb))                  # 本段右边缘到底
    pts.append((p_left, merged[-1][1]))
    pts.append((p_left, merged[0][0]))
    sc.poly(pts, layer=L_DATA, width=0.25, closed=True)   # 一条连续的外轮廓
    sc.region(pts, layer=L_DATA, width=0.25)             # 一个整区（MapGIS 面）

    # 剖面内的斜线填充（只进 DXF / PNG / PDF，MapGIS 里由区样式负责）
    for _ya, yb, L in merged:
        _hatch_bar(sc, p_left, _ya, p_left + max(L, 0.3), yb)


def _clip_rect(x0, y0, x1, y1, slope, c):
    """直线 y = slope*x + c 落在矩形内的线段 -> ((ax,ay),(bx,by)) 或 None"""
    pts = []
    for x in (x0, x1):
        y = slope * x + c
        if y0 - 1e-9 <= y <= y1 + 1e-9:
            pts.append((x, y))
    for y in (y0, y1):
        x = (y - c) / slope
        if x0 - 1e-9 <= x <= x1 + 1e-9:
            pts.append((x, y))
    if len(pts) < 2:
        return None
    pts.sort()
    return pts[0], pts[-1]


def _hatch_bar(sc: Scene, x0, y0, x1, y1, slope=0.5, step=4.9, **_kw):
    """RQD 剖面内的斜【实线】填充（照参考图：斜率 0.5≈27°、
    平行线法向间距 4.9mm、整条通长不打断）。

    2026-11-12 用户要求：MapGIS 的区里【不填任何图案】。
    所以这些斜线只进 DXF / PNG / PDF（mapgis=False），不进 .wp 的区。
    """
    if x1 - x0 < 0.35 or y1 - y0 < 0.35:
        return
    dc = step * (1.0 + slope * slope) ** 0.5
    c = y0 - slope * x1
    c_hi = y1 - slope * x0
    while c <= c_hi + dc:
        seg = _clip_rect(x0, y0, x1, y1, slope, c)
        if seg:
            (ax, ay), (bx, by) = seg
            sc.line(ax, ay, bx, by, layer=L_DATA, width=0.13, mapgis=False)
        c += dc


def _draw_rqd_avg(sc: Scene, p: Project, cx, Y):
    """RQD 平均值列：照参考图 —— 每组在「组底深度」处画一条下划线，
    均值数字写在这条线正上方、居中。

    2026-11-13 用户：「RQD平均值下面的下划线呢，标在对应的深度」——
    以前只有数字、没有任何横线，数字还落在回次中点，看不出对应哪一段。
    现在横线通栏（列左边界→右边界）落在该组【最后一条回次底深】，数字
    贴线写在上面，深度一眼对得上；线本身也把这一列按组分开。
    """
    x0, x1 = cx
    cxm = (x0 + x1) / 2.0
    groups = {}
    for r in p.rqd:
        groups.setdefault(r.group_index, []).append(r)
    for gi in sorted(groups):
        g1 = groups[gi][-1]
        if g1.group_avg is None:
            continue
        txt = f"{g1.group_avg:.2f}"
        hh = _fit_height(txt, (x1 - x0) - 1.0, 2.6, 1.5)
        # 组底深度 = 该组最后一条回次的底深（组内无底深时退回顶深）
        d_bot = g1.depth_to if g1.depth_to else g1.depth_from
        y_line = Y(d_bot)
        sc.line(x0, y_line, x1, y_line, layer=L_TABLE, width=0.18)
        n0 = len(sc.prims)
        sc.text(cxm, y_line - (hh / 2.0 + 0.45), txt, height=hh,
                align="center", valign="middle")
        # 2026-11-19 规格：RQD平均值【列下数据】高4 宽4 间隔0 居中
        _mg_apply_range(sc, n0, h=4, w=4, track=0, font=1)


# ------------------------------------------------------------------ 力学样
def _draw_samples(sc: Scene, p: Project, cx, Y, mp):
    """力学样：严格照参考图 —— 列内通栏小矩形格，格内横排居中写编号。

    参考图实测（原图 1600px 宽，1px = 0.2465mm）：「力学样位置及编号」列宽
    1046→1086px = 9.85mm；每个样品是一个横跨整列宽的小格，格高约 7px
    （≈1.73mm），编号小字横排居中夹在格的上下边线之间。
    不画引线、不画三角形、不画竖长条 —— 参考图没有这些。
    """
    x0, x1 = cx
    if not p.samples:
        return
    cxm = (x0 + x1) / 2.0
    inner_w = (x1 - x0) - 1.2

    items = []
    for s in p.samples:
        ya = Y(s.depth)
        seg = bool(s.depth_to and s.depth_to > s.depth)
        yb = Y(s.depth_to) if seg else ya
        items.append((s, ya, yb, seg, (ya + yb) / 2.0))
    items.sort(key=lambda t: t[4])

    for i, (s, ya, yb, seg, cy) in enumerate(items):
        if seg:
            # 段取样（有顶底深度）：画成按比例尺的竖长矩形
            bt, bb = ya, yb
        else:
            # 点取样：以取样深度为中心画通栏小格，格高按相邻样品间距收缩防叠压
            h = SMP_BOX_H
            if i > 0:
                h = min(h, (cy - items[i - 1][4]) * 0.84)
            if i < len(items) - 1:
                h = min(h, (items[i + 1][4] - cy) * 0.84)
            h = max(h, 1.0)
            bt, bb = cy - h / 2.0, cy + h / 2.0

        sc.rect(x0, bt, x1, bb, layer=L_DATA, width=0.3)

        if s.no:
            # 2026-11-19：标注高、宽写进 MapGIS 的精确规格仍是 1.5（用户指定），
            # 但预览 / DXF 的 height 提到 2.0 —— 1.5mm 在手机和 CAD 缩放下太难认，
            # 与 3.5mm 的表头反差太大。mgis_h 保持 1.5，MapGIS 文件一字不变。
            hh = 2.0
            sc.text(cxm, cy, s.no, height=hh, align="center", valign="middle",
                    char_w=1.5, mgis_h=1.5, mgis_note_track=0.0)


# ------------------------------------------------------------------ 图签
def _draw_title_block(sc: Scene, p: Project, x1, y_top, h, k=1.0):
    """图签（88.0 x 52.5mm；七行等高各 7.5mm；签署栏四列 20 / 24 / 20 / 24mm）。

    2026-11-19 用户给出参考工程 E:\图签\图签.WL/.WT，参数照此还原：
    · 外框 88.0 x 52.5mm、七行各 7.5mm；
    · 外框线宽 0.2mm、内框（行线 / 竖线）线宽 0.1mm；
    · 抬头第一行（单位名称）：字高 3.5、字宽 3.5、字间距 2、汉字字体 1（宋体）；
    · 抬头第二行（图名）：字高 4、字宽 3.6、字间距 0、汉字字体 3（黑体）；
    · 签署栏【标签列】/【姓名列】/【项目名列】：字高 3.5、字宽 3.5、
      字间距 1 / 3 / 1，汉字字体均 1（宋体）；
    · 数值列按项目名取参数：图号 / 顺序号 / 比例尺 → 字高 3.2、字宽 3、
      字间距 0.3；日期 → 字高 3.5、字宽 3.5、字间距 0.4；资料来源 →
      字高 3.5、字宽 3.5、字间距 1；汉字字体均 1（宋体）。
    ``font_code``（汉字字体号）/ ``char_w``（字宽）仅 MapGIS 导出使用，
    DXF / PDF / PNG 忽略这两个属性、按各自样式渲染。

    ``k``：图签缩放系数 = 100 / 图幅比例尺分母。k=1 即参考原尺寸（1:100），
    k=0.5 即整体缩一半（1:200）。外框 / 行高 / 列宽 / 线宽 / 字号 / 字距
    全部按 k 等比缩放，图签在图纸上的相对比例不随比例尺变化。
    """
    w = BLOCK_W * k
    x0 = x1 - w
    y1 = y_top + h
    sc.rect(x0, y_top, x1, y1, layer=L_TITLE, width=0.2 * k)   # 外框 0.2mm × k

    # 行边界：按 BLOCK_ROW_H 逐行累加后乘 k（参考：七行各 7.5mm = 52.5mm）
    edges = [y_top]
    for rh in BLOCK_ROW_H:
        edges.append(edges[-1] + rh * k)
    # 内框行线：6 条，线宽 0.1mm × k
    for i in range(1, BLOCK_ROWS):
        sc.line(x0, edges[i], x1, edges[i], layer=L_TITLE, width=0.1 * k)

    def _tb_cell(cx, cy, s, height, char_w, track, font_code, cell_w,
                 col_idx=None):
        """图签一格文字：格心水平 / 垂直居中，整串一个对象。

        2026-11-19 用户【图签文字撑满方框】：签署栏 标签列 / 人名列 /
        项目名列 的文字按格净宽摊开（两端各留 TB_FILL_PAD，间隔上限
        TB_FILL_GAP_MAX×字宽 —— 间隔要适中）；数值列（数字）保持
        原精确间隔、格心居中。字高 / 字宽统一 3.5×k。
        MapGIS 里整串宽 = 字宽×字数 + 间隔×(字数−1)，导出端按此算居中。
        间隔同时写进 ``track``（预览/DXF）与 ``mgis_note_track``（.wt），
        三种输出一致。

        ``col_idx``：None=抬头两行（单位名/图名，字数多按格宽缩字居中）；
        0=标签列 1=人名列 2=项目名列 3=数值列。
        """
        s = str(s or "").strip()
        if not s:
            return
        n = len(s)
        room_w = max(6.0 * k, float(cell_w) - 2 * TB_CELL_PAD * k)

        if col_idx is not None:
            # ---- 签署栏：统一 高3.5×k 宽3.5×k ----
            # 2026-11-19 用户：图签里的文字（数字除外）要【撑满方框】、
            # 间隔要适中 —— 标签列（拟编/总工程师…）/人名列/项目名列
            # （图号/日期…）按格净宽摊开：
            #     间隔 = (格宽 − 两端空隙 − 字宽×字数) / (字数−1)
            # 两端各留 TB_FILL_PAD；间隔上限 TB_FILL_GAP_MAX×字宽，
            # 两字词（拟编/图号）不至于拉开过大的空档。
            # 数值列（数字）保持原精确间隔、格心居中，不撑满。
            height = 3.5 * k
            char_w = 3.5 * k
            if col_idx == 3 or n <= 1:
                mgis_track = (float(track) if track is not None else 0.0) * k
            else:
                fill_room = float(cell_w) - 2 * TB_FILL_PAD * k
                mgis_track = min((fill_room - n * char_w) / (n - 1),
                                 TB_FILL_GAP_MAX * char_w)
            # 安全兜底：极端长串按格宽夹间隔/缩字，保证不压格线、仍居中
            one = max(float(char_w), measured_width(s, height) / float(n))
            need = n * one + mgis_track * (n - 1)
            if need > room_w:
                mgis_track = max(0.0, (room_w - n * one) / max(1, n - 1))
                need = n * one + mgis_track * (n - 1)
                if need > room_w and one > 0:
                    kk = room_w / need
                    height = max(1.2 * k, height * kk)
                    char_w = max(0.8 * k, char_w * kk)
            tprim = sc.text(cx, cy, s, height=height, align="center",
                            valign="middle", width_factor=1.0,
                            track=mgis_track,
                            font_code=font_code, char_w=char_w,
                            mgis_note_track=mgis_track)
            return

        # ---- 抬头两行（单位名 / 图名）：字数多，按格宽缩字、以格心居中 ----
        height = float(height) * k
        char_w = float(char_w) * k
        track = (float(track) if track is not None else 0.0) * k
        mgis_track = None
        est_w = float(n) * max(float(char_w),
                               measured_width(s, height) / float(n))
        if est_w > room_w:
            kk = room_w / est_w
            height = max(1.2 * k, height * kk)
            char_w = max(0.8 * k, char_w * kk)
        tprim = sc.text(cx, cy, s, height=height, align="center",
                        valign="middle", width_factor=1.0, track=track,
                        font_code=font_code, char_w=char_w,
                        mgis_note_track=mgis_track)
        try:
            tprim.mgis_max_w = room_w
        except Exception:
            pass

    # ---- 抬头两行（整串居中，按指定字高 / 字宽 / 字距 / 汉字字体）
    # 第 1 行：单位名称，宋体、字距 2
    _tb_cell((x0 + x1) / 2.0, (edges[0] + edges[1]) / 2.0, p.company or "",
             height=3.5, char_w=3.5, track=2.0, font_code=1, cell_w=w)
    # 第 2 行：图名，黑体、字距 0（一排，字高 4）
    _tb_cell((x0 + x1) / 2.0, (edges[1] + edges[2]) / 2.0, p.title or "",
             height=4.0, char_w=3.6, track=0.0, font_code=3, cell_w=w)

    # ---- 签署栏五行
    rows = [("拟编", p.author, "图号", p.drawing_no),
            ("审核", p.reviewer, "顺序号", p.serial_no),
            ("制图", p.drafter, "比例尺", f"1:{p.scale}"),
            ("总工程师", p.chief, "日期", p.tb_date),
            ("法人代表", p.legal, "资料来源", p.source)]
    cw = [c * k for c in BLOCK_CW]
    xa = x0 + cw[0]
    xb = xa + cw[1]
    xc = xb + cw[2]
    ya = edges[2]

    # 内框竖线：三条，贯通签署栏五行，线宽 0.1mm × k
    for xv in (xa, xb, xc):
        sc.line(xv, ya, xv, y1, layer=L_TITLE, width=0.1 * k)

    # 四列格心（各自水平居中）
    lab_cx = (x0 + xa) / 2.0
    nam_cx = (xa + xb) / 2.0
    key_cx = (xb + xc) / 2.0
    val_cx = (xc + x1) / 2.0

    # 签署栏各列统一参数（用户 2026-11-13）
    LAB_H = LAB_W = 3.5
    LAB_TRK = 1.0
    NAM_H = NAM_W = 3.5
    NAM_TRK = 3.0
    # 项目名（图号 / 顺序号 / 比例尺 / 日期 / 资料来源）列：高 3.5 / 宽 3.5，
    # 字间距按项目名取 —— 图号 / 日期 / 资料来源 = 1、顺序号 / 比例尺 = 0.5。
    KEY_PARAMS = {
        "图号": (3.5, 3.5, 1.0),
        "顺序号": (3.5, 3.5, 0.5),
        "比例尺": (3.5, 3.5, 0.5),
        "日期": (3.5, 3.5, 1.0),
        "资料来源": (3.5, 3.5, 1.0),
    }
    # 数值列按项目名取参数（图号 / 顺序号 / 比例尺 / 日期 / 资料来源）
    VAL_PARAMS = {
        "图号": (3.2, 3.0, 0.3),
        "顺序号": (3.2, 3.0, 0.3),
        "比例尺": (3.2, 3.0, 0.3),
        "日期": (3.5, 3.5, 0.4),
        "资料来源": (3.5, 3.5, 1.0),
    }

    for i, (l1, v1, l2, v2) in enumerate(rows):
        # 每行各自的行中心（用 edges 算更稳，改行高不会串行）
        cy = (edges[2 + i] + edges[3 + i]) / 2.0
        _tb_cell(lab_cx, cy, l1, LAB_H, LAB_W, LAB_TRK, 1,
                 cw[0], col_idx=0)                               # 标签（拟编 / …）
        _tb_cell(nam_cx, cy, v1, NAM_H, NAM_W, NAM_TRK, 1,
                 cw[1], col_idx=1)                               # 姓名（第二列，间隔3）
        kh, kw, ktrk = KEY_PARAMS[l2]
        _tb_cell(key_cx, cy, l2, kh, kw, ktrk, 1,
                 cw[2], col_idx=2)                               # 项目名
        vh, vw, vtrk = VAL_PARAMS[l2]
        _tb_cell(val_cx, cy, v2, vh, vw, vtrk, 1,
                 cw[3], col_idx=3)                               # 数值
