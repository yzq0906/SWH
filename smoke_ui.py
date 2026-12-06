# -*- coding: utf-8 -*-
"""界面冒烟测试：空态、载入数据、渲染、缩放、导出，不进入事件循环"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hydrocol.ui import App

app = App()
app.update()
print("窗口尺寸:", app.winfo_width(), "x", app.winfo_height())
print("状态栏:", app.status.get())

# 1) 启动应是空态：没有图，不预置示例数据
assert app.scene is None, "启动不应有图（示例应已删除）"
assert not app.has_data
print("空态 OK：scene=None，工程信息已禁用：",
      app._entries[0].cget("state"))

# 2) 导入数据后才有图（这里用内置示例数据代替 Excel 文件）
app.load_demo()
app.update()
print("载入数据后状态栏:", app.status.get())
print("图元:", len(app.scene.prims))

app.zoom = 0.6
app.render()
app.update()
print("zoom 0.6 OK, image:", app._photo.width(), "x", app._photo.height())

app.fit_width()
app.update()
print("fit_width OK, zoom:", round(app.zoom, 3))

# 3) 表格编辑模拟：直接改数据后重绘
app.p.layers[1].description = "测试：强风化花岗岩，岩芯呈碎块状，锤击易碎。" * 3
app.p.rqd[0].value = 8.0
app.p.samples[2].depth = 60.0
app.apply_and_refresh()
app.update()
print("编辑后重绘 OK, 状态栏:", app.status.get())

# 4) 侧栏位置：工程信息应在左、预览在右
bx = app.props.winfo_rootx() - app.winfo_rootx()
print("工程信息栏 x =", bx, "（应为 0 附近，即在左侧）")

# 5) 导出验证
from hydrocol import render_dxf, render_mapgis
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
dxf = os.path.join(out, "UI导出测试.dxf")
render_dxf.render(app.scene, dxf, app.p.title)
print("DXF:", os.path.getsize(dxf) // 1024, "KB, 审计:",
      render_dxf.audit(dxf) or "通过")

mg_dir = os.path.join(out, "UI导出测试_MapGIS")
os.makedirs(mg_dir, exist_ok=True)
mg = render_mapgis.export(app.scene, mg_dir,
                          app.p.title, base_name=app.p.hole_id)
print("MapGIS:", os.path.basename(mg["dir"]), "内含",
      os.path.basename(mg["mpj"]), "/", os.path.basename(mg["wt"]), "/",
      os.path.basename(mg["wl"]), "/", os.path.basename(mg["wp"]),
      "| 校验:", render_mapgis.verify(mg, app.scene) or "OK")
for k in ("mpj", "wt", "wl", "wp"):     # 2026-11-12 起包里不再有说明文件
    try:
        os.remove(mg[k])
    except (OSError, KeyError):
        pass

app.destroy()
print("SMOKE OK")
