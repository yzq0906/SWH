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


def main():
    try:
        from hydrocol.ui import App
        app = App()
        _close_splash()  # 兼容旧 spec 若仍带 splash；无 splash 时静默跳过
        # 卡密系统已移除：不再弹激活引导，启动后直接进入主界面。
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
