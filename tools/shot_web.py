# -*- coding: utf-8 -*-
"""为官网生成当前版本的实机截图（主界面空态 + 有数据态），输出到 output/webshots。

复用 shot_ui 的 PrintWindow 抓法与隐私打码，只截主界面两张，不覆盖 output/shots。
"""
import os
import sys
import time
import tkinter as tk

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

import winshot      # noqa: E402
import mosaic       # noqa: E402
from ctypes import wintypes  # noqa: E402
import ctypes       # noqa: E402
from hydrocol.ui import App  # noqa: E402
from hydrocol.model import demo_project  # noqa: E402

OUT = os.path.join(BASE, "output", "webshots")
os.makedirs(OUT, exist_ok=True)
user32 = ctypes.windll.user32


def pump(app, sec=0.5):
    t = time.time()
    while time.time() - t < sec:
        try:
            app.update()
        except tk.TclError:
            break
        time.sleep(0.03)


def client_shot(win):
    win.update_idletasks()
    full = winshot.grab_hwnd(winshot.hwnd_of(win))
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(winshot.hwnd_of(win)), ctypes.byref(rect))
    ox = win.winfo_rootx() - rect.left
    oy = win.winfo_rooty() - rect.top
    w = min(win.winfo_width(), full.width - ox)
    h = min(win.winfo_height(), full.height - oy)
    if ox < 0 or oy < 0 or w <= 0 or h <= 0:
        return full
    return full.crop((ox, oy, ox + w, oy + h))


def main():
    app = App()
    sw, sh = app.winfo_screenwidth(), app.winfo_screenheight()
    w = min(1280, sw - 60)
    h = min(800, sh - 96)
    app.geometry("%dx%d+24+12" % (w, h))
    app.deiconify()
    app.lift()
    app.attributes("-topmost", True)
    pump(app, 1.6)

    app.fit_width()
    pump(app, 0.8)
    app.load_demo()
    pump(app, 0.9)
    mosaic.patch_render(mosaic.sensitive_values(demo_project()))
    app.fit_width()
    pump(app, 1.1)
    img = client_shot(app)
    mosaic.mask_info_panel(img, app, app, has_menu=True)
    p = os.path.join(OUT, "软件界面_有数据.png")
    img.save(p)
    print("saved", p, img.size)

    app.attributes("-topmost", False)
    app.destroy()
    print("DONE", OUT)


if __name__ == "__main__":
    main()
