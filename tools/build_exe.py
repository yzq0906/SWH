# -*- coding: utf-8 -*-
"""打包 EXE（带 tkinter 守卫 + 产物校验）。

2026-11-12 事故：用 WorkBuddy 自带的精简 Python
（~/.workbuddy/binaries/python）打包，那个解释器没有 tkinter，
打出来的 EXE 一双击就报 ModuleNotFoundError: No module named 'tkinter'。
Tkinter 是纯动态模块，PyInstaller 发现不了缺失，只会安静地少打进去，
所以必须在打包前显式检查、打包后显式复查。

用法：
    python tools/build_exe.py            # 用当前解释器
    python tools/build_exe.py --python "C:/Path/to/python.exe"   # 指定解释器

成功时会打印 EXE 大小与归档校验结果；失败返回非 0，不会留下半成品。
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, "HydroColumnCAD.spec")
EXE = os.path.join(ROOT, "dist", "水文绘.exe")

# 冻结包里必须出现的文件（少一个就是打废了）
MUST_HAVE = ["_tkinter.pyd", "tcl86t.dll", "tk86t.dll"]
MUST_HAVE_DIRS = ["_tcl_data", "_tk_data"]


def check_tkinter(py: str) -> bool:
    """确认这个解释器能 import tkinter（能建 Tk 才算真能用）。"""
    code = ("import tkinter, sys;"
            "r = tkinter.Tk(); r.withdraw();"
            "print('tkinter OK', sys.executable, tkinter.TkVersion);"
            "r.destroy()")
    try:
        out = subprocess.run([py, "-c", code], capture_output=True,
                             text=True, timeout=90)
    except Exception as e:
        print("  检查失败：%s" % e)
        return False
    if out.returncode == 0 and "tkinter OK" in out.stdout:
        print("  " + out.stdout.strip())
        return True
    print("  该解释器不可用：%s" % (out.stderr.strip().splitlines()[-1:]
                                  or out.returncode))
    return False


def find_python() -> str:
    """当前解释器不行时，找系统里带 tkinter 的 Python。"""
    cands = []
    for ver in ("313", "312", "311", "310"):
        base = os.path.expandvars(
            r"%LOCALAPPDATA%\Programs\Python\Python" + ver + r"\python.exe")
        if os.path.exists(base):
            cands.append(base)
    for c in cands:
        print("尝试：%s" % c)
        if check_tkinter(c):
            return c
    return ""


def build(py: str) -> int:
    print("打包解释器：%s" % py)
    print("PyInstaller：%s" % SPEC)
    r = subprocess.run([py, "-m", "PyInstaller", SPEC,
                        "--noconfirm", "--clean"], cwd=ROOT)
    return r.returncode


def verify() -> bool:
    """检查 EXE 里真的带了 tkinter / tcl / tk，并核对归档源码。"""
    if not os.path.exists(EXE):
        print("找不到产物：%s" % EXE)
        return False
    from PyInstaller.archive.readers import CArchiveReader
    r = CArchiveReader(EXE)
    # 归档里的条目名保留原始分隔符（Windows 下是反斜杠），
    # 提取时必须用原始名，只做匹配时才归一化。
    raw = list(r.toc)
    names = [n.replace("\\", "/") for n in raw]
    base = {n.split("/")[-1] for n in names}
    ok = True
    for f in MUST_HAVE:
        hit = f in base
        ok &= hit
        print("  %-14s %s" % (f, "OK" if hit else "缺失 FAIL"))
    for d in MUST_HAVE_DIRS:
        n = len([x for x in names if x.startswith(d)])
        ok &= n > 0
        print("  %-14s %d 个文件 %s" % (d, n, "OK" if n else "缺失 FAIL"))
    # 归档里的 hydrocol 源码与磁盘逐字一致（防止打进旧代码）
    bad = []
    for orig, norm in zip(raw, names):
        if norm.endswith(".py") and "hydrocol/" in norm:
            d = r.extract(orig)
            if isinstance(d, tuple):
                d = d[-1]
            disk = os.path.join(ROOT, norm)
            if not os.path.exists(disk) or open(disk, "rb").read() != d:
                bad.append(norm)
    print("  源码逐字校验：%s（%d 个）"
          % ("OK" if not bad else "FAIL " + str(bad[:3]),
             len([x for x in names if x.endswith(".py") and "hydrocol/" in x])))
    ok &= not bad
    print("  EXE：%.1f MB" % (os.path.getsize(EXE) / 1024 / 1024))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default="", help="指定带 tkinter 的 python.exe")
    ap.add_argument("--verify-only", action="store_true",
                    help="不重新打包，只校验现有 EXE")
    args = ap.parse_args()

    if args.verify_only:
        print("=== 只校验现有产物 ===")
        return 0 if verify() else 1

    py = args.python or sys.executable
    print("=== 1. 检查解释器 ===")
    if not check_tkinter(py):
        if args.python:
            print("指定的解释器没有可用的 tkinter，已中止。")
            return 2
        print("当前解释器没有 tkinter，自动查找系统 Python…")
        py = find_python()
        if not py:
            print("没找到带 tkinter 的 Python，已中止（避免打出打不开的 EXE）。")
            return 2

    print("\n=== 2. 打包 ===")
    rc = build(py)
    if rc != 0:
        print("PyInstaller 失败，返回码 %d" % rc)
        return rc

    print("\n=== 3. 校验产物 ===")
    return 0 if verify() else 1


if __name__ == "__main__":
    sys.exit(main())
