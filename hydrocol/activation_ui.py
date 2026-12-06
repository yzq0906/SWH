# -*- coding: utf-8 -*-
"""卡密激活窗口

两种用法：
  1. 启动门禁（主窗口还没创建）：run_gate(client) —— 独立 Tk 根窗口，
     激活成功返回 True，用户关闭/失败返回 False；
  2. 软件内打开（帮助菜单）：open_window(parent, client, on_success) —— Toplevel。

界面内容：当前授权状态 / 卡密输入 / 激活按钮 / 购买入口（链接+二维码）/
机器码（发给客服用）/ 状态刷新。网络操作放后台线程，不卡界面。
"""
from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, Optional

from . import license_client as LC

# 配色（与主界面一致）
BRAND = "#123A5A"
ACC = "#2B6CA3"
OKC = "#188258"
WARN = "#B4762A"
DANGER = "#B03A3A"
CARD = "#FFFFFF"
BG = "#F2F6FA"
LINE = "#CBD6E0"
MUTE = "#5E7082"
TEXT = "#1B2A3A"
WARM_C = "#A8342A"

# 作者联系方式与套餐（与原购买界面一致；2026-11-18 购买界面取消，全部并入本页）
AUTHOR = "杨了个羊"
WECHAT = "18087464520（微信同号）"
PLANS = [
    ("三天", "3 天", "￥9.90"),
    ("一周", "1 周", "￥19.90"),
    ("一个月", "1 个月", "￥49.00"),
    ("一年", "1 年", "￥299.00"),
    ("永久", "长期有效", "￥699.00"),
]


def _font(size=10, bold=False):
    # 最小 9pt：低于 9 的中文在 100% 缩放下也显得细弱发虚
    size = max(9, int(round(size)))
    return ("Microsoft YaHei UI", size, "bold" if bold else "normal")


