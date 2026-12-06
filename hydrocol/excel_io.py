# -*- coding: utf-8 -*-
"""Excel 模板生成 / 导入 / 项目文件读写。

模板（默认单表版）只有两张表：
  「柱状图数据」 一张表纵向分四段，靠蓝色分段标题行分隔：
      一、工程信息   键值对，控制图名、孔号、坐标、比例尺等
      二、分层数据   每一层一行，控制柱状图的分层与描述
      三、RQD 明细   每一回次一行（只填终止深度与 RQD 值）
      四、力学样     每个样品一行，按采样深度标到图上
  「填表说明」   规则、花纹关键字、常见问题
导入时单表、旧版多表模板都能识别（按分段标题 + 表头特征逐行扫描）。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import (Alignment, Border, Font, PatternFill, Side)
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties

from .model import (Project, Layer, RQDItem, Sample, PATTERNS, PATTERN_CN,
                    _f, demo_project)

# 花纹名称下拉选项：默认用内置名称；界面导出模板前会用用户花纹库名称覆盖。
# Excel 数据验证的字面列表上限约 255 字符，这里按长度安全截断。
PATTERN_DROPDOWN_NAMES: list = list(PATTERN_CN.values())


def _pattern_formula(names=None) -> str:
    """生成 Excel 花纹下拉的字面列表公式（截断以规避 255 字符上限）。"""
    src = names if names is not None else PATTERN_DROPDOWN_NAMES
    picked, total = [], 0
    for n in src:
        n = str(n).replace(",", "，").replace('"', "")
        add = len(n) + (1 if picked else 0)
        if total + add > 250:
            break
        picked.append(n)
        total += add
    return '"' + ",".join(picked) + '"'


# ---------------------------------------------------------------- 常量
# 用户 2026-11-13：表格模板统一叫「水文地质柱状图模板」。
# 只管「模板」这个名字；图纸上那行大图名（…水文地质工程地质柱状图）
# 是成果图的标题，跟模板无关，不要跟着改。
TEMPLATE_TITLE = "水文地质柱状图模板"
TEMPLATE_NAME = TEMPLATE_TITLE + ".xlsx"

S_INFO = "①工程信息"
S_LAYER = "②分层数据"
S_RQD = "③RQD明细"
S_SMP = "④力学样"
S_HELP = "⑤填表说明"

INFO_ROWS = [
    # 第三列只是「写模板时的示例值」—— 隐私字段一律用 xxx 占位，不出现
    # 真实单位名 / 人名 / 地名 / 坐标；标高 H 保留数值以演示标高计算。
    ("图名", "title", "xxx建筑用花岗岩矿ZK102水文地质工程地质柱状图"),
    ("孔号", "hole_id", "ZK102"),
    ("比例尺（分母，如 200 表示 1:200）", "scale", 200),
    ("孔口坐标X（米）", "x", "xxx"),
    ("孔口坐标Y（米）", "y", "xxx"),
    ("孔口标高H（米）", "h", "1000.00"),
    ("开孔日期", "start_date", "2026年4月17日"),
    ("终孔日期", "end_date", "2026年4月22日"),
    ("终孔深度（米）", "final_depth", 122.60),
    ("开孔直径（毫米）", "dia_open", "91"),
    ("开孔倾角", "dip", "90°"),
    ("开孔方位角", "azimuth", ""),
    ("图幅宽度（毫米，默认280，只影响右边留白）", "paper_width", 280),
    ("RQD分组条数（每多少条算一个平均值）", "rqd_group", 10),
    ("RQD横轴上限（%，填0=按数据自动取整）", "rqd_axis_max", 0),
    ("图面附注（可空）", "extra_note", ""),
    # 图签字段（隐私一律 xxx 占位，单位名照示例写"xxx"）
    ("单位名称（图签抬头）", "company", "xxx"),
    ("图号", "drawing_no", "12"),
    ("顺序号", "serial_no", "32"),
    ("日期（图签，如 2026.5）", "tb_date", "2026.5"),
    ("拟编", "author", "xxx"),
    ("审核", "reviewer", "xxx"),
    ("制图", "drafter", "xxx"),
    ("总工程师", "chief", "xxx"),
    ("法人代表", "legal", "xxx"),
    ("资料来源", "source", "实地编录"),
]

LAYER_COLS = [
    ("层底深度(m)", "bottom_depth", 14, "必填。该层的底界深度，单位米；第一层从 0 算起"),
    ("地层代号", "code", 12,
     "可空。上下标用 _ 和 ^ 写：Q_4^{es} 显示为 Q 下标4 上标es；γ_5^3 显示为 γ 下标5 上标3"),
    ("岩性名称", "lithology", 20, "如 全风化花岗岩"),
    ("岩性花纹", "pattern", 22, "下拉选花纹，见⑤填表说明；也可直接写岩性名称自动匹配"),
    ("钻孔直径(mm)", "bore_dia", 14, "该段孔径，用于钻孔结构列"),
    ("换径孔深(m)", "dia_from", 14,
     "该孔径从哪个深度开始生效（留空＝随层顶）。可以填在地层中间，"
     "钻孔结构列的台阶就画在这个深度；同一深度有多行时以靠下的为准"),
    ("套管/固井", "casing", 18,
     "写“水泥”画水泥段、写“泥球封孔”画泥球段、写“φ110护壁套管”画套管；可空"),
    ("水文地质及工程地质特征", "description", 60, "该层描述，自动换行排入描述列"),
    ("含隔水层判断", "aquifer", 16, "含水层 / 弱含水层 / 隔水层（照图横排写在格中）"),
    ("含水层岩组划分", "aqg", 30,
     "照图分两行：上行写含水层、下行写岩组。在单元格里按 Alt+Enter 换行，"
     "例如「松散岩类孔隙含水层」Alt+Enter「松散软弱岩组」"),
    ("备注", "remark", 22, "可空"),
]

RQD_COLS = [
    ("序号", "seq", 8, "可空，按行顺序自动编号"),
    ("终止深度(m)", "depth_to", 14, "该回次底深，条形按此深度定位；起始深度自动＝上一回次终止深度"),
    ("RQD值(%)", "value", 14, "0~100 的数值；留空该条不画"),
]

SMP_COLS = [
    ("编号", "no", 12, "如 XY1-1，写在列内小格里"),
    ("采样起始深度(m)", "depth_from", 16, "必填，按此深度定位小格中心"),
    ("采样终止深度(m)", "depth_to", 16, "必填，画成按比例的取样段"),
    ("岩性/说明", "note", 26, "可空，不上图"),
]

THIN = Side(style="thin", color="FF808080")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="FF1F4E79")
HEAD_FONT = Font(name="微软雅黑", size=10, bold=True, color="FFFFFFFF")
BODY_FONT = Font(name="微软雅黑", size=10)
TITLE_FONT = Font(name="微软雅黑", size=13, bold=True, color="FF1F4E79")
HINT_FONT = Font(name="微软雅黑", size=9, color="FF808080")
REQ_FILL = PatternFill("solid", fgColor="FFFFF2CC")


# ---------------------------------------------------------------- 模板（版式美化）
# 五张表共用一套色板：深蓝表头 + 浅蓝标签 + 米白填写区 + 浅黄必填区
C_DEEP = "FF1F3864"        # 深蓝：主标题、表头底
C_MAIN = "FF2E75B6"        # 中蓝：强调线、章节竖条
C_LBL = "FFE9F1FA"         # 浅蓝：标签、副标题、分组条
C_VAL = "FFFFFDF4"         # 米白：可填单元格
C_REQ = "FFFFF2CC"         # 浅黄：必填单元格
C_LINE = "FFB9CCE0"        # 网格线
C_TXT = "FF262626"
C_TIP = "FF737373"

T_TITLE = Font(name="微软雅黑", size=16, bold=True, color=C_DEEP)
T_SUB = Font(name="微软雅黑", size=9, color=C_TIP)
T_HEAD = Font(name="微软雅黑", size=10, bold=True, color="FFFFFFFF")
T_BODY = Font(name="微软雅黑", size=10, color=C_TXT)
T_KEY = Font(name="微软雅黑", size=10, bold=True, color=C_DEEP)
T_NOTE = Font(name="微软雅黑", size=8.5, color=C_TIP)
T_GRP = Font(name="微软雅黑", size=10.5, bold=True, color=C_DEEP)

_LN = Side(style="thin", color=C_LINE)
_LM = Side(style="medium", color=C_MAIN)
BOX_ALL = Border(left=_LN, right=_LN, top=_LN, bottom=_LN)
BOX_HEAD = Border(left=Side(style="thin", color="FF4A6E9E"),
                  right=Side(style="thin", color="FF4A6E9E"),
                  top=_LM, bottom=_LM)

# 表头文字（第一行原列名，第二行填表提示；导入按第一行关键词匹配，不受影响）
LAYER_HEAD = [
    "层底深度(m)\n必填",
    "地层代号\n可空",
    "岩性名称\n必填",
    "岩性花纹\n下拉选择",
    "钻孔直径(mm)\n随层",
    "换径孔深(m)\n留空＝随层顶",
    "套管/固井\n水泥 · 泥球封孔",
    "水文地质及工程地质特征\n自动换行排版",
    "含隔水层判断\n下拉选择",
    "含水层岩组划分\nAlt+Enter 分两行",
    "备注\n可空",
]
RQD_HEAD = [
    "序号\n自动编号",
    "终止深度(m)\n必填",
    "RQD值(%)\n0~100 可空",
]
SMP_HEAD = [
    "编号\n如 XY1-1",
    "采样起始深度(m)\n必填",
    "采样终止深度(m)\n必填",
    "岩性/说明\n不上图",
]

INFO_NOTES = {
    "title": "图名，图幅正中最上方；过长会自动缩字。MapGIS 里按真实字宽（汉字全宽、字母数字半宽）正中排",
    "hole_id": "孔号，写在图名下面",
    "scale": "填分母：1:200 就填 200。1:200 时每米 5mm",
    "x": "孔口坐标 X，写在信息栏右侧",
    "y": "孔口坐标 Y，与 X 同排",
    "h": "孔口标高，层底标高 = H − 层底深度",
    "start_date": "开孔日期",
    "end_date": "终孔日期",
    "final_depth": "图幅总长以此为准，须 ≥ 最后一层层底深度",
    "dia_open": "开孔孔径，用于钻孔结构列孔口宽度",
    "dip": "如 90°，写在信息栏倾角处",
    "azimuth": "如 0°；留空则不写角度值",
    "paper_width": "列宽固定，这里只控制图幅总宽（右边留白）；出图宽约 293mm",
    "rqd_group": "默认 10：每 10 条 RQD 算一个平均值",
    "rqd_axis_max": "填 0 由软件按实测最大值 + 列宽自动定比例尺（如 max96→100、max30→30）",
    "extra_note": "图面附注，可空",
    "company": "图签抬头单位名称，可空",
    "drawing_no": "图签「图号」，可空",
    "serial_no": "图签「顺序号」，可空",
    "tb_date": "图签「日期」，照图写年月，如 2026.5",
    "author": "图签「拟编」，可空",
    "reviewer": "图签「审核」，可空",
    "drafter": "图签「制图」，可空",
    "chief": "图签「总工程师」，可空",
    "legal": "图签「法人代表」，可空",
    "source": "图签「资料来源」，如 实地编录",
}

# 2026-11-19 用户要求把图签加回图幅右下角（参数照参考工程 E:\图签\），
# 模板里的图签/签署栏字段组随之恢复。图签抬头单位名称原本只画在图签里，
# 也一并恢复。
# 2026-11-20 用户：基本信息 / 图签是两类信息，模板里必须分组、标注清楚，不能混。
INFO_GROUPS = [
    ("一、基本信息（图面信息）", ["title", "hole_id", "scale", "x", "y", "h",
                 "start_date", "end_date", "final_depth", "dia_open", "dip",
                 "azimuth"]),
    ("二、出图参数", ["paper_width", "rqd_group", "rqd_axis_max", "extra_note"]),
    ("三、图签内容（右下角图签，与基本信息分开填）",
     ["company", "drawing_no", "serial_no", "tb_date",
      "author", "reviewer", "drafter", "chief", "legal", "source"]),
]


def _solid(color):
    return PatternFill("solid", fgColor=color)


def _text_lines(text, per_line):
    """按字符宽度估算换行行数（中文按 2 个字符宽）"""
    lines, acc = 1, 0.0
    for ch in str(text):
        w = 2.0 if ord(ch) > 127 else 1.0
        if acc + w > per_line:
            lines += 1
            acc = 0.0
        acc += w
    return lines


def _banner(ws, ncol, title, sub):
    """页首标题带：大标题 + 浅蓝说明条（行高按文字长度自适应）；返回首个可用行号"""
    ws.sheet_view.showGridLines = False
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncol)
    t = ws.cell(row=1, column=1, value=title)
    t.font = T_TITLE
    t.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 44

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncol)
    s = ws.cell(row=2, column=1, value=sub)
    s.font = T_SUB
    s.fill = _solid(C_LBL)
    s.alignment = Alignment(horizontal="left", vertical="center",
                            indent=1, wrap_text=True)
    total_w = 0.0
    for c in range(1, ncol + 1):
        total_w += ws.column_dimensions[get_column_letter(c)].width or 8.43
    lines = _text_lines(sub, max(11.0, total_w * 0.55))
    ws.row_dimensions[2].height = max(26, 14 + (lines - 1) * 15)
    for c in range(1, ncol + 1):
        ws.cell(row=1, column=c).border = Border(bottom=_LM)
        ws.cell(row=2, column=c).border = Border(bottom=_LN)
    return 3


def _group_band(ws, r, ncol, text):
    """分组小标题条（浅蓝底 + 左侧深蓝色块）"""
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    c = ws.cell(row=r, column=1, value=text)
    c.font = T_GRP
    c.fill = _solid(C_LBL)
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    for cc in range(1, ncol + 1):
        ws.cell(row=r, column=cc).border = BOX_ALL
    ws.cell(row=r, column=1).border = Border(
        left=Side(style="thick", color=C_MAIN), right=_LN, top=_LN, bottom=_LN)
    ws.row_dimensions[r].height = 25
    return r + 1


def _tbl_head(ws, r, titles, hints):
    """表头行：深蓝底白字，可换行，附填表批注"""
    for j, title in enumerate(titles, start=1):
        c = ws.cell(row=r, column=j, value=title)
        c.fill = _solid(C_DEEP)
        c.font = T_HEAD
        c.border = BOX_HEAD
        c.alignment = Alignment(horizontal="center", vertical="center",
                                wrap_text=True)
        hint = hints[j - 1] if j - 1 < len(hints) else None
        if hint:
            cm = Comment(str(hint), "填表说明")
            cm.width, cm.height = 330, 120
            c.comment = cm
    ws.row_dimensions[r].height = 44
    return r + 1


def _tbl_row(ws, r, vals, ncol, centers=(), req=(), height=24, numfmt=None):
    """数据行：可填格米白、必填格浅黄，居中列不加缩进"""
    for j in range(1, ncol + 1):
        v = vals[j - 1] if j - 1 < len(vals) else None
        c = ws.cell(row=r, column=j, value=v)
        c.font = T_BODY
        c.border = BOX_ALL
        c.fill = _solid(C_REQ if j in req else C_VAL)
        c.alignment = Alignment(vertical="center", wrap_text=True,
                                horizontal="center" if j in centers else "left",
                                indent=0 if j in centers else 1)
        if numfmt and j in numfmt:
            c.number_format = numfmt[j]
    if height:                       # None = 交给 Excel 按内容自动行高
        ws.row_dimensions[r].height = height


def _page(ws, ncol, last_row, title_rows=None, fit_h=0):
    """横向 A4、按 1 页宽缩放、表头重复、页脚页码"""
    ws.print_area = f"A1:{get_column_letter(ncol)}{max(last_row, 3)}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = fit_h
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = 0.5
    ws.page_margins.bottom = 0.55
    ws.page_margins.footer = 0.2
    if title_rows:
        ws.print_title_rows = title_rows
    ws.oddFooter.center.text = "第 &P 页 / 共 &N 页"
    ws.oddFooter.center.size = 8
    ws.oddFooter.center.color = "808080"
    ws.oddFooter.right.text = TEMPLATE_TITLE
    ws.oddFooter.right.size = 8
    ws.oddFooter.right.color = "808080"


def write_template_multi(path: str, with_demo: bool = True) -> str:
    """界面默认模板：五张工作表分开（①工程信息 ②分层数据 ③RQD明细
    ④力学样 ⑤填表说明），已做统一版式美化 —— 深蓝表头、浅黄必填、
    表头批注、冻结窗格、打印按页宽缩放。"""
    wb = Workbook()
    p = demo_project() if with_demo else Project()
    info_val = {
        "company": p.company, "title": p.title, "hole_id": p.hole_id,
        "scale": p.scale, "x": p.x, "y": p.y, "h": p.h,
        "start_date": p.start_date, "end_date": p.end_date,
        "final_depth": p.final_depth, "dia_open": p.dia_open, "dip": p.dip,
        "azimuth": p.azimuth, "drawing_no": p.drawing_no,
        "serial_no": p.serial_no, "author": p.author, "reviewer": p.reviewer,
        "drafter": p.drafter, "chief": p.chief, "legal": p.legal,
        "tb_date": p.tb_date, "source": p.source, "paper_width": p.paper_width,
        "rqd_group": p.rqd_group, "rqd_axis_max": 0, "extra_note": "",
    }
    row_of_key = {k: (label, demo) for label, k, demo in INFO_ROWS}

    # ---------- ① 工程信息
    ws = wb.active
    ws.title = S_INFO
    for col, w in (("A", 40), ("B", 66)):
        ws.column_dimensions[col].width = w
    r = _banner(ws, 2, TEMPLATE_TITLE + " · 工程信息",
                "只填 B 列（米白底，浅黄为必填）。比例尺填分母：1:200 填 200。"
                "终孔深度须 ≥ 最后一个层底深度。鼠标停在 A 列字段名上看填写提示。")
    for j, title in enumerate(("项目", "填写内容"), start=1):
        c = ws.cell(row=r, column=j, value=title)
        c.fill, c.font, c.border = _solid(C_DEEP), T_HEAD, BOX_HEAD
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[r].height = 28
    r += 1
    for gname, keys in INFO_GROUPS:
        r = _group_band(ws, r, 2, gname)
        for key in keys:
            if key not in row_of_key:
                continue
            label, _demo = row_of_key[key]
            a = ws.cell(row=r, column=1, value=label)
            a.font = T_KEY
            a.fill = _solid(C_LBL)
            a.alignment = Alignment(horizontal="left", vertical="center",
                                    wrap_text=True, indent=1)
            note = INFO_NOTES.get(key)
            if note:
                cm = Comment(str(note), "填表说明")
                cm.width, cm.height = 300, 90
                a.comment = cm
            b = ws.cell(row=r, column=2, value=info_val.get(key, ""))
            b.font = T_BODY
            b.fill = _solid(C_REQ if key in ("scale", "final_depth", "title",
                                             "hole_id", "h") else C_VAL)
            b.alignment = Alignment(horizontal="left", vertical="center",
                                    wrap_text=True, indent=1)
            for cc in (1, 2):
                ws.cell(row=r, column=cc).border = BOX_ALL
            ws.row_dimensions[r].height = 26
            r += 1
    ws.freeze_panes = "A4"
    _page(ws, 2, r - 1, fit_h=1)

    # ---------- ② 分层数据
    ws = wb.create_sheet(S_LAYER)
    for j, (_t, _k, w, _h) in enumerate(LAYER_COLS, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ncol = len(LAYER_COLS)
    r = _banner(ws, ncol, "分层数据",
                "每层一行，层底深度自上而下递增；层厚、层底标高由软件自动计算，不用填。"
                "岩性花纹、含隔水层判断为下拉选择，也可直接写文字自动匹配。"
                "行不够时在表内插入整行即可。")
    r = _tbl_head(ws, r, LAYER_HEAD, [h for _t, _k, _w, h in LAYER_COLS])
    top = r
    n = max(16, len(p.layers))
    for i in range(n):
        if i < len(p.layers):
            l = p.layers[i]
            vals = [l.bottom_depth, l.code, l.lithology,
                    PATTERN_CN.get(l.pattern, l.pattern), l.bore_dia,
                    l.dia_from, l.casing, l.description, l.aquifer,
                    l.aquifer_group, None]  # 备注列模板里留空
        else:
            vals = [None] * ncol
        _tbl_row(ws, r, vals, ncol, centers=(1, 2, 3, 4, 5, 6, 9, 10), req=(1, 3),
                 height=None, numfmt={1: "0.00", 5: "0", 6: "0.00"})
        r += 1
    dv = DataValidation(type="list", formula1=_pattern_formula(),
                        allow_blank=True, showDropDown=False)
    ws.add_data_validation(dv)
    dv.add(f"D{top}:D{r - 1}")
    dv2 = DataValidation(type="list", formula1='"含水层,弱含水层,隔水层,相对隔水层"',
                         allow_blank=True, showDropDown=False)
    ws.add_data_validation(dv2)
    dv2.add(f"I{top}:I{r - 1}")
    # 岩组划分下拉（可空，用户仍可手工改成任意两行文本）
    dv3 = DataValidation(type="list",
                         formula1='"松散岩类孔隙含水层,基岩风化裂隙含水层,基岩构造裂隙含水层,岩溶裂隙含水层,相对隔水层"',
                         allow_blank=True, showDropDown=False)
    ws.add_data_validation(dv3)
    dv3.add(f"J{top}:J{r - 1}")
    ws.freeze_panes = f"A{top}"
    _page(ws, ncol, r - 1, title_rows=f"{top - 1}:{top - 1}")

    # ---------- ③ RQD 明细
    ws = wb.create_sheet(S_RQD)
    for col, w in (("A", 14), ("B", 24), ("C", 24)):
        ws.column_dimensions[col].width = w
    ncol = len(RQD_COLS)
    r = _banner(ws, ncol, "RQD 明细（逐回次）",
                "只填「终止深度」和「RQD值」；起始深度自动衔上一回次（首条从 0 起）。"
                "值填 0 或空只占深度不上图，每 N 条自动算一个平均值。")
    r = _tbl_head(ws, r, RQD_HEAD, [h for _t, _k, _w, h in RQD_COLS])
    top = r
    n = max(70, len(p.rqd))
    for i in range(n):
        if i < len(p.rqd):
            q = p.rqd[i]
            vals = [q.seq, q.depth_to, q.value]
        else:
            vals = [None, None, None]
        _tbl_row(ws, r, vals, ncol, centers=(1, 2, 3), req=(2,), height=20,
                 numfmt={2: "0.00", 3: "0"})
        r += 1
    ws.freeze_panes = f"A{top}"
    _page(ws, ncol, r - 1, title_rows=f"{top - 1}:{top - 1}")

    # ---------- ④ 力学样
    ws = wb.create_sheet(S_SMP)
    for col, w in (("A", 16), ("B", 22), ("C", 22), ("D", 32)):
        ws.column_dimensions[col].width = w
    ncol = len(SMP_COLS)
    r = _banner(ws, ncol, "力学样（采样位置）",
                "「编号」「采样起始深度」「采样终止深度」三项都要填，不能留空："
                "图上按起始深度定位小格、格内写编号，按起始～终止深度画取样段。"
                "样品过密时小格自动收窄。")
    r = _tbl_head(ws, r, SMP_HEAD, [h for _t, _k, _w, h in SMP_COLS])
    top = r
    n = max(12, len(p.samples))
    for i in range(n):
        if i < len(p.samples):
            s = p.samples[i]
            vals = [s.no, s.depth, s.depth_to if s.depth_to else round(s.depth + 2, 2), s.note]
        else:
            vals = [None, None, None, None]
        _tbl_row(ws, r, vals, ncol, centers=(1, 2, 3), req=(1, 2), height=24,
                 numfmt={2: "0.00", 3: "0.00"})
        r += 1
    ws.freeze_panes = f"A{top}"
    _page(ws, ncol, r - 1, title_rows=f"{top - 1}:{top - 1}")

    # ---------- ⑤ 填表说明
    ws = wb.create_sheet(S_HELP)
    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 112
    ws.sheet_view.showGridLines = False
    ws.merge_cells("A1:B1")
    t = ws.cell(row=1, column=1, value="填表说明（先读一遍，能省很多来回）")
    t.font = T_TITLE
    t.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 44
    for c in range(1, 3):
        ws.cell(row=1, column=c).border = Border(bottom=_LM)

    lines: List[tuple] = [
        ("h", "一、总的结构"),
        ("t", "整本五张表：①工程信息 ②分层数据 ③RQD明细 ④力学样 ⑤填表说明（本页）。"),
        ("t", "只改米白／浅黄底单元格；深蓝表头行、A 列字段名不要删改，否则导入会错位。"),
        ("t", "行数不够时在表内插入整行即可（格式会自动沿用）；表头第二行标「必填」的必须填。"),
        ("h", "二、工程信息"),
        ("t", "1. 比例尺填分母：1:200 填 200。柱状图纵向长度 = 终孔深度 ÷ 比例尺 × 1000"
              "（1:200 时每米 5mm，20m 每格）。"),
        ("t", "2. 终孔深度须 ≥ 最后一层层底深度，图幅总长以此为准。"),
        ("t", "3. 图幅宽度默认 280mm，只影响右边留白；柱状图列宽固定不变。"),
        ("t", "4. RQD 分组条数默认 10，即每 10 条 RQD 算一个平均值；"
              "RQD 横轴上限填 0 表示按实测最大值自动取整。"),
        ("h", "三、分层数据"),
        ("t", "1. 层底深度必须从小到大排列，单位米，可保留两位小数；层厚、层底标高软件自动算。"),
        ("t", "2. 地层代号上下标用 _ 和 ^ 写：Q_4^{es} 显示为 Q 下标 4 上标 es；"
              "γ_5^3 显示为 γ 下标 5 上标 3。"),
        ("t", "3. 岩性花纹可下拉选，也可直接写岩性名称（如「全风化花岗岩」）自动匹配；留空按岩性名称猜。"),
        ("t", "4. 「套管/固井」列怎么写就怎么画：「水泥」画水泥段、「泥球封孔」画泥球段、"
              "「φ110护壁套管」画套管；留空只有孔壁。一般第 1 层写水泥、其下写泥球封孔。"),
        ("t", "5. 「钻孔直径」按段填，图上钻孔结构列会按孔径自动画成台阶、变径处左右错接。"),
        ("t", "6. 「含水层岩组划分」照图分两行写：单元格内按 Alt+Enter 换行，"
              "上行写含水层、下行写岩组。"),
        ("h", "四、RQD 明细"),
        ("t", "1. 每行一个回次，只填「终止深度」和「RQD值」；起始深度不用填，"
              "软件自动取上一回次的终止深度（第一条从 0 起）。"),
        ("t", "2. RQD 值 0~100；填 0 或留空的回次只占深度、不上图（剖面长度为 0，与参考图一致）。"),
        ("t", "3. 条形长度按 RQD 占横轴的比例绘制；每 N 条算一个算术平均，"
              "写在该组最后一条深度处的「RQD平均值」列内。"),
        ("h", "五、力学样"),
        ("t", "1. 编号建议写成「XY1-1」这种「孔号-样号」；采样起始深度、采样终止深度两项都必须填，"
              "不能留空。图上按起始深度画小格、格内写编号，按起始～终止深度画取样段。"),
        ("t", "2. 样品过密时小格自动收窄，不会互相压字；字数越多字越小，超过列宽继续缩。"),
        ("t", "3. 「岩性/说明」只作数据记录，不上图。"),
        ("h", "六、出图"),
        ("t", "软件里点「导出 DXF」得到 CAD 文件：模型空间 1 单位 = 1mm，按 1:1 打印即为该比例尺图纸；"
              "所有线条、文字、花纹都是可编辑的 CAD 图元（不是图片），可直接在 CAD / MapGIS 里打开。"),
        ("h", "七、常见问题"),
        ("t", "· 图上少了某层？检查层底深度是否递增、是否 ≤ 终孔深度。"),
        ("t", "· RQD 没画出来？检查 RQD 值是否为 0 或空、终止深度是否大于起始深度。"),
        ("t", "· 导入后列错位？确认表头行没被删改（表头文字改了也能识别，但别整行删掉）。"),
    ]
    rr = 3
    for kind, text in lines:
        if kind == "h":
            # 合并 A:B 会丢掉非左上角的值 —— 先合并，再往 A 写文字
            ws.merge_cells(start_row=rr, start_column=1, end_row=rr, end_column=2)
            h = ws.cell(row=rr, column=1, value=text)
            h.font = T_GRP
            h.fill = _solid(C_LBL)
            h.alignment = Alignment(horizontal="left", vertical="center", indent=2)
            for cc in (1, 2):
                ws.cell(row=rr, column=cc).border = Border(top=_LN, bottom=_LN)
            ws.cell(row=rr, column=1).border = Border(
                left=Side(style="thick", color=C_MAIN), top=_LN, bottom=_LN)
            ws.row_dimensions[rr].height = 28
        else:
            c = ws.cell(row=rr, column=2, value=text)
            c.font = T_BODY
            c.alignment = Alignment(horizontal="left", vertical="center",
                                    wrap_text=True, indent=1)
            ws.row_dimensions[rr].height = 20 if len(text) < 55 else 30
        rr += 1
    _page(ws, 2, rr - 1)

    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    wb.save(path)
    return path



# ---------------------------------------------------------------- 解析工具
def _norm(s) -> str:
    s = str(s or "").strip().lower()
    s = s.replace("（", "(").replace("）", ")").replace("：", ":")
    s = re.sub(r"[\s\(\)\[\]（）]", "", s)
    return s


def _match(header: str, aliases: List[str]) -> bool:
    h = _norm(header)
    if not h:
        return False
    for a in aliases:
        na = _norm(a)
        if na and (na == h or na in h or h in na):
            return True
    return False


def _pick(row_headers: List[str], aliases: List[str]) -> Optional[int]:
    """列名匹配：先全等（去空格括号后），再模糊包含；单字别名不参与模糊。"""
    nh = [_norm(h) for h in row_headers]
    na = [_norm(a) for a in aliases if a and str(a).strip()]
    for a in na:                       # 1) 优先精确匹配
        if a in nh:
            return nh.index(a)
    for i, h in enumerate(nh):         # 2) 再模糊匹配
        if not h:
            continue
        for a in na:
            if len(a) >= 2 and (a in h or h in a):
                return i
    return None


def _find_cols(header_row, spec) -> Dict[str, int]:
    headers = [str(c or "") for c in header_row]
    out = {}
    for key, aliases in spec.items():
        idx = _pick(headers, aliases)
        if idx is not None:
            out[key] = idx
    return out


def _spec_ok(spec: Dict[str, int], required: List[str], min_cols: int = 3) -> bool:
    """表头行校验：必需列齐、匹配列数够、且各字段不能指向同一列
    （避免把“分层数据：每层一行…”这类标题文字误判为表头）"""
    if not all(k in spec for k in required):
        return False
    if len(spec) < min_cols:
        return False
    return len(set(spec.values())) == len(spec)


LAYER_ALIASES = {
    "bottom_depth": ["层底深度", "底深度", "层底", "深度", "层底深度m"],
    "code": ["地层代号", "代号", "地层时代", "时代"],
    "lithology": ["岩性名称", "岩性", "岩石名称"],
    "pattern": ["岩性花纹", "花纹", "图例", "花纹样式", "花纹代码"],
    "bore_dia": ["钻孔直径", "孔径", "终孔直径", "钻孔直径mm"],
    "dia_from": ["换径孔深", "换径深度", "变径孔深", "换径", "换径孔深m"],
    "casing": ["套管", "套管/固井", "护壁", "固井", "套管及固井"],
    "description": ["水文地质及工程地质特征", "地质描述", "岩性描述", "描述", "特征", "地质特征"],
    "aquifer": ["含隔水层判断", "含隔水层", "含水层判断", "富水性"],
    "aqg": ["含水层岩组划分", "岩组划分", "含水岩组", "含水层岩组"],
    "remark": ["备注", "说明"],
}

# 表头别名 -> Layer 字段名（个别别名与字段名不同）
_KEYMAP = {"aqg": "aquifer_group"}

RQD_ALIASES = {
    "seq": ["序号", "编号"],
    "depth_from": ["起始深度", "开始深度", "顶深", "起始深度m"],
    "depth_to": ["终止深度", "结束深度", "底深", "至深", "深度", "终止深度m"],
    "value": ["rqd值", "rqd", "rqd值(%)", "岩石质量指标", "rqd(%)"],
}

SMP_ALIASES = {
    "no": ["编号", "样号", "样品编号"],
    "depth_from": ["采样起始深度", "采样深度", "取样深度", "起始深度", "深度"],
    "depth_to": ["采样终止深度", "终止深度", "结束深度"],
    "note": ["岩性", "说明", "备注"],
}

INFO_ALIASES = {
    "company": ["单位名称", "单位", "公司名称"],
    "title": ["图名", "图幅名称", "柱状图名称", "图纸名称"],
    "hole_id": ["孔号", "钻孔编号", "钻孔号"],
    "scale": ["比例尺"],
    "x": ["孔口坐标x", "x坐标", "坐标x", "x"],
    "y": ["孔口坐标y", "y坐标", "坐标y", "y"],
    "h": ["孔口标高", "孔口高程", "标高", "高程", "h"],
    "start_date": ["开孔日期"],
    "end_date": ["终孔日期"],
    "final_depth": ["终孔深度", "孔深", "终孔孔深"],
    "dia_open": ["开孔直径"],
    "dip": ["开孔倾角", "倾角"],
    "azimuth": ["开孔方位角", "方位角"],
    "drawing_no": ["图号"],
    "serial_no": ["顺序号"],
    "author": ["拟编", "编制"],
    "reviewer": ["审核", "校核"],
    "drafter": ["制图"],
    "chief": ["总工程师"],
    "legal": ["法人代表", "法定代表人"],
    "tb_date": ["日期"],
    "source": ["资料来源"],
    "paper_width": ["图幅宽度"],
    "rqd_group": ["rqd分组", "分组条数", "每组条数", "rqd分组条数"],
    "rqd_axis_max": ["rqd横轴上限", "rqd刻度上限", "rqd上限"],
    "extra_note": ["图面附注", "附注"],
}


def _parse_scale(v) -> int:
    s = str(v or "").strip()
    m = re.search(r"(\d+)", s.replace("：", ":"))
    if not m:
        return 200
    n = int(m.group(1))
    return n if n >= 10 else 200


def _load_v1(path: str) -> Project:
    """旧版多工作表解析（保留备查；新版 load 已通吃单表/多表）"""
    wb = load_workbook(path, data_only=True)
    p = Project()

    def sheet_by(keywords, fallback_idx=None):
        for name in wb.sheetnames:
            if any(k in name for k in keywords):
                return wb[name]
        if fallback_idx is not None and fallback_idx < len(wb.sheetnames):
            return wb[wb.sheetnames[fallback_idx]]
        return None

    # ---------- 工程信息
    ws = sheet_by(["工程信息", "基本信息", "信息"], 0)
    if ws is not None:
        found = {}
        for row in ws.iter_rows(min_row=1, max_row=len(INFO_ROWS) + 8,
                                max_col=2, values_only=True):
            if not row:
                continue
            label, val = (row[0], row[1] if len(row) > 1 else None)
            if label is None:
                continue
            for key, aliases in INFO_ALIASES.items():
                if key in found:
                    continue
                if _match(label, aliases):
                    found[key] = val
        for key, val in found.items():
            if val is None or (isinstance(val, str) and not val.strip()):
                continue
            if key == "scale":
                p.scale = _parse_scale(val)
            elif key in ("paper_width",):
                p.paper_width = _f(val, 280.0) or 280.0
            elif key == "rqd_group":
                p.rqd_group = max(1, int(_f(val, 10) or 10))
            elif key == "rqd_axis_max":
                p.rqd_axis_max = _f(val, 0.0)
            elif key == "final_depth":
                p.final_depth = _f(val, 0.0)
            else:
                setattr(p, key, str(val).strip() if not isinstance(val, (int, float))
                        else (f"{val:g}" if isinstance(val, float) else str(val)))
        # h 必须是数字否则标高算不出
        p.h = str(p.h or "")

    # ---------- 分层数据
    ws = sheet_by(["分层", "地层"], 1)
    if ws is not None:
        header_row, cols = None, {}
        for r in range(1, min(12, ws.max_row + 1)):
            spec = _find_cols([c.value for c in ws[r]], LAYER_ALIASES)
            if _spec_ok(spec, ["bottom_depth"], 4):
                header_row, cols = r, spec
                break
        if header_row:
            for r in range(header_row + 1, ws.max_row + 1):
                vals = [c.value for c in ws[r]]
                if not any(v not in (None, "") for v in vals):
                    continue
                bd = _f(vals[cols["bottom_depth"]] if "bottom_depth" in cols else None)
                if bd <= 0:
                    continue
                l = Layer(bottom_depth=bd)
                for key, idx in cols.items():
                    if key == "bottom_depth":
                        continue
                    v = vals[idx] if idx < len(vals) else None
                    v = "" if v is None else str(v).strip()
                    # 表头别名 -> Layer 真实字段名（"aqg" 对应 aquifer_group）
                    setattr(l, _KEYMAP.get(key, key), v)
                if not str(l.bore_dia).strip():
                    l.bore_dia = p.dia_open or ""
                p.layers.append(l)

    # ---------- RQD
    ws = sheet_by(["RQD", "rqd", "质量指标"], 2)
    if ws is not None:
        header_row, cols = None, {}
        for r in range(1, min(12, ws.max_row + 1)):
            spec = _find_cols([c.value for c in ws[r]], RQD_ALIASES)
            if _spec_ok(spec, ["value"], 2):
                header_row, cols = r, spec
                break
        if header_row:
            prev_bottom = 0.0

            def g(vals, k):
                i = cols.get(k)
                if i is None or i >= len(vals):
                    return None
                return vals[i]

            for r in range(header_row + 1, ws.max_row + 1):
                vals = [c.value for c in ws[r]]
                if not any(v not in (None, "") for v in vals):
                    continue
                v = _f(g(vals, "value"), None)
                df = _f(g(vals, "depth_from"), 0.0)
                dt = _f(g(vals, "depth_to"), 0.0)
                if dt <= 0 and df <= 0:
                    continue
                if dt <= 0:
                    dt = df
                if df <= 0 or df >= dt:
                    df = prev_bottom if prev_bottom < dt else max(0.0, dt - 1.0)
                prev_bottom = dt
                p.rqd.append(RQDItem(depth_from=round(df, 2), depth_to=round(dt, 2),
                                     value=v))

    # ---------- 力学样
    ws = sheet_by(["力学样", "样品", "取样"], 3)
    if ws is not None:
        header_row, cols = None, {}
        for r in range(1, min(12, ws.max_row + 1)):
            spec = _find_cols([c.value for c in ws[r]], SMP_ALIASES)
            if _spec_ok(spec, ["depth_from"], 2):
                header_row, cols = r, spec
                break
        if header_row:
            for r in range(header_row + 1, ws.max_row + 1):
                vals = [c.value for c in ws[r]]
                if not any(v not in (None, "") for v in vals):
                    continue
                df = _f(vals[cols["depth_from"]] if cols["depth_from"] < len(vals) else None)
                if df <= 0:
                    continue
                s = Sample(depth=df)
                if "no" in cols and cols["no"] < len(vals):
                    s.no = str(vals[cols["no"]] or "").strip()
                if "depth_to" in cols and cols["depth_to"] < len(vals):
                    dt = _f(vals[cols["depth_to"]])
                    s.depth_to = dt if dt > 0 else None
                if "note" in cols and cols["note"] < len(vals):
                    s.note = str(vals[cols["note"]] or "").strip()
                p.samples.append(s)

    # 兜底：没有分层数据时给一层，避免出图失败
    if not p.layers:
        if p.final_depth > 0:
            p.layers.append(Layer(bottom_depth=p.final_depth, pattern="blank"))
        else:
            p.final_depth = 10.0
            p.layers.append(Layer(bottom_depth=10.0, pattern="blank"))
    return p.prepare()


def save_project(p: Project, path: str):
    p.save(path)


def write_template(path: str, with_demo: bool = True) -> str:
    """界面默认：原来的多工作表模板
    （①工程信息 ②分层数据 ③RQD明细 ④力学样 ⑤填表说明）。
    单表版另有 write_template_single()，导入两种都能识别。"""
    return write_template_multi(path, with_demo)


def load_project(path: str) -> Project:
    return Project.load(path)


# ================================================================
#  单表模板（界面默认）：工程信息 + 分层数据 + RQD + 力学样 全在一张表
# ================================================================
S_DATA = "柱状图数据"
DATA_COLW = [12, 10, 15, 15, 10, 12, 18, 40, 12, 20, 16]   # A..K 列宽
_NCOL = len(DATA_COLW)

SEG_FILL = PatternFill("solid", fgColor="FF1F4E79")
LBL_FILL = PatternFill("solid", fgColor="FFEAF1FA")
VAL_FILL = PatternFill("solid", fgColor="FFFFFDF3")


def _box(ws, r1, c1, r2, c2):
    """合并区域也要每个单元格加边框，Excel 里才显示成整块"""
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            ws.cell(row=r, column=c).border = BORDER


def _band(ws, r, text, tip):
    """分段标题条 + 浅灰提示行，返回下一可用行"""
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=_NCOL)
    c = ws.cell(row=r, column=1, value=text)
    c.fill = SEG_FILL
    c.font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFFFF")
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[r].height = 24
    ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=_NCOL)
    t = ws.cell(row=r + 1, column=1, value=tip)
    t.font = HINT_FONT
    t.alignment = Alignment(horizontal="left", vertical="center",
                            indent=1, wrap_text=True)
    ws.row_dimensions[r + 1].height = 20
    return r + 2


def _head(ws, r, titles):
    for j, title in enumerate(titles, start=1):
        c = ws.cell(row=r, column=j, value=title)
        c.fill, c.font, c.border = HEAD_FILL, HEAD_FONT, BORDER
        c.alignment = Alignment(horizontal="center", vertical="center",
                                wrap_text=True)
    ws.row_dimensions[r].height = 34
    return r + 1


def _kv(ws, r, label, value):
    """工程信息一行：标签 A:D、值 E:J"""
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    a = ws.cell(row=r, column=1, value=label)
    a.font = BODY_FONT
    a.alignment = Alignment(horizontal="left", vertical="center",
                            wrap_text=True, indent=1)
    ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=_NCOL)
    b = ws.cell(row=r, column=5, value=value)
    b.font = BODY_FONT
    b.alignment = Alignment(horizontal="left", vertical="center",
                            wrap_text=True, indent=1)
    _box(ws, r, 1, r, 4)
    _box(ws, r, 5, r, _NCOL)
    for c in range(1, 5):
        ws.cell(row=r, column=c).fill = LBL_FILL
    for c in range(5, _NCOL + 1):
        ws.cell(row=r, column=c).fill = VAL_FILL
    ws.row_dimensions[r].height = 20


# 2026-11-20 用户：单表模板里「基本信息」和「图签」不能混在一起，要分组、标注清楚。
_SUB_FILL = PatternFill("solid", fgColor="FF2E75B6")   # 中蓝小节条（区别于大分段深蓝）
_SUB_FONT = Font(name="微软雅黑", size=10, bold=True, color="FFFFFFFF")


def _subband(ws, r, text):
    """单表模板「工程信息」内的小节标题条（基本信息 / 出图参数 / 图签）。
    整行合并、只有首格有值；导入端 _info_row 对单格标题不取值，不会串数据。"""
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=_NCOL)
    c = ws.cell(row=r, column=1, value=text)
    c.fill, c.font = _SUB_FILL, _SUB_FONT
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[r].height = 22
    return r + 1


def _data(ws, r, vals, centers=()):
    for j, v in enumerate(vals, start=1):
        c = ws.cell(row=r, column=j, value=v)
        c.font, c.border = BODY_FONT, BORDER
        c.fill = VAL_FILL          # 浅黄底 = 可填写
        c.alignment = Alignment(vertical="center", wrap_text=True,
                                horizontal="center" if j in centers else "left")


def write_template_single(path: str, with_demo: bool = True) -> str:
    """单表版模板（备用）：一张「柱状图数据」表 + 一张「填表说明」"""
    wb = Workbook()
    p = demo_project() if with_demo else Project()

    ws = wb.active
    ws.title = S_DATA
    ws.sheet_view.showGridLines = False
    for j, w in enumerate(DATA_COLW, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=_NCOL)
    c = ws.cell(row=1, column=1,
                value=TEMPLATE_TITLE + " · 数据表"
                      "（只改浅黄底单元格；蓝色分段标题行不要删）")
    c.font = Font(name="微软雅黑", size=14, bold=True, color="FF1F4E79")
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 32

    # ---------------------------------------------------------- ① 工程信息
    r = _band(ws, 3, "一、工程信息",
              "只填右侧值列。比例尺填分母（1:200 填 200）；终孔深度 ≥ 最后一个层底深度；"
              "所有尺寸单位 mm、深度单位 m。")
    info_val = {
        "company": p.company, "title": p.title, "hole_id": p.hole_id,
        "scale": p.scale, "x": p.x, "y": p.y, "h": p.h,
        "start_date": p.start_date, "end_date": p.end_date,
        "final_depth": p.final_depth, "dia_open": p.dia_open, "dip": p.dip,
        "azimuth": p.azimuth, "drawing_no": p.drawing_no,
        "serial_no": p.serial_no, "author": p.author, "reviewer": p.reviewer,
        "drafter": p.drafter, "chief": p.chief, "legal": p.legal,
        "tb_date": p.tb_date, "source": p.source, "paper_width": p.paper_width,
        "rqd_group": p.rqd_group, "rqd_axis_max": 0, "extra_note": "",
    }
    # 2026-11-20 用户：基本信息与图签要在模板里分开、标注清楚。
    # 按 INFO_GROUPS 分小节绘制，每节前面加一条醒目的中蓝小节标题。
    row_of_key = {k: (label, demo) for label, k, demo in INFO_ROWS}
    for gname, keys in INFO_GROUPS:
        r = _subband(ws, r, gname)
        for key in keys:
            if key not in row_of_key:
                continue
            label, _demo = row_of_key[key]
            _kv(ws, r, label, info_val.get(key, ""))
            r += 1

    # ---------------------------------------------------------- ② 分层数据
    r += 1
    r = _band(ws, r, "二、分层数据",
              "每层一行，层底深度自上而下递增；层厚、层底标高由软件自动算，不用填。"
              "岩性花纹可下拉选，也可直接写岩性名称自动匹配。")
    r = _head(ws, r, [t for t, _k, _w, _h in LAYER_COLS])
    lay_top = r
    n_layer = max(14, len(p.layers))
    for i in range(n_layer):
        if i < len(p.layers):
            l = p.layers[i]
            vals = [l.bottom_depth, l.code, l.lithology,
                    PATTERN_CN.get(l.pattern, l.pattern), l.bore_dia,
                    l.dia_from, l.casing, l.description, l.aquifer,
                    l.aquifer_group, None]  # 备注列模板里留空
        else:
            vals = [None] * len(LAYER_COLS)
        _data(ws, r, vals, centers=(1, 2, 3, 4, 5, 6, 9, 10))
        r += 1
    lay_bot = r - 1
    dv = DataValidation(type="list", formula1=_pattern_formula(),
                        allow_blank=True, showDropDown=False)
    ws.add_data_validation(dv)
    dv.add(f"D{lay_top}:D{lay_bot}")
    dv2 = DataValidation(type="list",
                         formula1='"含水层,弱含水层,隔水层,相对隔水层"',
                         allow_blank=True, showDropDown=False)
    ws.add_data_validation(dv2)
    dv2.add(f"I{lay_top}:I{lay_bot}")
    dv3 = DataValidation(type="list",
                         formula1='"松散岩类孔隙含水层,基岩风化裂隙含水层,基岩构造裂隙含水层,岩溶裂隙含水层,相对隔水层"',
                         allow_blank=True, showDropDown=False)
    ws.add_data_validation(dv3)
    dv3.add(f"J{lay_top}:J{lay_bot}")

    # ---------------------------------------------------------- ③ RQD 明细
    r += 1
    r = _band(ws, r, "三、RQD 明细",
              "只填「终止深度」和「RQD值」—— 不填起始深度，起始深度自动＝上一回次的终止深度"
              "（第一条从 0 起）。RQD值填 0 或留空的回次只占深度、不上图。")
    r = _head(ws, r, [t for t, _k, _w, _h in RQD_COLS])
    n_rqd = max(66, len(p.rqd))
    for i in range(n_rqd):
        if i < len(p.rqd):
            q = p.rqd[i]
            vals = [q.seq, q.depth_to, q.value]
        else:
            vals = [None, None, None]
        _data(ws, r, vals, centers=(1, 2, 3))
        r += 1

    # ---------------------------------------------------------- ④ 力学样
    r += 1
    r = _band(ws, r, "四、力学样",
              "「编号」「采样起始深度」「采样终止深度」三项都要填、不能留空："
              "图上按起始深度在列内画通栏小格、格内居中写编号，按起始～终止深度画取样段。")
    r = _head(ws, r, [t for t, _k, _w, _h in SMP_COLS])
    n_smp = max(10, len(p.samples))
    for i in range(n_smp):
        if i < len(p.samples):
            s = p.samples[i]
            vals = [s.no, s.depth, s.depth_to if s.depth_to else round(s.depth + 2, 2), s.note]
        else:
            vals = [None, None, None, None]
        _data(ws, r, vals, centers=(1, 2, 3))
        r += 1

    ws.freeze_panes = "A3"

    # ---------------------------------------------------------- ⑤ 填表说明
    wh = wb.create_sheet("填表说明")
    wh.column_dimensions["A"].width = 4
    wh.column_dimensions["B"].width = 118
    wh["B1"] = "填表说明（先读一遍，能省很多来回）"
    wh["B1"].font = TITLE_FONT
    wh.row_dimensions[1].height = 28
    lines = [
        ("h", "一、总的结构"),
        ("t", "整本只有两张表：「柱状图数据」用来填数（四段：工程信息 / 分层数据 / RQD 明细 / 力学样），"
              "「填表说明」就是本页。"),
        ("t", "「柱状图数据」里四段是纵向排的，段与段之间靠蓝色标题行分隔；"
              "软件按蓝色标题行分段识别，这些标题行不要删、不要改字。"),
        ("t", "只改浅黄底（白底）单元格，灰色／蓝色格子是表头，不要动。行不够用时在段内插入整行即可。"),
        ("h", "二、工程信息"),
        ("t", "1. 比例尺填分母：1:200 就填 200。柱状图纵向长度 = 终孔深度 ÷ 比例尺×1000（1:200 时每米 5mm）。"),
        ("t", "2. 终孔深度须 ≥ 最后一个层底深度，图幅总长以此为准。"),
        ("t", "3. 图幅宽度默认 280mm，只影响右边留白；表格列宽固定不变。"),
        ("t", "4. RQD分组条数默认 10，即每 10 条 RQD 算一个平均值；RQD横轴上限填 0 表示按实测最大值自动取整。"),
        ("h", "三、分层数据"),
        ("t", "1. 层底深度必须从小到大排列，单位米，可保留两位小数；层厚、层底标高软件自动算。"),
        ("t", "2. 地层代号上下标用 _ 和 ^ 写：Q_4^{es} 显示为 Q 下标4 上标es；γ_5^3 显示为 γ 下标5 上标3。"),
        ("t", "3. 岩性花纹可下拉选，也可以直接写岩性名称（如「全风化花岗岩」）自动匹配。"),
        ("t", "4. 「套管/固井」列怎么写就怎么画：「水泥」画水泥段、「泥球封孔」画泥球段、"
              "「φ110护壁套管」画套管；留空只有孔壁。一般第 1 层写水泥、其下写泥球封孔。"),
        ("h", "四、RQD 明细"),
        ("t", "1. 每行一个回次，只填「终止深度」和「RQD值」；起始深度不填，"
              "软件自动取上一回次的终止深度（第一条从 0 起）。"),
        ("t", "2. RQD 值 0~100；填 0 或留空的回次只占深度、不上图。"),
        ("t", "3. 每 N 条算一个算术平均，写在该组最后一条深度处的「RQD平均值」列内。"),
        ("h", "五、力学样"),
        ("t", "1. 编号建议写成「XY1-1」这种「孔号-样号」；采样起始深度、采样终止深度两项都必须填，"
              "不能留空。图上按起始深度画小格、格内写编号，按起始～终止深度画取样段。"),
        ("t", "2. 样品过密时小格会自动收窄，不会互相压字。"),
        ("h", "六、出图"),
        ("t", "软件里点「导出 DXF」得到 CAD 文件：模型空间 1 单位 = 1mm，1:1 打印即为该比例尺图纸；"
              "所有线条、文字、花纹都是可编辑的 CAD 图元（不是图片）。"),
    ]
    rr = 2
    for kind, text in lines:
        cell = wh.cell(row=rr, column=2, value=text)
        if kind == "h":
            cell.font = Font(name="微软雅黑", size=11, bold=True, color="FF1F4E79")
        else:
            cell.font = Font(name="微软雅黑", size=10)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        wh.row_dimensions[rr].height = 22 if kind == "h" else 30
        rr += 1
    wh.sheet_view.showGridLines = False

    # A4 横向、按 1 页宽缩放，打印出来是一张完整表单
    ws.print_area = f"A1:J{r - 1}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)

    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    wb.save(path)
    return path


# ---------------------------------------------------------------- 解析（单表/多表通吃）
_SEG_WORDS = (
    (("工程信息", "基本信息", "图纸信息", "工程概况"), "info"),
    (("分层数据", "地层数据", "分层"), "layer"),
    (("rqd", "质量指标"), "rqd"),
    (("力学样", "样品", "取样"), "smp"),
    (("填表说明", "使用说明", "说明"), "help"),
)


def _seg_kind(text) -> Optional[str]:
    s = str(text or "").strip().lower()
    if not s or len(s) > 30 or "\n" in s:
        return None
    for words, kind in _SEG_WORDS:
        for w in words:
            if w in s:
                return kind
    return None


def _info_key(label) -> Optional[str]:
    s = str(label or "").strip()
    if not s or len(s) > 40:
        return None
    n = _norm(s)
    # 单独一个「孔口坐标」是表头式的引导词（后面才跟 X / Y / H 三格），
    # 不能再模糊匹配成 x，否则会把紧邻的「X」当成数值写进坐标。
    if n in ("孔口坐标", "坐标", "坐标值"):
        return None
    # 「孔口坐标X（米）」「X(m)」「H 米」这类带单位的写法，去掉尾部单位再匹配，
    # 否则单字母别名（x / y）匹配不上，坐标就整段丢了。
    m = re.sub(r"(米|毫米|mm|m|\(m\)|\(mm\))$", "", n)
    for cand in (n, m):
        if not cand:
            continue
        for key, aliases in INFO_ALIASES.items():
            for a in aliases:
                if _norm(a) == cand:
                    return key
        for key, aliases in INFO_ALIASES.items():
            for a in aliases:
                na = _norm(a)
                if len(na) >= 2 and (na in cand or cand in na):
                    return key
    return None


# ---- 单元格值 -> 文本（这里是「识别出错」的老病根）-----------------
# Excel 里坐标若真按数字录入，openpyxl 读回来是 float，旧代码用 f"{v:g}"
# 输出成 2.42283e+06；日期格读回来是 datetime，旧代码 str() 成
# "2026-04-17 00:00:00"。两者都会直接印到图上，看着就是「信息识别错了」。
_COORD_KEYS = ("x", "y", "h")
_DATE_KEYS = ("start_date", "end_date")
_UNIT_RE = re.compile(r"[\s]*(米|毫米|mm|m)$", re.I)


def _plain_num(v, nd: Optional[int] = 2) -> str:
    """数字转文本：绝不用科学计数法。nd=None 表示按实际精度、去尾零。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v).strip()
    if f != f or f in (float("inf"), float("-inf")):
        return ""
    if nd is None:
        s = f"{f:.10f}".rstrip("0").rstrip(".")
        return s or "0"
    return f"{f:.{nd}f}"


