# -*- coding: utf-8 -*-
"""软件内卡密购买界面

不跳浏览器，直接在软件里展示：套餐与时效、收款码、付款步骤、作者联系方式。
资源（收款码图片）随 EXE 一起打包，无需联网即可查看。
"""
from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

# 配色与激活窗口一致
BRAND = "#123A5A"
ACC = "#2B6CA3"
OKC = "#188258"
DANGER = "#B03A3A"
CARD = "#FFFFFF"
BG = "#F2F6FA"
LINE = "#CBD6E0"
MUTE = "#5E7082"
TEXT = "#1B2A3A"
WARM = "#A8342A"
WARM_BG = "#F6EDEA"

PHONE = "18087464520"
WECHAT = "18087464520（微信同号）"
AUTHOR = "杨了个羊"

# 套餐：名称 / 有效期 / 价格
PLANS = [
    ("三天", "3 天", "￥9.90"),
    ("一周", "1 周", "￥19.90"),
    ("一个月", "1 个月", "￥49.00"),
    ("一年", "1 年", "￥299.00"),
    ("永久", "长期有效", "￥699.00"),
]


def _font(size=10, bold=False):
    # tkinter 字号必须是整数（曾传 9.5 导致窗口打不开）；最小 9pt 保证清晰
    size = max(9, int(round(size)))
    return ("Microsoft YaHei UI", size, "bold" if bold else "normal")


def _res(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", "")
    if not base:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


class PurchaseFrame(ttk.Frame):
    def __init__(self, master, standalone: bool = False):
        super().__init__(master, style="Act.TFrame")
        self.standalone = standalone
        self._qr_img = None      # 持有 PhotoImage 引用
        self._build()

    def _build(self):
        # 顶部标题区：原生对话框风格（浅底细线，不用深色彩色横幅）
        head = tk.Frame(self, bg=CARD, height=46)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text="购买卡密", bg=CARD, fg=TEXT,
                 font=_font(13, True)).pack(side="left", padx=18, pady=10)
        tk.Label(head, text="水文绘 · 扫码付款后联系作者获取卡密", bg=CARD, fg=MUTE,
                 font=_font(9)).pack(side="left", pady=(13, 0))
        tk.Frame(self, bg=LINE, height=1).pack(fill="x")

        body = tk.Frame(self, bg=BG, padx=18, pady=12)
        body.pack(fill="both", expand=True)

        # 左右两栏。右栏不锁高度：内容有多高就占多高，作者联系方式永远显示；
        # 整窗由外层 Canvas 负责滚动（见 _scrollable），不再出现联系框被挤成 1×1。
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))
        right = tk.Frame(body, bg=BG, width=240)
        right.pack(side="right", fill="y")

        self._build_plans(left)
        self._build_steps(left)
        self._build_qr(right)
        self._build_contact(right)

        # 底部
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", side="bottom", pady=(6, 12))
        tk.Label(foot, text="卡密自激活当天开始计时 · 一卡绑定一台电脑",
                 bg=BG, fg=MUTE, font=_font(8)).pack(side="left", padx=18)
        tk.Button(foot, text="关闭", command=self._close, font=_font(9),
                  bg="#E4EDF6", fg=TEXT, relief="flat", cursor="hand2",
                  padx=14).pack(side="right", padx=18)

    def _card(self, parent, title):
        lf = tk.LabelFrame(parent, text=" " + title + " ", bg=CARD, fg=BRAND,
                           font=_font(10, True), padx=14, pady=10,
                           highlightbackground=LINE, highlightthickness=1)
        return lf

    def _build_plans(self, parent):
        box = self._card(parent, "套餐与时效")
        box.pack(fill="x")
        hdr = tk.Frame(box, bg=CARD)
        hdr.pack(fill="x")
        for text, w, anchor in (("套餐", 10, "w"), ("有效期", 12, "w"), ("价格", 8, "e")):
            tk.Label(hdr, text=text, bg=CARD, fg=MUTE, font=_font(9),
                     width=w, anchor=anchor).pack(side="left")
        tk.Frame(box, bg=LINE, height=1).pack(fill="x", pady=4)
        for name, life, price in PLANS:
            row = tk.Frame(box, bg=CARD)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=name, bg=CARD, fg=TEXT,
                     font=_font(10), width=10, anchor="w").pack(side="left")
            tk.Label(row, text=life, bg=CARD, fg=MUTE, font=_font(10),
                     width=12, anchor="w").pack(side="left")
            tk.Label(row, text=price, bg=CARD, fg=TEXT, font=_font(10),
                     width=8, anchor="e").pack(side="left")

    def _build_steps(self, parent):
        box = self._card(parent, "付款后如何拿卡密")
        box.pack(fill="both", expand=True, pady=(12, 0))
        steps = [
            "1. 扫描右侧收款码付款，并截图保存付款凭证。",
            "2. 把付款截图和所购套餐发给作者（微信同号）。",
            "3. 作者核对后发来卡密，一般几分钟内。",
            "4. 打开软件 → 帮助 → 卡密激活 → 输入卡密激活。",
        ]
        for s in steps:
            tk.Label(box, text=s, bg=CARD, fg=TEXT, font=_font(9.5),
                     anchor="w", justify="left").pack(fill="x", pady=2)

    def _build_qr(self, parent):
        box = self._card(parent, "扫码付款")
        box.pack(fill="x")
        path = _res("assets", "alipay-receive-code.jpg")
        if os.path.exists(path):
            try:
                from PIL import Image, ImageTk
                im = Image.open(path).convert("RGB")
                im.thumbnail((190, 240), Image.LANCZOS)
                self._qr_img = ImageTk.PhotoImage(im, master=self)
                tk.Label(box, image=self._qr_img, bg=CARD).pack(pady=(2, 4))
            except Exception:
                tk.Label(box, text="[收款码图片]", bg=CARD, fg=MUTE,
                         font=_font(9)).pack(pady=20)
        else:
            tk.Label(box, text="收款码图片缺失\n请联系作者", bg=CARD, fg=DANGER,
                     font=_font(9), justify="center").pack(pady=20)
        tk.Label(box, text="推荐支付宝扫码 · 支持信用卡 / 花呗",
                 bg=CARD, fg=MUTE, font=_font(8)).pack()

    def _build_contact(self, parent):
        box = tk.LabelFrame(parent, text=" 联系作者 ", bg=BRAND, fg="white",
                            font=_font(10, True), padx=12, pady=10,
                            highlightbackground=BRAND, highlightthickness=1)
        box.pack(fill="x", pady=(12, 0))
        tk.Label(box, text="付款后请联系作者获取卡密 · 作者：" + AUTHOR,
                 bg=BRAND, fg="#BFD4E6", font=_font(8.5)).pack(anchor="w")
        tk.Label(box, text=PHONE, bg=BRAND, fg="white",
                 font=_font(17, True)).pack(anchor="w", pady=3)
        tk.Label(box, text=WECHAT, bg=BRAND, fg="#BFD4E6",
                 font=_font(8.5)).pack(anchor="w")
        btnrow = tk.Frame(box, bg=BRAND)
        btnrow.pack(fill="x", pady=(10, 0))
        tk.Button(btnrow, text="复制号码", command=self._copy_phone,
                  font=_font(9, True), bg=WARM, fg="white", relief="flat",
                  cursor="hand2", padx=10).pack(side="left", fill="x", expand=True)
        tk.Button(btnrow, text="复制微信", command=self._copy_wechat,
                  font=_font(9), bg="#2E4E68", fg="white", relief="flat",
                  cursor="hand2", padx=10).pack(side="left", fill="x",
                                                expand=True, padx=(6, 0))

    def _to_clipboard(self, text: str, tip: str):
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
            messagebox.showinfo("已复制", tip, parent=self)
        except Exception:
            messagebox.showinfo("请手动复制", text, parent=self)

    def _copy_phone(self):
        self._to_clipboard(PHONE, "手机号已复制：" + PHONE + "\n可直接粘贴到微信添加好友。")

    def _copy_wechat(self):
        self._to_clipboard(PHONE, "微信号已复制：" + PHONE)

    def _close(self):
        top = self.winfo_toplevel()
        try:
            top.destroy()
        except Exception:
            pass


