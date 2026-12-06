# -*- coding: utf-8 -*-
"""抓取 Tk 原生下拉菜单（Windows 的 #32768 菜单窗口）

Tk 在 Windows 上弹出菜单会进入原生模态循环（TrackPopupMenu），主线程被占住，
所以抓图放在后台线程做，抓完给菜单窗口发 Esc 让它收起。
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from PIL import Image

import winshot

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND,
                                 wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                            ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                wintypes.WPARAM, wintypes.LPARAM]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

last_menu_img = None      # 最近一次抓到的菜单图，供调用方重新定位粘贴

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
VK_ESCAPE = 0x1B


def _pid() -> int:
    return kernel32.GetCurrentProcessId()


def find_menu_hwnd() -> int:
    """当前进程里可见的 #32768 菜单窗口"""
    me = _pid()
    found = []

    def cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, buf, 64)
        if buf.value != "#32768":
            return True
        p = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == me:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found[-1] if found else 0


def _close_menu(hwnd: int):
    user32.PostMessageW(wintypes.HWND(hwnd), WM_KEYDOWN, VK_ESCAPE, 0)
    user32.PostMessageW(wintypes.HWND(hwnd), WM_KEYUP, VK_ESCAPE, 0)


def popup_and_grab(menu, x: int, y: int, base: Image.Image,
                   origin=(0, 0), delay=1.1):
    """弹出 menu 并把它叠到 base 上；返回合成后的图"""
    box = {}

    def worker():
        try:
            time.sleep(delay)
            hwnd = find_menu_hwnd()
            if not hwnd:
                return
            img = winshot.grab_hwnd(hwnd)
            rect = wintypes.RECT()
            user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
            box["img"] = img
            box["pos"] = (rect.left - origin[0], rect.top - origin[1])
        finally:
            hwnd = box.get("hwnd") or find_menu_hwnd()
            if hwnd:
                _close_menu(hwnd)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    try:
        menu.tk_popup(x, y)          # 阻塞，直到菜单收起
    finally:
        t.join(3.0)

    global last_menu_img
    out = base.copy()
    if "img" in box:
        last_menu_img = box["img"]
        out.paste(box["img"], box["pos"])
        return out, True
    last_menu_img = None
    return out, False
