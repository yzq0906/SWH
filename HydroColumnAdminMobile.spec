# -*- mode: python ; coding: utf-8 -*-
"""水文绘后台端 · 手机端 —— 独立 EXE 的打包配置

入口 tools/admin_mobile_console.py：本地起 admin_mobile/server.py 的 Web 服务，
窗口里显示手机访问地址。只带后台自己需要的模块，不带主软件渲染/导出依赖。
config.json / index.html 必须落在包内 admin_mobile/ 目录
（server.py 按 BASE_DIR = dirname(__file__) 读它们）。
"""
import os

BASE = os.getcwd()
for _cand in (os.path.abspath(SPECPATH), os.getcwd(),
              os.path.dirname(os.path.abspath(SPECPATH))):
    if os.path.isdir(os.path.join(_cand, 'hydrocol')):
        BASE = _cand
        break

AM = os.path.join(BASE, 'admin_mobile')

a = Analysis(
    [os.path.join(BASE, 'tools', 'admin_mobile_console.py')],
    pathex=[BASE],
    binaries=[],
    datas=[
        (os.path.join(AM, 'config.json'), 'admin_mobile'),
        (os.path.join(AM, 'index.html'), 'admin_mobile'),
        (os.path.join(BASE, 'assets', 'app.png'), 'assets'),
        (os.path.join(BASE, 'assets', 'app.ico'), 'assets'),
    ],
    hiddenimports=['admin_mobile.server'],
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
    name='水文绘后台端手机版',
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
    icon=[os.path.join(BASE, 'assets', 'app.ico')],
)
