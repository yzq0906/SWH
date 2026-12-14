# -*- mode: python ; coding: utf-8 -*-
"""授权管理后台 —— 独立 EXE 的打包配置

只打包后台自己（tools/admin_console.py）+ hydrocol 的必要模块，
不带上主软件那些渲染/导出依赖，体积小、启动快。
"""
import os

# PyInstaller 会在 spec 命名空间里注入 SPECPATH（spec 文件所在目录）。
# 这里再逐级向上找含 hydrocol/ 的目录，避免路径层级不一致。
BASE = os.getcwd()
for _cand in (os.path.abspath(SPECPATH), os.getcwd(),
              os.path.dirname(os.path.abspath(SPECPATH))):
    if os.path.isdir(os.path.join(_cand, 'hydrocol')):
        BASE = _cand
        break

a = Analysis(
    [os.path.join(BASE, 'tools', 'admin_console.py')],
    pathex=[BASE, os.path.join(BASE, 'tools')],
    binaries=[],
    datas=[(os.path.join(BASE, 'assets'), 'assets')],
    hiddenimports=['cloud_admin'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['ezdxf', 'openpyxl', 'reportlab', 'numpy', 'scipy'],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='水文绘后台端',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    manifest=os.path.join(BASE, 'app.manifest'),
    version=os.path.join(BASE, 'version_info_admin.txt'),
    icon=[os.path.join(BASE, 'assets', 'app.ico')],
)
