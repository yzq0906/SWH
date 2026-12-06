# -*- coding: utf-8 -*-
"""马赛克打码：把截图 / 预览图里的敏感文字（人名、地名、单位名）打上像素块。

用户 2026-11-19：使用手册里的软件截图里，**人名（作者除外）、地名、单位名**
全部打上马赛克。

两条路子一起用，保证两个区域都盖得住：

① **图纸预览区**（栅格图）
   图纸是 ``render_raster.render_image`` 渲染出来的位图，位图上每个像素都能
   反算回图面 mm 坐标（px = (margin_mm + mm) × px_per_mm）。所以先扫出
   Scene 里文字内容命中敏感值的那些 Text 图元，取它们的包围盒（mm），
   再按 mm→px 换算在渲染结果上打码 —— 位置精确，不会盖错字。

② **工程信息面板**（左侧输入框）
   Tk 控件能直接问出屏幕坐标，把敏感字段的 Entry 内容像素化即可。

打码效果是**马赛克**（先缩小再放大，块状），不是简单涂黑 —— 既遮住内容，
又能让读者看出"这里原本有内容"。
"""
from __future__ import annotations

from PIL import Image

# 需要打码的工程信息字段：单位名 / 地名（孔号、坐标、标高）/ 人名 / 图签信息
# （日期不在此列 —— 用户只要求人名、地名、单位名）
SENSITIVE_KEYS = (
    "company", "title", "hole_id", "x", "y", "h",
    "author", "reviewer", "drafter", "chief", "legal",
    "drawing_no", "serial_no", "source",
)

BLOCK = 5          # 马赛克块边长（像素）


def pixelate(img: Image.Image, box, block: int = BLOCK) -> bool:
    """把 ``box``（x0, y0, x1, y1，像素）区域打成马赛克。返回是否真的盖了。"""
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0 = max(0, x0)
    y0 = max(0, y0)
    x1 = min(img.width, x1)
    y1 = min(img.height, y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return False
    reg = img.crop((x0, y0, x1, y1))
    w, h = reg.size
    small = reg.resize((max(1, w // block), max(1, h // block)), Image.BOX)
    img.paste(small.resize((w, h), Image.NEAREST), (x0, y0))
    return True


def sensitive_values(project) -> set:
    """工程里所有需要打码的字符串。"""
    out = set()
    for k in SENSITIVE_KEYS:
        v = getattr(project, k, None)
        if v is None:
            continue
        v = str(v).strip()
        if v:
            out.add(v)
    return out


def scene_boxes(scene, values: set):
    """Scene 里文字内容命中敏感值的 Text 图元的包围盒（mm，图面坐标）。

    宽度按【栅格渲染实际用的规则】算（指定了 char_w 的按 MapGIS 字宽规则：
    汉字 = 字宽、ASCII = 字宽/2），否则打码框会比实际文字窄、盖不全。
    """
    from hydrocol.prims import (Text, text_extent, mgis_char_width,
                                line_centers)
    boxes = []
    for pr in getattr(scene, "prims", []):
        if not isinstance(pr, Text):
            continue
        if str(pr.text).strip() not in values:
            continue
        cw = getattr(pr, "char_w", None)
        txt = str(pr.text)
        if cw and not pr.vertical and pr.align in ("left", "center", "right"):
            trk = pr.mgis_note_track if getattr(pr, "mgis_note_track", None) \
                is not None else (pr.track or 0.0)
            widths = [mgis_char_width(ch, float(cw)) for ch in txt]
            total = sum(widths) + float(trk) * max(0, len(txt) - 1)
            if pr.align == "center":
                x0 = float(pr.x) - total / 2.0
            elif pr.align == "right":
                x0 = float(pr.x) - total
            else:
                x0 = float(pr.x)
            ys = line_centers(pr)
            h = max(0.2, float(pr.height))
            boxes.append((x0, ys[0] - h / 2.0, x0 + total, ys[-1] + h / 2.0,
                          txt, h))
        else:
            ex0, ey0, ex1, ey1 = text_extent(pr)
            boxes.append((float(ex0), float(ey0), float(ex1), float(ey1),
                          txt, max(0.2, float(pr.height))))
    return boxes


def patch_render(values: set):
    """给 ``render_raster.render_image`` 装一个后处理：渲染完立刻打码。

    敏感包围盒在**每次渲染时**按当前 Scene 现算（换工程/换数据都不用重装）。
    返回一个还原函数（便于测试时撤销）。只影响【预览区那张位图】。
    """
    from hydrocol import render_raster
    orig = render_raster.render_image

    def render_image(scene, px_per_mm=2.4, supersample=2, margin_mm=0.0,
                     progress=None):
        img = orig(scene, px_per_mm=px_per_mm, supersample=supersample,
                   margin_mm=margin_mm, progress=progress)
        if not values:
            return img
        for (x0, y0, x1, y1, _t, h_mm) in scene_boxes(scene, values):
            px0 = (float(margin_mm) + x0) * px_per_mm
            py0 = (float(margin_mm) + y0) * px_per_mm
            px1 = (float(margin_mm) + x1) * px_per_mm
            py1 = (float(margin_mm) + y1) * px_per_mm
            # 马赛克块按【字高的一半】取：字高越小块越小，
            # 反正每个字都会糊成 2×2 的色块，看不出原文。
            blk = max(5, int(round(float(h_mm) * px_per_mm / 2.0)))
            pixelate(img, (px0, py0, px1, py1), block=blk)
        return img

    render_raster.render_image = render_image
    return lambda: setattr(render_raster, "render_image", orig)


def mask_info_panel(img: Image.Image, app, win, has_menu: bool = True,
                    keys=SENSITIVE_KEYS) -> list:
    """把工程信息面板里敏感字段的输入框内容打上马赛克。

    ``win`` 是主窗口；控件的屏幕坐标换算到截图坐标系（与 shot_ui.client_shot
    的裁剪方式一致）。返回实际盖住的字段清单。
    """
    import ctypes
    SM_CYMENU = int(round(ctypes.windll.user32.GetSystemMetrics(15)))
    off_y = SM_CYMENU if has_menu else 0
    rx0 = win.winfo_rootx()
    ry0 = win.winfo_rooty()
    entries = list(getattr(app, "_entries", []))
    done = []
    for key in keys:
        var = getattr(app, "vars", {}).get(key)
        if var is None:
            continue
        name = str(var)
        for e in entries:
            try:
                if str(e.cget("textvariable")) != name:
                    continue
            except Exception:
                continue
            if not e.winfo_ismapped():
                break
            x0 = e.winfo_rootx() - rx0
            y0 = e.winfo_rooty() - ry0 + off_y
            w = e.winfo_width()
            h = e.winfo_height()
            if w < 3 or h < 3:
                break
            if pixelate(img, (x0, y0, x0 + w, y0 + h), block=4):
                done.append(key)
            break
    return done
