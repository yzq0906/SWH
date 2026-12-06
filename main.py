# -*- coding: utf-8 -*-
"""水文绘 —— 水文地质工程地质柱状图 CAD 生成器，程序入口

双击 启动软件.bat 或运行：  python main.py
"""
import json
import os
import sys
import traceback

# 必须在任何窗口创建前完成两件事（顺序不能错）：
#  1) 声明 DPI 感知（用户 2026-11-20「加高频 DPI 感知」：强化多显示器 /
#     缩放变动场景）。否则在 125%/150%/200% 高分屏上，Windows 会把整个
#     程序当位图拉伸，所有文字发虚 —— 这是「字迹模糊」的根本原因。
#     manifest(app.manifest) 已声明 PerMonitorV2，这里再用 API 兜底，
#     保证未读到 manifest 的环境也按真实像素渲染。
#  2) 任务栏图标统一：不设 AppUserModelID 时 onefile 打包会显示通用图标。
if sys.platform == "win32":
    try:
        import ctypes
        _dpi_ok = False
        try:
            # -2 = DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 (Win10 1703+)
            hr = ctypes.windll.user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(-2))
            _dpi_ok = bool(hr)
        except Exception:
            pass
        if not _dpi_ok:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_AWARE
                _dpi_ok = True
            except Exception:
                pass
        if not _dpi_ok:
            try:
                ctypes.windll.user32.SetProcessDPIAware()       # 旧版系统兜底
            except Exception:
                pass
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "HydroColumnCAD.HydroCol.1")
    except Exception:
        pass

# 必须在 ezdxf 被任何模块 import 之前设置（hydrocol.render_dxf 会引 ezdxf）：
# ezdxf 的 Cython 加速模块（ezdxf.acc.*.pyd）顶层依赖 numpy，而打包时为了
# 启动速度把 numpy 排除了 —— 设 1 后 ezdxf 走纯 Python 实现，DXF 导出正常，
# 只是矩阵运算慢一点点（柱状图规模完全无感）。2026-11-17 启动崩溃修复。
os.environ.setdefault("EZDXF_DISABLE_C_EXT", "1")

BASE = os.path.dirname(os.path.abspath(
    sys.executable if getattr(sys, "frozen", False) else __file__))
if not getattr(sys, "frozen", False) and BASE not in sys.path:
    sys.path.insert(0, BASE)

LOG = os.path.join(BASE, "运行日志.txt")


def _log(msg: str):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(msg.rstrip() + "\n")
    except Exception:
        pass


def _close_splash():
    """关闭 PyInstaller 启动画面（若 spec 里仍有 splash）；无则静默跳过。"""
    try:
        import pyi_splash  # type: ignore
        pyi_splash.close()
    except Exception:
        pass


def _first_run_marker() -> str:
    """首次启动标记文件：记录本机是否已弹过「激活+购买」引导。"""
    return os.path.join(os.path.expanduser("~"), ".yanchi_license", "first_run.json")


def _need_first_guide() -> bool:
    """未激活 且 本机从未弹过首次引导 → True（激活后永久不再弹）。"""
    path = _first_run_marker()
    try:
        with open(path, "r", encoding="utf-8") as f:
            if json.load(f).get("guided"):
                return False
    except Exception:
        pass
    try:
        from hydrocol import license_client as LC
        c = LC.client()
        return not c.licensed
    except Exception:
        return False


def _mark_guided():
    try:
        path = _first_run_marker()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"guided": True}, f)
    except Exception:
        pass


def _license_boot(app) -> None:
    """启动授权处理：所有用户都能正常进软件，导入/导出才需要卡密。

    - 新用户（未激活且首次）→ 弹出激活+购买引导窗；
    - 已激活 / 已弹过引导 → 直接进主界面，不再打扰。
    授权状态与到期判断仍强制走云端（见 license_client.check_access）。
    """
    try:
        from hydrocol import license_client as LC
        c = LC.client()                  # 触发签到，后台线程里跑，不阻塞
    except Exception:
        LC = None
        c = None
    if _need_first_guide():
        _mark_guided()                   # 弹一次即标记，之后不再打扰
        try:
            _show_welcome(app, c)
        except Exception:
            pass


