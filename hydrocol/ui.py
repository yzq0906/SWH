# -*- coding: utf-8 -*-
"""桌面界面（Tkinter，Python 自带，无需安装任何 GUI 库）

左侧：工程信息表单     右侧：数据表格（分层/RQD/力学样）+ 图纸预览
菜单栏：文件 / 编辑 / 视图 / 帮助
工具栏：打开 / 保存 / 导入Excel / 导出模板 / 导出DXF / MapGIS / PDF / PNG
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

from PIL import Image, ImageDraw, ImageTk

from .model import Project, Layer, RQDItem, Sample, demo_project, _f, PATTERN_CN
# 启动时只加载绘图必需的轻模块；导出相关重模块延迟到首次使用时再导入，
# 显著缩短启动时间、避免打开就卡（ezdxf 带 numpy/fontTools，openpyxl 也很大）。
from . import layout, render_raster, syslib, theme

# 夜间模式：启动时读取用户上次选择（配色常量在下方直接从主题取值）
theme.load()


class _LazyModule:
    """模块代理：首次访问属性时才真正 import，兼顾启动速度与裸名可用。

    注意：模块级 ``__getattr__`` 不会被函数内的 ``LOAD_GLOBAL`` 触发，
    所以此前 ``helpdoc.sections()`` / ``excel_io.load()`` 这类裸写会
    NameError（表现为帮助页空白、模板读取失败、导出报错）。改用绑定到
    全局名的代理对象：裸名解析到代理，``.xxx`` 访问时再按需加载真模块。
    """
    __slots__ = ("_mod_name", "_mod")

    def __init__(self, mod_name: str):
        object.__setattr__(self, "_mod_name", mod_name)
        object.__setattr__(self, "_mod", None)

    def _load(self):
        mod = object.__getattribute__(self, "_mod")
        if mod is None:
            import importlib
            mod = importlib.import_module(
                "." + object.__getattribute__(self, "_mod_name"), __package__)
            object.__setattr__(self, "_mod", mod)
        return mod

    def __getattr__(self, item):
        return getattr(self._load(), item)

    def __setattr__(self, key, value):
        setattr(self._load(), key, value)


# 重模块按需加载：helpdoc/openpyxl/ezdxf 只在真正用到时才 import
helpdoc = _LazyModule("helpdoc")
excel_io = _LazyModule("excel_io")
render_dxf = _LazyModule("render_dxf")
render_mapgis = _LazyModule("render_mapgis")

# 产品名「水文绘」（用户 2026-11-16 改名）：做水文地质柱状图的「绘」。
# 两个字、贴行业、不带 AI 味；EXE 文件名仍沿用 HydroColumnCAD.exe，
# 以免破坏已有快捷方式与存放路径。
APP_NAME = "水文绘"
APP_FULL = "水文地质工程地质柱状图 CAD 生成器"
APP_TITLE = "水文绘 v1.0 · 水文地质柱状图"
APP_VER = "v1.0"
AUTHOR = "杨了个羊"
WECHAT = "YZQ0906219"

# 导入 / 导出各流程的步骤清单 —— 进度浮层按这份清单逐条显示
# 「已完成 ✓ / 正在进行 ▶ / 待办 ○」。步骤名对应真实写文件的阶段，顺序与
# worker 里 prog(..., step=i) 的序号一致（用户 2026-11-13）。
TASK_STEPS = {
    "open_project": ["读取工程文件", "解析工程数据", "载入界面与图纸"],
    "save_project": ["整理工程数据", "写入 JSON 文件", "校验文件"],
    "import_excel": ["打开工作簿", "读取工作表数据", "整理分层与 RQD",
                     "校验并载入工程"],
    "template":     ["创建工作簿", "写入表头与样式", "保存 Excel 文件"],
    "dxf":          ["整理图元", "写入 DXF 实体", "保存并校验 DXF"],
    "mapgis":       ["拆解图元", "写入点工作区 .wt", "写入线工作区 .wl",
                     "写入区工作区 .wp", "写工程文件 .mpj", "逐图元读回校验"],
    "pdf":          ["准备画布", "绘制图面", "写入 PDF 文件", "校验输出"],
    "png":          ["准备画布", "绘制图面", "写入 PNG 文件", "校验输出"],
}

# 字号基准 10pt（正文）/ 9pt（次要），与 Windows 桌面软件一致。
# 之前 9/8pt 偏小，加上未开 DPI 感知被位图拉伸，观感就是「字迹模糊」。
FONT = ("Microsoft YaHei UI", 10)
FONT_B = ("Microsoft YaHei UI", 10, "bold")
FONT_S = ("Microsoft YaHei UI", 9)
FONT_T = ("Microsoft YaHei UI", 11, "bold")
FONT_MONO = ("Consolas", 10)

# ---------------------------------------------------------------- 配色
# 传统工程制图软件的观感：白底、浅灰命令条、细线分隔、单一蓝灰强调色。
# 刻意不用渐变、不用大色块标题栏、不用卡片套卡片 —— 那才是"模板味"的来源。
# 2026-11-20 夜间模式：常量一律从当前主题取值（theme.load() 已在模块顶部执行）。
# 这样「上次选了夜间、 reopen 软件」首启即为深色；运行中切换由 _retheme 处理。
_P = theme.palette()
C_BG = _P["bg"]             # 窗口底
C_PANEL = _P["panel"]       # 属性栏 / 状态栏这类次级面板
C_TOOLBAR = _P["toolbar"]   # 命令条
C_CARD = _P["card"]         # 内容区
C_LINE = _P["line"]         # 主要分隔线
C_LINE_SOFT = _P["line_soft"]  # 次级分隔线
C_TEXT = _P["text"]         # 正文
C_MUTE = _P["mute"]         # 次要文字（加深，避免浅灰造成的发虚观感）
C_FADE = _P["fade"]         # 更弱的提示文字（加深，保证足够对比度）
C_ICON = _P["icon"]         # 图标线条
C_ICON_BG = _P["icon_bg"]   # 工具栏图标底色
C_ICON_BD = _P["icon_bd"]   # 图标底色边线
C_BRAND = _P["brand"]       # 品牌 / 强调（蓝灰，非高饱和）
C_ACCENT = _P["accent"]
C_ACCENT_H = _P["accent_h"]
C_ACCENT_D = _P["accent_d"]
C_BAND = _P["band"]         # 表格斑马纹
C_SEL = _P["sel"]          # 选中行
C_CANVAS = _P["canvas"]    # 图纸工作区底色
C_HOVER = _P["hover"]      # 悬停


def _draw_icon(name: str, color: str = C_ICON, size: int = 16,
               chip: bool = False, solid: bool = False):
    """矢量线条图标（4 倍超采样后缩小，边缘干净）。

    chip=True 时先铺一个圆角方块底，字形画在上面 —— 工具栏就变成一排
    像样的「工具按钮」；solid=True 时方块用字形色填充、字形改白色，用于主命令。
    """
    k = 4
    n = size * k

    def S(v):
        return v * n / 24.0

    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(2, int(round(1.25 * k)))   # 缩到 16px 后约 1.2px 线宽，细而不糊

    # 圆角方块底：轻量强调，比一排灰线按钮更像专业工具条
    if chip:
        if solid:
            d.rounded_rectangle([S(1), S(1), S(23), S(23)], radius=S(5.5),
                                fill=color)
            color = "#FFFFFF"
        else:
            d.rounded_rectangle([S(1), S(1), S(23), S(23)], radius=S(5.5),
                                fill=C_ICON_BG)
            d.rounded_rectangle([S(1), S(1), S(23), S(23)], radius=S(5.5),
                                outline=C_ICON_BD,
                                width=max(2, int(round(1.5 * k))))

    def L(pts, width=None):
        d.line([(S(x), S(y)) for x, y in pts], fill=color,
               width=width or w, joint="curve")

    def R(x0, y0, x1, y1, width=None, r=1.6):
        d.rounded_rectangle([S(x0), S(y0), S(x1), S(y1)], radius=S(r),
                            outline=color, width=width or w)

    def page(right=18, bottom=21.5, left=6, top=2.5):
        R(left, top, right, bottom, r=1.8)

    # 带 chip 时，外层圆角方块已是容器，不再画 page / 外层方框，只画特征笔画
    no_outer = chip
    if name == "new":
        if not no_outer:
            page()
        L([(12, 8.5), (12, 16.5)])
        L([(8, 12.5), (16, 12.5)])
    elif name == "open":
        L([(2.5, 19.5), (2.5, 6.5), (9, 6.5), (10.6, 9.2), (21.5, 9.2),
           (21.5, 19.5), (2.5, 19.5)])
        L([(2.5, 19.5), (5.4, 12.2), (21.5, 12.2)])
    elif name == "save":
        # 向下箭头落入托盘：小尺寸下比软盘更好认
        L([(12, 3.2), (12, 13.4)])
        L([(7.6, 9.4), (12, 13.9), (16.4, 9.4)])
        L([(4, 15.6), (4, 19.6), (20, 19.6), (20, 15.6)])
    elif name == "excel":
        if not no_outer:
            R(3.5, 4.5, 20.5, 19.5, r=1.4)
        L([(3.5, 9.6), (20.5, 9.6)])
        L([(3.5, 14.6), (20.5, 14.6)])
        L([(9.7, 9.6), (9.7, 19.5)])
        L([(15, 9.6), (15, 19.5)])
    elif name == "template":
        if not no_outer:
            page()
        L([(6, 9.4), (18, 9.4)])
        L([(6, 14.4), (18, 14.4)])
        L([(12, 9.4), (12, 19.2)])
    elif name == "dxf":
        if not no_outer:
            page()
        L([(9.2, 17.2), (12, 9.8), (14.8, 17.2), (9.2, 17.2)])
    elif name == "pdf":
        if not no_outer:
            page()
        L([(9, 10.6), (15, 10.6)])
        L([(9, 14), (15, 14)])
        L([(9, 17.4), (13, 17.4)])
    elif name == "png":
        if not no_outer:
            R(3, 5, 21, 19, r=2)
        d.ellipse([S(6.4), S(7.9), S(10.2), S(11.7)], outline=color, width=w)
        L([(4.2, 17.6), (9.2, 12.2), (13, 16), (15.6, 12.8), (19.8, 16.6)])
    elif name == "refresh":
        d.arc([S(4), S(4), S(20), S(20)], start=52, end=330, fill=color, width=w)
        L([(14.2, 3.2), (19.4, 5.0), (17.8, 10.0)])
    elif name == "help":
        d.ellipse([S(3), S(3), S(21), S(21)], outline=color, width=w)
        d.arc([S(8), S(6.4), S(16), S(14)], start=170, end=15, fill=color, width=w)
        L([(12, 13.4), (12, 15.2)])
        d.ellipse([S(10.9), S(16.9), S(13.1), S(19.1)], fill=color)
    elif name == "fit":
        L([(3, 12), (21, 12)])
        L([(3.2, 7.4), (3.2, 16.6)])
        L([(20.8, 7.4), (20.8, 16.6)])
        L([(7.4, 8.2), (3.2, 12), (7.4, 15.8)])
        L([(16.6, 8.2), (20.8, 12), (16.6, 15.8)])
    elif name == "check":
        L([(4, 12.6), (9.6, 18.2), (20, 6.2)], width=int(w * 1.15))
    elif name == "plus":
        L([(12, 4), (12, 20)])
        L([(4, 12), (20, 12)])
    elif name == "minus":
        L([(4, 12), (20, 12)])
    elif name == "moon":
        # 夜间模式：弯月（用两条圆弧相减做出月牙）
        d.arc([S(4), S(3), S(21), S(20)], start=55, end=305, fill=color, width=w)
        d.arc([S(8), S(4), S(22), S(19)], start=45, end=315, fill=color, width=w)
    elif name == "sun":
        import math as _m
        d.ellipse([S(8), S(8), S(16), S(16)], outline=color, width=w)
        for ang in range(0, 360, 45):
            a = _m.radians(ang)
            L([(12 + 8.5 * _m.cos(a), 12 + 8.5 * _m.sin(a)),
               (12 + 11 * _m.cos(a), 12 + 11 * _m.sin(a))])
    return im.resize((size, size), Image.LANCZOS)


def _res(*parts: str) -> str:
    """资源绝对路径（源码运行 / PyInstaller 单文件都能取到）"""
    base = getattr(sys, "_MEIPASS", "")
    if not base:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


_WIN_ICON = None        # 全局持有 PhotoImage，tkinter 不保留引用就会被回收
_WIN_ICON_KEY = None    # image 所属 Tk 解释器 —— 跨 root 不能复用同一 image


def _set_window_icon(win) -> None:
    """给窗口左上角挂【且只挂一个】软件图标。

    2026-11-20 修复「每个界面左上角出现两个图标」：原来同时用
    ``iconbitmap(ico)`` + ``iconphoto(True, png)``，而 iconphoto 的第一个
    参数 default=True 会把图片注册成「所有窗口的默认图标」，与先设的
    iconbitmap 叠加，标题栏左上角就出现两个图标。改为只用一次：
    Windows 上 iconbitmap 已同时管标题栏与任务栏，不再调用 iconphoto(default=True)。
    仅当 iconbitmap 失败（非 Windows / ico 缺失）时才退回 iconphoto 且
    default=False（只作用于本窗口，不污染其它窗口）。

    2026-11-17 修复启动崩溃（image "pyimageN" doesn't exist）：
    PhotoImage 必须显式 master=win 并按解释器缓存 —— 否则图标对象
    挂在已销毁的门禁 root 上，主窗口所有按钮图标全部失效。
    """
    global _WIN_ICON, _WIN_ICON_KEY
    try:
        win.iconbitmap(_res("assets", "app.ico"))
        return                      # 成功即止：一个窗口只设一次图标
    except Exception:
        pass
    # 退回方案：仅本窗口，绝不再 default=True（那正是重复图标的根源）
    try:
        try:
            key = win.tk.interpaddr()
        except Exception:
            key = id(win)
        if _WIN_ICON is None or _WIN_ICON_KEY != key:
            im = Image.open(_res("assets", "app.png")).resize(
                (64, 64), Image.LANCZOS)
            _WIN_ICON = ImageTk.PhotoImage(im, master=win)
            _WIN_ICON_KEY = key
        win.iconphoto(False, _WIN_ICON)
    except Exception:
        pass


INFO_FIELDS = [
    ("基本信息", [
        ("title", "图名"), ("hole_id", "孔号"),
        ("scale", "比例尺分母"), ("final_depth", "终孔深度(m)"),
        ("x", "孔口坐标X(m)"), ("y", "孔口坐标Y(m)"), ("h", "孔口标高H(m)"),
        ("start_date", "开孔日期"), ("end_date", "终孔日期"),
        ("dia_open", "开孔直径(mm)"), ("dip", "开孔倾角"), ("azimuth", "开孔方位角"),
    ]),
    ("版式", [
        ("paper_width", "图幅宽度(mm)"), ("rqd_group", "RQD每组条数"),
        ("rqd_axis_max", "RQD横轴上限(0=自动)"),
    ]),
    ("图签", [
        ("company", "单位名称"), ("drawing_no", "图号"),
        ("serial_no", "顺序号"), ("tb_date", "日期"),
        ("author", "拟编"), ("reviewer", "审核"), ("drafter", "制图"),
        ("chief", "总工程师"), ("legal", "法人代表"),
        ("source", "资料来源"),
    ]),
]
# 2026-11-19 用户先要求去掉图签（界面/模板/绘图一起撤掉），当日又给出参考工程
# E:\图签\ 要求把图签加回右下角。图签绘制（layout.SHOW_TITLE_BLOCK）与这里的
# 录入字段一并恢复；工程文件里旧值一直保留，恢复后无需重填。

LAYER_COLS = [
    ("bottom_depth", "层底深度(m)", 86),
    ("thickness", "层厚(m)", 66),
    ("bottom_elev", "层底标高(m)", 88),
    ("code", "地层代号", 76),
    ("lithology", "岩性名称", 130),
    ("pattern", "岩性花纹", 118),
    ("bore_dia", "孔径(mm)", 68),
    ("dia_from", "换径孔深(m)", 96),
    ("casing", "套管/固井", 110),
    ("description", "水文地质及工程地质特征", 300),
    ("aquifer", "含隔水层判断", 100),
    ("aquifer_group", "含水层岩组划分", 150),
    ("remark", "备注", 150),
]

RQD_COLS = [("seq", "序号", 50),
            ("depth_to", "终止深度(m)", 110), ("value", "RQD值(%)", 90)]

# 2026-11-20 用户：力学样的采样起始深度、终止深度都不能为空（两项必填）。
SMP_COLS = [("no", "编号", 72), ("depth", "采样起始深度(m) *", 132),
            ("depth_to", "采样终止深度(m) *", 132), ("note", "岩性/说明", 200)]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        # 用户 2026-11-12：打开软件默认全屏 —— 先按屏幕可用区铺满，
        # 再调用 Windows 的「最大化」，任务栏、菜单栏都正常可用。
        self.minsize(1120, 700)
        self._fill_screen()
        self.p: Project = Project()      # 启动时是空工程，不预置任何示例数据
        self.has_data = False            # 导入 Excel / 打开工程后才为 True
        self.vars: Dict[str, tk.StringVar] = {}
        self._entries = []
        self.scene = None
        self._photo = None
        self.zoom = 1.0
        self._pending = None
        self._cur_file: Optional[str] = None
        # 批量工作集：一次导入多个钻孔，每个钻孔一页；导出按孔号分文件夹
        self.batch: list = []            # List[Project]
        self.batch_files: list = []      # 对应的 Excel 源路径
        self.page = 0                    # 当前预览页（0 起）
        # MapGIS 系统库 / 花纹库配置（用户本机持久化）
        self.sys_cfg: dict = {}   # 已移除 MapGIS 库配置，表格花纹名用内置清单

        self._style()
        self._menubar()
        self._keys()
        self._build()
        self.load_ui()
        self._apply_data_state()
        self._license_init()
        self.after(120, self.refresh)
        self.after(1500, self._poll_cloud_badge)

    # ---------------------------------------------------------------- 样式
    def _fill_screen(self):
        """默认全屏：先按屏幕尺寸铺满（去掉任务栏高度），再尝试最大化。

        Windows 上 state("zoomed") 就是「最大化」，标题栏、菜单栏、
        任务栏都还可用；某些窗口管理器不支持时不报错，退回手工铺满。
        """
        try:
            sw = self.winfo_screenwidth()
            sh = self.winfo_screenheight()
            self.geometry(f"{max(1120, sw)}x{max(700, sh - 80)}+0+0")
        except Exception:
            self.geometry("1500x920")
        try:
            self.after(60, lambda: self._zoom_state())
        except Exception:
            pass

    def _zoom_state(self):
        try:
            self.state("zoomed")
        except Exception:
            pass

    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        P = theme.palette
        st.configure(".", font=FONT, background=P()["bg"], foreground=P()["text"])
        st.configure("TFrame", background=P()["bg"])
        st.configure("Card.TFrame", background=P()["card"])
        st.configure("Tool.TFrame", background=P()["toolbar"])
        st.configure("Panel.TFrame", background=P()["panel"])

        st.configure("TLabel", background=P()["bg"], foreground=P()["text"])
        st.configure("Card.TLabel", background=P()["card"], foreground=P()["text"])
        st.configure("H.TLabel", background=P()["card"], foreground=P()["text"],
                     font=FONT_B)
        st.configure("Mute.TLabel", background=P()["card"], foreground=P()["fade"],
                     font=FONT_S)
        st.configure("Form.TLabel", background=P()["card"], foreground=P()["mute"],
                     font=FONT_S)
        st.configure("Foot.TLabel", background=P()["panel"], foreground=P()["fade"],
                     font=FONT_S)

        # 命令条按钮：无边框、悬停浅灰 —— 传统制图软件的命令条就是这个手感
        st.configure("Tool.TButton", background=P()["toolbar"], foreground=P()["text"],
                     bordercolor=P()["toolbar"], lightcolor=P()["toolbar"],
                     darkcolor=P()["toolbar"], relief="flat", borderwidth=0,
                     padding=(7, 5), font=FONT, focusthickness=0)
        st.map("Tool.TButton",
               background=[("pressed", P()["btn_press"]), ("active", P()["hover"])],
               bordercolor=[("active", P()["hover"])],
               lightcolor=[("active", P()["hover"])])

        # 主命令按钮：夜间模式下用提亮的强调蓝做底、白字，保证对比度
        btn_bg = P()["brand"] if theme.is_dark() else "#E9F0F6"
        btn_fg = "#FFFFFF" if theme.is_dark() else P()["accent_d"]
        btn_bd = P()["brand"] if theme.is_dark() else "#D8E4EE"
        st.configure("ToolAccent.TButton", background=btn_bg,
                     foreground=btn_fg, bordercolor=btn_bd,
                     lightcolor=btn_bg, darkcolor=btn_bg,
                     relief="flat", borderwidth=1, padding=(8, 5),
                     font=FONT_B, focusthickness=0)
        st.map("ToolAccent.TButton",
               background=[("pressed", P()["btn_press"]), ("active", P()["btn_hover"])],
               bordercolor=[("active", P()["field_bd"])])

        st.configure("TButton", background=P()["card"], foreground=P()["text"],
                     bordercolor=P()["line"], lightcolor=P()["card"], darkcolor=P()["card"],
                     relief="flat", borderwidth=1, padding=(11, 4), font=FONT,
                     focusthickness=0)
        st.map("TButton",
               background=[("pressed", P()["btn_press"]), ("active", P()["btn_hover"])],
               bordercolor=[("active", P()["scroll_arrow"])])
        # 主命令用浅蓝底 + 深蓝字，不铺一块高饱和蓝（那种色块最像模板）
        pri_bg = P()["brand"] if theme.is_dark() else "#E9F0F6"
        pri_fg = "#FFFFFF" if theme.is_dark() else "#22496B"
        pri_bd = P()["brand"] if theme.is_dark() else "#CBDCEA"
        st.configure("Primary.TButton", background=pri_bg,
                     foreground=pri_fg, bordercolor=pri_bd,
                     lightcolor=pri_bg, darkcolor=pri_bg,
                     font=FONT_B, padding=(11, 5))
        st.map("Primary.TButton",
               background=[("pressed", P()["btn_press"]), ("active", P()["btn_hover"])],
               bordercolor=[("active", P()["field_bd"])])
        st.configure("Mini.TButton", padding=(6, 2), font=FONT_S)
        st.configure("TabMini.TButton", padding=(8, 3), font=FONT)

        st.configure("TEntry", fieldbackground=P()["field"], bordercolor=P()["field_bd"],
                     lightcolor=P()["field"], darkcolor=P()["field_bd"],
                     insertcolor=P()["text"], padding=(5, 3), relief="flat")
        st.map("TEntry", bordercolor=[("focus", P()["entry_focus"])],
               lightcolor=[("focus", P()["field"])])

        # 2026-11-20 用户：表格再美化一下 —— 品牌蓝表头 + 白字、行高加大、
        # 字体略放大、斑马纹更清晰，整体更清爽易读（只改表格观感，不动数据逻辑）。
        st.configure("Treeview", background=P()["field"], fieldbackground=P()["field"],
                     foreground=P()["text"], borderwidth=0, rowheight=29,
                     font=("Microsoft YaHei UI", 10))
        head_bg = P()["brand"]
        st.configure("Treeview.Heading", background=head_bg,
                     foreground="#FFFFFF", relief="flat", borderwidth=0,
                     font=FONT_B, padding=(7, 7))
        st.map("Treeview.Heading", background=[("active", P()["accent_h"])])
        st.map("Treeview", background=[("selected", P()["sel"])],
               foreground=[("selected", P()["text"])])

        st.configure("TScrollbar", background=P()["scroll"], troughcolor=P()["panel"],
                     bordercolor=P()["panel"], arrowcolor=P()["scroll_arrow"],
                     lightcolor=P()["scroll"], darkcolor=P()["scroll"], width=11,
                     borderwidth=0, arrowsize=11)
        st.map("TScrollbar", background=[("active", P()["scroll_arrow"])])

        try:
            st.configure("TPanedwindow", background=P()["bg"])
            st.configure("Sash", sashthickness=4, gripcount=0,
                         background=P()["bg"])
        except Exception:
            pass
        st.configure("TSeparator", background=P()["line"])

    # ---------------------------------------------------------------- 夜间模式
    def toggle_theme(self):
        """浅色 <-> 夜间实时切换，并持久化。整窗重着色，无需重启。"""
        theme.toggle()
        theme.apply_globals(sys.modules[__name__])
        self._retheme(self)
        self._style()                       # ttk Style 重建（新 C_* 已写入）

        # 重建依赖主题的图标缓存，并更新工具栏按钮文字/图标
        try:
            self._icons = {}
            if getattr(self, "_theme_btn", None) is not None:
                self._theme_btn.configure(
                    text="夜间模式" if not theme.is_dark() else "日间模式",
                    image=self._ic("moon" if not theme.is_dark() else "sun",
                                   C_BRAND, chip=True))
            self._retheme_toolbar_icons()
        except Exception:
            pass

        # 画布：图纸快照不反色，只重画工作区/空态提示
        try:
            if self.has_data and self.scene:
                self.render()
            else:
                self._empty_state()
        except Exception:
            pass
        self.update_idletasks()

    def _retheme(self, w):
        """递归把 tk 原生控件背景/前景切到当前主题（ttk 交给 Style）。

        图纸快照是彩色图片、不反色；这里只处理控件自身配色。
        用 theme 的「背景/前景」分表映射，避免把表头白字误转成深色。
        """
        try:
            opts = w.configure()
        except Exception:
            return
        updates = {}
        bg_opts = ("background", "activebackground", "selectbackground",
                   "readonlybackground", "troughcolor", "highlightbackground")
        fg_opts = ("foreground", "activeforeground", "disabledforeground")
        for opt in bg_opts:
            if opt in opts:
                cur = opts[opt][-1]
                if isinstance(cur, str) and cur.startswith("#"):
                    new = theme.map_bg(cur)
                    if new != cur:
                        updates[opt] = new
        for opt in fg_opts:
            if opt in opts:
                cur = opts[opt][-1]
                if isinstance(cur, str) and cur.startswith("#"):
                    new = theme.map_fg(cur)
                    if new != cur:
                        updates[opt] = new
        if updates:
            try:
                w.configure(**updates)
            except Exception:
                pass
        for child in w.winfo_children():
            self._retheme(child)

    def _retheme_toolbar_icons(self):
        """工具栏按钮图片随 chip 底色切换（浅色白底 / 夜间深底）。"""
        bar = getattr(self, "_brandbar", None)
        if bar is None:
            return
        specs = [
            ("打开", "open", C_BRAND, False), ("保存", "save", C_BRAND, False),
            ("导入 Excel", "excel", C_BRAND, False),
            ("导出模板", "template", C_BRAND, False),
            ("导出 DXF", "dxf", C_ACCENT_D, True),
            ("导出 MapGIS", "dxf", C_BRAND, False),
            ("导出 PDF", "pdf", C_BRAND, False),
            ("导出 PNG", "png", C_BRAND, False),
        ]
        for child in bar.winfo_children():
            if not isinstance(child, ttk.Button):
                continue
            txt = child.cget("text")
            for label, name, color, solid in specs:
                if txt == label:
                    try:
                        child.configure(image=self._ic(name, color, chip=True,
                                                       solid=solid))
                    except Exception:
                        pass
                    break

    # ---------------------------------------------------------------- 菜单
    def _menubar(self):
        mb = tk.Menu(self, tearoff=0, bd=0, relief="flat",
                     bg=C_CARD, fg=C_TEXT, activebackground="#E4EDF6",
                     activeforeground=C_BRAND, activeborderwidth=0,
                     font=FONT)

        self._menus = {}

        def make(name, items):
            m = tk.Menu(mb, tearoff=0, bd=0, relief="flat",
                        bg=C_CARD, fg=C_TEXT, activebackground=C_ACCENT,
                        activeforeground="#FFFFFF", activeborderwidth=0,
                        font=FONT)
            for it in items:
                if it is None:
                    m.add_separator()
                    continue
                text, cmd = it[0], it[1]
                acc = it[2] if len(it) > 2 else ""
                m.add_command(label=text, command=cmd,
                              accelerator=acc)
            self._menus[name] = m
            return m

        mb.add_cascade(label="文件", underline=0, menu=make("file", [
            # 用户 2026-11-18：不再支持软件内新建工程，只支持表格导入
            ("打开工程…", self.open_project, "Ctrl+O"),
            ("保存工程", self.save_project, "Ctrl+S"),
            None,
            ("导入 Excel 数据…", self.import_excel, "Ctrl+I"),
            ("批量导入 Excel（多个钻孔）…", self.batch_import),
            ("导出 Excel 模板…", self.export_template),
            None,
            ("导出 DXF（CAD）…", self.export_dxf, "Ctrl+E"),
            ("导出 MAPGIS 文件（工程+点+线+区）…", self.export_mapgis, "Ctrl+M"),
            ("导出 PDF…", self.export_pdf, "Ctrl+P"),
            ("导出 PNG 图片…", self.export_png),
            None,
            ("批量导出（按孔号分文件夹）…", self.batch_export),
            None,
            ("退出", self.destroy, "Alt+F4"),
        ]))

        mb.add_cascade(label="编辑", underline=0, menu=make("edit", [
            ("增加分层", self.add_layer),
            ("删除选中分层", self.del_layer),
            None,
            ("增加 RQD 回次", self.add_rqd),
            ("删除选中回次", self.del_rqd),
            None,
            ("增加力学样", self.add_smp),
            ("删除选中力学样", self.del_smp),
            None,
            ("应用修改并刷新", self.apply_and_refresh, "F5"),
        ]))

        mb.add_cascade(label="视图", underline=0, menu=make("view", [
            ("放大", lambda: self.set_zoom(self.zoom * 1.25), "Ctrl+="),
            ("缩小", lambda: self.set_zoom(self.zoom / 1.25), "Ctrl+-"),
            ("实际大小 100%", lambda: self.set_zoom(1.0), "Ctrl+0"),
            ("适应宽度", self.fit_width),
            None,
            ("刷新预览", self.refresh, "F5"),
            None,
            ("夜间模式", self.toggle_theme),
        ]))

        mb.add_cascade(label="帮助", underline=0, menu=make("help", [
            ("卡密激活 / 授权信息", self.show_activation),
            ("使用说明书（PDF）", self.open_manual),
            ("使用帮助", self.show_help, "F1"),
            ("操作速查（快捷键）", self.show_help_keys),
            None,
            ("导出帮助文档（HTML）…", self.export_help),
            None,
            ("关于本软件", self.show_about),
        ]))

        self.config(menu=mb)
        self._mb = mb

    def _keys(self):
        binds = [
            # Ctrl+N 已取消：不再支持软件内新建工程（用户 2026-11-18）
            ("<Control-o>", lambda e: self.open_project()),
            ("<Control-s>", lambda e: self.save_project()),
            ("<Control-i>", lambda e: self.import_excel()),
            ("<Control-e>", lambda e: self.export_dxf()),
            ("<Control-m>", lambda e: self.export_mapgis()),
            ("<Control-p>", lambda e: self.export_pdf()),
            ("<F5>", lambda e: self.apply_and_refresh()),
            ("<F1>", lambda e: self.show_help()),
            ("<Control-equal>", lambda e: self.set_zoom(self.zoom * 1.25)),
            ("<Control-plus>", lambda e: self.set_zoom(self.zoom * 1.25)),
            ("<Control-minus>", lambda e: self.set_zoom(self.zoom / 1.25)),
            ("<Control-Key-0>", lambda e: self.set_zoom(1.0)),
        ]
        for seq, fn in binds:
            self.bind_all(seq, fn)

    # ---------------------------------------------------------------- 布局
    def _icon(self):
        _set_window_icon(self)

    def _ic(self, name, color=None, size=18, chip=False, solid=False):
        """图标按需绘制并缓存（tkinter 必须自己持有 PhotoImage 引用）"""
        color = color or C_ICON
        key = (name, color, size, chip, solid)
        if key not in self._icons:
            self._icons[key] = ImageTk.PhotoImage(
                _draw_icon(name, color, size, chip, solid), master=self)
        return self._icons[key]

    def _hair(self, parent, soft=False):
        return tk.Frame(parent, bg=C_LINE_SOFT if soft else C_LINE, height=1)

    # ---------------------------------------------------------------- 授权
    def _license_init(self):
        """云端授权：状态栏显示 + 后台心跳。

        卡密模式：进入主界面前 main.py 已校验过激活状态；这里只做
        「上报 + 显示状态 + 定时刷新授权」。心跳放后台线程，不拖慢启动。
        """
        try:
            from . import license_client as LC
        except Exception:
            return
        try:
            c = LC.client(self._license_status)
            self._license_client = c
        except Exception:
            return
        # 心跳与首次签到都放后台线程，绝不拖慢启动
        # 立即用本地缓存刷新状态栏剩余时间，不必等网络
        try:
            self._update_remain_label()
        except Exception:
            pass
        # 用户 2026-11-18：右下角卡密剩余时间精确到秒 —— 每秒走一次表
        try:
            self.after(1000, self._tick_remain_clock)
        except Exception:
            pass
        def boot():
            # 先用不带归属地查询的签到快速拿到在线/授权状态，
            # 云端标识能立刻显示；归属地单独后台上报，不拖慢界面。
            try:
                c.checkin(with_geo=False)
                self.after(0, lambda: self._sync_online_badge())
                c.start_heartbeat()
            except Exception:
                pass

        def report_geo():
            try:
                c.checkin(with_geo=True)
            except Exception:
                pass

        threading.Thread(target=boot, daemon=True).start()
        threading.Thread(target=report_geo, daemon=True).start()

    def _sync_online_badge(self):
        """按授权客户端当前联网状态统一刷新云端标识与授权灯。"""
        try:
            c = getattr(self, "_license_client", None)
            online = bool(c and getattr(c, "online", False))
            self._update_cloud_badge(online)
            if not online:
                # 未联网时授权灯也回到红色（不再用缓存冒充已授权）
                self._draw_lic_dot("#C0392B")
        except Exception:
            pass

    def _poll_cloud_badge(self):
        """定时核对联网状态：网络断开/恢复后云端标识自动隐藏/显示。"""
        try:
            self._sync_online_badge()
        except Exception:
            pass
        try:
            self.after(3000, self._poll_cloud_badge)
        except Exception:
            pass

    def _update_cloud_badge(self, online: bool):
        """按联网状态显示/隐藏「已接入云端服务器」文字标识。

        2026-11-18：授权状态圆点/「授权：xx」文字已按用户要求移除，但联网
        标识（已接入云端服务器）用户要求保留。这里只显示纯文字、不画任何圆点。
        """
        if getattr(self, "_cloud_on", None) == bool(online):
            return
        self._cloud_on = bool(online)
        holder = getattr(self, "_cloud_holder", None)
        if holder is None:
            return
        for w in list(holder.winfo_children()):
            w.destroy()
        if not online:
            return
        cloud_blue = "#1F6FB2"
        tk.Label(holder, text="已接入云端服务器", bg=C_PANEL, fg=cloud_blue,
                 font=FONT_S, anchor="w").pack(side="left")

    def _draw_lic_dot(self, color: str):
        """在右下角圆点上画指定颜色（外圈微暗描边，更像状态灯）。"""
        try:
            cv = getattr(self, "_lic_dot", None)
            if cv is None:
                return
            cv.delete("all")
            cv.create_oval(2, 2, 11, 11, fill=color, outline="",
                           tags=("dot",))
        except Exception:
            pass

    def _license_status(self, text: str):
        """后台线程回调 → 主线程更新标题栏授权后缀（线程安全）。

        2026-11-18：状态栏的「授权：xx」文字已按用户要求移除，这里只更新
        窗口标题的【已授权 / 已停用 / 离线…】后缀，并刷新右下角的卡密剩余时间。
        """
        def apply():
            try:
                # 用户 2026-11-18：授权状态写进窗口标题（…【已授权】）
                self._set_title_lic(text)
                # 状态栏右侧：卡密剩余时间（从授权客户端读取权威信息）
                if hasattr(self, "_remain_var"):
                    self._update_remain_label()
            except Exception:
                pass
        try:
            self.after(0, apply)
        except Exception:
            pass

    def _set_title_lic(self, text: str):
        """把授权状态写进窗口标题（用户 2026-11-18）：水文绘 v1.0 …【已授权】。"""
        t = str(text or "")
        if t.startswith("已授权"):
            tag = "已授权"
        elif "停用" in t:
            tag = "已停用"
        elif "离线" in t:
            tag = "离线"
        elif "过期" in t:
            tag = "已过期"
        elif "未激活" in t:
            tag = "未激活"
        else:
            return          # 网络检测中的中间态不改标题，保留上一次状态
        try:
            self.title(APP_TITLE + "【%s】" % tag)
        except Exception:
            pass

    def _tick_remain_clock(self):
        """每秒刷新右下角卡密剩余时间（精确到秒）。"""
        try:
            if hasattr(self, "_remain_var"):
                self._update_remain_label()
        except Exception:
            pass
        try:
            self.after(1000, self._tick_remain_clock)
        except Exception:
            pass

    def _update_remain_label(self):
        """刷新状态栏右侧的卡密剩余时间显示（精确到秒）+ 标题栏授权标记。"""
        try:
            c = getattr(self, "_license_client", None)
            if c is None:
                return
            info = c.license_info()
            banned = info.get("banned") == "是"
            licensed = info.get("licensed") == "是"
            plan = str(info.get("plan") or "")
            # 用户 2026-11-18：剩余时间精确到秒（服务器时间基准）
            precise = ""
            try:
                from . import license_client as _LC
                precise = _LC.remaining_precise(getattr(c, "expires_at", None),
                                                getattr(c, "plan", ""))
            except Exception:
                precise = str(info.get("remaining") or "")
            if banned:
                self._remain_var.set("卡密：已停用")
                self._remain_lbl.configure(fg="#B03A3A")
                self._draw_lic_dot("#C0392B")
                self._set_title_lic("已停用")
            elif licensed and precise:
                if precise == "永久有效":
                    self._remain_var.set("卡密：永久有效")
                else:
                    self._remain_var.set("卡密剩余：" + precise)
                self._remain_lbl.configure(fg="#188258")
                self._draw_lic_dot("#1F8A4C")
                self._set_title_lic("已授权")
            else:
                # 有卡密号但已无剩余时间 → 已过期；连卡密都没有 → 未激活
                expired = bool(getattr(c, "code", None)) and not precise
                self._remain_var.set("卡密：已过期" if expired else "卡密：未激活")
                self._remain_lbl.configure(fg="#B03A3A")
                self._draw_lic_dot("#C0392B")
                self._set_title_lic("已过期" if expired else "未激活")
        except Exception:
            pass

    def _license_recheck(self) -> bool:
        """导入/导出前复检：必须联网且有有效卡密，否则禁用。

        软件必须联网使用：断网、未激活、已过期、被停用一律拦住，
        且授权状态实时以云端为准（防改本机时间/缓存刷时长）。
        """
        c = getattr(self, "_license_client", None)
        if c is None:
            self._show_no_auth("授权模块未就绪，请重启软件后重试")
            return False
        try:
            # 2026-11-19「导入导出太慢」：用快速复检 —— 后台心跳每 5 分钟
            # 已同步过云端授权，缓存新鲜时直接放行（秒开），不再每次导出
            # 都同步等 6~10s 的云端 RPC；缓存过期才会真正联网复核。
            ok, reason = c.check_access_cached()
            if ok:
                return True
        except Exception as e:
            reason = str(e)
        from tkinter import messagebox
        if c.banned:
            title = "%s · 已停用" % APP_NAME
            msg = ("此软件已被停用，无法继续导入/导出。\n\n停用原因：%s\n\n"
                   "如需恢复，请联系软件提供方。" % (c.ban_reason or "未授权使用"))
        elif not getattr(c, "online", False) or "网络" in str(reason):
            title = "%s · 需要联网" % APP_NAME
            msg = ("本软件必须联网使用，当前无法连接云端服务器。\n\n"
                   "请检查网络连接后重试。导入/导出功能已暂时禁用。")
        else:
            title = "%s · 授权已失效" % APP_NAME
            msg = ("卡密未激活或已过期，无法继续导入/导出。\n\n"
                   "请在「帮助 → 卡密激活 / 授权信息」里查看价格详情，"
                   "联系作者获取卡密后激活。")
        messagebox.showerror(title, msg, parent=self)
        return False

    def _show_no_auth(self, detail=""):
        from tkinter import messagebox
        messagebox.showerror("%s · 未授权" % APP_NAME,
                             "导入/导出功能需要有效卡密。\n%s" % detail,
                             parent=self)

    def show_activation(self):
        """帮助菜单：打开卡密激活 / 授权信息窗口。"""
        try:
            from . import activation_ui as AU
            c = getattr(self, "_license_client", None)
            if c is None:
                from . import license_client as LC
                c = LC.client(self._license_status)
                self._license_client = c
            AU.open_window(self, c, on_success=lambda: self._on_license_changed())
        except Exception as e:
            messagebox.showerror("打开失败", str(e), parent=self)

    def _on_license_changed(self):
        """激活成功后：刷新状态栏授权与剩余时间。"""
        try:
            self._license_status("已授权")
        except Exception:
            pass

    def show_purchase(self):
        """兼容旧调用：购买界面已取消，统一转到卡密激活页（价格详情在此）。"""
        self.show_activation()

    def show_license_info(self):
        """帮助菜单：显示当前授权详情。"""
        from tkinter import messagebox
        c = getattr(self, "_license_client", None)
        if c is None:
            messagebox.showinfo("授权信息", "授权模块未加载。", parent=self)
            return
        try:
            c.checkin()
        except Exception:
            pass
        info = c.license_info()
        txt = ("套餐：%s\n卡密：%s\n到期：%s\n剩余：%s\n已授权：%s\n已停用：%s" % (
            info["plan"], info["code"], info["expires_at"],
            info["remaining"], info["licensed"], info["banned"]))
        messagebox.showinfo("授权信息", txt, parent=self)

    def _build(self):
        self._icons = {}
        self._icon()
        self._toolbar()

        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(side="top", fill="both", expand=True)

        # 工程信息栏放在【左侧】（用户 2026-11-12 要求）
        self.props = tk.Frame(body, bg=C_CARD, width=320)
        body.add(self.props, weight=0)
        self._props(self.props)

        left = ttk.Panedwindow(body, orient="vertical")
        body.add(left, weight=1)
        tbl = tk.Frame(left, bg=C_CARD)
        left.add(tbl, weight=2)
        self._tables(tbl)
        pv = tk.Frame(left, bg=C_CARD)
        left.add(pv, weight=3)
        self._preview(pv)

        self._statusbar()

    def _toolbar(self):
        bar = tk.Frame(self, bg=C_TOOLBAR, height=40)
        self._brandbar = bar
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)
        self._hair(self).pack(side="top", fill="x")

        # 用户要求：去掉"打开"左边的产品标识（软件图标 + 名称 + 版本 +
        # 分隔线），工具栏直接从"打开"开始。brandbar 变量保留供主题换肤用。

        def btn(text, cmd, icon, style="Tool.TButton", color=None, solid=False):
            b = ttk.Button(bar, width=0, text=text, command=cmd, style=style,
                           image=self._ic(icon, color, chip=True, solid=solid),
                           compound="left")
            b.pack(side="left", padx=2, pady=4)
            return b

        btn("打开", self.open_project, "open", color=C_BRAND)
        btn("保存", self.save_project, "save", color=C_BRAND)
        self._cmd_sep(bar)
        btn("导入 Excel", self.import_excel, "excel", color=C_BRAND)
        btn("导出模板", self.export_template, "template", color=C_BRAND)
        self._cmd_sep(bar)
        btn("导出 DXF", self.export_dxf, "dxf", color=C_ACCENT_D, solid=True)
        btn("导出 MapGIS", self.export_mapgis, "dxf", color=C_BRAND)
        btn("导出 PDF", self.export_pdf, "pdf", color=C_BRAND)
        btn("导出 PNG", self.export_png, "png", color=C_BRAND)

        # 夜间模式切换按钮（月亮/太阳），紧挨使用帮助左侧
        self._theme_btn = ttk.Button(
            bar, width=0, text="夜间模式" if not theme.is_dark() else "日间模式",
            style="Tool.TButton",
            image=self._ic("moon" if not theme.is_dark() else "sun",
                           C_BRAND, chip=True),
            compound="left", command=self.toggle_theme)
        self._theme_btn.pack(side="right", padx=(2, 6), pady=4)

        ttk.Button(bar, width=0, text="使用帮助", style="Tool.TButton",
                   image=self._ic("help", C_BRAND, chip=True), compound="left",
                   command=self.show_help).pack(side="right",
                                                padx=(2, 11), pady=4)

    def _cmd_sep(self, bar):
        tk.Frame(bar, bg=C_LINE, width=1).pack(side="left", fill="y",
                                               pady=9, padx=8)

    def _statusbar(self):
        self.status = tk.StringVar(value="就绪")
        wrap = tk.Frame(self, bg=C_PANEL)
        wrap.pack(side="bottom", fill="x")
        self._hair(wrap).pack(side="top", fill="x")
        row = tk.Frame(wrap, bg=C_PANEL)
        row.pack(fill="x")
        tk.Label(row, textvariable=self.status, bg=C_PANEL, fg=C_TEXT,
                 anchor="w", font=FONT_S).pack(side="left", padx=11, pady=3)
        # 卡密剩余时间（状态栏右侧常驻，精确到秒）
        self._remain_var = tk.StringVar(value="卡密：未激活")
        self._remain_lbl = tk.Label(row, textvariable=self._remain_var, bg=C_PANEL,
                                    fg="#B03A3A", anchor="e", font=FONT_S)
        self._remain_lbl.pack(side="right", padx=(2, 8), pady=3)
        # 2026-11-18：右下角授权状态圆点已移除；「已接入云端服务器」按用户
        # 最新要求恢复，但只显示纯文字（不画任何圆点/图标）。
        self._lic_dot = None
        # 云端接入标识：固定占位，联网成功时放入纯文字，断网时留空。
        self._cloud_holder = tk.Frame(row, bg=C_PANEL)
        self._cloud_holder.pack(side="right", padx=(0, 10), pady=3)
        self._cloud_on = None
        self._update_cloud_badge(False)
        # 导入 / 导出进度：转圈指示 + 文字，平时不占位，任务开始才显示
        self._plabel = tk.Label(row, text="", bg=C_PANEL, fg=C_TEXT,
                                font=FONT_S, anchor="e")

    # ---------------------------------------------------------------- 进度条
    # 2026-11-12：原来只在状态栏右侧挂一个 6px 的小蓝条，导出快的任务一闪就
    # 过去了；改成【屏幕中央浮层 + 状态栏小条】双保险，任务放后台线程、主线程
    # 每 60ms 轮询刷新。
    # 2026-11-13：浮层升级成「步骤清单」—— 正在进行的高亮、已完成的打勾、
    # 未开始的置灰，并给出「已完成 k / n 步」。步骤名见 TASK_STEPS；worker 通过
    # prog(frac, text, step=i) 上报真实阶段，界面只在 worker 真的走到该步之后
    # 才允许把它点亮，不会凭空打勾。
    def _task_begin(self, text="正在处理…", value=0.0, steps=None):
        """标准「请稍候」浮层：一个真正旋转的圆环 + 一行状态文字。

        去掉了旧的步骤清单（✓/▶/○）与状态栏进度条——那是「像模板/AI」的
        主要来源，市面软件（Office / AutoCAD）都只给一个转圈加一行说明。
        """
        try:
            self._plabel.config(text="◐  " + text)
            if not self._plabel.winfo_ismapped():
                self._plabel.pack(side="right", padx=(0, 10))
        except Exception:
            pass
        try:
            if getattr(self, "_dlg", None) is not None:
                self._dlg.destroy()
            outer = tk.Frame(self, bg="#C9D2DB")
            body = tk.Frame(outer, bg=C_CARD)
            body.pack(fill="both", expand=True, padx=1, pady=1)
            self._dlg_title = tk.Label(
                body, text=text, bg=C_CARD, fg=C_TEXT, anchor="w",
                font=("Microsoft YaHei UI", 10, "bold"))
            self._dlg_title.pack(fill="x", padx=20, pady=(16, 4))
            # 真正的旋转圆环：Canvas 画圆弧，按帧旋转，不是字符动画
            self._dlg_spin = tk.Canvas(
                body, width=48, height=48, bg=C_CARD, highlightthickness=0)
            self._dlg_spin.pack(padx=20, pady=(6, 8))
            self._dlg_now = tk.Label(
                body, text="请稍候…", bg=C_CARD, fg=C_ICON, anchor="w",
                font=("Microsoft YaHei UI", 9))
            self._dlg_now.pack(fill="x", padx=20, pady=(0, 6))
            # 百分比进度（2026-11-18 用户要求恢复）：确定性进度条 + 右侧百分比数字
            self._dlg_pct = tk.Label(
                body, text="0%", bg=C_CARD, fg=C_ACCENT,
                font=("Microsoft YaHei UI", 9, "bold"))
            self._dlg_pct.pack(fill="x", padx=20, pady=(0, 2))
            self._dlg_pb = ttk.Progressbar(
                body, orient="horizontal", mode="determinate", maximum=100)
            self._dlg_pb.pack(fill="x", padx=20, pady=(0, 16))
            self._dlg = outer
            self._spin_draw(0)
            self.update_idletasks()
            self._dlg.place(relx=0.5, rely=0.46, anchor="center",
                            width=300, height=196)
            self._dlg.lift()
            self.update_idletasks()
        except Exception:
            pass

    def _spin_draw(self, frame):
        """绘制转圈的一帧：浅灰整圈 + 深蓝旋转弧。"""
        try:
            cv = self._dlg_spin
            cv.delete("all")
            cv.create_arc((6, 6, 42, 42), start=0, extent=359.9,
                          outline="#E3E8EC", width=4, style="arc")
            start = (frame * 24) % 360
            cv.create_arc((6, 6, 42, 42), start=start, extent=105,
                          outline=C_ACCENT, width=4, style="arc")
        except Exception:
            pass

    def _task_step(self, frac, text=None, n_done=0, total=0):
        """状态文字更新（不再有百分比进度条）。"""
        try:
            if text is not None:
                self._plabel.config(text=text)
        except Exception:
            pass

    def _task_steps_update(self, steps, n_done, active, detail="", total=None):
        """把当前步骤写进转圈浮层的一行文字。"""
        total = len(steps) if total is None else total
        try:
            if active is not None and active < len(steps):
                self._dlg_now.config(text="%s" % steps[active])
                self._plabel.config(text="%d/%d %s" % (n_done, total, steps[active]))
            else:
                self._dlg_now.config(text="即将完成…")
                self._plabel.config(text="完成")
        except Exception:
            pass

    def _task_end(self):
        try:
            self._plabel.pack_forget()
        except Exception:
            pass
        try:
            if getattr(self, "_dlg", None) is not None:
                self._dlg.place_forget()
        except Exception:
            pass

    # 导入 / 导出任务本身都很快（亚秒级）。转圈只用于「让用户知道在干活」，
    # 不再人为拉长 —— 那是「导入导出很卡、软件反应迟钝」的主因。
    # 2026-11-19 用户再次反馈反应慢：把可视下限从 0.9s 收到 0.35s，
    # worker 一结束立刻收尾。功能逻辑一律不动。
    # 注意：不能拿 worker 上报的 frac 直接算进度 —— 它瞬间就到 1.0，旧实现会
    # 一开局把进度条顶到 99% 然后卡住。真实上报只用来约束「步骤点亮上限」。
    TASK_MIN_DURATION = 0.35

    def _run_task(self, title, worker, done=None, duration=None, steps=None):
        """后台线程跑耗时任务，主线程用动画驱动进度条（界面不僵、进度一直动）。

        worker(prog) —— prog(frac, text=None, step=None)，只能在 worker 里调用：
            frac 0~1；text 当前细节文字；step 该细节所属步骤序号（0 起）。
        done(ok, result_or_exc) —— 回到主线程执行，可以安全操作界面。
        steps —— 步骤名列表，浮层按它逐条显示「已完成 / 正在进行 / 待办」。
        duration —— 进度条可见时长下限（秒），给了 steps 时按步骤数自动定。
        """
        steps = list(steps or [])
        if duration is None:
            # 有步骤时给一个短暂可视时长（够逐条点亮），但不再按每步 1 秒硬拖。
            duration = (max(0.35, min(0.9, 0.18 + 0.12 * len(steps)))
                        if steps else self.TASK_MIN_DURATION)
        self._task_begin(title, 0.0, steps)
        q = queue.Queue()
        res = {"ok": False, "val": None}
        # details[步骤号] = 该步的真实细节文字。按步存而不是只留最后一条，
        # 否则 worker 一瞬间跑完时，动画还停在第 2 步、细节行却写着第 4 步的话。
        real = {"frac": 0.0, "text": "", "step": -1, "details": {}}

        class _Prog:
            """只在 worker 线程里用：往队列投消息，绝不碰 Tk 对象。"""
            def __call__(self, frac, text=None, step=None):
                q.put(("p", float(frac), text, step))

            def at(self, step, frac, text=None):
                q.put(("p", float(frac), text, step))

        prog = _Prog()

        def run():
            try:
                res["val"] = worker(prog)
                res["ok"] = True
            except Exception as e:           # noqa: BLE001
                res["val"] = e
                res["ok"] = False

        threading.Thread(target=run, daemon=True).start()
        start = time.time()

        spin = {"i": 0}

        def animate():
            # 转圈动画：每帧旋转 Canvas 圆弧，导入/导出期间一直转
            spin["i"] += 1
            self._spin_draw(spin["i"])
            while True:
                try:
                    m = q.get_nowait()
                except queue.Empty:
                    break
                if m[0] == "p":
                    _, f, txt, stp = m
                    real["frac"] = max(real["frac"], float(f))
                    # 「完成」这类收尾词不留在细节行，否则进度条才 30% 就写着完成
                    if txt and f < 0.999 and "完成" not in str(txt):
                        real["text"] = str(txt)
                        if stp is not None:
                            real["details"][int(stp)] = str(txt)
                    if stp is not None:
                        real["step"] = max(real["step"], int(stp))
            elapsed = time.time() - start
            time_frac = min(1.0, elapsed / duration)
            worker_done = res["ok"] or (res["val"] is not None and not res["ok"])
            n = len(steps)
            # 必须「worker 跑完」且「已铺满最短时长」才收尾
            if worker_done and elapsed >= duration:
                if not res["ok"] and n:
                    bad = min(max(0, real["step"]), n - 1)
                    self._task_steps_update(steps, bad, bad, str(res["val"]), n)
                    try:
                        self._dlg_now.config(
                            text="第 %d 步失败：%s" % (bad + 1, steps[bad]),
                            fg="#B03A2E")
                        self._dlg_title.config(text="操作未完成")
                        self._plabel.config(text="第 %d 步失败" % (bad + 1))
                    except Exception:
                        pass
                    self.after(700, lambda: self._finish(done, False, res["val"]))
                    return
                try:
                    self._dlg_pb["value"] = 100
                    self._dlg_pct.config(text="100%")
                except Exception:
                    pass
                self._task_step(1.0, "完成", n, n)
                if n:
                    self._task_steps_update(steps, n, None, "全部完成", n)
                self.after(220, lambda: self._finish(done, True, res["val"]))
                return
            shown = min(0.99, time_frac)
            # 百分比进度条：随时间推进平滑增长，完成后归一到 100%
            try:
                pct = int(round(shown * 100))
                self._dlg_pb["value"] = pct
                self._dlg_pct.config(text="%d%%" % pct)
            except Exception:
                pass
            if n:
                # worker 没走到那一步就不许打勾：cap 是已完成数的上限
                cap = n if worker_done else max(0, real["step"])
                n_done = min(int(shown * n), cap)
                active = n_done if n_done < n else None
                detail = real["details"].get(active, "") if active is not None else ""
                self._task_steps_update(steps, n_done, active, detail, n)
                self._task_step(shown, None, n_done, n)
            else:
                self._task_step(shown, real["text"] or title)
            self.after(60, animate)

        self.after(60, animate)

    def _finish(self, done, ok, payload):
        self._task_end()
        if done:
            done(ok, payload)

    # ---------------------------------------------------------------- 属性栏
    def _props(self, parent):
        head = tk.Frame(parent, bg=C_CARD, height=30)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text="工程信息", bg=C_CARD, fg=C_TEXT,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(
            side="left", padx=(12, 0), pady=5)
        tk.Label(head, text="改完即刷新", bg=C_CARD, fg=C_FADE,
                 font=FONT_S).pack(side="right", padx=(0, 11))
        self._hair(parent).pack(fill="x")

        # 底部动作条固定在下面，不随表单滚动
        foot = tk.Frame(parent, bg=C_PANEL)
        foot.pack(side="bottom", fill="x")
        self._hair(foot).pack(side="top", fill="x")
        ttk.Button(foot, width=0, text="应用并刷新图纸", style="Primary.TButton",
                   image=self._ic("check", C_ACCENT_D), compound="left",
                   command=self.apply_and_refresh).pack(padx=10, pady=8,
                                                        fill="x")
        tk.Label(foot, text="比例尺 1:200 时，图上每米 5mm", bg=C_PANEL,
                 fg=C_FADE, font=FONT_S).pack(anchor="w", padx=11,
                                              pady=(0, 7))

        holder = tk.Frame(parent, bg=C_CARD)
        holder.pack(fill="both", expand=True)
        canvas = tk.Canvas(holder, bg=C_CARD, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=C_CARD)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>",
                   lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(win, width=e.width))

        def _wheel(e):
            canvas.yview_scroll(int(-e.delta / 120), "units")

        canvas.bind("<Enter>",
                    lambda e: canvas.bind_all("<MouseWheel>", _wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))

        for group, fields in INFO_FIELDS:
            # 只有「基本信息」默认展开；「版式」折叠起来，属性栏才收得住
            self._section(inner, group, fields,
                          collapsed=(group != "基本信息"))

    def _section(self, parent, title, fields, collapsed=False):
        """可折叠分组：一条 27px 的分组条 + 平铺的两列网格（不做卡片边框）"""
        box = tk.Frame(parent, bg=C_CARD)
        box.pack(fill="x")

        head = tk.Frame(box, bg=C_PANEL, height=27, cursor="hand2")
        head.pack(fill="x")
        head.pack_propagate(False)
        tri = tk.Label(head, text="▸" if collapsed else "▾", bg=C_PANEL,
                       fg=C_MUTE, font=("Microsoft YaHei UI", 8))
        tri.pack(side="left", padx=(11, 5))
        name = tk.Label(head, text=title, bg=C_PANEL, fg=C_TEXT,
                        font=FONT_B, cursor="hand2")
        name.pack(side="left", pady=4)
        self._hair(box, soft=True).pack(fill="x")

        body = tk.Frame(box, bg=C_CARD, padx=11, pady=7)
        body.columnconfigure(1, weight=1)
        for r, (key, label) in enumerate(fields):
            tk.Label(body, text=label, bg=C_CARD, fg=C_MUTE, font=FONT_S,
                     anchor="w").grid(row=r, column=0, sticky="w",
                                      pady=2, padx=(0, 7))
            v = tk.StringVar()
            self.vars[key] = v
            e = ttk.Entry(body, textvariable=v)
            e.grid(row=r, column=1, sticky="ew", pady=2)
            e.bind("<Return>", lambda ev: self.apply_and_refresh())
            e.bind("<FocusOut>", lambda ev: self.apply_and_refresh(quiet=True))
            self._entries.append(e)
        if not collapsed:
            body.pack(fill="x")

        state = {"open": not collapsed}

        def toggle(_e=None):
            if state["open"]:
                body.pack_forget()
                tri.configure(text="▸")
            else:
                body.pack(fill="x")
                tri.configure(text="▾")
            state["open"] = not state["open"]

        def hover(_e, on):
            tri.configure(fg=C_TEXT if on else C_MUTE)

        for wdg in (head, tri, name):
            wdg.bind("<Button-1>", toggle)
            wdg.bind("<Enter>", lambda e: hover(e, True))
            wdg.bind("<Leave>", lambda e: hover(e, False))

    # ---------------------------------------------------------------- 数据表
    def _tables(self, parent):
        self._tab_idx = 0
        self._tab_frames = []
        self._tab_labels = []
        self._tab_lines = []

        strip = tk.Frame(parent, bg=C_CARD, height=36)
        strip.pack(fill="x")
        strip.pack_propagate(False)

        # 表格动作放右上角，随当前标签页切换（省掉整行工具栏）
        act = tk.Frame(strip, bg=C_CARD)
        act.pack(side="right", padx=(0, 9))
        self._hint = tk.StringVar(value="")
        tk.Label(act, textvariable=self._hint, bg=C_CARD, fg=C_FADE,
                 font=FONT_S).pack(side="left", padx=(0, 10))
        ttk.Button(act, width=0, text="－ 删除", style="TabMini.TButton",
                   command=self._del_cur).pack(side="left", pady=4)
        ttk.Button(act, width=0, text="＋ 增加", style="TabMini.TButton",
                   command=self._add_cur).pack(side="left", padx=(0, 3),
                                               pady=4)
        tk.Frame(strip, bg=C_LINE, width=1).pack(side="right", fill="y",
                                                 pady=8, padx=(0, 9))

        specs = [("分层数据", LAYER_COLS,
                  "双击单元格编辑 · 层厚与层底标高自动算"),
                 ("RQD 明细", RQD_COLS,
                  "只填终止深度，起始深度承接上一回次"),
                 ("力学样", SMP_COLS,
                  "编号 + 采样起始深度 + 采样终止深度，两项深度都不能为空")]
        self._tab_hints = [s[2] for s in specs]

        holder = tk.Frame(parent, bg=C_CARD)
        holder.pack(fill="both", expand=True)
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        self._hair(parent, soft=True).pack(fill="x", before=holder)

        for i, (name, cols, _h) in enumerate(specs):
            cell = tk.Frame(strip, bg=C_CARD, cursor="hand2")
            cell.pack(side="left", padx=(9, 0) if i == 0 else (0, 0))
            lab = tk.Label(cell, text=name, bg=C_CARD, fg=C_MUTE, font=FONT,
                           padx=13, pady=5, cursor="hand2")
            lab.pack()
            line = tk.Frame(cell, bg=C_CARD, height=2)
            line.pack(fill="x")

            frm = tk.Frame(holder, bg=C_CARD)
            frm.grid(row=0, column=0, sticky="nsew")
            tv = self._make_tree(frm, cols)
            setattr(self, ("tv1", "tv2", "tv3")[i], tv)

            for wdg in (cell, lab):
                wdg.bind("<Button-1>", lambda e, k=i: self._show_tab(k))
                wdg.bind("<Enter>", lambda e, k=i: self._tab_hover(k, True))
                wdg.bind("<Leave>", lambda e, k=i: self._tab_hover(k, False))
            self._tab_frames.append(frm)
            self._tab_labels.append(lab)
            self._tab_lines.append(line)

        self._show_tab(0)

    def _tab_hover(self, i, on):
        if i == self._tab_idx:
            return
        self._tab_labels[i].configure(fg="#41505E" if on else C_MUTE)

    def _show_tab(self, i):
        """切标签：文字加粗 + 2px 强调色下划线，像制图软件的工具页签"""
        self._tab_idx = i
        for k, (lab, line) in enumerate(zip(self._tab_labels,
                                            self._tab_lines)):
            on = (k == i)
            lab.configure(fg=C_TEXT if on else C_MUTE,
                          font=FONT_B if on else FONT)
            line.configure(bg=C_ACCENT if on else C_CARD)
        self._tab_frames[i].tkraise()
        self._hint.set(self._tab_hints[i])

    def _add_cur(self):
        (self.add_layer, self.add_rqd, self.add_smp)[self._tab_idx]()

    def _del_cur(self):
        (self.del_layer, self.del_rqd, self.del_smp)[self._tab_idx]()

    def _make_tree(self, parent, cols):
        wrap = tk.Frame(parent, bg=C_CARD)
        wrap.pack(fill="both", expand=True)
        tv = ttk.Treeview(wrap, columns=[c[0] for c in cols], show="headings",
                          selectmode="browse")
        # 斑马纹用略深的浅蓝灰，行间更易分辨（2026-11-20 表格美化）
        tv.tag_configure("odd", background="#F3F7FB")
        for key, title, w in cols:
            tv.heading(key, text=title)
            tv.column(key, width=w, minwidth=50,
                      anchor="w" if w > 120 else "center", stretch=False)
        ys = ttk.Scrollbar(wrap, orient="vertical", command=tv.yview)
        xs = ttk.Scrollbar(wrap, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        tv.bind("<Double-1>", lambda e: self.edit_cell(e, tv, cols))
        return tv

    def _preview(self, parent):
        head = tk.Frame(parent, bg=C_CARD, height=31)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text="图纸预览", bg=C_CARD, fg=C_TEXT,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(
            side="left", padx=(11, 8), pady=5)
        self.info_lbl = tk.StringVar(value="")
        tk.Label(head, textvariable=self.info_lbl, bg=C_CARD, fg=C_MUTE,
                 font=FONT_S).pack(side="left")
        # 页码导航：批量导入多个钻孔时「第 X / N 页」，想看哪页翻哪页
        self.page_var = tk.StringVar(value="第 1 / 1 页")
        ttk.Button(head, width=0, text="◀", style="Mini.TButton",
                   command=lambda: self.goto_page(self.page - 1)).pack(
            side="right", padx=(0, 2), pady=5)
        tk.Label(head, textvariable=self.page_var, bg=C_CARD, fg=C_TEXT,
                 font=FONT_S, width=11, anchor="center").pack(side="right", pady=5)
        ttk.Button(head, width=0, text="▶", style="Mini.TButton",
                   command=lambda: self.goto_page(self.page + 1)).pack(
            side="right", padx=(2, 11), pady=5)
        self._hair(parent).pack(fill="x")

        # 缩放控件跟着图纸走，不再占主命令条：刷新 ｜ － 100% ＋  适应宽度
        self.zoom_var = tk.StringVar(value="100%")
        ttk.Button(head, width=0, text="适应宽度", style="Mini.TButton",
                   image=self._ic("fit", C_BRAND), compound="left",
                   command=self.fit_width).pack(side="right", padx=(0, 11),
                                                pady=5)
        ttk.Button(head, width=0, text="＋", style="Mini.TButton",
                   command=lambda: self.set_zoom(self.zoom * 1.25)).pack(
            side="right", pady=5)
        tk.Label(head, textvariable=self.zoom_var, bg=C_CARD, fg=C_TEXT,
                 font=FONT_S, width=5, anchor="center").pack(side="right")
        ttk.Button(head, width=0, text="－", style="Mini.TButton",
                   command=lambda: self.set_zoom(self.zoom / 1.25)).pack(
            side="right", pady=5)
        tk.Frame(head, bg=C_LINE, width=1).pack(side="right", fill="y",
                                                pady=8, padx=(6, 8))
        ttk.Button(head, width=0, text="刷新", style="Mini.TButton",
                   image=self._ic("refresh", C_BRAND), compound="left",
                   command=self.refresh).pack(side="right", padx=(0, 10),
                                              pady=5)

        wrap = tk.Frame(parent, bg=C_CANVAS)
        wrap.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(wrap, bg=C_CANVAS, highlightthickness=0, bd=0)
        ys = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        xs = ttk.Scrollbar(wrap, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        self.canvas.bind("<Button-1>", lambda e: self.canvas.focus_set())
        # 窗口一改大小就重排一次，图纸始终在工作区里居中
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<MouseWheel>", self._on_wheel)

    # ---------------------------------------------------------------- 关于
    def show_about(self):
        """关于软件：品牌头图 + 卡片式信息，精致不花哨。"""
        dlg = tk.Toplevel(self)
        dlg.title("关于 水文绘")
        dlg.transient(self)
        dlg.resizable(False, False)
        dlg.configure(bg=theme.t("about_bg"))
        _set_window_icon(dlg)

        BRAND = "#123A5A"
        BRAND2 = "#1C527D"
        INK = "#1B2A3A"
        MUTE = "#6A7C8C"
        LINE = "#D8E2EC"
        CARD = "#FFFFFF"
        GOLD = "#B4762A"

        def F(sz=10, bold=False):
            sz = max(8, int(round(sz)))
            return ("Microsoft YaHei UI", sz, "bold" if bold else "normal")

        # ---- 顶部品牌头（深蓝渐变观感：两块相邻色 + 细金线） ----
        # 头部不写死高度：原来 height=132 + pack_propagate(False)，三行
        # 文字用 place 硬定位，高 DPI（150%/200%）下第三行小字会被底边
        # 裁掉看不见。改成 pack 自然排布，头部高度跟内容走，任何缩放
        # 比例都完整显示。
        head = tk.Frame(dlg, bg=BRAND)
        head.pack(fill="x")
        # 右侧深色块 + 底部金线只做背景装饰，先创建垫在文字下面
        tk.Frame(head, bg=BRAND2).place(relx=0.55, y=0, relwidth=0.45, relheight=1)
        tk.Frame(head, bg=GOLD, height=2).pack(side="bottom", fill="x")

        row = tk.Frame(head, bg=BRAND)
        row.pack(fill="x", padx=26, pady=22)
        try:
            im = Image.open(_res("assets", "app.png")).resize((60, 60), Image.LANCZOS)
            self._about_img = ImageTk.PhotoImage(im, master=self)
            tk.Label(row, image=self._about_img, bg=BRAND).pack(side="left")
        except Exception:
            tk.Label(row, text="◈", bg=BRAND, fg="white", font=F(34)).pack(side="left")

        txtcol = tk.Frame(row, bg=BRAND)
        txtcol.pack(side="left", padx=(18, 0))
        tk.Label(txtcol, text="水 文 绘", bg=BRAND, fg="white",
                 font=F(22, True)).pack(anchor="w")
        tk.Label(txtcol, text="水文地质 · 工程地质柱状图 CAD", bg=BRAND,
                 fg="#BFD4E6", font=F(10)).pack(anchor="w", pady=(6, 0))
        tk.Label(txtcol, text="专业出图  ·  简洁高效", bg=BRAND,
                 fg="#8FB4D4", font=F(9)).pack(anchor="w", pady=(3, 0))
        tk.Label(head, text=APP_VER, bg=BRAND2, fg="#D8E6F2",
                 font=F(9)).place(relx=1.0, x=-14, y=10, anchor="ne")

        # ---- 主体卡片 ----
        wrap = tk.Frame(dlg, bg=theme.t("about_bg"), padx=18, pady=16)
        wrap.pack(fill="both", expand=True)

        def card(parent, title):
            lf = tk.LabelFrame(parent, text="  " + title + "  ", bg=CARD, fg=BRAND,
                               font=F(10, True), padx=16, pady=12,
                               highlightbackground=LINE, highlightthickness=1)
            return lf

        info = card(wrap, "软件信息")
        info.pack(fill="x")
        rows = [("版本", APP_VER + "（单文件版 · 免安装）"),
                ("功能", "工程编录 · 分层 / RQD / 力学样 · 实时预览"),
                ("导出", "DXF · MapGIS 四文件 · PDF · PNG · Excel 模板")]
        for i, (k, v) in enumerate(rows):
            tk.Label(info, text=k, bg=CARD, fg=MUTE, font=F(9),
                     width=6, anchor="w").grid(row=i, column=0, sticky="w", pady=3)
            tk.Label(info, text=v, bg=CARD, fg=INK, font=F(9.5),
                     anchor="w", justify="left").grid(row=i, column=1, sticky="w",
                                                      pady=3, padx=(6, 0))

        author = card(wrap, "作者与支持")
        author.pack(fill="x", pady=(12, 0))
        tk.Label(author, text="作者", bg=CARD, fg=MUTE, font=F(9),
                 width=6, anchor="w").grid(row=0, column=0, sticky="w", pady=3)
        tk.Label(author, text=AUTHOR, bg=CARD, fg=INK, font=F(10, True),
                 anchor="w").grid(row=0, column=1, sticky="w", pady=3, padx=(6, 0))
        tk.Label(author, text="微信", bg=CARD, fg=MUTE, font=F(9),
                 width=6, anchor="w").grid(row=1, column=0, sticky="w", pady=3)
        wx = tk.Label(author, text=WECHAT + "  （点击复制）", bg=CARD,
                      fg="#2B6CA3", font=F(10, True), anchor="w", cursor="hand2")
        wx.grid(row=1, column=1, sticky="w", pady=3, padx=(6, 0))
        wx.bind("<Button-1>", lambda e, t=WECHAT: self._copy(t, dlg))

        tips = card(wrap, "使用提示")
        tips.pack(fill="x", pady=(12, 0))
        tk.Label(tips,
                 text="导入 / 导出功能需先激活卡密。\n"
                      "卡密咨询购买、价格详情请见「帮助 → 卡密激活 / 授权信息」。\n"
                      "使用问题、意见反馈：微信 " + WECHAT + "。",
                 bg=CARD, fg=MUTE, font=F(9), anchor="w", justify="left").pack(anchor="w")

        # ---- 底部 ----
        foot = tk.Frame(dlg, bg="#E4EBF2")
        foot.pack(fill="x")
        tk.Frame(foot, bg=LINE, height=1).pack(fill="x")
        body = tk.Frame(foot, bg="#E4EBF2")
        body.pack(fill="x", padx=18, pady=10)
        ttk.Button(body, width=9, text="使用帮助",
                   command=lambda: (dlg.destroy(), self.show_help())).pack(
            side="right", padx=(8, 0))
        ttk.Button(body, width=9, text="关闭",
                   command=dlg.destroy).pack(side="right")
        # 版权行放按钮左侧：用 pack 的填充顺序保证窄窗口下先给按钮留位，
        # 剩余宽度全部给文字，文字过长时截断省略而不是被按钮盖住。
        tk.Label(body, text="© 2026 " + AUTHOR + "  保留所有权利",
                 bg="#E4EBF2", fg=MUTE, font=F(8), anchor="w").pack(
            side="left", fill="x", expand=True)

        dlg.update_idletasks()
        w, h = dlg.winfo_width(), dlg.winfo_height()
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 3
        dlg.geometry("+%d+%d" % (max(0, x), max(0, y)))
        dlg.grab_set()

    def _copy(self, text, dlg=None):
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.status.set("微信号 %s 已复制到剪贴板" % text)
        except Exception:
            pass


    # ---------------------------------------------------------------- 帮助
    def _help_bar(self, dlg):
        """帮助窗口的顶部标题条（白底细线，不用深色横幅）

        注意：窗口标题栏已有系统软件图标，这里不再重复放 app 图标，
        否则左上角会出现两个图标；副标题也不再重复"使用帮助"字样。
        """
        head = tk.Frame(dlg, bg=C_CARD)
        head.pack(fill="x")
        tk.Label(head, text="帮助目录", bg=C_CARD, fg=C_TEXT,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(
            side="left", padx=(16, 0), pady=11)
        tk.Label(head, text="%s %s" % (APP_NAME, APP_VER), bg=C_CARD,
                 fg=C_FADE, font=FONT_S).pack(side="left", padx=(10, 0),
                                              pady=(4, 0))

    def show_help(self, section: Optional[str] = None):
        old = getattr(self, "_help", None)
        if old is not None and old.winfo_exists():
            old.deiconify()
            old.lift()
            old.focus_force()
            if section:
                self._help_goto(section)
            return

        dlg = tk.Toplevel(self)
        self._help = dlg
        dlg.title("使用帮助 · " + APP_NAME)
        dlg.configure(bg=C_CARD)
        dlg.geometry("1060x730")
        dlg.minsize(840, 540)
        _set_window_icon(dlg)

        self._help_bar(dlg)
        tk.Frame(dlg, bg=C_LINE, height=1).pack(fill="x")

        body = tk.Frame(dlg, bg=C_CARD)
        body.pack(fill="both", expand=True)

        # ---- 左：目录
        left = tk.Frame(body, bg=C_PANEL, width=182)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(left, text="目录", bg=C_PANEL, fg=C_MUTE,
                 font=FONT_B).pack(anchor="w", padx=15, pady=(13, 6))
        toc = tk.Listbox(left, bd=0, highlightthickness=0, activestyle="none",
                         bg=C_PANEL, fg=C_TEXT, font=FONT,
                         selectbackground=C_SEL, selectforeground=C_TEXT,
                         cursor="hand2", exportselection=False)
        toc.pack(fill="both", expand=True, padx=(10, 6), pady=(0, 10))
        secs = helpdoc.sections()
        for title, _blocks in secs:
            toc.insert("end", "  " + title)
        tk.Frame(body, bg=C_LINE, width=1).pack(side="left", fill="y")

        # ---- 右：正文
        right = tk.Frame(body, bg=C_CARD)
        right.pack(side="left", fill="both", expand=True)
        txt = tk.Text(right, bd=0, highlightthickness=0, wrap="word",
                      bg=C_CARD, fg=C_TEXT, font=("Microsoft YaHei UI", 9),
                      padx=26, pady=18, spacing1=2, spacing3=2,
                      cursor="arrow", insertwidth=0)
        sb = ttk.Scrollbar(right, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)

        self._help_tags(txt)
        self._help_fill(txt, secs)
        txt.configure(state="disabled")
        self._help_txt = txt

        def on_pick(_ev=None):
            sel = toc.curselection()
            if sel:
                txt.yview("sec%d" % sel[0])

        toc.bind("<<ListboxSelect>>", on_pick)
        self._help_toc = toc

        # ---- 底栏
        tk.Frame(dlg, bg=C_LINE, height=1).pack(fill="x")
        foot = tk.Frame(dlg, bg=C_PANEL)
        foot.pack(fill="x")
        ttk.Button(foot, width=0, text="关闭", command=dlg.destroy).pack(
            side="right", padx=(6, 18), pady=10)
        ttk.Button(foot, width=0, text="导出为 HTML 文档",
                   command=lambda: self.export_help(dlg)).pack(
            side="right", pady=10)
        tk.Label(foot, text="提示：F1 随时打开本帮助 · 左侧点目录跳转 · 滚轮翻页",
                 bg=C_PANEL, fg=C_FADE, font=FONT_S).pack(
            side="left", padx=16)

        dlg.protocol("WM_DELETE_WINDOW", lambda: (dlg.destroy(),
                                                  setattr(self, "_help", None)))
        dlg.bind("<Escape>", lambda e: dlg.destroy())

        dlg.update_idletasks()
        w, h = dlg.winfo_width(), dlg.winfo_height()
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        if w < 200:
            w, h = 1060, 730
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 3)
        dlg.geometry("%dx%d+%d+%d" % (w, h, x, y))

        if section:
            dlg.after(120, lambda: self._help_goto(section))
        else:
            dlg.after(60, lambda: toc.selection_set(0))

    def _help_tags(self, txt: tk.Text):
        mono = ("Consolas", 10, "bold")
        # 手册正文用 10~11pt，行距放宽 —— 阅读区字号偏小是「看不清」的主因。
        txt.tag_configure("h2", font=("Microsoft YaHei UI", 14, "bold"),
                          foreground="#26313C", spacing1=20, spacing3=14,
                          lmargin1=0, lmargin2=0)
        txt.tag_configure("h3", font=("Microsoft YaHei UI", 11, "bold"),
                          foreground=C_ACCENT_D, spacing1=13, spacing3=4,
                          lmargin1=2, lmargin2=2)
        txt.tag_configure("body", font=("Microsoft YaHei UI", 10),
                          spacing1=6, spacing3=6, lmargin1=18, lmargin2=18)
        txt.tag_configure("li", font=("Microsoft YaHei UI", 10),
                          spacing1=4, spacing3=4, lmargin1=20, lmargin2=42)
        txt.tag_configure("cell", font=("Microsoft YaHei UI", 10),
                          spacing1=5, spacing3=5, lmargin1=20, lmargin2=168,
                          tabs=("200",))
        txt.tag_configure("th", font=("Microsoft YaHei UI", 10, "bold"),
                          foreground="#1D3247", background="#E9EFF5")
        txt.tag_configure("note", font=("Microsoft YaHei UI", 10),
                          foreground="#28455F", background="#EEF5FB",
                          lmargin1=18, lmargin2=18, rmargin=18,
                          spacing1=9, spacing3=9)
        txt.tag_configure("warn", font=("Microsoft YaHei UI", 10),
                          foreground="#6B4A17", background="#FDF3E8",
                          lmargin1=18, lmargin2=18, rmargin=18,
                          spacing1=9, spacing3=9)
        txt.tag_configure("kbd", font=mono, foreground="#33475B",
                          background="#F1F5F9")

    def _help_fill(self, txt: tk.Text, secs):
        def ins(s, *tags):
            tg = []
            for t in tags:
                if isinstance(t, (tuple, list)):
                    tg.extend(t)
                elif t:
                    tg.append(t)
            txt.insert("end", s, tuple(tg))

        for i, (title, blocks) in enumerate(secs):
            txt.mark_set("sec%d" % i, "end-1c")
            txt.mark_gravity("sec%d" % i, "left")
            ins(" " + title + " ", "h2")
            ins("\n", "h2")
            for kind, val in blocks:
                if kind == "h":
                    ins(str(val) + "\n", "h3")
                elif kind == "p":
                    ins(str(val) + "\n", "body")
                elif kind == "b":
                    for x in val:
                        ins("·\u00a0" + str(x) + "\n", "li")
                elif kind == "n":
                    for n, x in enumerate(val, 1):
                        ins("%d.\u00a0%s\n" % (n, x), "li")
                elif kind == "t":
                    rows = list(val)
                    for n, r in enumerate(rows):
                        cells = list(r)
                        while len(cells) < 2:
                            cells.append("")
                        tag = "th" if n == 0 else ""
                        ins(str(cells[0]), ("cell", tag) if tag else ("cell",))
                        ins("\t" + str(cells[1]) + "\n",
                            ("cell", tag) if tag else ("cell",))
                elif kind == "k":
                    for k, d in val:
                        ins(str(k), ("cell", "kbd"))
                        ins("\t" + str(d) + "\n", ("cell",))
                elif kind == "note":
                    ins("※\u00a0" + str(val) + "\n", "note")
                elif kind == "warn":
                    ins("！\u00a0" + str(val) + "\n", "warn")
            ins("\n", "body")

    def _help_goto(self, title):
        for i, (t, _b) in enumerate(helpdoc.sections()):
            if t == title:
                try:
                    self._help_toc.selection_clear(0, "end")
                    self._help_toc.selection_set(i)
                    self._help_toc.see(i)
                    self._help_txt.yview("sec%d" % i)
                except Exception:
                    pass
                return

    def show_help_keys(self):
        self.show_help("快捷键")

    def export_help(self, parent=None):
        f = filedialog.asksaveasfilename(
            parent=parent or self,
            title="导出使用帮助文档", defaultextension=".html",
            filetypes=[("HTML 网页", "*.html"), ("纯文本", "*.txt")],
            initialfile="柱状图软件使用说明.html",
            initialdir=os.path.dirname(self._default_name("")))
        if not f:
            return
        try:
            if f.lower().endswith(".txt"):
                data = helpdoc.to_text()
                with open(f, "w", encoding="utf-8-sig") as fh:
                    fh.write(data)
            else:
                with open(f, "w", encoding="utf-8") as fh:
                    fh.write(helpdoc.to_html(self.p.title or APP_NAME))
        except Exception as e:
            messagebox.showerror("导出失败", str(e), parent=parent or self)
            return
        self.status.set(f"帮助文档已导出：{f}")
        if messagebox.askyesno("导出成功", f"帮助文档已保存：\n{f}\n\n现在打开吗？",
                               parent=parent or self):
            self._open_file(f)

    # ---------------------------------------------------------------- 说明书 PDF
    def _manual_pdf_candidates(self):
        """使用说明书 PDF 的可能位置，按优先级排列。

        1) EXE / 源码根目录：和程序放在一起，用户可直接替换更新，无需重新打包；
        2) 打包内置 assets：保证绿色版单文件始终自带一份。
        """
        name = "水文绘_使用说明书.pdf"
        if getattr(sys, "frozen", False):
            root = os.path.dirname(os.path.abspath(sys.executable))
        else:
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return [
            os.path.join(root, name),
            os.path.join(root, "output", name),
            _res("assets", name),
        ]

    def open_manual(self):
        path = None
        for c in self._manual_pdf_candidates():
            if os.path.exists(c):
                path = c
                break
        if not path:
            if messagebox.askyesno(
                    "使用说明书",
                    "没有找到随程序附带的使用说明书 PDF。\n\n"
                    "请把《水文绘_使用说明书.pdf》放到本程序同一目录后重试。\n"
                    "是否先导出一份 HTML 帮助文档？", parent=self):
                self.export_help()
            return
        self._open_file(path)
        self.status.set("已打开使用说明书：" + os.path.basename(path))

    # ---------------------------------------------------------------- 交互
    def _on_wheel(self, e):
        if e.state & 0x0004:      # Ctrl + 滚轮缩放
            self.set_zoom(self.zoom * (1.1 if e.delta > 0 else 1 / 1.1))
        else:
            self.canvas.yview_scroll(int(-e.delta / 120), "units")

    def set_zoom(self, z):
        self.zoom = max(0.2, min(2.2, z))
        self.zoom_var.set(f"{self.zoom*100:.0f}%")
        self.render()

    def fit_width(self):
        if not self.scene:
            return
        w = max(200, self.canvas.winfo_width() - 24)
        # render() 里 px = 1.9 * zoom * mm，所以缩放要按这个系数反算
        self.zoom = max(0.2, min(2.2, w / (self.scene.width * 1.9)))
        self.zoom_var.set(f"{self.zoom*100:.0f}%")
        self.render()

    # ---------------------------------------------------------------- 数据绑定
    def load_ui(self):
        p = self.p
        vals = {
            "company": p.company, "title": p.title, "hole_id": p.hole_id,
            "scale": p.scale, "final_depth": f"{p.final_depth:g}",
            "x": p.x, "y": p.y, "h": p.h, "start_date": p.start_date,
            "end_date": p.end_date, "dia_open": p.dia_open, "dip": p.dip,
            "azimuth": p.azimuth, "author": p.author, "reviewer": p.reviewer,
            "drafter": p.drafter, "chief": p.chief, "legal": p.legal,
            "drawing_no": p.drawing_no, "serial_no": p.serial_no,
            "tb_date": p.tb_date, "source": p.source,
            "paper_width": f"{p.paper_width:g}", "rqd_group": p.rqd_group,
            "rqd_axis_max": f"{p.rqd_axis_max:g}",
        }
        for k, v in vals.items():
            if k in self.vars:
                # 空态不显示任何默认值（孔号 ZK1 / 比例尺 200 之类），
                # 免得看起来像已经载入了数据
                if not self.has_data:
                    self.vars[k].set("")
                    continue
                self.vars[k].set("" if v is None else str(v))
        self.fill_tables()

    def collect_ui(self) -> Project:
        p = self.p
        for k, var in self.vars.items():
            s = var.get().strip()
            if k in ("scale",):
                try:
                    p.scale = max(10, int(float(s)))
                except Exception:
                    p.scale = 200
            elif k in ("final_depth",):
                p.final_depth = _f(s, 0.0)
            elif k in ("paper_width",):
                p.paper_width = _f(s, 280.0) or 280.0
            elif k in ("rqd_group",):
                p.rqd_group = max(1, int(_f(s, 10) or 10))
            elif k in ("rqd_axis_max",):
                p.rqd_axis_max = _f(s, 0.0)
            else:
                setattr(p, k, s)
        return p.prepare()

    def fill_tables(self):
        p = self.p.prepare()
        self.tv1.delete(*self.tv1.get_children())
        for i, l in enumerate(p.layers):
            self.tv1.insert("", "end", tags=("odd",) if i % 2 else (), values=(
                f"{l.bottom_depth:.2f}", f"{l.thickness:.2f}",
                f"{l.bottom_elev:.2f}" if _f(p.h) else "",
                l.code, l.lithology,
                (l.pattern_name or PATTERN_CN.get(l.pattern, l.pattern)),
                l.bore_dia, l.dia_from,
                l.casing, l.description, l.aquifer, l.aquifer_group,
                l.remark))
        self.tv2.delete(*self.tv2.get_children())
        for i, r in enumerate(p.rqd):
            self.tv2.insert("", "end", tags=("odd",) if i % 2 else (), values=(
                r.seq, f"{r.depth_to:.2f}",
                "" if r.value is None else f"{r.value:g}"))
        self.tv3.delete(*self.tv3.get_children())
        for i, s in enumerate(p.samples):
            self.tv3.insert("", "end", tags=("odd",) if i % 2 else (), values=(
                s.no, f"{s.depth:.2f}",
                f"{s.depth_to:.2f}" if s.depth_to else "", s.note))

    def _guard(self) -> bool:
        """没有数据就不让导出/刷新，避免生成一张空图（用户 2026-11-12 要求）。"""
        if self.has_data:
            return True
        messagebox.showinfo(
            "尚无数据",
            "还没有导入数据。\n\n请用「导入 Excel 数据…」载入填好的模板；\n"
            "没有模板可先用「文件 → 导出 Excel 模板…」导出再填。", parent=self)
        return False

    def apply_and_refresh(self, quiet=False):
        # 2026-11-19 反应慢：连续 Tab 切字段时 FocusOut 会连发，
        # 每次都重建整图太浪费。quiet（失焦/静默）走 100ms 去抖，
        # 只画最后一次；回车/点按钮等非 quiet 调用仍立即刷新。
        if quiet:
            pending = getattr(self, "_apply_pending", None)
            if pending:
                try:
                    self.after_cancel(pending)
                except Exception:
                    pass
            self._apply_pending = self.after(100, self._apply_now)
            return
        self._apply_now()

    def _apply_now(self):
        self._apply_pending = None
        self.collect_ui()
        # RQD 不录入起始深度：统一交给上一回次的终止深度承接
        for r in self.p.rqd:
            r.depth_from = 0.0
        self.fill_tables()
        self.refresh()

    # ---------------------------------------------------------------- 编辑单元格
    def edit_cell(self, event, tv, cols):
        row = tv.identify_row(event.y)
        col = tv.identify_column(event.x)
        if not row or not col:
            return
        idx = int(col[1:]) - 1
        if idx < 0 or idx >= len(cols):
            return
        key, title, _w = cols[idx]
        if tv is self.tv1 and key in ("thickness", "bottom_elev"):
            return
        if tv is self.tv1:
            items = self.p.layers
        elif tv is self.tv2:
            items = self.p.rqd
        else:
            items = self.p.samples
        pos = tv.index(row)
        if pos >= len(items):
            return
        obj = items[pos]
        cur = getattr(obj, key, "")
        cur = "" if cur is None else f"{cur:g}" if isinstance(cur, float) else str(cur)

        # ---- 分层表的四个"智能列"：花纹名称 / 描述 / 含隔水层 / 岩组划分 ----
        if tv is self.tv1 and key == "pattern":
            # 花纹名称：内置岩性花纹名称下拉，可直接输入自定义名称
            shown = obj.pattern_name or PATTERN_CN.get(obj.pattern, "")
            val = self._ask_choice(title, shown, list(PATTERN_CN.values()))
            if val is None:
                return
            obj.pattern_name = val.strip()
            obj.pattern = syslib.name_to_key(val.strip())
            # 描述为空时按花纹名称自动推荐一段（用户仍可再改）
            if not (obj.description or "").strip():
                rec = syslib.recommend_description(obj.pattern_name, obj.lithology)
                if rec:
                    obj.description = rec
            self.apply_and_refresh()
            return

        if tv is self.tv1 and key == "aquifer":
            val = self._ask_choice(title, cur, syslib.AQUIFER_OPTIONS)
            if val is None:
                return
            setattr(obj, key, val.strip())
            self.apply_and_refresh()
            return

        if tv is self.tv1 and key == "aquifer_group":
            val = self._ask_choice_multi(title, cur, syslib.AQUIFER_GROUP_OPTIONS)
            if val is None:
                return
            setattr(obj, key, val)
            self.apply_and_refresh()
            return

        if tv is self.tv1 and key == "description":
            # 推荐描述取自当前花纹名称（可为空则按需生成），用户可自由修改
            pname = obj.pattern_name or PATTERN_CN.get(obj.pattern, "")
            rec = syslib.recommend_description(pname, obj.lithology)
            val = self._ask(title, cur, multiline=True, recommend=rec)
            if val is None:
                return
            setattr(obj, key, val)
            self.apply_and_refresh()
            return

        val = self._ask(title, cur, multiline=(key in ("description", "remark",
                                                       "aquifer_group", "casing")))
        if val is None:
            return
        # 2026-11-20 用户：力学样表格里「采样起始深度 / 采样终止深度」不能为空。
        # tv3 是力学样表；这两列填了空就拦下并提示，保持原值不变。
        if tv is self.tv3 and key in ("depth", "depth_to") and not val.strip():
            messagebox.showwarning(
                "不能为空",
                "力学样的「采样起始深度」和「采样终止深度」都必须填写，不能留空。",
                parent=self)
            return
        if key in ("bottom_depth", "depth", "depth_from"):
            setattr(obj, key, _f(val, 0.0))
        elif key in ("depth_to",):
            setattr(obj, key, _f(val, 0.0) if val.strip() else None)
        elif key in ("value",):
            setattr(obj, key, _f(val, None) if val.strip() else None)
        elif key in ("seq",):
            setattr(obj, key, int(_f(val, 0)))
        else:
            setattr(obj, key, val)
        self.apply_and_refresh()

    def _ask(self, title, cur, multiline=False, recommend=None):
        dlg = tk.Toplevel(self)
        dlg.title(title)
        _set_window_icon(dlg)
        dlg.transient(self)
        dlg.grab_set()
        dlg.configure(bg=C_CARD)
        dlg.geometry("560x230" if multiline else "420x116")
        tk.Label(dlg, text=title, bg=C_CARD, fg=C_TEXT,
                 font=FONT_B).pack(anchor="w", padx=14, pady=(12, 6))
        if multiline:
            txt = tk.Text(dlg, height=6, font=FONT, wrap="word",
                          bg=C_CARD, fg=C_TEXT, relief="solid",
                          borderwidth=1, highlightthickness=0, padx=6, pady=5,
                          insertbackground=C_TEXT)
            txt.pack(fill="both", expand=True, padx=14)
            txt.insert("1.0", cur)
        else:
            var = tk.StringVar(value=cur)
            e = ttk.Entry(dlg, textvariable=var, font=FONT)
            e.pack(fill="x", padx=14, pady=2)
            e.focus_set()
            e.select_range(0, "end")
        out = {"v": None}

        def ok(ev=None):
            out["v"] = txt.get("1.0", "end").strip() if multiline else var.get()
            dlg.destroy()

        def cancel(ev=None):
            dlg.destroy()

        row = tk.Frame(dlg, bg=C_CARD)
        row.pack(fill="x", padx=14, pady=12)
        if multiline and recommend:
            def fill_recommend():
                txt.delete("1.0", "end")
                txt.insert("1.0", recommend)
            ttk.Button(row, width=0, text="按花纹填入推荐描述",
                       command=fill_recommend).pack(side="left")
        ttk.Button(row, width=0, text="确定", style="Primary.TButton",
                   command=ok).pack(side="right")
        ttk.Button(row, width=0, text="取消", command=cancel).pack(side="right", padx=6)
        dlg.bind("<Return>", ok if not multiline else lambda e: None)
        dlg.bind("<Escape>", cancel)
        self.wait_window(dlg)
        return out["v"]

    def _ask_choice(self, title, cur, choices):
        """下拉选择对话框：选项来自用户花纹库/内置数据，也可直接输入自定义值。"""
        choices = [str(c) for c in (choices or [])]
        dlg = tk.Toplevel(self)
        dlg.title(title)
        _set_window_icon(dlg)
        dlg.transient(self)
        dlg.grab_set()
        dlg.configure(bg=C_CARD)
        dlg.geometry("440x140")
        tk.Label(dlg, text=title + "（可下拉选择，也可直接输入）", bg=C_CARD,
                 fg=C_TEXT, font=FONT_B).pack(anchor="w", padx=14, pady=(12, 6))
        var = tk.StringVar(value=cur or "")
        cb = ttk.Combobox(dlg, textvariable=var, values=choices, font=FONT,
                          state="normal")
        cb.pack(fill="x", padx=14, pady=2)
        if cur and cur in choices:
            cb.current(choices.index(cur))
        cb.focus_set()
        out = {"v": None}

        def ok(ev=None):
            out["v"] = var.get()
            dlg.destroy()

        def cancel(ev=None):
            dlg.destroy()

        row = tk.Frame(dlg, bg=C_CARD)
        row.pack(fill="x", padx=14, pady=12)
        ttk.Button(row, width=0, text="确定", style="Primary.TButton",
                   command=ok).pack(side="right")
        ttk.Button(row, width=0, text="取消", command=cancel).pack(side="right", padx=6)
        dlg.bind("<Return>", ok)
        dlg.bind("<Escape>", cancel)
        self.wait_window(dlg)
        return out["v"]

    def _ask_choice_multi(self, title, cur, choices):
        """多行选项对话框：左侧列表点选（含换行的成套选项），右侧文本可改。"""
        choices = [str(c) for c in (choices or [])]
        dlg = tk.Toplevel(self)
        dlg.title(title)
        _set_window_icon(dlg)
        dlg.transient(self)
        dlg.grab_set()
        dlg.configure(bg=C_CARD)
        dlg.geometry("620x300")
        tk.Label(dlg, text=title + "（左侧点选常用项，右侧可修改）", bg=C_CARD,
                 fg=C_TEXT, font=FONT_B).pack(anchor="w", padx=14, pady=(12, 6))
        body = tk.Frame(dlg, bg=C_CARD)
        body.pack(fill="both", expand=True, padx=14)
        disp = [c.replace("\n", " / ") for c in choices]
        lb = tk.Listbox(body, height=8, font=FONT, relief="solid", borderwidth=1,
                        highlightthickness=0)
        for d in disp:
            lb.insert("end", d)
        lb.pack(side="left", fill="y")
        txt = tk.Text(body, height=8, font=FONT, wrap="word", relief="solid",
                      borderwidth=1, highlightthickness=0, padx=6, pady=5,
                      insertbackground=C_TEXT)
        txt.pack(side="left", fill="both", expand=True, padx=(8, 0))
        txt.insert("1.0", cur or "")

        def on_pick(ev=None):
            sel = lb.curselection()
            if not sel:
                return
            txt.delete("1.0", "end")
            txt.insert("1.0", choices[sel[0]])

        lb.bind("<<ListboxSelect>>", on_pick)
        out = {"v": None}

        def ok(ev=None):
            out["v"] = txt.get("1.0", "end").strip()
            dlg.destroy()

        def cancel(ev=None):
            dlg.destroy()

        row = tk.Frame(dlg, bg=C_CARD)
        row.pack(fill="x", padx=14, pady=12)
        ttk.Button(row, width=0, text="确定", style="Primary.TButton",
                   command=ok).pack(side="right")
        ttk.Button(row, width=0, text="取消", command=cancel).pack(side="right", padx=6)
        dlg.bind("<Escape>", cancel)
        self.wait_window(dlg)
        return out["v"]

    # ---------------------------------------------------------------- 行操作
    def _add(self, items, obj):
        items.append(obj)
        self.apply_and_refresh()

    def add_layer(self):
        last = self.p.layers[-1].bottom_depth if self.p.layers else 0
        self._add(self.p.layers, Layer(bottom_depth=round(last + 5, 2),
                                       lithology="", pattern="clay"))

    def del_layer(self):
        sel = self.tv1.selection()
        if not sel:
            return
        i = self.tv1.index(sel[0])
        if 0 <= i < len(self.p.layers):
            del self.p.layers[i]
            self.apply_and_refresh()

    def add_rqd(self):
        last = self.p.rqd[-1].depth_to if self.p.rqd else 0
        # 起始深度不再录入，由上一回次终止深度自动承接
        self._add(self.p.rqd, RQDItem(depth_from=0.0,
                                      depth_to=round(last + 2, 2), value=50.0))

    def del_rqd(self):
        sel = self.tv2.selection()
        if not sel:
            return
        i = self.tv2.index(sel[0])
        if 0 <= i < len(self.p.rqd):
            del self.p.rqd[i]
            self.apply_and_refresh()

    def add_smp(self):
        # 2026-11-20 用户：采样起始/终止深度都不能为空。新增即给两项默认值，
        # 起始取上一个样品的终止深度（没有则 5m），终止在起始基础上 +2m。
        last = self.p.samples[-1].depth_to if self.p.samples else None
        d0 = round(float(last), 2) if last else 5.0
        self._add(self.p.samples, Sample("Y%d" % (len(self.p.samples) + 1),
                                         d0, round(d0 + 2, 2), ""))

    def del_smp(self):
        sel = self.tv3.selection()
        if not sel:
            return
        i = self.tv3.index(sel[0])
        if 0 <= i < len(self.p.samples):
            del self.p.samples[i]
            self.apply_and_refresh()

    # ---------------------------------------------------------------- 渲染
    def _apply_data_state(self):
        """没有数据时：工程信息只读、预览区显示引导语（用户 2026-11-12 要求）。"""
        st = "normal" if self.has_data else "disabled"
        for e in self._entries:
            try:
                e.configure(state=st)
            except Exception:
                pass
        if hasattr(self, "status") and not self.has_data:
            self.status.set("尚未导入数据 —— 请「文件 → 导入 Excel 数据…」载入填好的模板")

    def _empty_state(self):
        """空白引导页：不画图框，也不预填任何示例数据。"""
        if not getattr(self, "canvas", None):
            return
        cw = max(240, self.canvas.winfo_width())
        ch = max(160, self.canvas.winfo_height())
        self.canvas.delete("all")
        self.canvas.config(scrollregion=(0, 0, cw, ch))
        P = theme.palette()
        # 灰底工作区上放一张白卡，文字才看得清
        bw, bh = 420, 132
        x0, y0 = (cw - bw) / 2.0, (ch - bh) / 2.0
        self.canvas.create_rectangle(x0 + 4, y0 + 4, x0 + bw + 4, y0 + bh + 4,
                                     fill=P["shadow"], outline="")
        self.canvas.create_rectangle(x0, y0, x0 + bw, y0 + bh,
                                     fill=P["card"], outline=P["frame"])
        self.canvas.create_text(
            cw / 2.0, y0 + 40, text="尚未导入数据",
            fill=P["text"], font=("Microsoft YaHei UI", 15, "bold"))
        self.canvas.create_text(
            cw / 2.0, y0 + 74,
            text="导入 Excel 数据后开始绘制柱状图；工程信息与数据均可修改",
            fill=P["mute"], font=("Microsoft YaHei UI", 10))
        self.canvas.create_text(
            cw / 2.0, y0 + 100,
            text="顶部命令条「导入 Excel」或 文件 → 导入 Excel 数据…",
            fill=P["fade"], font=("Microsoft YaHei UI", 9))

    def refresh(self):
        # 2026-11-18 修复「导入后工程信息栏仍然不能改」：原来只有空态分支
        # 调用 _apply_data_state()（把输入框置灰），有数据的分支从不调用，
        # 于是导入成功后输入框一直停在启动时的 disabled 状态。这里改成
        # 无论有没有数据都先同步一次输入框可用状态。
        self._apply_data_state()
        if not self.has_data:
            self.scene = None
            self.info_lbl.set("")
            self._empty_state()
            return
        try:
            self.scene = layout.build(self.p)
        except Exception as e:
            messagebox.showerror("生成失败", f"{e}", parent=self)
            return
        self.status.set(
            f"图幅 {self.scene.width:.0f} × {self.scene.height:.0f} mm  |  "
            f"比例尺 1:{self.p.scale}（10mm=2m）  |  "
            f"每米 {layout.mm_per_m(self.p.scale):g} mm  |  "
            f"图元 {len(self.scene.prims)} 个  |  孔深 {self.p.final_depth:g} m")
        self.info_lbl.set(f"{self.scene.width:.0f}×{self.scene.height:.0f} mm")
        self._sync_page_label()
        self.render()

    def _on_resize(self, _e=None):
        """画布尺寸变了就重排（去抖 120ms，拖窗口时不会反复重绘整张图）"""
        if self._pending:
            try:
                self.after_cancel(self._pending)
            except Exception:
                pass
        self._pending = self.after(120, self.render)

    def render(self):
        if not self.scene:
            self._pending = None
            self._empty_state()
            return
        self._pending = None
        ppm = max(0.38, min(4.2, 1.9 * self.zoom))
        ss = 1 if ppm * self.scene.height > 9000 else 2
        img = render_raster.render_image(self.scene, px_per_mm=ppm,
                                         supersample=ss, margin_mm=1.5)
        self._photo = ImageTk.PhotoImage(img, master=self)
        # 图纸在灰底工作区里居中摆，像 CAD 的模型空间
        cw = max(240, self.canvas.winfo_width())
        ch = max(160, self.canvas.winfo_height())
        ox = max(6, (cw - img.width) // 2)
        oy = max(6, (ch - img.height) // 2)
        self.canvas.delete("all")
        self.canvas.config(scrollregion=(0, 0, max(cw, img.width + 20),
                                         max(ch, img.height + 20)))
        # 纸张投影：偏右下 4px 的柔和灰块，让白图纸像浮在工作台上
        P = theme.palette()
        sh = 4
        self.canvas.create_rectangle(
            ox + sh, oy + sh, ox + img.width + sh, oy + img.height + sh,
            fill=P["shadow"], outline="")
        # 细边框：图纸与工作区分界清晰，不抢图面
        self.canvas.create_rectangle(ox - 1, oy - 1,
                                     ox + img.width + 1, oy + img.height + 1,
                                     outline=P["frame"], fill="")
        self.canvas.create_image(ox, oy, image=self._photo, anchor="nw")

    # ---------------------------------------------------------------- 文件
    def _default_name(self, ext):
        name = f"{self.p.hole_id or 'ZK'}_水文地质工程地质柱状图"
        return os.path.join(os.path.expanduser("~"), f"{name}{ext}")

    def new_project(self):
        """2026-11-18 起不再支持软件内新建工程，只支持表格导入。

        保留方法本体（兼容可能的旧调用点），但一律引导去导入 Excel。
        """
        messagebox.showinfo(
            "请导入表格建立工程",
            "本软件通过导入 Excel 表格建立工程，不再支持新建空白工程。\n\n"
            "先用「文件 → 导出 Excel 模板…」拿到表格，填好后\n"
            "用「文件 → 导入 Excel 数据…」导入即可；\n"
            "导入后工程信息（孔号、坐标、日期等）和数据都能在软件里直接修改。",
            parent=self)
        self.status.set("请用「导入 Excel 数据…」载入填好的模板建立工程")

    def load_demo(self):
        self.p = demo_project()
        self.has_data = True
        self.load_ui()
        self.refresh()
        self.status.set("已载入示例工程（ZK102，122.60m）")

    def open_project(self):
        f = filedialog.askopenfilename(parent=self, title="打开工程",
                                       filetypes=[("工程文件", "*.json"),
                                                  ("所有文件", "*.*")])
        if not f:
            return

        def work(prog):
            prog.at(0, 0.10, "读取工程文件…")
            prog.at(1, 0.40, "解析工程数据…")
            p = Project.load(f)
            prog.at(2, 0.85, "载入界面与图纸…")
            prog.at(2, 1.0)
            return p

        def done(ok, res):
            if not ok:
                messagebox.showerror("打开失败", str(res), parent=self)
                return
            self.p = res
            self._cur_file = f
            self.has_data = True
            self.load_ui()
            self.refresh()
            self.status.set(f"已打开：{f}")

        self._run_task("正在打开工程…", work, done,
                       steps=TASK_STEPS["open_project"])

    def save_project(self):
        f = self._cur_file or filedialog.asksaveasfilename(
            parent=self, title="保存工程", defaultextension=".json",
            filetypes=[("工程文件", "*.json")],
            initialdir=os.path.dirname(self._default_name("")))
        if not f:
            return

        def work(prog):
            prog.at(0, 0.15, "整理工程数据…")
            prog.at(1, 0.45, "写入 JSON 文件…")
            self.p.save(f)
            prog.at(2, 0.85, "校验文件…")
            prog.at(2, 1.0)
            return f

        def done(ok, res):
            if not ok:
                messagebox.showerror("保存失败", str(res), parent=self)
                return
            self._cur_file = f
            self.status.set(f"已保存：{f}")

        self._run_task("正在保存工程…", work, done,
                       steps=TASK_STEPS["save_project"])

    # -------------------------------------------------- 批量工作集 / 预览分页
    def goto_page(self, page: int):
        """预览翻页：批量导入多个钻孔时按页显示，想看哪页翻哪页。"""
        total = len(self.batch)
        if total <= 1:
            return
        self.page = max(0, min(total - 1, int(page)))
        self.p = self.batch[self.page]
        self.load_ui()
        self.refresh()

    def _sync_page_label(self):
        total = max(1, len(self.batch))
        try:
            self.page_var.set(f"第 {self.page + 1} / {total} 页")
        except Exception:
            pass

    def batch_import(self):
        """一次导入多个 Excel（每个文件一个钻孔），预览可翻页，导出按孔号分文件夹。"""
        if not self._license_recheck():
            return
        files = filedialog.askopenfilenames(
            parent=self, title="选择多个填好的 Excel（可多选）",
            filetypes=[("Excel", "*.xlsx *.xlsm")])
        if not files:
            return
        files = list(files)

        def work(prog):
            projects = []
            for i, f in enumerate(files):
                def raw(frac, text=None, _i=i):
                    base = _i / max(1, len(files))
                    prog(base + frac / max(1, len(files)),
                         f"[{_i + 1}/{len(files)}] {text or ''}", step=min(3, _i % 4))
                projects.append((f, excel_io.load(f, progress=raw)))
            return projects

        def done(ok, res):
            if not ok:
                messagebox.showerror("批量导入失败", str(res), parent=self)
                return
            self.batch_files = [f for f, _ in res]
            self.batch = [p for _, p in res]
            self.page = 0
            self.p = self.batch[0]
            self.has_data = True
            self._cur_file = self.batch_files[0]
            self.load_ui()
            self.refresh()
            self.status.set(f"已批量导入 {len(self.batch)} 个钻孔，可在预览右上角翻页")

        self._run_task(f"正在批量导入 {len(files)} 个钻孔…", work, done,
                       duration=max(0.35, min(1.0, 0.25 + 0.15 * len(files))),
                       steps=TASK_STEPS["import_excel"])

    def batch_export(self):
        """把批量工作集里的每个钻孔导出到以孔号命名的文件夹（MapGIS 四文件）。"""
        if not self._license_recheck():
            return
        if not self.batch:
            messagebox.showinfo(
                "尚无批量数据",
                "请先「批量导入 Excel」载入一个或多个钻孔，再批量导出。", parent=self)
            return
        root = filedialog.askdirectory(
            parent=self, title="选择批量导出的根目录（下面按孔号建子文件夹）",
            mustexist=False)
        if not root:
            return
        self.collect_ui()
        items = list(zip(self.batch, self.batch_files))
        scenes = []
        for p, f in items:
            try:
                scenes.append((p, f, layout.build(p)))
            except Exception as e:
                messagebox.showerror("生成失败",
                                     f"钻孔 {p.hole_id or f} 生成图形失败：{e}", parent=self)
                return

        def work(prog):
            out = []
            for i, (p, f, sc) in enumerate(scenes):
                hole = (p.hole_id or os.path.splitext(os.path.basename(f))[0]
                        or f"钻孔{i + 1}").strip().replace("/", "_").replace("\\", "_")
                folder = os.path.join(root, hole)
                os.makedirs(folder, exist_ok=True)
                res = render_mapgis.export(sc, folder, p.title, base_name=hole)
                out.append(folder)
                prog((i + 1) / len(scenes), f"已导出：{hole}", step=min(5, i % 6))
            return out

        def done(ok, res):
            if not ok:
                messagebox.showerror("批量导出失败", str(res), parent=self)
                return
            messagebox.showinfo("批量导出完成",
                                f"已导出 {len(res)} 个钻孔到：\n{root}\n\n"
                                "每个钻孔一个以孔号命名的文件夹，内含 MapGIS 四文件。",
                                parent=self)
            self.status.set(f"批量导出完成：{len(res)} 个钻孔 → {root}")

        self._run_task(f"正在批量导出 {len(scenes)} 个钻孔…", work, done,
                       duration=max(0.5, 0.22 * len(scenes)),
                       steps=TASK_STEPS["mapgis"])

    def import_excel(self):
        if not self._license_recheck():
            return
        f = filedialog.askopenfilename(
            parent=self, title="选择填好的 Excel", filetypes=[("Excel", "*.xlsx *.xlsm")])
        if not f:
            return
        def work(prog):
            # excel_io.load 自己会上报「打开工作簿…」「读取「xxx」…」等细节，
            # 这里按它给的 frac 归到 4 个步骤，细节文字原样透传到浮层。
            def raw(frac, text=None):
                if frac >= 0.995:
                    s = 3
                elif frac >= 0.90:
                    s = 2
                elif frac >= 0.10:
                    s = 1
                else:
                    s = 0
                prog(frac, text, step=s)
            return excel_io.load(f, progress=raw)

        def done(ok, res):
            if not ok:
                messagebox.showerror(
                    "导入失败",
                    f"{res}\n\n请确认使用的是本软件导出的模板。", parent=self)
                return
            self.p = res
            self.batch = [res]
            self.batch_files = [f]
            self.page = 0
            self.has_data = True
            self.load_ui()
            self.refresh()
            self.status.set(f"已导入：{os.path.basename(f)}（{len(res.layers)} 层 / "
                            f"{len(res.rqd)} 条 RQD / {len(res.samples)} 个样）")

        self._run_task("正在导入 Excel…", work, done,
                       steps=TASK_STEPS["import_excel"])

    def export_template(self):
        if not self._license_recheck():
            return
        f = filedialog.asksaveasfilename(
            parent=self, title="保存 Excel 模板", defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx")],
            initialfile=excel_io.TEMPLATE_NAME,
            initialdir=os.path.dirname(self._default_name("")))
        if not f:
            return
        # 花纹下拉用内置岩性名称（已移除用户花纹库配置）
        excel_io.PATTERN_DROPDOWN_NAMES = list(PATTERN_CN.values())
        def work(prog):
            prog.at(0, 0.05, "创建工作簿…")
            prog.at(1, 0.30, "写入表头与样式…")
            excel_io.write_template(f)
            prog.at(2, 0.80, "保存 Excel 文件…")
            prog.at(2, 1.0)
            return f

        def done(ok, res):
            if not ok:
                messagebox.showerror("生成失败", str(res), parent=self)
                return
            self.status.set(f"模板已保存：{f}")
            self._export_done(os.path.dirname(f))

        self._run_task("正在生成 Excel 模板…", work, done,
                       steps=TASK_STEPS["template"])

    def export_dxf(self):
        if not self._license_recheck():
            return
        if not self._guard():
            return
        self.collect_ui()
        self.refresh()
        f = filedialog.asksaveasfilename(
            parent=self, title="导出 DXF（AutoCAD 可打开）", defaultextension=".dxf",
            filetypes=[("DXF 图形", "*.dxf")],
            initialfile=os.path.basename(self._default_name(".dxf")),
            initialdir=os.path.dirname(self._default_name("")))
        if not f:
            return
        scene, title, scale = self.scene, self.p.title, self.p.scale

        def work(prog):
            prog.at(0, 0.05, "整理图元…")
            prog.at(1, 0.30, "写入 DXF 实体…")
            render_dxf.render(scene, f, title)
            prog.at(2, 0.85, "保存并校验 DXF…")
            prog.at(2, 1.0)
            return f

        def done(ok, res):
            if not ok:
                messagebox.showerror("导出失败", str(res), parent=self)
                return
            self.status.set(f"DXF 已导出：{f}")
            self._export_done(os.path.dirname(f))

        self._run_task("正在导出 DXF…", work, done,
                       steps=TASK_STEPS["dxf"])

    def configure_syslib(self):
        """配置本机 MapGIS 系统库 / 花纹库，并预览从花纹库读到的花纹名称。"""
        cfg = dict(self.sys_cfg)
        dlg = tk.Toplevel(self)
        dlg.title("配置 MapGIS 系统库 / 花纹库")
        _set_window_icon(dlg)
        dlg.transient(self)
        dlg.grab_set()
        dlg.configure(bg=C_CARD)
        dlg.geometry("680x560")

        head = tk.Label(dlg, text="MapGIS 系统库 / 花纹库配置", bg=C_CARD,
                        fg=C_TEXT, font=FONT_T)
        head.pack(anchor="w", padx=18, pady=(16, 4))
        tip = ("导出 MapGIS 前，请指向本机 MapGIS 6.7 的系统库目录（含 FILLGRPH.LIB 等）。\n"
               "花纹名称会优先从 FILLGRPH.txt 读取；读不到可用内置名称并手工补充。")
        tk.Label(dlg, text=tip, bg=C_CARD, fg=C_MUTE, font=FONT_S,
                 justify="left").pack(anchor="w", padx=18, pady=(0, 10))

        vars_: Dict[str, tk.StringVar] = {}
        rows = [
            ("slib_dir", "系统库目录：", "dir",
             "如 C:\\MapGIS67\\slib（含 FILLGRPH.LIB / SUBGRAPH.LIB）"),
            ("fillgrph_lib", "花纹库文件：", "file",
             "FILLGRPH.LIB（可空，通常从系统库目录自动定位）"),
            ("pattern_txt", "花纹名称表：", "file",
             "FILLGRPH.txt（可空，自动在系统库目录查找）"),
        ]

        def pick(kind, var):
            if kind == "dir":
                p = filedialog.askdirectory(parent=dlg, title="选择系统库目录")
            else:
                p = filedialog.askopenfilename(
                    parent=dlg, title="选择文件",
                    filetypes=[("MapGIS 库/文本", "*.lib *.txt"), ("所有文件", "*.*")])
            if p:
                var.set(p)
                refresh_preview()

        for key, label, kind, hint in rows:
            fr = tk.Frame(dlg, bg=C_CARD)
            fr.pack(fill="x", padx=18, pady=4)
            tk.Label(fr, text=label, bg=C_CARD, fg=C_TEXT, font=FONT,
                     width=12, anchor="w").pack(side="left")
            var = tk.StringVar(value=str(cfg.get(key) or ""))
            vars_[key] = var
            ttk.Entry(fr, textvariable=var, font=FONT_S).pack(
                side="left", fill="x", expand=True, padx=(0, 6))
            ttk.Button(fr, text="浏览…", width=8,
                       command=lambda k=kind, v=var: pick(k, v)).pack(side="left")
            tk.Label(dlg, text="    " + hint, bg=C_CARD, fg=C_FADE,
                     font=FONT_S).pack(anchor="w", padx=18)

        # 手工补充花纹名称
        fr2 = tk.Frame(dlg, bg=C_CARD)
        fr2.pack(fill="x", padx=18, pady=(10, 2))
        tk.Label(fr2, text="补充花纹名称：", bg=C_CARD, fg=C_TEXT, font=FONT,
                 width=12, anchor="w").pack(side="left")
        custom_var = tk.StringVar(value=",".join(cfg.get("custom_patterns") or []))
        ttk.Entry(fr2, textvariable=custom_var, font=FONT_S).pack(
            side="left", fill="x", expand=True)
        tk.Label(dlg, text="    多个用逗号分隔；用于花纹库没有名称表时手工补充。",
                 bg=C_CARD, fg=C_FADE, font=FONT_S).pack(anchor="w", padx=18)

        # 预览读到的花纹名称
        tk.Label(dlg, text="读取到的花纹名称（预览）：", bg=C_CARD, fg=C_TEXT,
                 font=FONT_B).pack(anchor="w", padx=18, pady=(12, 4))
        src_var = tk.StringVar(value="")
        tk.Label(dlg, textvariable=src_var, bg=C_CARD, fg=C_MUTE,
                 font=FONT_S, anchor="w").pack(fill="x", padx=18)
        listbox = tk.Listbox(dlg, height=9, font=FONT_S, relief="solid",
                             borderwidth=1, highlightthickness=0)
        listbox.pack(fill="both", expand=True, padx=18, pady=6)

        def refresh_preview():
            tmp = {
                "slib_dir": vars_["slib_dir"].get().strip(),
                "fillgrph_lib": vars_["fillgrph_lib"].get().strip(),
                "pattern_txt": vars_["pattern_txt"].get().strip(),
                "custom_patterns": [x.strip() for x in custom_var.get().replace(
                    "，", ",").split(",") if x.strip()],
            }
            names, src = syslib.read_user_pattern_names(tmp)
            src_var.set("来源：" + src + "　共 %d 项" % len(names))
            listbox.delete(0, "end")
            for n in names:
                listbox.insert("end", n)

        btnrow = tk.Frame(dlg, bg=C_CARD)
        btnrow.pack(fill="x", padx=18, pady=12)
        ttk.Button(btnrow, text="刷新预览", command=refresh_preview).pack(side="left")

        def save():
            self.sys_cfg = {
                "slib_dir": vars_["slib_dir"].get().strip(),
                "fillgrph_lib": vars_["fillgrph_lib"].get().strip(),
                "pattern_txt": vars_["pattern_txt"].get().strip(),
                "custom_patterns": [x.strip() for x in custom_var.get().replace(
                    "，", ",").split(",") if x.strip()],
            }
            path = syslib.save_config(self.sys_cfg)
            dlg.destroy()
            messagebox.showinfo("已保存",
                                "系统库 / 花纹库配置已保存：\n%s\n\n"
                                "下次导出 MapGIS 时将自动使用；表格花纹名称下拉也会同步更新。"
                                % path, parent=self)

        ttk.Button(btnrow, text="保存配置", style="Primary.TButton",
                   command=save).pack(side="right")
        ttk.Button(btnrow, text="取消", command=dlg.destroy).pack(side="right", padx=6)
        refresh_preview()

    def export_mapgis(self):
        if not self._license_recheck():
            return
        """导出 MapGIS 6.7 文件：四个文件直接写进选定文件夹（不打包）。"""
        if not self._guard():
            return
        self.collect_ui()
        self.refresh()
        hid = self.p.hole_id or "钻孔"
        d = filedialog.askdirectory(
            parent=self, title="选择导出文件夹（直接生成 mpj / wt / wl / wp 四个文件）",
            initialdir=os.path.dirname(self._default_name("")) or None,
            mustexist=False)
        if not d:
            return
        scene, title, hole = self.scene, self.p.title, self.p.hole_id

        def work(prog):
            # render_mapgis.export 按「拆解 / wt / wl / wp / mpj / 校验」六段
            # 上报 frac，这里映射到六个步骤，细节文字原样显示。
            def raw(frac, text=None):
                if frac >= 0.80:
                    s = 5
                elif frac >= 0.70:
                    s = 4
                elif frac >= 0.55:
                    s = 3
                elif frac >= 0.38:
                    s = 2
                elif frac >= 0.18:
                    s = 1
                else:
                    s = 0
                prog(frac, text, step=s)
            return render_mapgis.export(scene, d, title, base_name=hole,
                                        progress=raw)

        def done(ok, res):
            if not ok:
                messagebox.showerror("导出失败", str(res), parent=self)
                return
            self.status.set(f"MapGIS 文件已导出：{res['dir']}")
            self._export_done(res["dir"])

        self._run_task("正在导出 MapGIS…", work, done,
                       steps=TASK_STEPS["mapgis"])

    def export_pdf(self):
        if not self._license_recheck():
            return
        if not self._guard():
            return
        self.collect_ui()
        self.refresh()
        f = filedialog.asksaveasfilename(
            parent=self, title="导出 PDF", defaultextension=".pdf",
            filetypes=[("PDF", "*.pdf")],
            initialfile=os.path.basename(self._default_name(".pdf")),
            initialdir=os.path.dirname(self._default_name("")))
        if not f:
            return
        scene = self.scene

        def work(prog):
            prog.at(0, 0.02, "准备画布…")
            last = [0.0]

            def draw(frac):
                # 图元上千个，节流一下，别往队列里塞几千条消息
                if frac - last[0] >= 0.02 or frac >= 0.999:
                    last[0] = frac
                    prog(min(0.85, frac * 0.85), "绘制图面…", step=1)

            render_raster.to_pdf(scene, f, px_per_mm=10.0, progress=draw)
            prog.at(2, 0.90, "写入 PDF 文件…")
            prog.at(3, 0.96, "校验输出…")
            prog.at(3, 1.0)
            return f

        def done(ok, res):
            if not ok:
                messagebox.showerror("导出失败", str(res), parent=self)
                return
            self.status.set(f"PDF 已导出：{f}")
            self._export_done(os.path.dirname(f))

        self._run_task("正在导出 PDF…", work, done,
                       steps=TASK_STEPS["pdf"])

    def export_png(self):
        if not self._license_recheck():
            return
        if not self._guard():
            return
        self.collect_ui()
        self.refresh()
        f = filedialog.asksaveasfilename(
            parent=self, title="导出 PNG", defaultextension=".png",
            filetypes=[("PNG 图片", "*.png")],
            initialfile=os.path.basename(self._default_name(".png")),
            initialdir=os.path.dirname(self._default_name("")))
        if not f:
            return
        scene = self.scene

        def work(prog):
            prog.at(0, 0.02, "准备画布…")
            last = [0.0]

            def draw(frac):
                if frac - last[0] >= 0.02 or frac >= 0.999:
                    last[0] = frac
                    prog(min(0.85, frac * 0.85), "绘制图面…", step=1)

            render_raster.to_png(scene, f, px_per_mm=8.0, progress=draw)
            prog.at(2, 0.90, "写入 PNG 文件…")
            prog.at(3, 0.96, "校验输出…")
            prog.at(3, 1.0)
            return f

        def done(ok, res):
            if not ok:
                messagebox.showerror("导出失败", str(res), parent=self)
                return
            self.status.set(f"PNG 已导出：{f}")
            self._export_done(os.path.dirname(f))

        self._run_task("正在导出 PNG…", work, done,
                       steps=TASK_STEPS["png"])

    def _reveal(self, path):
        """打开所在文件夹（path 是文件夹就打开它，是文件就选中它）。"""
        try:
            p = os.path.normpath(path)
            if os.path.isdir(p):
                subprocess.Popen(["explorer", p])
            else:
                subprocess.Popen(["explorer", "/select,", p])
        except Exception:
            pass

    def _export_done(self, folder, parent=None):
        """导出成功提示（用户 2026-11-12 要求）。

        只有一句话 ＋ 一个「打开所在文件夹」，不再刷一屏说明文字。
        """
        win = tk.Toplevel(parent or self)
        win.title("导出成功")
        _set_window_icon(win)
        win.transient(parent or self)
        win.resizable(False, False)
        win.configure(bg=C_CARD)
        body = tk.Frame(win, bg=C_CARD, padx=26, pady=20)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="导出成功", bg=C_CARD, fg=C_TEXT,
                 font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
        tk.Label(body, text=os.path.normpath(folder), bg=C_CARD,
                 fg="#6b7280", font=("Microsoft YaHei UI", 9),
                 wraplength=420, justify="left").pack(anchor="w", pady=(8, 16))

        row = tk.Frame(body, bg=C_CARD)
        row.pack(fill="x")

        def _open():
            win.grab_release()
            win.destroy()
            self._reveal(folder)

        btn_open = ttk.Button(row, text="打开所在文件夹", command=_open)
        btn_open.pack(side="left")
        ttk.Button(row, text="关闭", command=lambda: (win.grab_release(),
                                                     win.destroy())).pack(
            side="right")
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        pw, ph = (parent or self).winfo_rootx(), (parent or self).winfo_rooty()
        sw, sh = (parent or self).winfo_width(), (parent or self).winfo_height()
        win.geometry(f"{w}x{h}+{pw + (sw - w) // 2}+{ph + (sh - h) // 3}")
        win.grab_set()
        btn_open.focus_set()
        win.bind("<Return>", lambda e: _open())
        win.bind("<Escape>", lambda e: (win.grab_release(), win.destroy()))
        return win

    def _open_file(self, path):
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception:
            pass


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
