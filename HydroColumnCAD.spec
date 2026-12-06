# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('hydrocol', 'hydrocol'), ('assets', 'assets'),
           ('output/水文绘_使用说明书.pdf', 'assets')],
    # 这些模块在 ui.py 里通过 _LazyModule 动态 import，静态扫描看不到，
    # 必须显式列进 hiddenimports，否则打包后「帮助空白 / 模板失败 / 导出报错」。
    hiddenimports=['hydrocol.helpdoc', 'hydrocol.excel_io',
                   'hydrocol.render_dxf', 'hydrocol.render_mapgis',
                   'hydrocol.theme'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # ezdxf 1.4+ 硬依赖 numpy 与 fontTools（ezdxf.render → fonts 硬 import 链），
    # 两者都必须保留。只能排除 numpy 的 f2py/testing/matlib 等无关子模块。
    excludes=['pandas', 'matplotlib', 'numpy.f2py', 'numpy.testing', 'numpy.matlib'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# 2026-11-17：按用户要求去掉启动画面（Splash），启动直接进激活/主窗口。

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='水文绘',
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
    manifest='app.manifest',
    version='version_info.txt',
    icon=['assets/app.ico'],
)