def _show_welcome(app, client) -> None:
    """新用户首次登录：欢迎 + 引导激活（附作者联系方式，带「去激活」按钮）。"""
    import tkinter as tk
    from tkinter import ttk
    from hydrocol.ui import _set_window_icon

    WELCOME_BG = "#F7FAFC"
    CARD = "#FFFFFF"
    BRAND = "#123A5A"
    ACC = "#2B6CA3"
    MUTE = "#5E7082"
    TEXT = "#1B2A3A"
    LINE = "#D8E2EC"

    def F(sz=10, bold=False):
        sz = max(8, int(round(sz)))
        return ("Microsoft YaHei UI", sz, "bold" if bold else "normal")

    dlg = tk.Toplevel(app)
    dlg.title("欢迎使用 水文绘")
    dlg.resizable(False, False)
    dlg.configure(bg=WELCOME_BG)
    _set_window_icon(dlg)
    dlg.transient(app)

    head = tk.Frame(dlg, bg=BRAND, height=86)
    head.pack(fill="x")
    head.pack_propagate(False)
    tk.Label(head, text="欢迎使用  水文绘", bg=BRAND, fg="white",
             font=F(16, True)).pack(anchor="w", padx=24, pady=(18, 0))
    tk.Label(head, text="水文地质 · 工程地质柱状图 CAD 生成器",
             bg=BRAND, fg="#BFD4E6", font=F(9)).pack(anchor="w", padx=24, pady=(3, 0))

    body = tk.Frame(dlg, bg=CARD, padx=24, pady=20)
    body.pack(fill="both", expand=True)
    tk.Label(body, text="感谢选择水文绘", bg=CARD, fg=TEXT,
             font=F(12, True), anchor="w").pack(fill="x")
    tips = [
        "· 通过导入 Excel 表格建立工程；导入后工程信息与数据都能在软件里修改。",
        "· 导入 Excel 数据与导出 DXF / MapGIS / PDF / PNG 需先激活卡密。",
        "· 卡密咨询购买请联系作者，价格详情可在「卡密激活」页查看。",
    ]
    for t in tips:
        tk.Label(body, text=t, bg=CARD, fg=TEXT, font=F(9.5),
                 anchor="w", justify="left").pack(fill="x", pady=(5, 0))

    tk.Frame(body, bg=LINE, height=1).pack(fill="x", pady=(14, 10))
    tk.Label(body, text="卡密咨询购买联系作者", bg=CARD, fg=BRAND,
             font=F(10, True), anchor="w").pack(fill="x")
    tk.Label(body, text="作者：杨了个羊    电话 / 微信：18087464520（微信同号）",
             bg=CARD, fg=ACC, font=F(10, True), anchor="w").pack(fill="x", pady=(4, 0))

    def go_activate():
        dlg.destroy()
        try:
            from hydrocol import activation_ui as AU
            AU.open_window(app, client, standalone=False, on_success=None)
        except Exception:
            pass

    foot = tk.Frame(dlg, bg=WELCOME_BG)
    foot.pack(fill="x", pady=(0, 16))
    ttk.Button(foot, text="稍后再说", command=dlg.destroy).pack(
        side="right", padx=(6, 24))
    tk.Button(foot, text="去激活", command=go_activate, font=F(10, True),
              bg=ACC, fg="white", activebackground=BRAND, activeforeground="white",
              relief="flat", cursor="hand2", padx=20).pack(side="right")

    dlg.update_idletasks()
    x = app.winfo_rootx() + (app.winfo_width() - dlg.winfo_width()) // 2
    y = app.winfo_rooty() + (app.winfo_height() - dlg.winfo_height()) // 3
    dlg.geometry("+%d+%d" % (max(0, x), max(0, y)))
    dlg.grab_set()


def _show_banned(reason: str):
    """被停用时的提示框（不依赖主窗口）。"""
    txt = ("此软件已被停用，无法继续使用。\n\n"
           "停用原因：%s\n\n"
           "如需恢复，请联系软件提供方。" % (reason or "未授权使用"))
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        try:
            from hydrocol.ui import _set_window_icon
            _set_window_icon(r)
        except Exception:
            pass
        messagebox.showerror("水文绘 · 已停用", txt)
        r.destroy()
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, txt, "水文绘 · 已停用", 0x10)
        except Exception:
            pass


def main():
    try:
        from hydrocol.ui import App
        app = App()
        _close_splash()  # 兼容旧 spec 若仍带 splash；无 splash 时静默跳过
        # 首次引导（激活+购买）在主窗口建好后安排，避免抢在 Tk 根窗口之前；
        # 所有用户都能正常进软件，只有导入/导出才需要有效卡密。
        app.after(350, lambda: _license_boot(app))
        app.mainloop()
    except Exception:
        tb = traceback.format_exc()
        _log("=" * 60)
        _log(tb)
        _alert(tb)
        sys.exit(1)


def _alert(tb: str):
    """尽力弹出错误框。tkinter 本身缺失时退回 Win32 消息框。

    2026-11-12：用没带 tkinter 的解释器打包过一版 EXE，启动就
    ModuleNotFoundError，而错误框同样依赖 tkinter，结果什么都不显示，
    只剩控制台/日志里的一行。这里加 ctypes 兜底，任何情况都能看到原因。
    """
    msg = ("程序启动时出错，详细信息已写入：\n%s\n\n%s" % (LOG, tb[-1200:]))
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()

        r.withdraw()
        try:                                # 错误窗口左上角也用软件图标
            base = getattr(sys, "_MEIPASS", BASE)
            r.iconbitmap(os.path.join(base, "assets", "app.ico"))
        except Exception:
            pass
        messagebox.showerror("水文绘 · 启动失败", msg)
        r.destroy()
        return
    except Exception:
        pass
    try:                                    # 没有 tkinter 时的兜底
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            0, msg, "水文绘 · 启动失败", 0x10)
    except Exception:
        pass


if __name__ == "__main__":
    main()