def _to_date(v):
    """把 datetime / date / Excel 序列号 统一成 date，认不出就返回 None。"""
    import datetime as _dt
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    if isinstance(v, (int, float)) and 20000 <= float(v) <= 80000:
        return _dt.date(1899, 12, 30) + _dt.timedelta(days=int(v))
    return None


def _date_text(v, key: str) -> str:
    d = _to_date(v)
    if d is not None:
        if key == "tb_date":                      # 图签「日期」照图写年月
            return f"{d.year}.{d.month}"
        return f"{d.year}年{d.month}月{d.day}日"
    return str(v).strip()


def _coord_text(v) -> str:
    """坐标 / 标高：数字统一两位小数（如 1234567.89），文本去掉「米/m」后缀
    与千分位逗号，原样保留用户已经写好的小数位。"""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return _plain_num(v, 2)
    s = str(v).strip().replace(",", "").replace("，", "")
    s = _UNIT_RE.sub("", s).strip()
    # 文本但确实是纯数字：补齐两位小数，避免图上 1234567.8 / 456.9 长短不齐
    if re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
        return _plain_num(s, 2)
    return s


def _apply_info(p: Project, key: str, val):
    if val is None or (isinstance(val, str) and not val.strip()):
        return
    if key == "scale":
        p.scale = _parse_scale(val)
    elif key == "paper_width":
        p.paper_width = _f(val, 280.0) or 280.0
    elif key == "rqd_group":
        p.rqd_group = max(1, int(_f(val, 10) or 10))
    elif key == "rqd_axis_max":
        p.rqd_axis_max = _f(val, 0.0)
    elif key == "final_depth":
        p.final_depth = _f(val, 0.0)
    elif key in _COORD_KEYS:
        s = _coord_text(val)
        if s:
            setattr(p, key, s)
    elif key in _DATE_KEYS or key == "tb_date":
        s = _date_text(val, key)
        if s:
            setattr(p, key, s)
    elif isinstance(val, bool):
        return
    elif isinstance(val, float):
        setattr(p, key, _plain_num(val, None))
    elif isinstance(val, int):
        setattr(p, key, str(val))
    else:
        setattr(p, key, str(val).strip())