class ActivationFrame(ttk.Frame):
    """激活界面主体，可放进根窗口或 Toplevel。"""

    def __init__(self, master, client: LC.LicenseClient,
                 on_success: Optional[Callable[[], None]] = None,
                 standalone: bool = False):
        super().__init__(master, style="Act.TFrame")
        self.client = client
        self.on_success = on_success
        self.standalone = standalone
        self._build()

    def _build(self):
        # ---- 顶部标题区：原生对话框风格（浅底细线，不用深色彩色横幅） ----
        head = tk.Frame(self, bg=CARD, height=46)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text="卡密激活", bg=CARD, fg=TEXT,
                 font=_font(13, True)).pack(side="left", padx=18, pady=10)
        tk.Label(head, text="水文绘 · 请输入卡密以使用导入和导出功能",
                 bg=CARD, fg=MUTE, font=_font(9)).pack(side="left", pady=(13, 0))
        tk.Frame(self, bg=LINE, height=1).pack(fill="x")

        # 外层 Canvas 让整窗内容超出时可滚轮滑动（价格表+联系方式内容较多）
        body = self._scrollable_body()
        # body 是放进 Canvas 的内容帧
        self._body = body

        # ---- 授权状态卡 ----
        st = tk.LabelFrame(body, text=" 当前授权状态 ", bg=CARD, fg=BRAND,
                           font=_font(10, True), padx=14, pady=10,
                           highlightbackground=LINE, highlightthickness=1)
        st.pack(fill="x")
        self.var_state = tk.StringVar(value="检测中…")
        self.var_detail = tk.StringVar(value="")
        self.lbl_state = tk.Label(st, textvariable=self.var_state, bg=CARD, fg=TEXT,
                                  font=_font(12, True), anchor="w")
        self.lbl_state.pack(fill="x")
        # 剩余时间（单独一行醒目显示）
        self.var_remain = tk.StringVar(value="")
        tk.Label(st, textvariable=self.var_remain, bg=CARD, fg=OKC,
                 font=_font(11, True), anchor="w").pack(fill="x", pady=(2, 0))
        tk.Label(st, textvariable=self.var_detail, bg=CARD, fg=MUTE,
                 font=_font(9), anchor="w", justify="left").pack(fill="x", pady=(4, 0))
        tk.Button(st, text="刷新状态", command=self._refresh, font=_font(9),
                  relief="flat", bg="#E8F0F7", fg=BRAND, cursor="hand2").pack(
                     anchor="e", pady=(6, 0))

        # ---- 卡密输入 ----
        card = tk.LabelFrame(body, text=" 输入卡密激活 ", bg=CARD, fg=BRAND,
                             font=_font(10, True), padx=14, pady=12,
                             highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="x", pady=(12, 0))
        tk.Label(card, text="卡密格式：SW-XXXX-XXXX-XXXX（不区分大小写）",
                 bg=CARD, fg=MUTE, font=_font(9)).pack(anchor="w")
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        self.var_code = tk.StringVar()
        ent = tk.Entry(row, textvariable=self.var_code, font=_font(12),
                       width=26, relief="solid", bd=1)
        ent.pack(side="left", fill="x", expand=True, ipady=5)
        ent.focus_set()
        self.btn_act = tk.Button(row, text="激 活", command=self._activate,
                                 font=_font(11, True), bg=ACC, fg="white",
                                 activebackground=BRAND, activeforeground="white",
                                 relief="flat", cursor="hand2", width=9)
        self.btn_act.pack(side="left", padx=(8, 0), ipady=5)
        ent.bind("<Return>", lambda e: self._activate())

        # ---- 价格详情（原购买界面内容并入激活界面） ----
        price = tk.LabelFrame(body, text=" 价格详情 ", bg=CARD, fg=BRAND,
                              font=_font(10, True), padx=14, pady=10,
                              highlightbackground=LINE, highlightthickness=1)
        price.pack(fill="x", pady=(12, 0))
        hdr = tk.Frame(price, bg=CARD)
        hdr.pack(fill="x")
        for text, w, anchor in (("套餐", 12, "w"), ("有效期", 14, "w"),
                                ("价格", 10, "e")):
            tk.Label(hdr, text=text, bg=CARD, fg=MUTE, font=_font(9, True),
                     width=w, anchor=anchor).pack(side="left")
        tk.Frame(price, bg=LINE, height=1).pack(fill="x", pady=3)
        for name, life, cost in self._plans():
            row = tk.Frame(price, bg=CARD)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=name, bg=CARD, fg=TEXT, font=_font(9.5),
                     width=12, anchor="w").pack(side="left")
            tk.Label(row, text=life, bg=CARD, fg=MUTE, font=_font(9.5),
                     width=14, anchor="w").pack(side="left")
            tk.Label(row, text=cost, bg=CARD, fg=WARM_C, font=_font(9.5, True),
                     width=10, anchor="e").pack(side="left")
        tk.Label(price, text="卡密自激活当天开始计时 · 一卡绑定一台电脑",
                 bg=CARD, fg=MUTE, font=_font(8)).pack(anchor="w", pady=(6, 0))

        # ---- 卡密咨询购买：联系作者 ----
        contact = tk.LabelFrame(body, text=" 卡密咨询购买 ", bg=CARD, fg=BRAND,
                                font=_font(10, True), padx=14, pady=10,
                                highlightbackground=LINE, highlightthickness=1)
        contact.pack(fill="x", pady=(12, 0))
        tk.Label(contact, text="卡密咨询购买联系作者", bg=CARD, fg=TEXT,
                 font=_font(10, True)).pack(anchor="w")
        tk.Label(contact, text="作者：%s    电话 / 微信：%s" % (AUTHOR, WECHAT),
                 bg=CARD, fg=BRAND, font=_font(9.5)).pack(anchor="w", pady=(5, 0))
        brow = tk.Frame(contact, bg=CARD)
        brow.pack(fill="x", pady=(8, 0))
        tk.Button(brow, text="复制联系方式", command=self._copy_contact,
                  font=_font(9), bg="#E9F0F6", fg=BRAND,
                  activebackground="#D8E4EE", activeforeground=BRAND,
                  relief="flat", cursor="hand2", padx=12,
                  highlightbackground=LINE, highlightthickness=1).pack(side="left")
        tk.Label(contact, text="拿到卡密后粘贴到上方输入框，点击「激活」。",
                 bg=CARD, fg=MUTE, font=_font(9)).pack(anchor="w", pady=(6, 0))

        # ---- 底部：机器码 + 进入/退出 ----
        # 机器码内部要跑 ipconfig /all（可达数秒），放后台线程算，
        # 先显示占位，算好再回填，避免激活窗「打开很慢 / 卡一下」。
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", side="bottom", pady=(8, 12))
        self._mid_var = tk.StringVar(value="机器码：读取中…")
        tk.Label(foot, textvariable=self._mid_var,
                 bg=BG, fg=MUTE, font=_font(8)).pack(side="left", padx=20)

        def _load_mid():
            try:
                mid = LC.machine_id()
            except Exception:
                mid = "—"
            def apply():
                try:
                    self._mid_var.set("机器码：" + mid + "（联系客服时请提供）")
                except Exception:
                    pass
            try:
                self.after(0, apply)
            except Exception:
                pass
        threading.Thread(target=_load_mid, daemon=True).start()
        if self.standalone:
            tk.Button(foot, text="退出软件", command=self.master.destroy,
                      font=_font(9), bg="#E4EDF6", fg=TEXT, relief="flat",
                      cursor="hand2").pack(side="right", padx=20)

        self._refresh()

    @staticmethod
    def _plans():
        """套餐价格表（与原购买界面一致）。"""
        return PLANS

    def _copy_contact(self):
        """复制作者联系方式到剪贴板。"""
        text = "%s %s" % (AUTHOR, WECHAT)
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
            messagebox.showinfo("已复制",
                                "联系方式已复制：\n" + text, parent=self)
        except Exception:
            messagebox.showinfo("请手动复制", text, parent=self)

    def _scrollable_body(self):
        """返回可滚轮滑动的内容帧，赋给 self 上的变量以免被回收。"""
        cv = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=BG, padx=18, pady=12)
        win = cv.create_window((0, 0), window=inner, anchor="nw")

        def _cfg(_e=None):
            try:
                cv.configure(scrollregion=cv.bbox("all"))
                cv.itemconfig(win, width=cv.winfo_width())
            except Exception:
                pass

        inner.bind("<Configure>", _cfg)
        cv.bind("<Configure>", _cfg)

        def _wheel(e):
            cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
            return "break"

        cv.bind("<MouseWheel>", _wheel)
        inner.bind("<MouseWheel>", _wheel)
        self._act_cv = cv
        return inner

    def _refresh(self):
        """从客户端当前状态刷新授权显示。"""
        try:
            info = self.client.license_info()
        except Exception:
            info = {}
        licensed = info.get("licensed") == "是"
        banned = info.get("banned") == "否" and False or info.get("banned") == "是"
        self.var_remain.set("")
        if banned:
            self.var_state.set("已停用")
            self.lbl_state.configure(fg=DANGER)
            self.var_detail.set("停用原因：" + str(info.get("ban_reason") or "—")
                                + "\n请联系软件提供方。")
        elif licensed:
            self.var_state.set("已授权")
            self.lbl_state.configure(fg=OKC)
            remain = str(info.get("remaining") or "")
            if remain:
                self.var_remain.set("卡密剩余：" + remain
                                    + ("（长期有效）" if remain == "永久有效" else ""))
            self.var_detail.set("套餐：%s    到期：%s    卡密：%s" % (
                info.get("plan", "—"), info.get("expires_at", "—"),
                self._mask_code(info.get("code", "—"))))
        else:
            self.var_state.set("未激活 / 已过期")
            self.lbl_state.configure(fg=WARN)
            self.var_detail.set("请按下方价格详情联系作者获取卡密，再输入激活。")

    @staticmethod
    def _mask_code(code: str) -> str:
        code = str(code or "")
        if len(code) >= 12:
            return code[:7] + "****" + code[-4:]
        return code

    def _activate(self):
        code = self.var_code.get().strip()
        if not code:
            messagebox.showwarning("提示", "请输入卡密", parent=self)
            return
        self.btn_act.configure(state="disabled", text="激活中…")
        self.update_idletasks()

        def work():
            try:
                ok, msg = self.client.activate(code)
            except Exception as e:
                ok, msg = False, "激活失败：%s" % e
            self.after(0, lambda: self._activated(ok, msg))

        threading.Thread(target=work, daemon=True).start()

    def _activated(self, ok: bool, msg: str):
        self.btn_act.configure(state="normal", text="激 活")
        if ok:
            messagebox.showinfo("激活成功", "卡密激活成功！\n" + msg, parent=self)
            self.var_code.set("")
            self._refresh()
            if self.on_success:
                try:
                    self.on_success()
                except Exception:
                    pass
        else:
            messagebox.showerror("激活失败", msg, parent=self)


