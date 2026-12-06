# -*- coding: utf-8 -*-
"""生成《水文绘 使用说明书》PDF（图文并茂）

内容来源：hydrocol/helpdoc.py（内置帮助）、README.md、授权后台说明。
配图来源：output/ 与 output/shots/ 下的真实运行截图。
仅在开发机运行，不参与打包。

用法：
    python tools/make_manual_pdf.py
输出：
    output/水文绘_使用说明书.pdf
"""
from __future__ import annotations

import os
import math
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Image, Table,
    TableStyle, PageBreak, NextPageTemplate, KeepTogether, HRFlowable,
    ListFlowable, ListItem, CondPageBreak,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "output")
PDF_PATH = os.path.join(OUT, "水文绘_使用说明书.pdf")

# ---------------------------------------------------------------- 字体
pdfmetrics.registerFont(TTFont("YaHei", r"C:\Windows\Fonts\msyh.ttc", subfontIndex=0))
pdfmetrics.registerFont(TTFont("YaHeiB", r"C:\Windows\Fonts\msyhbd.ttc", subfontIndex=0))
pdfmetrics.registerFont(TTFont("SimHei", r"C:\Windows\Fonts\simhei.ttf"))
pdfmetrics.registerFont(TTFont("Kai", r"C:\Windows\Fonts\simkai.ttf"))
pdfmetrics.registerFontFamily("YaHei", normal="YaHei", bold="YaHeiB",
                              italic="Kai", boldItalic="YaHeiB")

# ---------------------------------------------------------------- 配色
INK = colors.HexColor("#1B2A3A")       # 正文深墨
BRAND = colors.HexColor("#123A5A")     # 主品牌深蓝
ACCENT = colors.HexColor("#2B6CA3")    # 强调蓝
ACCENT2 = colors.HexColor("#1F8A70")   # 辅助青绿
MUTE = colors.HexColor("#5E7082")      # 次要灰
LINE = colors.HexColor("#CBD6E0")      # 分隔线
PANEL = colors.HexColor("#F2F6FA")     # 浅底
PANEL2 = colors.HexColor("#E8F0F7")    # 浅蓝底
WARNBG = colors.HexColor("#FCF3E6")
WARNBD = colors.HexColor("#C8892F")
NOTEBG = colors.HexColor("#EDF5FC")
NOTEBD = colors.HexColor("#2B6CA3")
WHITE = colors.white

PW, PH = A4                            # 210 x 297 mm
LM = RM = 18 * mm
TM = 20 * mm
BM = 18 * mm
CW = PW - LM - RM                      # 正文宽 ≈ 174mm

# ---------------------------------------------------------------- 样式
ss = getSampleStyleSheet()


def S(name, **kw):
    # wordWrap="CJK"：中文按字断行。两端对齐时多余宽度分摊到汉字之间，
    # 不会出现「一行里夹着英文空格就把行撑出大空隙」的情况。
    base = dict(fontName="YaHei", fontSize=9.6, leading=15.6, textColor=INK,
                alignment=TA_JUSTIFY, spaceAfter=5, wordWrap="CJK")
    base.update(kw)
    return ParagraphStyle(name, **base)


ST = {
    "title": S("t", fontName="YaHeiB", fontSize=30, leading=40, textColor=WHITE,
               alignment=TA_CENTER),
    "subtitle": S("st", fontName="YaHei", fontSize=13.5, leading=22,
                  textColor=colors.HexColor("#BFD4E6"), alignment=TA_CENTER),
    "cover_meta": S("cm", fontName="YaHei", fontSize=11, leading=24,
                    textColor=colors.HexColor("#D8E6F2"), alignment=TA_CENTER),
    "h1": S("h1", fontName="YaHeiB", fontSize=17, leading=24, textColor=WHITE,
            alignment=TA_LEFT, spaceBefore=0, spaceAfter=0),
    "h2": S("h2", fontName="YaHeiB", fontSize=13, leading=20, textColor=BRAND,
            spaceBefore=11, spaceAfter=5, alignment=TA_LEFT),
    "h3": S("h3", fontName="YaHeiB", fontSize=10.8, leading=17, textColor=ACCENT,
            spaceBefore=8, spaceAfter=3, alignment=TA_LEFT),
    "body": S("body"),
    "li": S("li", leading=15),
    "small": S("small", fontSize=8.6, leading=13.4, textColor=MUTE),
    "cap": S("cap", fontSize=8.4, leading=12.6, textColor=MUTE,
             alignment=TA_CENTER, spaceBefore=3, spaceAfter=8),
    "toc1": S("toc1", fontName="YaHeiB", fontSize=11, leading=22, textColor=BRAND),
    "toc2": S("toc2", fontSize=9.6, leading=18, textColor=INK, leftIndent=14),
    "note": S("note", fontSize=9.2, leading=14.6, textColor=colors.HexColor("#22455F")),
    "warn": S("warn", fontSize=9.2, leading=14.6, textColor=colors.HexColor("#6B4A17")),
    "tbl": S("tbl", fontSize=8.8, leading=13.2, alignment=TA_LEFT),
    "tblh": S("tblh", fontName="YaHeiB", fontSize=8.8, leading=13.2,
              textColor=WHITE, alignment=TA_LEFT),
    "code": S("code", fontName="SimHei", fontSize=9, leading=15,
              textColor=colors.HexColor("#20344A")),
}

# ---------------------------------------------------------------- 辅助


def P(text, style="body"):
    return Paragraph(text, ST[style])


def H1(num, text):
    """章标题：整条深蓝色带 + 白字 + 编号圆角块"""
    t = Table([[Paragraph(f'<font color="#7FB2DA">{num}</font>　{text}', ST["h1"])]],
              colWidths=[CW])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BRAND),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return [t, Spacer(1, 8)]