def _info_row(ne, p: Project):
    """一行里的 (标签, 值) 对，支持左右两栏排布"""
    i = 0
    while i < len(ne):
        ci, txt = ne[i]
        key = _info_key(txt)
        if key is not None and i + 1 < len(ne):
            vj, val = ne[i + 1]
            if vj > ci and _info_key(val) is None:
                _apply_info(p, key, val)
                i += 2
                continue
        i += 1


_HDR_SPECS = (
    ("layer", LAYER_ALIASES, ["bottom_depth"], 4),
    ("rqd", RQD_ALIASES, ["value"], 2),
    ("smp", SMP_ALIASES, ["depth_from"], 2),
)


def _cell(vals, idx):
    if idx is None or idx >= len(vals):
        return None
    return vals[idx]


def _data_row(kind: str, vals, spec, p: Project):
    if kind == "layer":
        bd = _f(_cell(vals, spec.get("bottom_depth")))
        if bd <= 0:
            return
        l = Layer(bottom_depth=bd)
        for key, idx in spec.items():
            if key == "bottom_depth":
                continue
            v = _cell(vals, idx)
            setattr(l, _KEYMAP.get(key, key), "" if v is None else str(v).strip())
        p.layers.append(l)

    elif kind == "rqd":
        dt = _f(_cell(vals, spec.get("depth_to")))
        if dt <= 0:
            return
        df = _f(_cell(vals, spec.get("depth_from")), 0.0)
        if df <= 0 or df >= dt:
            df = p.rqd[-1].depth_to if p.rqd else 0.0
        p.rqd.append(RQDItem(depth_from=round(df, 2), depth_to=round(dt, 2),
                             value=_f(_cell(vals, spec.get("value")))))

    elif kind == "smp":
        df = _f(_cell(vals, spec.get("depth_from")))
        if df <= 0:
            return
        s = Sample(depth=df)
        v = _cell(vals, spec.get("no"))
        if v is not None:
            s.no = str(v).strip()
        dt = _f(_cell(vals, spec.get("depth_to")))
        s.depth_to = dt if dt > 0 else None
        v = _cell(vals, spec.get("note"))
        if v is not None:
            s.note = str(v).strip()
        p.samples.append(s)


