# -*- coding: utf-8 -*-
"""截图脚本：主界面 / 菜单 / 帮助 / 关于，输出到 output/shots

用 PrintWindow 抓窗口本身（这台机器 ImageGrab 只抓到桌面壁纸）；
原生下拉菜单用后台线程单独抓再叠回主图。
只在开发机上跑，不参与打包。
"""
import ctypes
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

import winshot      # noqa: E402
import menushot     # noqa: E402
import mosaic       # noqa: E402
from hydrocol.ui import App  # noqa: E402
from hydrocol.model import demo_project  # noqa: E402

OUT = os.path.join(BASE, "output", "shots")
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


def client_shot(win, has_menu=False):
    """抓窗口客户区（去掉标题栏与边框）；有菜单栏时把菜单条也算进来"""
    win.update_idletasks()
    full = winshot.grab_hwnd(winshot.hwnd_of(win))
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(winshot.hwnd_of(win)),
                         ctypes.byref(rect))
    ox = win.winfo_rootx() - rect.left
    oy = win.winfo_rooty() - rect.top
    if has_menu:
        oy -= int(round(user32.GetSystemMetrics(15)))   # SM_CYMENU
        oy = max(0, oy)
    w = min(win.winfo_width(), full.width - ox)
    h = min(win.winfo_height(), full.height - oy)
    if ox < 0 or oy < 0 or w <= 0 or h <= 0:
        return full
    return full.crop((ox, oy, ox + w, oy + h))


MASKED = []          # 已打码的字段清单（写进 _mosaic.json 备查）


def save(img, name):
    p = os.path.join(OUT, name)
    img.save(p)
    print("saved", name, img.size)
    return p


def mask_panel(img, app, has_menu=True):
    """工程信息面板里的敏感字段（单位名 / 地名 / 人名）打马赛克。"""
    done = mosaic.mask_info_panel(img, app, app, has_menu=has_menu)
    if done:
        MASKED.extend(done)
        print("   打码字段：", "、".join(done))
    return img


def press_menu(app, name, base, x_off, y_off=24, delay=1.1, align_x=None):
    m = app._menus[name]
    img, ok = menushot.popup_and_grab(
        m, app.winfo_rootx() + x_off, app.winfo_rooty() + y_off, base,
        origin=(app.winfo_rootx(), app.winfo_rooty()), delay=delay)
    if ok and align_x is not None:
        # 菜单窗口可能被系统挪了位置，统一贴到标签左边缘下方
        img = base.copy()
        img.paste(menushot.last_menu_img, (align_x, y_off))
    return img, ok


def menu_label_x(img, n=4):
    """从菜单栏那一行里找出各菜单标签的左边缘，好把弹菜单对齐贴回去"""
    g = img.convert("L")
    px = g.load()
    W, _H = g.size
    cols = []
    for x in range(W):
        dark = False
        for y in range(3, 19):
            if px[x, y] < 130:
                dark = True
                break
        cols.append(dark)
    runs = []
    x = 0
    while x < W:
        if cols[x]:
            s = x
            while x < W and cols[x]:
                x += 1
            if x - s >= 2:
                runs.append([s, x])
        else:
            x += 1
    merged = []
    for s, e in runs:
        if merged and s - merged[-1][1] < 8:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    return [s for s, _e in merged[:n]]


def main():
    app = App()
    sw, sh = app.winfo_screenwidth(), app.winfo_screenheight()
    w = min(1440, sw - 60)
    h = min(880, sh - 96)
    app.geometry("%dx%d+24+12" % (w, h))
    app.deiconify()
    app.lift()
    app.attributes("-topmost", True)
    pump(app, 1.8)

    app.fit_width()
    pump(app, 0.9)
    base = client_shot(app, has_menu=True)
    save(base, "01_界面总览.png")          # 启动空态：无数据、左侧信息栏只读

    # 载入数据后再抓一张（左侧工程信息栏 + 图纸）
    app.load_demo()
    pump(app, 1.0)
    # 2026-11-19 用户：手册截图里的人名（作者除外）、地名、单位名全部打马赛克。
    # 图纸预览区是位图 → 按图面 mm 坐标打码；左侧信息栏 → 按控件坐标打码。
    mosaic.patch_render(mosaic.sensitive_values(demo_project()))
    app.fit_width()
    pump(app, 1.2)
    base = client_shot(app, has_menu=True)
    mask_panel(base, app)
    save(base, "01b_界面_有数据.png")

    lx = menu_label_x(base)
    print("菜单标签 x:", lx)

    for name, fname, idx in (("file", "02_文件菜单.png", 0),
                             ("edit", "03_编辑菜单.png", 1),
                             ("view", "04_视图菜单.png", 2),
                             ("help", "05_帮助菜单.png", 3)):
        ax = lx[idx] if idx < len(lx) else 8 + idx * 46
        img, ok = press_menu(app, name, base, ax, align_x=ax)
        if ok:
            mask_panel(img, app)
            save(img, fname)
        else:
            print("menu", name, "grab failed")
        pump(app, 0.35)

    # ---- 帮助窗口
    app.show_help()
    pump(app, 1.2)
    hw = app._help
    hw.lift()
    pump(app, 0.7)
    save(client_shot(hw), "06_使用帮助.png")

    for sec, fname in (("数据录入规则", "07_帮助_录入规则.png"),
                       ("导出与打印", "08_帮助_导出与MapGIS.png"),
                       ("快捷键", "09_帮助_快捷键.png"),
                       ("常见问题", "10_帮助_常见问题.png")):
        app._help_goto(sec)
        pump(app, 0.7)
        save(client_shot(hw), fname)

    hw.destroy()
    app._help = None
    pump(app, 0.3)

    # ---- 关于
    app.show_about()
    pump(app, 0.9)
    for ch in app.winfo_children():
        if isinstance(ch, tk.Toplevel) and ch.winfo_viewable():
            save(client_shot(ch), "11_关于.png")
            ch.destroy()
            break
    pump(app, 0.3)

    app.attributes("-topmost", False)
    app.destroy()
    import json
    with open(os.path.join(OUT, "_mosaic.json"), "w", encoding="utf-8") as f:
        json.dump({"fields": sorted(set(MASKED)),
                   "keys": list(mosaic.SENSITIVE_KEYS)}, f,
                  ensure_ascii=False, indent=2)
    print("打码字段合计：", sorted(set(MASKED)))
    print("DONE", OUT)


if __name__ == "__main__":
    main()
