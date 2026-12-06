# -*- coding: utf-8 -*-
"""把部署操作手册.md 渲染成中文 PDF（reportlab，微软雅黑）。"""
from __future__ import annotations

import os
import re

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph,
                                Spacer, Table, TableStyle, Preformatted, KeepTogether)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MD = os.path.join(BASE, "dist", "自建服务器部署包", "部署操作手册.md")
OUT = os.path.join(BASE, "dist", "自建服务器部署包", "部署操作手册.pdf")

pdfmetrics.registerFont(TTFont("YaHei", r"C:\Windows\Fonts\msyh.ttc", subfontIndex=0))
pdfmetrics.registerFont(TTFont("YaHeiB", r"C:\Windows\Fonts\msyhbd.ttc", subfontIndex=0))
pdfmetrics.registerFontFamily("YaHei", normal="YaHei", bold="YaHeiB",
                              italic="YaHei", boldItalic="YaHeiB")

ss = getSampleStyleSheet()
S = {
    "h1": ParagraphStyle("h1", fontName="YaHeiB", fontSize=19, leading=27,
                         textColor=colors.HexColor("#1F3A5F"), spaceBefore=6, spaceAfter=12),
    "h2": ParagraphStyle("h2", fontName="YaHeiB", fontSize=14, leading=21,
                         textColor=colors.HexColor("#22527B"), spaceBefore=14, spaceAfter=7),
    "h3": ParagraphStyle("h3", fontName="YaHeiB", fontSize=11.5, leading=18,
                         textColor=colors.HexColor("#2E6E9E"), spaceBefore=10, spaceAfter=5),
    "body": ParagraphStyle("body", fontName="YaHei", fontSize=9.6, leading=15.5,
                           textColor=colors.HexColor("#25313D"), spaceAfter=5, alignment=TA_LEFT),
    "li": ParagraphStyle("li", fontName="YaHei", fontSize=9.6, leading=15.5,
                         textColor=colors.HexColor("#25313D"), leftIndent=13,
                         bulletIndent=3, spaceAfter=3),
    "quote": ParagraphStyle("quote", fontName="YaHei", fontSize=9.2, leading=15,
                            textColor=colors.HexColor("#7A4E00"), leftIndent=8,
                            backColor=colors.HexColor("#FFF6E0"), borderPadding=6,
                            spaceBefore=4, spaceAfter=7),
    "code": ParagraphStyle("code", fontName="YaHei", fontSize=8.4, leading=12.5,
                           textColor=colors.HexColor("#E8E8E8"),
                           backColor=colors.HexColor("#1E2630"), borderPadding=7,
                           leftIndent=4, spaceBefore=4, spaceAfter=8),
    "cell": ParagraphStyle("cell", fontName="YaHei", fontSize=8.6, leading=13,
                           textColor=colors.HexColor("#25313D")),
    "cellh": ParagraphStyle("cellh", fontName="YaHeiB", fontSize=8.8, leading=13,
                            textColor=colors.white),
}


def inline(t: str) -> str:
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    t = re.sub(r"\*\*(.+?)\*\*", r'<b>\1</b>', t)
    t = re.sub(r"`(.+?)`", r'<font face="YaHei" color="#B23A2B">\1</font>', t)
    t = re.sub(r"\[(.+?)\]\((.+?)\)", r'<font color="#1B6FB0" underline="1">\1</font>', t)
    return t


def parse_table(lines, i):
    rows = []
    while i < len(lines) and lines[i].strip().startswith("|"):
        cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
            rows.append(cells)
        i += 1
    if not rows:
        return None, i
    ncol = max(len(r) for r in rows)
    data = []
    for ri, row in enumerate(rows):
        data.append([Paragraph(inline(c), S["cellh"] if ri == 0 else S["cell"])
                     for c in (row + [""] * (ncol - len(row)))])
    t = Table(data, colWidths=[None] * ncol, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#22527B")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#C8D4DF")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F7FA")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t, i


def main():
    lines = open(MD, encoding="utf-8").read().splitlines()
    story = []
    i = 0
    code_buf = []
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith("```"):
            if code_buf:
                ctext = "\n".join(code_buf)
                for a, b in (("├─", "|-"), ("└─", "|-"), ("│", "|")):
                    ctext = ctext.replace(a, b)
                story.append(Preformatted(ctext, S["code"]))
                code_buf = []
            else:
                # 代码块结束前的普通段落先冲掉
                pass
            i += 1
            continue
        if code_buf:
            code_buf.append(ln)
            i += 1
            continue
        if s.startswith("|"):
            tbl, i = parse_table(lines, i)
            if tbl:
                story.append(tbl); story.append(Spacer(1, 6))
            continue
        if not s or s == ">":
            i += 1; continue
        if s.startswith("# "):
            story.append(Paragraph(inline(s[2:]), S["h1"]))
        elif s.startswith("## "):
            story.append(Paragraph(inline(s[3:]), S["h2"]))
        elif s.startswith("### "):
            story.append(Paragraph(inline(s[4:]), S["h3"]))
        elif s.startswith("> "):
            story.append(Paragraph(inline(s[2:]), S["quote"]))
        elif s.startswith(("- ", "* ")):
            story.append(Paragraph(inline(s[2:]), S["li"], bulletText="•"))
        elif re.match(r"^\d+\.\s", s):
            story.append(Paragraph(inline(s), S["li"]))
        elif s.startswith("---"):
            story.append(Spacer(1, 4))
        else:
            story.append(Paragraph(inline(s), S["body"]))
        i += 1
    if code_buf:
        story.append(Preformatted("\n".join(code_buf), S["code"]))

    doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=16 * mm,
                          topMargin=16 * mm, bottomMargin=16 * mm,
                          title="水文绘 · 部署到自有服务器操作手册", author="杨了个羊")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="n")

    def footer(canvas, docu):
        canvas.saveState()
        canvas.setFont("YaHei", 8)
        canvas.setFillColor(colors.HexColor("#8A97A3"))
        canvas.drawString(18 * mm, 9 * mm, "水文绘 · 自建服务器部署手册")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, "第 %d 页" % docu.page)
        canvas.setStrokeColor(colors.HexColor("#D5DEE6"))
        canvas.line(18 * mm, 12 * mm, A4[0] - 16 * mm, 12 * mm)
        canvas.restoreState()

    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=footer)])
    doc.build(story)
    print("PDF 生成:", OUT)


if __name__ == "__main__":
    main()