def _parse_sheet(ws, p: Project):
    kind = _seg_kind(ws.title)
    if kind == "help":
        return
    spec = None
    for r in range(1, ws.max_row + 1):
        vals = [c.value for c in ws[r]]
        ne = [(i, v) for i, v in enumerate(vals) if v not in (None, "")]
        if not ne:
            continue
        # 分段标题行（合并单元格，只有首格有值）
        if len(ne) == 1:
            k = _seg_kind(ne[0][1])
            if k:
                kind, spec = k, None
                continue
        # 表头行
        headers = ["" if v is None else str(v) for v in vals]
        hit = None
        for k, aliases, req, minc in _HDR_SPECS:
            sp = _find_cols(headers, aliases)
            if _spec_ok(sp, req, minc):
                hit = (k, sp)
                break
        if hit:
            kind, spec = hit
            continue
        # 数据行
        if kind == "info":
            _info_row(ne, p)
        elif spec is not None and kind in ("layer", "rqd", "smp"):
            _data_row(kind, vals, spec, p)


def load(path: str, progress=None) -> Project:
    """读取填写好的 Excel（新单表模板 / 旧多表模板都能识别）。

    progress(frac, text) 可选：0~1 进度 + 提示文字（界面进度条用）。
    """
    def _p(frac, text=None):
        if progress:
            try:
                progress(frac, text)
            except Exception:
                pass

    _p(0.05, "打开工作簿…")
    wb = load_workbook(path, data_only=True)
    p = Project()
    n = max(1, len(wb.worksheets))
    for i, ws in enumerate(wb.worksheets):
        _p(0.10 + 0.80 * i / n, f"读取「{ws.title}」…")
        _parse_sheet(ws, p)
    _p(0.92, "整理分层与 RQD…")

    # 分层没填孔径时用开孔直径兜底
    for l in p.layers:
        if not str(l.bore_dia).strip():
            l.bore_dia = p.dia_open or ""

    # 兜底：没有分层数据时给一层，避免出图失败
    if not p.layers:
        if p.final_depth > 0:
            p.layers.append(Layer(bottom_depth=p.final_depth, pattern="blank"))
        else:
            p.final_depth = 10.0
            p.layers.append(Layer(bottom_depth=10.0, pattern="blank"))
    p.h = str(p.h or "")
    out = p.prepare()
    _p(1.0, "读取完成")
    return out
