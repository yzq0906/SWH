# -*- coding: utf-8 -*-
"""水文绘后台端 · 手机端启动器

打包成独立 EXE（HydroColumnAdminMobile.spec → 水文绘后台端手机版.exe）：
  · 启动本地 Web 服务（admin_mobile/server.py，账号 admin / 密码与后台一致）；
  · 弹出窗口显示手机访问地址（电脑和手机连同一 Wi-Fi，手机浏览器打开）；
  · 「打开管理页」直接在电脑浏览器里打开，「复制地址」方便发给手机。
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import webbrowser

# Windows 任务栏图标统一（与主程序同一做法，须在窗口创建前设置）
if sys.platform == "win32":
    try:
        import ctypes as _ctypes
        try:
            _ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                _ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        _ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "HydroColumnCAD.HydroCol.AdminMobile.1")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from admin_mobile import server as srv        # noqa: E402

INK = "#162D4A"
ACC = "#1E5E9E"
BG = "#F5F7FA"
CARD = "#FFFFFF"
LINE = "#DCE3EB"
MUTE = "#5F6E7C"
OKC = "#188258"

ICON_IMG = None


def _set_window_icon(win) -> None:
    global ICON_IMG
    try:
        from PIL import Image, ImageTk
        base = getattr(sys, "_MEIPASS",
                       os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        png = os.path.join(base, "assets", "app.png")
        im = Image.open(png).resize((64, 64), Image.LANCZOS)
        ICON_IMG = ImageTk.PhotoImage(im, master=win)
        win.iconphoto(True, ICON_IMG)
    except Exception:
        pass


def _lan_ip() -> str:
    """取本机局域网 IP（手机访问用）；取不到就回退本机回环。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.5)
        s.connect(("223.5.5.5", 80))          # 不发数据，只为选路由
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def start_server():
    """在 8000..8010 里挑一个空闲端口起服务，返回 (端口, 线程, 失败原因)。"""
    for port in range(8000, 8011):
        try:
            httpd = srv.ThreadingHTTPServer(("0.0.0.0", port), srv.Handler)
        except OSError:
            continue
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        return port, t, None
    return None, None, "8000~8010 端口都被占用"


def main():
    import tkinter as tk
    from tkinter import ttk

    port, _t, err = start_server()

    win = tk.Tk()
    win.title("水文绘后台端 · 手机端")
    win.geometry("560x420")
    win.minsize(520, 380)
    win.configure(bg=BG)
    win.resizable(False, False)
    _set_window_icon(win)

    # ---- 品牌头 ----
    head = tk.Frame(win, bg=INK)
    head.pack(fill="x")
    tk.Label(head, text="水文绘后台端 · 手机端", bg=INK, fg="#FFFFFF",
             font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=20, pady=(14, 2))
    tk.Label(head, text="手机浏览器管理 · 与电脑端数据统一", bg=INK, fg="#BBD3EA",
             font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=20, pady=(0, 12))

    body = tk.Frame(win, bg=BG)
    body.pack(fill="both", expand=True, padx=20, pady=16)

    if err:
        card = tk.Frame(body, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="x", pady=(0, 12))
        tk.Label(card, text="服务启动失败：" + err, bg=CARD, fg="#B03A3A",
                 font=("Microsoft YaHei UI", 11)).pack(anchor="w", padx=16, pady=16)
    else:
        url = "http://%s:%d" % (_lan_ip(), port)
        local = "http://localhost:%d" % port

        # ---- 访问地址卡片 ----
        card = tk.Frame(body, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="x", pady=(0, 12))
        tk.Label(card, text="手机访问地址", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=16, pady=(12, 2))
        tk.Label(card, text=url, bg=CARD, fg=ACC,
                 font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w", padx=16)
        tk.Label(card, text="电脑和手机连同一个 Wi-Fi / 热点，手机浏览器打开上面这个地址；\n"
                            "电脑上也可以用 " + local,
                 bg=CARD, fg=MUTE, justify="left",
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=16, pady=(6, 4))
        row = tk.Frame(card, bg=CARD)
        row.pack(anchor="w", padx=16, pady=(2, 12))

        def copy_url():
            win.clipboard_clear()
            win.clipboard_append(url)
            msg.set("已复制手机访问地址：" + url)

        tk.Button(row, text="复制地址", command=copy_url, bg=ACC, fg="#FFFFFF",
                  activebackground=INK, activeforeground="#FFFFFF", relief="flat",
                  font=("Microsoft YaHei UI", 10), padx=14, pady=4).pack(side="left")
        tk.Button(row, text="打开管理页", command=lambda: webbrowser.open(local),
                  bg="#FFFFFF", fg=ACC, activebackground=ACC, activeforeground="#FFFFFF",
                  relief="flat", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 10), padx=14, pady=4).pack(side="left", padx=8)

        # ---- 登录信息卡片 ----
        card2 = tk.Frame(body, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        card2.pack(fill="x", pady=(0, 12))
        tk.Label(card2, text="登录账号", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=16, pady=(12, 2))
        pw = "已设置（与电脑端后台一致）" if srv.ADMIN_PASSWORD else "未设置（请在 config.json 配置）"
        tk.Label(card2, text="账号  %s        密码  %s" % (srv.ADMIN_USERNAME, pw),
                 bg=CARD, fg=INK, font=("Microsoft YaHei UI", 11, "bold")
                 ).pack(anchor="w", padx=16, pady=(0, 4))
        tk.Label(card2, text="服务在本机运行，数据仍读写云端授权库；关掉本窗口即停止服务。",
                 bg=CARD, fg=MUTE, font=("Microsoft YaHei UI", 9)
                 ).pack(anchor="w", padx=16, pady=(2, 12))

    msg = tk.StringVar(value="服务运行中" if not err else "服务未运行")
    bar = tk.Frame(win, bg=BG)
    bar.pack(fill="x", side="bottom", padx=20, pady=(0, 14))
    tk.Label(bar, textvariable=msg, bg=BG, fg=OKC if not err else "#B03A3A",
             font=("Microsoft YaHei UI", 10)).pack(side="left")
    ttk.Button(bar, text="关闭", command=win.destroy).pack(side="right")

    win.mainloop()


if __name__ == "__main__":
    main()