def H2(text):
    t = Table([[Paragraph(text, ST["h2"])]], colWidths=[CW])
    t.setStyle(TableStyle([
        ("LINEBEFORE", (0, 0), (0, 0), 3.2, ACCENT),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


def bullets(items, numbered=False):
    flow = []
    for it in items:
        bullet = "•" if not numbered else None
        if numbered:
            continue
        flow.append(ListItem(Paragraph(it, ST["li"]), value=None, leftIndent=12))
    return ListFlowable(flow, bulletType="bullet", start="•",
                        bulletColor=ACCENT, leftIndent=14, bulletFontSize=8,
                        spaceBefore=2, spaceAfter=5)


def steps(items):
    """编号步骤：蓝色圆数字"""
    flow = []
    for i, it in enumerate(items, 1):
        flow.append(ListItem(Paragraph(it, ST["li"]), value=i))
    return ListFlowable(flow, bulletType="1", leftIndent=18, bulletColor=ACCENT,
                        bulletFontName="YaHeiB", bulletFontSize=9,
                        spaceBefore=2, spaceAfter=6)


def note(text, kind="note"):
    """提示/注意 卡片"""
    is_warn = kind == "warn"
    bg, bd = (WARNBG, WARNBD) if is_warn else (NOTEBG, NOTEBD)
    label = "注意" if is_warn else "提示"
    cls = "warn" if is_warn else "note"
    inner = Paragraph(f'<b>{label}　</b>{text}', ST[cls])
    t = Table([[inner]], colWidths=[CW - 8])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("LINEBEFORE", (0, 0), (0, 0), 3, bd),
        ("BOX", (0, 0), (-1, -1), 0.6, bd),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return [t, Spacer(1, 6)]


def table(rows, widths=None, header=True, font=8.8):
    """两列或多列表格；rows[0] 为表头"""
    data = []
    for ri, row in enumerate(rows):
        style = "tblh" if (header and ri == 0) else "tbl"
        data.append([Paragraph(str(c), ST[style]) for c in row])
    ncol = len(rows[0])
    if widths is None:
        widths = [CW / ncol] * ncol
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    cmds = [
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    if header:
        cmds += [("BACKGROUND", (0, 0), (-1, 0), BRAND)]
        for r in range(2, len(rows), 2):
            cmds.append(("BACKGROUND", (0, r), (-1, r), PANEL))
    t.setStyle(TableStyle(cmds))
    return [t, Spacer(1, 7)]


# ---- 图片箭头标注：在 PDF 坐标系叠加，字号固定，缩放后依旧清晰 ----
ARR = colors.HexColor("#C0392B")       # 箭头红
ARRTXT = colors.HexColor("#8E2B20")   # 标签深红
ARRFS = 7.6                            # 标签字号（pt）


def _arrow(c, x1, y1, x2, y2, head=5.5):
    """在 PDF 画布上画一条带三角箭头的引线"""
    c.saveState()
    c.setStrokeColor(ARR)
    c.setFillColor(ARR)
    c.setLineWidth(1.1)
    a = math.atan2(y2 - y1, x2 - x1)
    c.line(x1, y1, x2 - head * 0.8 * math.cos(a), y2 - head * 0.8 * math.sin(a))
    p = c.beginPath()
    p.moveTo(x2, y2)
    p.lineTo(x2 - head * math.cos(a - 0.42), y2 - head * math.sin(a - 0.42))
    p.lineTo(x2 - head * math.cos(a + 0.42), y2 - head * math.sin(a + 0.42))
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.restoreState()


class AnnotImage(Image):
    """带箭头标注的图片。

    annots: [(目标x, 目标y, 标签文字, 标签x, 标签y), ...]
    坐标全部使用原图像素（左上为原点），绘制时按比例映射到 PDF 显示区域。
    """

    def __init__(self, filename, annots=None, **kw):
        super().__init__(filename, **kw)
        self.annots = annots or []
        from PIL import Image as PILImage
        with PILImage.open(filename) as im:
            self._px_size = im.size

    def draw(self):
        super().draw()
        if not self.annots:
            return
        c = self.canv
        w, h = self.drawWidth, self.drawHeight
        iw, ih = self._px_size
        c.saveState()
        c.setFont("YaHeiB", ARRFS)
        for tpx, tpy, label, lpx, lpy in self.annots:
            tx, ty = tpx / iw * w, (1 - tpy / ih) * h
            lx, ly = lpx / iw * w, (1 - lpy / ih) * h
            tw = pdfmetrics.stringWidth(label, "YaHeiB", ARRFS)
            bw, bh = tw + 9, 12.5
            lx = max(bw / 2 + 1, min(w - bw / 2 - 1, lx))
            ly = max(bh / 2 + 1, min(h - bh / 2 - 1, ly))
            dx, dy = tx - lx, ty - ly
            dist = math.hypot(dx, dy)
            if dist > 2:
                ux, uy = dx / dist, dy / dist
                _arrow(c, lx + ux * (bw / 2 + 1), ly + uy * (bh / 2 + 1), tx, ty)
            c.setFillColor(colors.white)
            c.setStrokeColor(ARR)
            c.setLineWidth(0.7)
            c.roundRect(lx - bw / 2, ly - bh / 2, bw, bh, 2.5, stroke=1, fill=1)
            c.setFillColor(ARRTXT)
            c.drawCentredString(lx, ly - ARRFS * 0.32, label)
        c.restoreState()


def figure(path, caption, max_w=None, max_h=None, tail=True, annots=None):
    """插入图片并居中，自动按可用宽高等比缩放；tail=False 时不加尾部留白"""
    full = os.path.join(BASE, path)
    if not os.path.exists(full):
        return [P(f"[缺失配图：{path}]", "small")]
    from PIL import Image as PILImage
    with PILImage.open(full) as im:
        iw, ih = im.size
    max_w = max_w or (CW - 6)
    max_h = max_h or 108 * mm
    scale = min(max_w / iw, max_h / ih, 1.0)
    w, h = iw * scale, ih * scale
    img = AnnotImage(full, width=w, height=h, annots=annots)
    img.hAlign = "CENTER"
    flow = [Spacer(1, 3), img]
    if caption:
        cap = Table([[Paragraph(caption, ST["cap"])]], colWidths=[CW])
        cap.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), PANEL),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        flow.append(cap)
    if tail:
        flow.append(Spacer(1, 6))
    return flow


def gap(h=6):
    return Spacer(1, h)


# ---------------------------------------------------------------- 页眉页脚
class DocTpl(BaseDocTemplate):
    def __init__(self, path, **kw):
        super().__init__(path, **kw)
        frame = Frame(LM, BM, CW, PH - TM - BM, id="main",
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        cover_frame = Frame(0, 0, PW, PH, id="cover",
                            leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates([
            PageTemplate(id="Cover", frames=[cover_frame], onPage=self._cover_bg),
            PageTemplate(id="Body", frames=[frame], onPage=self._body_deco),
        ])

    def _cover_bg(self, canv, doc):
        canv.saveState()
        canv.setFillColor(BRAND)
        canv.rect(0, 0, PW, PH, stroke=0, fill=1)
        # 顶部与底部装饰条
        canv.setFillColor(ACCENT)
        canv.rect(0, PH - 14 * mm, PW, 3 * mm, stroke=0, fill=1)
        canv.rect(0, 0, PW, 6 * mm, stroke=0, fill=1)
        canv.setFillColor(colors.HexColor("#1E537E"))
        canv.circle(PW - 32 * mm, PH - 42 * mm, 26 * mm, stroke=0, fill=1)
        canv.circle(34 * mm, 60 * mm, 18 * mm, stroke=0, fill=1)
        canv.restoreState()

    def _body_deco(self, canv, doc):
        canv.saveState()
        # 页眉
        canv.setFillColor(BRAND)
        canv.setFont("YaHei", 8)
        canv.drawString(LM, PH - 12 * mm, "水文绘 · 使用说明书")
        canv.setFillColor(MUTE)
        canv.drawRightString(PW - RM, PH - 12 * mm,
                             "水文地质工程地质柱状图  ·  DXF/MapGIS/PDF/PNG 四格式输出  ·  v1.0")
        canv.setStrokeColor(LINE)
        canv.setLineWidth(0.6)
        canv.line(LM, PH - 14 * mm, PW - RM, PH - 14 * mm)
        # 页脚
        canv.line(LM, 13 * mm, PW - RM, 13 * mm)
        canv.setFillColor(MUTE)
        canv.setFont("YaHei", 8)
        canv.drawString(LM, 9 * mm, "水文绘 · 使用说明书")
        canv.drawRightString(PW - RM, 9 * mm, "第 %d 页" % doc.page)
        canv.restoreState()

# ================================================================ 内容
story = []


def add(*flows):
    for f in flows:
        if isinstance(f, list):
            story.extend(f)
        else:
            story.append(f)


# ---------------------------------------------------------------- 封面
add(
    Spacer(1, 34 * mm),
    P("水文绘", "title"),
    Spacer(1, 4 * mm),
    P("水文地质工程地质柱状图 CAD 生成器", "subtitle"),
    Spacer(1, 3 * mm),
    P("使 用 说 明 书", "subtitle"),
    Spacer(1, 16 * mm),
)
_cover_logo = os.path.join(BASE, "assets", "app.png")
if os.path.exists(_cover_logo):
    add(figure("assets/app.png", "", max_w=32 * mm, max_h=32 * mm))
add(
    Spacer(1, 14 * mm),
    P("版本 v1.0", "cover_meta"),
    P("从 Excel 表格到可编辑 CAD 柱状图，一步到位", "cover_meta"),
    Spacer(1, 20 * mm),
    P("Windows 7 及以上　·　单文件免安装　·　DXF / MapGIS / PDF / PNG 多格式输出", "small"),
    NextPageTemplate("Body"),
    PageBreak(),
)

# ---------------------------------------------------------------- 快速入门（封面后第一页）
add(H1("00", "快速入门：3 分钟出第一张图"))
add(P("第一次打开软件是一张空工程。照下面四步走一遍，就能从 Excel 表格得到一张可编辑的柱状图。", "body"))

# 四步流程卡片
def _qcell(num, title, sub):
    return Paragraph(
        f'<font color="#FFFFFF" size="17"><b>{num}</b></font><br/>'
        f'<b>{title}</b><br/><font color="#D8E6F2" size="8">{sub}</font>',
        S("qf", fontName="YaHei", fontSize=10.4, leading=15,
          textColor=WHITE, alignment=TA_CENTER, spaceAfter=0))

_qflow = Table([[
    _qcell("1", "导出模板", "得到 Excel 模板"),
    _qcell("2", "填表导入", "Ctrl+I 出预览"),
    _qcell("3", "看图改图", "F5 刷新"),
    _qcell("4", "导出成果", "DXF/PDF/PNG"),
]], colWidths=[CW / 4] * 4)
_qflow.setStyle(TableStyle([
    ("BACKGROUND", (0, 0), (-1, -1), ACCENT),
    ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#245C8C")),
    ("BACKGROUND", (3, 0), (3, 0), colors.HexColor("#245C8C")),
    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ("TOPPADDING", (0, 0), (-1, -1), 9),
    ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ("LINEAFTER", (0, 0), (2, 0), 1, colors.HexColor("#5B8CB6")),
]))
add(_qflow, gap(9))

add(figure("output/shots/01b_界面_有数据.png",
           "图 0-1　出图后的主界面：命令条在上、数据表居中、图纸预览在下",
           max_h=88 * mm,
           annots=[(493, 32, "①命令条：模板/导入/导出", 1000, 30),
                   (495, 87, "②数据表：分层/RQD/力学样", 930, 145),
                   (183, 424, "工程信息：图名/孔号/比例尺", 183, 700),
                   (951, 599, "③图纸预览：所见即所得", 1250, 720)]))

add(note("第一次用先点「导出模板」拿到 Excel，把数据填进去再「导入」——不要在空工程里直接找图，"
         "图纸是导入数据后才生成的。详细字段说明见第三章、第四章。"))

add(H2("各步在本书的哪一章"))
add(table([
    ["这一步", "详细阅读", "能学到什么"],
    ["① 导出模板", "第三章", "五张工作表的列名、单位、必填项"],
    ["② 填表导入", "第三 / 五章", "分层深度、RQD、力学样怎么填才不出错"],
    ["③ 看图改图", "第二 / 六章", "界面分区、双击编辑、F5 刷新时机"],
    ["④ 导出成果", "第七 / 九章", "DXF、MapGIS、PDF、PNG 各自的用途与检查"],
], widths=[40 * mm, 34 * mm, CW - 74 * mm]))
add(P("只想快速上手，照本页四步即可；遇到具体字段或报错，按上表翻到对应章节查。", "small"))
add(PageBreak())

# ---------------------------------------------------------------- 目录
add(Spacer(1, 6 * mm))
_toc_title = Table([[Paragraph("目　录", S("toct", fontName="YaHeiB", fontSize=20,
                                          leading=28, textColor=BRAND, alignment=TA_CENTER))]],
                   colWidths=[CW])
_toc_title.setStyle(TableStyle([
    ("LINEBELOW", (0, 0), (-1, -1), 1.4, ACCENT),
    ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
]))
add(_toc_title, Spacer(1, 8 * mm))

TOC = [
    ("第一章", "软件简介与快速开始"),
    ("第二章", "界面全览"),
    ("第三章", "数据准备：Excel 模板"),
    ("第四章", "工程信息字段详解"),
    ("第五章", "数据录入规则"),
    ("第六章", "完整操作流程"),
    ("第七章", "图纸输出与打印"),
    ("第八章", "图面元素与版式规则"),
    ("第九章", "导出 MapGIS 文件"),
    ("第十章", "快捷键速查"),
    ("第十一章", "常见问题"),
    ("附录", "运行环境与技术规格"),
]
for num, title in TOC:
    row = Table([[Paragraph(num, ST["toc1"]), Paragraph(title, ST["toc1"])]],
                colWidths=[26 * mm, CW - 26 * mm])
    row.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    add(row)
add(PageBreak())

# ------------------------------------------------------------------ 打码说明
add(note("本手册所有软件截图里的人名（作者署名除外）、地名、单位名称均已打上马赛克，"
         "用于对外分发；软件本身与它导出的 DXF / MapGIS / PDF / PNG 不含任何打码，"
         "成果文件始终是完整可读的。"))

# ================================================================ 第一章
add(*H1("01", "软件简介与快速开始"))
add(P("「水文绘」把勘察成果表里的地层、RQD、力学样等数据排成一张"
      "<strong>水文地质工程地质柱状图</strong>，输出 DXF、MapGIS 四文件、PDF、PNG。"
      "DXF 是给 AutoCAD 继续编辑用的，PDF 与 PNG 用来打印和发甲方。", "body"))
add(P("单文件绿色版，双击即可运行，不需要装 Python，也不需要数据库。"
      "数据量大就先用 Excel 模板批量录，数据量小就在界面里直接改。", "body"))

add(H2("1.1　它能做什么"))
add(bullets([
    "<b>一张标准柱状图</b>：12 列固定版式，含深度标尺、地层代号、地层深度及标高、"
    "钻孔结构、地层柱状、水文地质及工程地质特征描述、RQD 值与平均值、"
    "含隔水层判断、含水层岩组划分、力学样位置及编号、备注。",
    "<b>按比例尺精确出图</b>：纵向长度随孔深与比例尺变化（1:200 时每米 5mm），"
    "深度、标高、RQD 条、力学样位置全部按同一比例定位。",
    "<b>可直接编辑的 CAD 图形</b>：DXF 里所有内容都是独立的 LINE / TEXT / CIRCLE 图元，"
    "没有多段线、没有块参照、没有外部参照，可在 CAD 里随意修改。",
    "<b>一条龙导出</b>：DXF（推荐）、MapGIS 四文件、PDF、PNG，以及可复用的 Excel 模板。",
]))

add(H2("1.2　两种启动方式"))
add(table([
    ["方式", "操作", "适用"],
    ["绿色版（推荐）", "双击 dist\\水文绘.exe", "无需任何环境，可放 U 盘随身携带"],
    ["源码版", "双击 启动软件.bat", "本机需装 Python 3.8+ 官方版（自带 tkinter）"],
], widths=[30 * mm, 62 * mm, CW - 92 * mm]))
add(note("软件启动后是<strong>空工程</strong>：不预置数据，预览区显示「尚未导入数据」，"
         "左侧工程信息只读。导入数据之后就能正常出图。"))

add(H2("1.3　四步出一张图"))
add(steps([
    "<b>启动软件</b>：双击 水文绘.exe，窗口自动最大化铺满屏幕。",
    "<b>导出模板</b>：点命令条「导出模板」，得到「水文地质柱状图模板.xlsx」，按表填入自己的数据。",
    "<b>导入出图</b>：点「导入 Excel」读入模板，中间立刻出现图纸预览，左侧工程信息同步变为可编辑。",
    "<b>导出成果</b>：点「导出 DXF」交给 AutoCAD 编辑；或导出 PDF / PNG 直接打印、发甲方。",
]))
add(figure("output/shots/01b_界面_有数据.png",
           "图 1-1　导入数据后的主界面：左侧工程信息、上方数据表、下方图纸预览", max_h=96 * mm,
           annots=[(493, 32, "顶部命令条：打开/导入/导出", 1000, 32), (495, 87, "数据标签：分层/RQD/力学样", 900, 140),
                   (183, 424, "工程信息栏：图名/孔号/比例尺", 183, 700), (951, 599, "图纸预览：与导出 DXF 一致", 1250, 720)]))

add(H2("1.4　一个最小可复现示例"))
add(P("用一个只有两层的假想钻孔 ZK1 走一遍最短流程：", "body"))
add(table([
    ["步骤", "操作", "预期结果"],
    ["1", "点「导出模板」，打开生成的「水文地质柱状图模板.xlsx」", "得到五张工作表"],
    ["2", "在「工程信息」表填孔号 ZK1、比例尺分母 200、终孔深度 10、孔口标高 H=100", "图名与标高计算有依据"],
    ["3", "在「分层数据」表填两行：层底 4.50 填土；层底 10.00 强风化花岗岩", "层底标高自动算出 95.50 / 90.00"],
    ["4", "删掉模板自带的示例行，保存 Excel", "避免示例数据混进正式图"],
    ["5", "回软件点「导入 Excel」，选刚保存的文件", "进度浮层走完四步，出现图纸预览"],
    ["6", "点「导出 DXF」，用 AutoCAD 打开", "得到 1:1 毫米单位、可编辑的柱状图"],
], widths=[12 * mm, 96 * mm, CW - 108 * mm]))
add(note("这是演示用的最小数据，正式出图请按勘察报告填写完整分层、RQD 与力学样。"))

add(H2("1.5　联网与卡密激活"))
add(P("本软件需联网使用，授权状态显示在<strong>窗口标题栏</strong>（如 水文绘 v1.0 …【已授权】），"
      "状态栏右下角同时显示卡密剩余时间（精确到秒）。首次打开会弹出欢迎窗口，"
      "引导前往「卡密激活」页；即使尚未激活，也能正常查看界面，"
      "但<strong>导入 Excel 与所有导出功能</strong>需要先激活卡密。", "body"))
add(P("激活步骤：在「帮助 → 卡密激活 / 授权信息」打开激活页，该页同时列出价格详情与"
      "作者联系方式。卡密咨询购买联系作者，拿到卡密后按格式 SW-XXXX-XXXX-XXXX 输入，"
      "点「激活」即可；激活成功后向导不再弹出。卡密一卡绑定一台电脑，"
      "自激活当天开始计时。", "body"))
add(H2("1.6　价格详情与联系方式"))
add(table([
    ["套餐", "有效期", "价格"],
    ["三天", "3 天", "￥9.90"],
    ["一周", "1 周", "￥19.90"],
    ["一个月", "1 个月", "￥49.00"],
    ["一年", "1 年", "￥299.00"],
    ["永久", "长期有效", "￥699.00"],
], widths=[36 * mm, 40 * mm, CW - 76 * mm]))
add(note("<b>卡密咨询购买联系作者</b>：杨了个羊　电话 / 微信 18087464520（微信同号）。"
         "付款后联系作者获取卡密，再在激活页输入。"))

# ================================================================ 第二章
add(PageBreak())
add(*H1("02", "界面全览"))
add(P("窗口打开即最大化全屏，最小尺寸 1120×700，1366×768 的笔记本也够用。"
      "整个窗口分为六个区域。", "body"))

add(H2("2.1　窗口分区"))
add(table([
    ["区域", "位置", "作用"],
    ["标题与命令条", "顶部", "左端软件名与版本（授权状态以【已授权】等标记跟在标题后）；中间分组命令（打开/保存 ｜ 导入/模板 ｜ 导出 DXF/MapGIS/PDF/PNG）；右端「使用帮助」"],
    ["菜单栏", "命令条上方", "文件 / 编辑 / 视图 / 帮助 四个菜单，F1 随时调出内置帮助"],
    ["数据录入表", "中上", "分层数据 / RQD 明细 / 力学样 三张标签表，右上角「＋增加」「－删除」"],
    ["图纸预览", "中下", "与导出的 DXF 完全一致；可刷新、缩放、适应宽度，图纸居中摆放"],
    ["工程信息栏", "左侧", "基本信息 / 版式 两组，点标题可折叠；底部「应用并刷新图纸」"],
    ["状态栏", "底部", "图幅尺寸、比例尺、每米毫米数、图元数、孔深；右侧同步显示导入导出进度"],
], widths=[26 * mm, 20 * mm, CW - 46 * mm]))
add(figure("output/shots/01_界面总览.png",
           "图 2-1　启动后的界面总览（空工程状态）", max_h=92 * mm,
           annots=[(768, 58, "命令条：打开/导入/导出", 1150, 58), (194, 470, "工程信息栏（空工程只读）", 190, 710),
                   (560, 112, "数据标签页（空表）", 950, 145), (963, 590, "「尚未导入数据」提示", 1250, 690),
                   (768, 812, "底部状态栏", 1200, 785)]))

add(H2("2.2　菜单栏一览"))
add(table([
    ["菜单", "包含命令"],
    ["文件", "打开、保存、导入 Excel、导出模板、导出 DXF / MapGIS / PDF / PNG、退出"],
    ["编辑", "增加/删除分层、增加/删除 RQD 回次、增加/删除力学样、应用并刷新"],
    ["视图", "放大、缩小、实际大小、适应宽度、刷新预览"],
    ["帮助", "使用帮助（F1）、快捷键一览、导出帮助文档、关于本软件"],
], widths=[26 * mm, CW - 26 * mm]))
add(figure("output/shots/02_文件菜单.png",
           "图 2-2　「文件」菜单：导入、各类导出命令集中于此", max_h=86 * mm,
           annots=[(17, 8, "文件菜单（下拉）", 600, 35), (164, 84, "导入 Excel（Ctrl+I）", 600, 100),
                   (164, 120, "导出 DXF（Ctrl+E）", 600, 155), (164, 137, "导出 MapGIS（Ctrl+M）", 600, 210)]))

add(H2("2.3　数据录入标签页"))
add(P("界面中上部是三张可切换的表格，对应三类源数据：", "body"))
add(table([
    ["标签页", "一行代表", "最少填写"],
    ["分层数据", "一个地层", "层底深度、岩性、花纹"],
    ["RQD 明细", "一个回次", "终止深度、RQD 值"],
    ["力学样", "一个样品", "编号、采样起始深度"],
], widths=[30 * mm, 30 * mm, CW - 60 * mm]))
add(P("每张表右上角都有「＋ 增加」和「－ 删除」，直接点击即可增删行；"
      "双击任意单元格进入编辑。改完按 F5 或点「应用并刷新图纸」，预览即时更新。", "body"))

add(P("表格还有几个常用操作，第一次用时容易忽略：", "body"))
add(bullets([
    "点右上角「＋增加」在末尾追加一行；「－删除」删掉当前选中行，删除前会再次确认。",
    "双击单元格进入编辑，输入后按回车确认；按 Esc 放弃本次修改。",
    "可以像 Excel 一样拖选整列，多行数据从 Excel 复制粘贴过来也能被正确识别。",
    "改完不会立刻重画图面——按 F5 或点「应用并刷新图纸」才会重新排布全部图元。",
]))

add(H2("2.4　图纸预览与缩放"))
add(P("中下区域是图纸预览，与最终导出的 DXF 完全一致——所见即所得。"
      "右上角提供「刷新」「－ 100% ＋」「适应宽度」三个控件：", "body"))
add(bullets([
    "<b>＋ / －</b>：以鼠标位置为中心放大/缩小；按住 Ctrl 滚动鼠标滚轮同样可缩放。",
    "<b>100%</b>：恢复实际显示比例；<b>适应宽度</b>：把整张图缩放到刚好铺满预览区。",
    "<b>滚轮</b>：在预览区上下滚动浏览；图纸始终居中摆放，不会跑偏。",
]))

add(H2("2.5　导入导出进度浮层"))
add(P("打开/保存工程、导入 Excel、导出模板/DXF/MapGIS/PDF/PNG 时，"
      "窗口正中弹出进度卡：当前步骤、百分比、「已完成 k / n 步」，"
      "下方是完整步骤清单——✓ 已完成（绿）、▶ 进行中（蓝）、○ 待办（灰）、✗ 失败（红）。"
      "任务跑在后台线程上，界面不卡；步骤真正走到了才打勾，全部完成后浮层自动收起。"
      "出错时停在失败那一步并标红，可以直接看出是哪一步的问题。", "body"))
add(figure("output/进度浮层.png",
           "图 2-3　导出进度浮层：步骤清单、百分比与状态栏同步进度", max_h=88 * mm,
           annots=[(764, 427, "居中进度浮层", 1150, 390), (579, 409, "百分比 + 当前步骤", 1150, 460),
                   (1146, 859, "状态栏同步进度", 1150, 780)]))

# ================================================================ 第三章
add(PageBreak())
add(*H1("03", "数据准备：Excel 模板"))
add(P("最快捷的录数据方式是先导出模板、在 Excel 里填好、再一次性导入。"
      "点命令条「导出模板」，会生成名为「水文地质柱状图模板.xlsx」的文件，"
      "里面含五张工作表。", "body"))

add(H2("3.1　五张工作表"))
add(table([
    ["工作表", "填什么"],
    ["① 工程信息", "只有 B 列（米白/浅黄底）要填；A 列字段名别删。鼠标停在字段名上会弹出填写提示"],
    ["② 分层数据", "每层一行：层底深度、地层代号、岩性、花纹、描述、含隔水层判断等"],
    ["③ RQD 明细", "每回次一行：终止深度 + RQD 值（起始深度不用填）"],
    ["④ 力学样", "每个样一行：编号 + 采样起始深度 + 采样终止深度，两项深度都不能留空"],
    ["⑤ 填表说明", "规则速查与花纹关键词，随便看不影响导入"],
], widths=[30 * mm, CW - 30 * mm]))

add(H2("3.2　填表通用规则"))
add(bullets([
    "<b>浅黄底＝必填</b>，<b>米白底＝可空</b>，深蓝表头不要改名或删除。",
    "行数不够就在表内插入整行，格式会自动沿用。",
    "导入时按<strong>表头文字</strong>识别列，列顺序可以调整，但列名要保留。",
    "模板自带示例数据，导入后就是示例图；正式使用时把示例行删掉再填自己的数据。",
]))
add(note("如果导入时报「没读到分层数据」，多半是表头被改过。"
         "请用「导出模板」重新生成一份，把数据复制到新模板里，"
         "不要删改深蓝色表头行。", "warn"))

add(H2("3.2.1　常见填表错误与修正"))
add(table([
    ["现象", "常见原因", "修正方法"],
    ["导入报「没读到分层数据」", "表头被改名或删除", "重新导出模板，把数据粘到新模板里"],
    ["标高列整列空白", "孔口标高 H 没填", "在「工程信息」表填 H（孔口高程）"],
    ["图上某层没画出来", "层底深度大于终孔深度", "调大终孔深度，或删掉超深的那层"],
    ["深度分数上下颠倒", "把标高填进了深度列", "深度列只填深度，标高由程序自动算"],
    ["RQD 条全都不显示", "RQD 填了 0 或留空", "填入 0~100 的数值；0 表示该回次不上图"],
], widths=[52 * mm, 52 * mm, CW - 104 * mm]))

add(H2("3.3　工程信息表（①）"))
add(P("这张表决定图名、孔号、比例尺、坐标、标高与日期。只有 B 列要填，"
      "字段名（A 列）保持原样。关键字段：", "body"))
add(table([
    ["字段", "填写说明"],
    ["图名", "图上最大的标题，如「XX 矿区 ZK1 水文地质工程地质柱状图」；过长自动缩字"],
    ["孔号", "如 ZK1、ZK102；同时作为导出文件的默认文件名"],
    ["比例尺分母", "填分母：1:200 就填 200"],
    ["终孔深度", "必须 ≥ 最后一个层底深度，否则图纸会被裁断"],
    ["孔口坐标 X / Y / H", "图上「孔口坐标」行，单位 m，可留空；H 用于自动算层底标高"],
    ["开孔/终孔日期", "画在基本信息栏，可留空"],
], widths=[40 * mm, CW - 40 * mm]))

add(H2("3.4　分层数据表（②）"))
add(bullets([
    "层底深度从浅到深填写，填完一层自动算出层厚与层底标高。",
    "层底标高 = 孔口标高 H − 层底深度，所以 H 要填对，否则标高列为空。",
    "钻孔结构填「钻孔直径(mm)」，换径深度填「换径孔深(m)」：留空随层顶，"
    "填了就从该深度换径，可落在地层中间。",
    "岩性花纹用下拉关键词（见第五章 5.4）；也可写岩性名称自动匹配相近花纹。",
    "「含水层岩组划分」建议用 Alt+Enter 换行写两行（上行含水层、下行岩组）。",
]))

add(H2("3.5　RQD 明细表（③）与力学样表（④）"))
add(bullets([
    "<b>RQD 明细</b>：只填「终止深度 + RQD 值」。起始深度自动＝上一回次终止深度，"
    "第一条从 0 起。RQD 填 0 或留空则该回次只占深度、不上图。",
    "<b>力学样</b>：最少填「编号 + 采样起始深度」，图上在该深度画通栏小格并写编号；"
    "填了采样终止深度则画成按比例尺的取样段。",
]))

# ================================================================ 第四章
add(PageBreak())
add(*H1("04", "工程信息字段详解"))
add(P("软件左侧的「工程信息」栏分三组：基本信息、版式、图签。点分组标题可折叠展开。"
      "有数据时这些字段可编辑；改完按回车或点底部「应用并刷新图纸」即可生效。", "body"))

add(H2("4.1　基本信息组"))
add(table([
    ["字段", "说明"],
    ["图名", "图上最大的标题，居中排在图框内顶部；MapGIS 里字高 12mm、字宽 11mm，过长自动缩字"],
    ["孔号", "ZK1、ZK102 之类，同时用于导出文件的默认文件名"],
    ["比例尺分母", "填分母：1:200 就填 200。纵向固定 10mm = 2m"],
    ["终孔深度", "必须 ≥ 最后一个层底深度，否则图纸会被裁断"],
    ["孔口坐标 X / Y / H", "图上「孔口坐标」行，单位 m，可留空"],
    ["开孔/终孔日期", "画在基本信息栏，可留空"],
    ["开孔直径 / 倾角 / 方位角", "孔口与钻孔结构栏的标注"],
], widths=[42 * mm, CW - 42 * mm]))

add(H2("4.2　版式组"))
add(table([
    ["字段", "说明", "默认"],
    ["图幅宽度", "纸宽下限（mm）；列宽固定，实际出图约 293mm", "280"],
    ["RQD 每组条数", "每几条回次算一个平均值", "10"],
    ["RQD 横轴上限", "0＝自动按实测最大值定比例尺；也可写死上限便于多孔对比", "0（自动）"],
], widths=[30 * mm, CW - 52 * mm, 22 * mm]))
add(note("「RQD 每组条数」和「RQD 横轴上限」在左侧工程信息的「版式」组里"
         "（点分组标题展开）。改完按回车，或点底部「应用并刷新图纸」。"))

add(H2("4.3　图签组（右下角）"))
add(P("图签画在图框外的右下角，底边与外边框的底边齐平，中间留一条细缝。"
      "尺寸按 1:100 图纸量取：外框 88×52.5mm，七行等高；下面五行是签署栏，"
      "左到右四列 20 / 24 / 20 / 24mm。图签整体随图幅比例尺等比缩放："
      "1:100 用原尺寸，1:200 缩一半（44×26.25mm），字号、字距、线宽同步缩放。"
      "各字段填进对应格子，留空的格子画出来是空的：", "body"))
add(table([
    ["字段", "填在图签哪一格"],
    ["单位名称", "顶部第一行，整行居中"],
    ["图名", "顶部第二行，用基本信息里的「图名」，这里不用另填"],
    ["图号 / 顺序号 / 比例尺 / 日期 / 资料来源", "右侧两列：项目名 + 对应数值"],
    ["拟编 / 审核 / 制图 / 总工程师 / 法人代表", "左侧两列：标签 + 姓名"],
], widths=[70 * mm, CW - 70 * mm]))
add(note("图签也已在 Excel 模板「①工程信息」表的「三、图签（右下角）」组里，"
         "可以直接在表格里填好再导入。图名字号、字体、行距已按参考图签调好，不用手动调。"
         "本手册的图签示例与配图里的人名、地名、单位名称均已打码，"
         "仅展示字段位置与版式；真实项目信息请填在自己的 Excel 模板里。"))

add(H2("4.4　字段与图面元素的联动关系"))
add(P("左侧工程信息栏和 Excel「工程信息」表是同一份数据的两个入口，改动后按 F5 即可同步到图面。主要联动如下：", "body"))
add(table([
    ["字段", "影响图面哪里", "不填的后果"],
    ["图名", "图框内顶部大标题（水平居中）", "标题位置留空"],
    ["孔号", "导出文件的默认文件名", "导出时需另起文件名"],
    ["比例尺分母", "纵向每米毫米数、图幅高度", "无法正确换算深度"],
    ["终孔深度", "图纸裁切位置", "超出该深度的层不画"],
    ["孔口坐标 X / Y / H", "孔口坐标行、层底标高", "标高列空白"],
    ["开孔 / 终孔日期", "基本信息栏日期行", "日期行留空"],
], widths=[42 * mm, 74 * mm, CW - 116 * mm]))

# ================================================================ 第五章
add(PageBreak())
add(*H1("05", "数据录入规则"))
add(P("三类数据的录入规则，以及软件替你自动做了哪些事。", "body"))

add(H2("5.1　分层数据"))
add(bullets([
    "层底深度从浅到深填写，填完一层自动算出层厚与层底标高。",
    "层底标高 = 孔口标高 H − 层底深度，所以 H 要填对。",
    "<b>钻孔直径 / 换径孔深</b>：钻孔结构列按「换径孔深」分段——本层孔径从该深度开始生效，"
    "留空则等于从层顶生效。例如 14.00~26.50 的层填孔径 91、换径孔深 18.50，"
    "则该列 14.00~18.50 仍画上一段孔径，台阶画在 18.50m。",
    "段宽与该段孔径成正比（最大孔径占满半宽，最小不小于 0.34 倍），每段一个台阶，"
    "同时各登记成一个「区（面）」。",
    "段内「套管 / 护壁」格写「水泥」「泥球封孔」等会填对应花纹，花纹自动给文字让位，不会把字划穿。",
]))

add(P("换径示例（三段孔径 110 → 91 → 75 mm）：", "body"))
add(table([
    ["层段 (m)", "钻孔直径", "换径孔深", "图上表现"],
    ["0.00 ~ 14.00", "110", "留空", "从层顶起画 110 孔径宽度的段"],
    ["14.00 ~ 26.50", "91", "18.50", "14.00~18.50 仍画 110，18.50 处出现台阶换画 91"],
    ["26.50 ~ 40.00", "75", "留空", "从层顶 26.50 起画 75 孔径宽度的段"],
], widths=[34 * mm, 22 * mm, 24 * mm, CW - 80 * mm]))

add(H2("5.2　描述列自动排版"))
add(P("「水文地质及工程地质特征」是描述列，软件按黑体真实字宽精心排版：", "body"))
add(bullets([
    "整段描述当一个整体在格内<strong>居中排</strong>，一行放不下就折成两排（极长才三排），"
    "折行只发生在字与字之间，数字/单位/英文（如 φ110、RQD）不会被劈开。",
    "描述整段<strong>不截断、不丢字</strong>：层段矮时先收行距、再缩字（可读到 2.0mm 以下），"
    "宁可字小也不加省略号；极薄层连一行都放不下才不画，绝不压到相邻层。",
    "φ / ℃ / … / ± / × / ① 等符号按真实字宽度量，文字不会顶出描述列，"
    "也不会上下压到相邻层的层界线。",
    "在 CAD / 手机看图软件里换字体后也不越界：每行只用列宽的 80%，右端留白充足。",
]))
add(figure("output/描述列_写不下自动多排.png",
           "图 5-1　描述列自动排版：整段居中、写不下自动折成多排，不截断不越界", max_h=82 * mm,
           annots=[(925, 490, "整段居中，写不下自动折多排", 950, 130),
                   (1894, 530, "文字不越出列界", 1500, 850)]))

add(H2("5.3　RQD 明细与力学样"))
add(table([
    ["项目", "规则"],
    ["起始深度", "不用填，自动＝上一回次终止深度；第一条从 0 起"],
    ["比例尺", "自动跟随数值：整孔最大 96 → 0~100；最大 30 → 0~30；最大 3 → 0~3，最大那条始终铺满列宽"],
    ["RQD = 0 / 空", "该回次只占深度、不上图"],
    ["平均值", "每 N 条（默认 10）算一个算术平均，标在该组最后一条旁边，并用虚线框标出组范围"],
    ["力学样", "编号 + 采样起始深度 + 采样终止深度都必须填，两项深度画成按比例尺的取样段；过密时小格自动收窄"],
], widths=[30 * mm, CW - 30 * mm]))
add(figure("output/RQD_一条连续线一个整区.png",
           "图 5-2　RQD 列：剖面是一条连续阶梯形闭合轮廓（MapGIS 里线是一条、区是一个）", max_h=78 * mm,
           annots=[(1060, 875, "连续闭合轮廓", 1400, 1150),
                   (1510, 553, "组平均值", 1400, 300)]))

add(H2("5.4　岩性花纹关键词"))
add(P("岩性花纹必须用下拉里的关键词，或直接写岩性名称让软件自动匹配相近花纹；留空则按名称猜。", "body"))
add(table([
    ["类别", "关键词"],
    ["第四系松散层", "素填土 / 粘土 / 粉质粘土 / 砂 / 砾石"],
    ["残坡积", "残坡积"],
    ["风化分带", "全风化岩 / 强风化岩 / 中风化岩 / 微风化岩"],
    ["基岩岩性", "花岗岩 / 灰岩 / 砂岩 / 泥岩 / 片岩"],
    ["特殊需要", "矿体 / 45°斜线 / 交叉网格 / 空白"],
], widths=[30 * mm, CW - 30 * mm]))
add(note("深度必须单调递增。若某层填得比上一层还浅，软件会按填写顺序重排，"
         "图上会出现交错——请回头检查数据。", "warn"))

# ================================================================ 第六章
add(PageBreak())
add(*H1("06", "完整操作流程"))
add(P("从空白到出图，按顺序走一遍。", "body"))

add(H2("6.1　打开 / 保存工程"))
add(P("工程只通过导入 Excel 建立，软件里没有「新建空白工程」。"
      "先导出模板填好，再导入；导入之后工程信息与全部数据都能在软件里改（见 6.3）。", "body"))
add(table([
    ["操作", "命令 / 快捷键", "说明"],
    ["打开", "文件→打开 / Ctrl+O", "打开之前保存的 .json 工程文件"],
    ["保存", "文件→保存 / Ctrl+S", "把当前数据存成 .json 工程，下次可继续编辑"],
], widths=[20 * mm, 46 * mm, CW - 66 * mm]))

add(H2("6.2　导入 Excel"))
add(steps([
    "点「导入 Excel」（Ctrl+I），选择填好的模板文件。",
    "读取五张工作表，自动合并为一个完整工程；窗口中央显示进度浮层。",
    "导入完成后，中间出现图纸预览，左侧工程信息变为可编辑。",
    "在预览区核对图面，确认无误后再导出。",
]))
add(note("「导入 Excel」四步：打开工作簿 → 读取工作表 → 整理分层与 RQD → 校验载入。"
         "每一步在进度浮层里都有对应提示。"))
add(P("导入失败按这个顺序查：", "body"))
add(steps([
    "确认选中的是软件导出的「水文地质柱状图模板.xlsx」，不是另存为其他格式的副本。",
    "打开文件看第一张表是不是「工程信息」、第二张是不是「分层数据」；表名被改过就重新导出模板。",
    "检查「分层数据」表至少有一行，层底深度必须是数字，不能写成「4.50m」这类带单位的文本。",
    "深度必须由浅到深递增；若某行比上一行还浅，先按深度排序再导入。",
    "仍失败时把 Excel 另存为 .xlsx 格式（本软件不支持老式 .xls）后重试。",
]))

add(H2("6.3　直接录入与编辑"))
add(P("数据量少时，可以不用 Excel，直接在软件界面里录入：", "body"))
add(bullets([
    "在「分层数据 / RQD 明细 / 力学样」标签页里点「＋ 增加」增删行。",
    "双击任意单元格编辑内容，按回车确认。",
    "左侧工程信息栏填写图名、孔号、比例尺等参数。",
    "改完按 F5 或点「应用并刷新图纸」，预览立即更新。",
]))
add(P("改完按 <b>F5</b> 或点「应用并刷新图纸」，软件会重新排布全部图元——"
      "任何修改都需要让图纸重算一次，预览与最终导出的 DXF 始终保持完全一致。", "body"))
add(figure("output/shots/04_编辑单元格_数据表.png",
           "图 6-1　数据表局部：双击单元格即可编辑，右上角可增删行", max_h=66 * mm, tail=False,
           annots=[(75, 65, "双击单元格编辑", 330, 130), (142, 11, "分层/RQD/力学样 三表", 430, 30),
                   (1147, 10, "右上角：增加/删除行", 980, 95)]))

# ================================================================ 第七章
add(PageBreak())
add(*H1("07", "图纸输出与打印"))
add(P("四种输出：DXF（推荐，可编辑）、MapGIS 四文件、PDF、PNG。下面是出图规则与各格式的用法。", "body"))

add(H2("7.1　出图规则"))
add(table([
    ["规则", "实现"],
    ["柱状图宽度固定", "12 列宽度写死为常量，合计 280.0mm，任何数据都不会改变列宽"],
    ["长度 = 孔深 × 比例尺", "纵向长度 = 终孔深度 ÷ 比例尺 × 1000；1:200 时 10mm 正好代表 2m"],
    ["所有数据按比例尺", "深度标尺、层界线、层底深度/标高、RQD 条、力学样全部按同一比例定位"],
    ["RQD 比例尺自动", "按实测最大值 + 列宽定比例尺，最大值至少占满列宽 65%；刻度自动收放"],
    ["每 10 条算平均", "按 RQD 顺序每 10 条一组求算术平均，标在组末旁边并虚线框标出范围"],
], widths=[34 * mm, CW - 34 * mm]))

add(H2("7.2　导出 DXF（推荐）"))
add(bullets([
    "格式：DXF R2000 + GBK(ANSI_936)，AutoCAD 2000+、中望、浩辰、天正、CASS 都能直接打开，中文不乱码。",
    "单位：模型空间 1 单位 = 1mm；<strong>按 1:1 打印即得 1:200 图纸</strong>，不用再缩放。",
    "文字样式 HZ 使用黑体（simhei.ttf），在 CAD 里可直接双击改字。",
    "图层（全 ASCII，避免乱码）：01_FRAME 图框、02_TABLE 表格线、03_TEXT 文字、"
    "04_PATTERN 岩性花纹、05_DATA 数据线、06_TITLE（备用图层，当前为空）。",
    "全部是独立 LINE / TEXT / CIRCLE 图元，没有多段线、没有块参照、没有外部参照，可随意编辑。",
]))
add(note("CAD 里看着字小/大？DXF 是 1:1 真实尺寸。用 Z → E（缩放到范围）查看即可，"
         "不要改缩放比例。打印时选比例 1:1、纸型「自定义」按图幅尺寸。"))
add(P("在 CAD 里拿到 DXF 后，按这份清单快速核对：", "body"))
add(bullets([
    "用 Z → E（缩放到范围）看到整张图；若只看到零星的线，检查是不是关掉了相关图层。",
    "输入 UNITS 检查单位：长度类型应为「毫米」，插入比例 1:1。",
    "检查文字样式：STYLE → HZ，字体应为黑体；若显示问号，改成「黑体」或「宋体」后执行 REGEN。",
    "图层共六个：01_FRAME 图框、02_TABLE 表格线、03_TEXT 文字、04_PATTERN 花纹、05_DATA 数据线、06_TITLE（备用）。",
    "打印选比例 1:1、纸型「自定义」按图幅尺寸，不要按 A4 强行缩放。",
]))

add(H2("7.3　导出 PDF / PNG"))
add(bullets([
    "<b>PDF</b>：矢量按 10 px/mm 光栅化，用于打印或发甲方，A4 以上幅面也清楚；"
    "页面 = 图幅真实毫米，选「实际大小」打印。",
    "<b>PNG</b>：8 px/mm（写入真实 DPI 203），用于插进 Word 报告或微信发送；"
    "插入文档时按「原始尺寸 / 100%」即 1:200。",
    "要改图还是得用 DXF——PDF / PNG 只是看和打印。",
]))
add(figure("output/_manual_图签打码.png",
           "图 7-1　最终成果：水文地质工程地质柱状图（对外展示版，图名与图签已打码）",
           max_h=110 * mm,
           annots=[(1170, 117, "图名", 2750, 400), (1755, 3000, "RQD列", 2750, 2400)]))

add(H2("7.4　图幅尺寸说明"))
add(P("图幅高度 = 固定 105mm + 孔深 × 5mm（1:200 时每米 5mm）。"
      "例如 122.6m 钻孔 → 613 + 105 = 718mm。"
      "不带图签时约 293mm 宽。带图签时按 1:100 基准算，图框右边再接一条 5mm 细缝"
      "和 88mm 宽的图签，总宽约 386mm（1:200 时图签缩一半，总宽约 340mm）；"
      "用 A2 加长或 A1 打印。"
      "也可把比例尺改为 1:250 / 1:500，图会自动缩短。"
      "软件里「图幅宽度」默认 280mm 只是纸宽下限，加大时图框右边线一起右移、"
      "右边仍不留白。", "body"))

# ================================================================ 第八章
add(PageBreak())
add(*H1("08", "图面元素与版式规则"))
add(P("图面细节多数由软件自动处理，这里说明规则，方便你核对出图效果。", "body"))

add(H2("8.1　表头 12 列"))
add(P("表头 12 列，宽度依次 10/10/15/20/20/100/20/10/15/30/10/20 mm：", "body"))
add(P("深度标尺(米) ｜ 地层代号 ｜ 地层深度及标高(米) ｜ 钻孔结构 ｜ 地层柱状 ｜ "
      "水文地质及工程地质特征 ｜ RQD值(%) ｜ RQD平均值 ｜ 含隔水层判断 ｜ "
      "含水层岩组划分 ｜ 力学样位置及编号 ｜ 备注", "code"))
add(figure("output/表头_第一列无分数_第二列有分数.png",
           "图 8-1　表头左半：深度标尺、地层代号竖排；第三列「地层深度及标高」"
           "栏名拆三行横排，下方是「深度／标高」真分数", max_h=72 * mm))
add(figure("output/表头_含水层岩组划分分数.png",
           "图 8-2　表头右半：「含水层岩组划分」列头同样是真分数，居中在本列", max_h=72 * mm))

add(H2("8.2　深度标尺与深度标高"))
add(bullets([
    "深度标尺刻度从列左边界向右伸出 3.6mm，数字写在刻度线右端、与线同高；"
    "每 2m 一格、每 10m 标数字。",
    "地层深度及标高写成<strong>真分数</strong>：分子＝层底深度，分母＝层底标高，"
    "中间分数线是只跨数字宽度的独立短线，与层界线、左右列线都不相连。",
    "地层代号支持上下标：表里写 Q_4^{es}、γ_5^3，图上即显示为上下标。",
]))
add(note("MapGIS 里的分数用「/分子/分母/」写法，MapGIS 会渲染成真正的上下分数"
         "（分子在上、分母在下、中间一条分数线），不是一行斜杠文字。"
         "定位按 MapGIS 的真实规则来：分数块宽 = max(分子宽, 分母宽)，"
         "块心对齐所在列的列心——第三列表头、第三列表体每层的深度／标高、"
         "含水层岩组划分列表头与表体的每一组分数，全部正中落在本列内，"
         "不会偏到邻列去。"))

add(H2("8.3　钻孔结构与换径"))
add(P("钻孔结构列照台阶式画法：按孔径把连续层合并成孔径段，每段两根贯通竖孔壁线"
      "（段宽与孔径成正比），变径深度画一条水平短台阶线把上下两段错开连接，孔口横线封顶。"
      "段内按套管类型填水泥虚线纹或泥球小圆，花纹会给说明文字让位。", "body"))

add(H2("8.4　图名（图幅正中最上方）"))
add(P("图名是图幅里最大的一行字，水平居中排在图框内顶部：", "body"))
add(bullets([
    "预览 / DXF / PDF / PNG 里字高 9mm；MapGIS 里按用户规格用<strong>字高 12mm、"
    "字宽 11mm、字间距 0、黑体</strong>。",
    "MapGIS 里的居中位置按<strong>真实串宽</strong>反算："
    "汉字按一个字宽、数字与字母按<strong>半个字宽</strong>（半角）计算，"
    "所以含 ZK102 这类字母数字的图名也能正中落在图框的水平中心，不会整串偏左。",
    "字宽上限按图框内宽反算：图名太长时等比缩字宽，绝不越出图框左右边线。",
]))
add(note("软件内置自检（selfcheck.py），逐条核对标题中心与图框中心的偏差、"
         "各列分数块是否落在本列内。"))

add(H2("8.5　图面外框与图签"))
add(P("图面只画一圈外边框（线宽 0.5mm），框住表格区、图名、信息栏，"
      "到纸边留 2mm。图纸范围由文件头 $EXTMIN/$EXTMAX、"
      "$LIMMIN/$LIMMAX 表达，CAD 里 ZOOM E / 打印范围不受影响。", "body"))
add(P("图签在图框外面的右下角：底边与外边框的底边齐平，左边与外框右边线隔一条细缝。"
      "尺寸按 1:100 图纸量取——外框 88×52.5mm、七行等高，"
      "签署栏四列 20 / 24 / 20 / 24mm；随图幅比例尺等比缩放"
      "（系数 = 100 / 比例尺分母），字号 / 字距 / 线宽同步缩放。"
      "图签线宽外框 0.2mm、内线 0.1mm；文字宋体为主、图名用黑体。"
      "填写入口见 4.3 节。", "body"))

# ================================================================ 第九章
add(PageBreak())
add(*H1("09", "导出 MapGIS 文件"))
add(P("文件菜单「导出 MapGIS 文件…」或 Ctrl+M：选一个文件夹，导出完成后"
      "那个文件夹里直接就是四个文件，文件名就是钻孔号，不打 zip。", "body"))

add(H2("9.1　四个文件"))
add(table([
    ["文件", "内容"],
    ["{孔号}.mpj", "工程文件"],
    ["{孔号}.wt", "点文件：文字注记"],
    ["{孔号}.wl", "线文件：线条 / 表格 / 花纹"],
    ["{孔号}.wp", "区文件：面"],
], widths=[34 * mm, CW - 34 * mm]))
add(P("只靠扩展名区分点线区，不加任何前后缀。例如孔号 ZK102，"
      "导出即 ZK102.mpj / ZK102.wt / ZK102.wl / ZK102.wp。", "body"))

add(H2("9.2　文字整串不打断"))
add(bullets([
    "横排文字一律整行一个注记，字距写进注记的「字间距」字段，MapGIS 里点选/双击改字时选中整行。",
    "描述列折成两排、三排也仍是一个对象，写成「文本/版面」（点类型 5，带版面宽高与行距）。",
    "竖排文字（地层代号、钻孔结构、RQD平均值、深度标尺、表头竖排）同样整串一个注记，"
    "靠「排列」字段竖排。",
    "中文统一 GB18030（兼容 GBK/GB2312），无 UTF-8 BOM、无转义；中文孔号也不乱码。"
    "注记字体写「黑体」，与 DXF 一致。",
]))

add(H2("9.3　区（面）"))
add(P(".wp 文件收入三类面（单个孔约 60~70 个区），在 MapGIS 里是真正的区对象，"
      "可单独选中、改样式、挂属性：", "body"))
add(bullets([
    "地层柱状列每一层一个面；",
    "钻孔结构列按换径孔深分段，每段一个面，孔径不同则面宽不同；",
    "RQD 列整列一个面——剖面是一条连续阶梯形闭合轮廓，线是一条、区是一个。",
]))
add(figure("output/MapGIS打开ZK102_区已显示.png",
           "图 9-1　MapGIS 中打开导出的 ZK102 工程，区（面）正常显示", max_h=82 * mm,
           annots=[(938, 373, "区（面）正常显示", 1500, 250),
                   (110, 487, "左侧工程文件树", 480, 950)]))

add(H2("9.4　怎么打开"))
add(steps([
    "直接双击那个文件夹里的 {孔号}.mpj。",
    "若按「复位窗口」图形没居中，再按一次即可。",
    "四个文件挪到别的目录时，在 MapGIS 里「装入点/线/区文件」重新登记后另存工程。",
]))
add(figure("output/MAPGIS导出_文件与校验.png",
           "图 9-2　导出 MapGIS 四文件与逐图元读回校验", max_h=76 * mm,
           annots=[(619, 229, "四个文件：mpj/wt/wl/wp", 1000, 100),
                   (300, 608, "逐图元读回校验 OK", 950, 690)]))
add(note("导出时逐图元读回比对：中文整串往返、坐标误差 <1e-6mm、区闭合、"
         "工程头非空、登记路径正确。对不上就报错，不会输出错位的文件。"))

# ================================================================ 第十章
add(PageBreak())
add(*H1("10", "快捷键速查"))
add(P("全部快捷键：", "body"))
add(table([
    ["快捷键", "功能", "快捷键", "功能"],
    ["Ctrl + O", "打开工程（.json）", "F1", "打开使用帮助"],
    ["Ctrl + S", "保存工程", "Ctrl + = / -", "放大 / 缩小预览"],
    ["Ctrl + I", "导入 Excel", "Ctrl + 0", "预览恢复 100%"],
    ["Ctrl + E", "导出 DXF", "滚轮", "在预览区上下滚动"],
    ["Ctrl + M", "导出 MapGIS 文件", "双击单元格", "编辑该格内容"],
    ["Ctrl + P", "导出 PDF", "F5", "应用修改并刷新预览"],
], widths=[30 * mm, 52 * mm, 30 * mm, CW - 112 * mm]))
add(figure("output/shots/09_帮助_快捷键.png",
           "图 10-1　软件内置「快捷键一览」（帮助菜单）", max_h=80 * mm,
           annots=[(350, 315, "内置快捷键一览", 830, 160),
                   (350, 240, "Ctrl+E：导出 DXF", 830, 250)]))

# ================================================================ 第十一章
add(PageBreak())
add(*H1("11", "常见问题"))

FAQ = [
    ("导出的图在 CAD 里字很小 / 很大",
     "DXF 是 1:1 真实尺寸（单位 mm），按 1:1 出图才对。在模型空间里看着小，"
     "用 Z → E 缩放到范围即可，不要改缩放比例。若中文乱码，执行 STYLE → 选 HZ → "
     "字体改「黑体」或「宋体」→ 应用 → REGEN。"),
    ("图上没出现某层",
     "先看该层层底深度是否大于终孔深度——超出终孔深度的层不画。"
     "另外层厚过薄时（图上不足 1mm）自动省略文字，只保留花纹与界线。"),
    ("标高那一列是空的",
     "孔口标高 H 没填。填上 H 后，层底标高和深度分数会自动算出来。"),
    ("导入 Excel 报错「没读到分层数据」",
     "多半是表头被改过。请用软件「导出模板」重新生成一份，"
     "把数据复制到新模板里，不要删改深蓝色的表头行。"),
    ("MapGIS 打开是空白 / 工程打不开",
     "先按「复位窗口」；若仍看不见图形，在 MapGIS 编辑器里分别「装入点文件」"
     "「装入线文件」「装入区文件」再另存工程。确认用的是本软件导出的文件。"),
    ("想要 1:100 或 1:500 的图",
     "把「比例尺分母」改成 100 或 500 即可，列宽与表头不变，"
     "只是纵向每米的毫米数随之变化（1:100 时每米 10mm）。"),
    ("RQD 值很小的层，条形几乎看不见",
     "不用手动改。比例尺会跟着数值自动降，最大的那条始终铺满列宽。"
     "只有想让几个孔横轴范围一致、便于横向对比时，才把「RQD横轴上限」写死。"),
    ("图太长，打印机放不下",
     "图幅高度 = 105mm + 孔深×5mm。可把比例尺改为 1:250 / 1:500，图会自动缩短；"
     "或用 A1 加长 / 卷筒纸打印。"),
    ("想改列宽 / 增加一列",
     "改 hydrocol/layout.py 顶部 COLUMNS（列名、标题、宽度 mm），同步改 TABLE_W。"
     "修改后列宽依然对所有数据固定。"),
    ("改了 Excel 但图没变",
     "软件读的是导入时的数据副本，Excel 改完必须重新点「导入 Excel」；"
     "若只改了界面里的工程信息，则按 F5 刷新即可。"),
    ("导出的 PNG 分辨率不够",
     "PNG 按 8 px/mm 输出（DPI 203），插入 Word 时按原始尺寸即 1:200。"
     "需要更高精度请导出 PDF 矢量版，或导出 DXF 后在 CAD 里自行出图。"),
    ("能一次画多个钻孔吗",
     "一张图对应一个钻孔。多个孔请分别导入各自的 Excel，逐个导出并用孔号区分文件名。"),
]
for i, (q, a) in enumerate(FAQ, 1):
    add(Paragraph(f"<b>Q{i}　{q}</b>", ST["h3"]))
    add(P(a, "body"))

# ================================================================ 附录
add(PageBreak())
add(*H1("附", "附录：运行环境与技术规格"))
add(H2("A.　运行环境"))
add(table([
    ["项目", "规格"],
    ["操作系统", "Windows 7 及以上（32/64 位）"],
    ["安装要求", "单文件绿色版，免安装；源码版需 Python 3.8+ 官方版（带 tkinter）"],
    ["屏幕", "最小 1120×700；1366×768 笔记本可用；启动自动最大化"],
], widths=[30 * mm, CW - 30 * mm]))

add(H2("B.　导出格式一览"))
add(table([
    ["格式", "用途", "特点"],
    ["DXF", "交给 AutoCAD 编辑", "R2000 + GBK；1 单位=1mm；独立图元可直接改"],
    ["MapGIS 四文件", "MapGIS 成图", ".mpj/.wt/.wl/.wp；文字整串、区可编辑"],
    ["PDF", "打印 / 发甲方", "10 px/mm 光栅化；页面为图幅真实毫米"],
    ["PNG", "插 Word / 微信", "8 px/mm，真实 DPI 203"],
    ["Excel 模板", "批量录数据", "五张工作表，可反复导出复用"],
], widths=[30 * mm, 48 * mm, CW - 78 * mm]))

add(H2("C.　图幅与比例"))
add(table([
    ["项目", "数值 / 规则"],
    ["表格列宽", "12 列合计 280.0mm，固定不变"],
    ["纵向比例", "1:200 时每米 5mm（10mm = 2m）"],
    ["图幅高度", "105mm + 孔深 × 5mm"],
    ["实际出图宽度", "约 293mm（图框右边线贴纸边）"],
    ["DXF 打印", "比例 1:1，纸型自定义按图幅尺寸"],
], widths=[36 * mm, CW - 36 * mm]))

add(H2("D.　文件与目录说明"))
add(table([
    ["文件", "用途"],
    ["水文绘.exe", "主程序，发给使用者，单文件免安装"],
    ["水文地质柱状图模板.xlsx", "五张工作表的录数据模板，可反复导出复用"],
    ["*.json", "工程文件，可保存后再次打开继续编辑"],
    ["导出的 DXF / MapGIS / PDF / PNG", "成果文件，文件名默认取孔号"],
], widths=[62 * mm, CW - 62 * mm]))

add(Spacer(1, 3 * mm))
add(HRFlowable(width="100%", thickness=1, color=LINE))
add(Spacer(1, 2 * mm))
add(P("水文绘 v1.0　·　水文地质工程地质柱状图 CAD 生成器", "small"))

# ================================================================ 构建
doc = DocTpl(
    PDF_PATH,
    pagesize=A4,
    title="水文绘 使用说明书",
    author="",
    subject="水文地质工程地质柱状图 CAD 生成器 v1.0 使用说明",
)


def first_page(canv, d):
    pass


doc.build(story)
print("PDF 生成完成:", PDF_PATH)
print("大小: %.2f MB" % (os.path.getsize(PDF_PATH) / 1024 / 1024))