def _mousewheel_walk(widget):
    """让本窗口内所有控件都能滚轮滑动，且不影响其它窗口。

    Tk 的绑定不冒泡，所以对该窗口树里的每个控件单独绑定；滚动时向上找
    最近的可滚动容器。绝不用 bind_all —— 那会抢走主界面表格的滚轮。
    """
    def on_wheel(event):
        cur = event.widget
        while cur is not None:
            if isinstance(cur, (tk.Canvas, tk.Text, tk.Listbox, ttk.Treeview)):
                try:
                    cur.yview_scroll(-1 if event.delta > 0 else 1, "units")
                    return "break"
                except Exception:
                    pass
            cur = getattr(cur, "master", None)

    def bind_tree(w):
        try:
            w.bind("<MouseWheel>", on_wheel)
        except Exception:
            pass
        for c in w.winfo_children():
            bind_tree(c)

    widget.after(50, lambda: bind_tree(widget))


def open_window(parent, client: LC.LicenseClient,
                on_success: Optional[Callable[[], None]] = None,
                standalone: bool = False):
    """打开激活窗口：parent 存在时是 Toplevel；parent=None 时独立根窗口。

    standalone=True 用于首次启动引导（无主窗口可挂）。
    """
    if parent is None or standalone:
        root = tk.Tk()
        root.title("水文绘 · 卡密激活")
        root.geometry("660x760")
        root.resizable(True, True)
        root.configure(bg=BG)
        try:
            from .ui import _set_window_icon
            _set_window_icon(root)
        except Exception:
            pass
        frame = ActivationFrame(root, client, on_success=on_success,
                                standalone=True)
        frame.pack(fill="both", expand=True)
        _mousewheel_walk(root)
        return root
    dlg = tk.Toplevel(parent)
    dlg.title("水文绘 · 卡密激活")
    dlg.geometry("660x760")
    dlg.resizable(True, True)
    dlg.transient(parent)
    dlg.configure(bg=BG)
    try:
        from .ui import _set_window_icon
        _set_window_icon(dlg)
    except Exception:
        pass
    frame = ActivationFrame(dlg, client, on_success=on_success)
    frame.pack(fill="both", expand=True)
    _mousewheel_walk(dlg)
    return dlg


def run_gate(client: LC.LicenseClient) -> bool:
    """启动门禁：独立运行激活窗口，激活成功返回 True。"""
    result = {"ok": False}
    root = tk.Tk()
    root.title("水文绘 · 卡密激活")
    root.geometry("560x540")
    root.resizable(False, False)
    root.configure(bg=BG)
    try:
        from .ui import _set_window_icon
        _set_window_icon(root)
    except Exception:
        pass

    def on_ok():
        result["ok"] = True
        root.quit()

    frame = ActivationFrame(root, client, on_success=on_ok, standalone=True)
    frame.pack(fill="both", expand=True)
    # 若已授权（例如断网用缓存），也允许进入：给个「进入软件」按钮
    if frame.client.license_info().get("licensed") == "是":
        tk.Button(frame, text="进入软件", command=on_ok, font=_font(10, True),
                  bg=OKC, fg="white", relief="flat", cursor="hand2",
                  padx=18).pack(side="bottom", pady=(0, 6))

    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass
    return result["ok"]
