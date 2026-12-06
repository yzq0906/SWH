# -*- coding: utf-8 -*-
"""核对「水文绘」改名与软件图标：主窗口 + 全部弹出窗口左上角图标

用 PrintWindow 抓窗口本身（这台机器 ImageGrab 只抓到桌面壁纸）。
同时用 GetIconInfo 取窗口图标位图做 SHA1 比对，证明各窗口图标图像一致。
只在开发机上跑，不参与打包。
"""
import ctypes
import hashlib
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

import winshot      # noqa: E402
# 复用 winshot 的位图结构体：gdi32.GetDIBits.argtypes 是进程级共享的，
# 用同一个类才能通过 ctypes 的类型检查（另起一个同名类会报
# "expected LP_BITMAPINFO instance instead of pointer to BITMAPINFO"）。
BITMAPINFO = winshot.BITMAPINFO
BITMAPINFOHEADER = winshot.BITMAPINFOHEADER
from hydrocol.ui import App, APP_NAME, APP_TITLE   # noqa: E402

OUT = os.path.join(BASE, "output", "shots")
os.makedirs(OUT, exist_ok=True)

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD),
                ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP),
                ("hbmColor", wintypes.HBITMAP)]


def pump(app, sec=0.6):
    t = time.time()
    while time.time() - t < sec:
        app.update()
        time.sleep(0.02)


def icon_sha1(hwnd):
    """取窗口图标位图的 SHA1，用于证明各窗口图标图像一致。"""
    hicon = user32.SendMessageW(wintypes.HWND(hwnd), 0x007F, 1, 0)  # WM_GETICON ICON_SMALL2
    if not hicon:
        hicon = user32.SendMessageW(wintypes.HWND(hwnd), 0x007F, 0, 0)
    if not hicon:
        hicon = user32.GetClassLongPtrW(wintypes.HWND(hwnd), -14)
    if not hicon:
        return None
    ii = ICONINFO()
    if not user32.GetIconInfo(wintypes.HICON(hicon), ctypes.byref(ii)):
        return None
    hbm = ii.hbmColor or ii.hbmMask
    if not hbm:
        return None
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = 32
    bmi.bmiHeader.biHeight = -32
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    buf = ctypes.create_string_buffer(32 * 32 * 4)
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT,
                                wintypes.UINT, ctypes.c_void_p,
                                ctypes.POINTER(BITMAPINFO), wintypes.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.GetDIBits(None, wintypes.HBITMAP(hbm), 0, 32, buf,
                    ctypes.byref(bmi), 0)
    return hashlib.sha1(buf.raw).hexdigest()[:12]


def tops_of(app):
    """取当前打开的 Toplevel 窗口列表。"""
    return [w for w in app.winfo_children() if isinstance(w, tk.Toplevel)]


def main():
    app = App()
    app.update()
    pump(app, 1.2)
    rows = []

    def grab(widget, name, crop=None):
        pump(app, 0.6)
        hwnd = winshot.hwnd_of(widget)
        img = winshot.grab_hwnd(hwnd)
        path = os.path.join(OUT, name + ".png")
        img.save(path)
        title = widget.title()
        sha = icon_sha1(hwnd)
        rows.append((name, title, sha, path))
        return img

    # 1) 主窗口
    grab(app, "01_主窗口")

    # 2) 关于
    app.show_about()
    pump(app, 0.8)
    tops = tops_of(app)
    if tops:
        grab(tops[-1], "02_关于")
        tops[-1].destroy()
        pump(app, 0.3)

    # 3) 使用帮助
    app.show_help()
    pump(app, 1.0)
    tops = tops_of(app)
    if tops:
        grab(tops[-1], "03_使用帮助")
        tops[-1].destroy()
        pump(app, 0.3)

    # 4) 编辑单元格对话框（_ask 是同步弹窗，这里手动造一个同款窗口验证）
    from hydrocol import ui as U
    dlg = tk.Toplevel(app)
    dlg.title("编辑单元格")
    U._set_window_icon(dlg)
    pump(app, 0.5)
    grab(dlg, "04_编辑单元格")
    dlg.destroy()
    pump(app, 0.3)

    # 5) 导出成功窗口
    app._export_done(os.path.join(BASE, "output"))
    pump(app, 0.8)
    tops = tops_of(app)
    if tops:
        grab(tops[-1], "05_导出成功")
        tops[-1].destroy()
        pump(app, 0.3)

    print("APP_NAME =", APP_NAME)
    print("APP_TITLE =", app.title())
    print("-" * 78)
    for name, title, sha, path in rows:
        print("%-14s 标题=%-30s 图标SHA1=%s" % (name, title, sha))
    print("-" * 78)
    shas = {r[2] for r in rows if r[2]}
    print("图标一致:", len(shas) == 1, shas)

    app.destroy()


if __name__ == "__main__":
    main()