def _scrollable(master):
    """返回 (容器, 内容帧)：内容超出窗口时可鼠标滚轮上下滑动。"""
    from tkinter import ttk as _ttk
    cv = tk.Canvas(master, bg=BG, highlightthickness=0, bd=0)
    sb = _ttk.Scrollbar(master, orient="vertical", command=cv.yview)
    cv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    cv.pack(side="left", fill="both", expand=True)
    inner = tk.Frame(cv, bg=BG)
    win = cv.create_window((0, 0), window=inner, anchor="nw")
    def _cfg(_e=None):
        cv.configure(scrollregion=cv.bbox("all"))
        cv.itemconfig(win, width=cv.winfo_width())
    inner.bind("<Configure>", _cfg)
    cv.bind("<Configure>", _cfg)
    def _wheel(e):
        cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"
    # 只绑定到本窗口的画布，不用 bind_all（会抢走其它窗口/表格的滚轮）
    cv.bind("<MouseWheel>", _wheel)
    inner.bind("<MouseWheel>", _wheel)
    return cv, inner


def open_window(parent=None, standalone: bool = False):
    """打开软件内购买窗口（内容超出时可滚轮滑动）。

    standalone=True 时创建独立根窗口（用于启动门禁阶段），
    否则创建 Toplevel 挂在 parent 下。
    """
    if standalone or parent is None:
        root = tk.Tk()
        root.title("水文绘 · 购买卡密")
        root.geometry("800x620")
        root.resizable(True, True)
        root.configure(bg=BG)
        try:
            from .ui import _set_window_icon
            _set_window_icon(root)
        except Exception:
            pass
        _cv, inner = _scrollable(root)
        frame = PurchaseFrame(inner, standalone=True)
        frame.pack(fill="both", expand=True)
        root.mainloop()
        return None

    dlg = tk.Toplevel(parent)
    dlg.title("水文绘 · 购买卡密")
    dlg.geometry("800x620")
    dlg.resizable(True, True)
    dlg.transient(parent)
    dlg.configure(bg=BG)
    try:
        from .ui import _set_window_icon
        _set_window_icon(dlg)
    except Exception:
        pass
    _cv, inner = _scrollable(dlg)
    frame = PurchaseFrame(inner)
    frame.pack(fill="both", expand=True)
    return dlg
