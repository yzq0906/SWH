# -*- coding: utf-8 -*-
"""实机抓取「导入 / 导出步骤化进度条」核对图。

真实跑 MapGIS 导出（6 步）、Excel 导入（4 步）和一条异常路径（3 步），
在不同时刻用 PrintWindow 截下浮层，拼成 output/进度步骤_核对.png。

注意：这台机器上 ImageGrab 抓屏幕只会得到桌面壁纸，必须走
tools/winshot.py 的 PrintWindow(PW_RENDERFULLCONTENT)。
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
import winshot  # noqa: E402
from hydrocol import ui  # noqa: E402
from hydrocol.ui import App  # noqa: E402

_user32 = ctypes.windll.user32
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

OUT = os.path.join(BASE, "output", "_进度验证")
TARGET = os.path.join(BASE, "output", "进度步骤_核对.png")


def _font(sz, bold=False):
    for p in (["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
              if bold else
              ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc"]):
        try:
            return ImageFont.truetype(p, sz)
        except Exception:
            pass
    return ImageFont.load_default()


def main():
    os.makedirs(OUT, exist_ok=True)
    for fn in os.listdir(OUT):
        if fn.lower().endswith(".png"):
            os.remove(os.path.join(OUT, fn))

    app = App()
    app.geometry("1200x780+30+20")
    app.deiconify()
    app.lift()
    app.attributes("-topmost", True)
    app.load_demo()

    def pump(sec):
        t = time.time()
        while time.time() - t < sec:
            try:
                app.update()
            except tk.TclError:
                break
            time.sleep(0.015)

    pump(1.0)
    shots = []

    def snap(tag, desc):
        dlg = app._dlg
        if dlg is None or not dlg.winfo_ismapped():
            print("[%s] 浮层未显示" % tag)
            return
        app.update_idletasks()
        hwnd = winshot.hwnd_of(app)
        r = wintypes.RECT()
        _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        full = winshot.grab_hwnd(hwnd)
        dx, dy = dlg.winfo_rootx() - r.left, dlg.winfo_rooty() - r.top
        w, h = dlg.winfo_width(), dlg.winfo_height()
        im = full.crop((dx, dy, dx + w, dy + h)).convert("RGB")
        im.save(os.path.join(OUT, tag + ".png"))
        info = (app._dlg_sub.cget("text"), app._dlg_now.cget("text"),
                app._dlg_count.cget("text"))
        print("[%s] 高 %d | %s | %s | %s" % (tag, h, info[0], info[1], info[2]))
        shots.append((desc, im, info))

    # 1) 真实 MapGIS 导出：六步
    ui.filedialog.askdirectory = lambda **kw: OUT
    app._export_done = lambda *a, **k: None
    app.export_mapgis()
    for delay, tag, desc in (
            (1.2, "01_mapgis", "MapGIS 导出 · 第 1 步进行中"),
            (2.3, "02_mapgis", "MapGIS 导出 · 前 2 步已完成"),
            (2.4, "03_mapgis", "MapGIS 导出 · 前 4 步已完成")):
        pump(delay)
        snap(tag, desc)
    pump(2.0)

    # 2) 真实 Excel 导入：四步
    sample = os.path.join(BASE, "samples", "水文地质柱状图模板.xlsx")
    ui.filedialog.askopenfilename = lambda **kw: sample
    app.import_excel()
    pump(2.3)
    snap("04_import", "Excel 导入 · 前 2 步已完成")
    pump(3.3)

    # 3) 异常路径：失败那一步标红
    def bad_work(prog):
        prog.at(0, 0.10, "整理图元…")
        prog.at(1, 0.40, "写入 DXF 实体…")
        raise RuntimeError("模拟写入失败")

    app._run_task("正在导出 DXF…", bad_work, done=lambda ok, r: None,
                  duration=2.0, steps=ui.TASK_STEPS["dxf"])
    pump(2.5)
    snap("05_fail", "异常路径 · 第 2 步失败")
    pump(0.9)

    # 拼图
    W = 24 + max(s[1].width for s in shots) + 24
    H = 92 + sum(s[1].height + 66 for s in shots) + 40
    cv = Image.new("RGB", (W, H), (247, 249, 252))
    d = ImageDraw.Draw(cv)
    navy = (22, 51, 77)
    d.rectangle((0, 0, W, 80), fill=navy)
    d.text((24, 14), "导入 / 导出 · 步骤化进度条", font=_font(25, True),
           fill=(255, 255, 255))
    d.text((24, 49),
           "PrintWindow 实机抓取：✓ 已完成   ▶ 正在进行   ○ 待办   ✗ 失败",
           font=_font(13), fill=(198, 216, 232))
    y = 92
    for desc, im, info in shots:
        d.text((24, y), desc, font=_font(15, True), fill=navy)
        d.text((24, y + 24), "%s   %s" % (info[0], info[1]),
               font=_font(12), fill=(80, 92, 104))
        y += 48
        cv.paste(im, (24, y))
        y += im.height + 18
    d.text((24, H - 26),
           "百分比、已完成计数、当前步骤、细节文字与状态栏随进度同步；"
           "步骤逐条点亮，失败时标红并停止。",
           font=_font(12), fill=(80, 92, 104))
    cv.save(TARGET)
    print("\n核对图：", TARGET, cv.size)

    # 验证时导出的 MapGIS 四文件是临时产物，不留在 output 里
    for fn in os.listdir(OUT):
        if fn.lower().endswith((".wt", ".wl", ".wp", ".mpj")):
            os.remove(os.path.join(OUT, fn))
    app.attributes("-topmost", False)
    app.destroy()


if __name__ == "__main__":
    main()
