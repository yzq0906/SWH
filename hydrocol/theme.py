# -*- coding: utf-8 -*-
"""水文绘 主题配色（浅色 / 夜间）。

设计目标：
1. 一处集中管理浅色与夜间两套配色，界面模块只认语义色名。
2. 提供 light->dark 的「背景色 / 前景色」双向映射表，供递归重着色使用 ——
   同一浅色 hex 作为背景要压暗、作为文字要提亮，必须分开映射，否则表头
   白字会被错误地转成深色。
3. 模式持久化到用户目录（EXE 可能在只读位置，不往程序目录写）。

夜间模式不反转图纸本身：柱状图是要出图/打印的工程图，始终保持白底，
只把「工作区、面板、表格、菜单」这些界面元素变暗。
"""
from __future__ import annotations

import json
import os

# ------------------------------------------------------------------ 两套配色
LIGHT = {
    "bg": "#FFFFFF", "panel": "#FAFBFC", "toolbar": "#F4F5F6",
    "card": "#FFFFFF", "line": "#D6DADE", "line_soft": "#E9EBED",
    "text": "#1F252C", "mute": "#4E5964", "fade": "#6B7580",
    "icon": "#46545F", "icon_bg": "#FFFFFF", "icon_bd": "#C2D6EA",
    "brand": "#35618A", "accent": "#35618A", "accent_h": "#3F7099",
    "accent_d": "#2A4E70", "band": "#F3F7FB", "sel": "#DDE8F1",
    "canvas": "#E9EEF3", "hover": "#E7E9EB",
    "btn_soft": "#E9F0F6", "btn_soft_fg": "#22496B",
    "btn_hover": "#DEE9F3", "btn_press": "#D5E1EC",
    "scroll": "#DBDFE3", "scroll_arrow": "#7C868F",
    "field": "#FFFFFF", "field_bd": "#C7CDD4",
    "menu_active": "#E4EDF6",
    "about_bg": "#EEF3F8", "about_brand": "#123A5A",
    "about_brand2": "#1C527D", "about_ink": "#1B2A3A",
    "about_line": "#D8E2EC", "about_gold": "#B4762A",
    "about_mute": "#6A7C8C",
    "shadow": "#C4CCD4", "frame": "#9AA6B1", "entry_focus": "#35618A",
}

DARK = {
    "bg": "#1E242B", "panel": "#232A31", "toolbar": "#262D34",
    "card": "#1E242B", "line": "#3A444E", "line_soft": "#303941",
    "text": "#E6EDF3", "mute": "#B9C4CE", "fade": "#9AA8B5",
    "icon": "#C8D3DE", "icon_bg": "#2A3138", "icon_bd": "#3C4A58",
    "brand": "#2E6FA0", "accent": "#2E6FA0", "accent_h": "#3D82B8",
    "accent_d": "#2E6FA0", "band": "#252F38", "sel": "#33465A",
    "canvas": "#171C22", "hover": "#323B44",
    "btn_soft": "#2A3B4B", "btn_soft_fg": "#A8CBE8",
    "btn_hover": "#33485C", "btn_press": "#3A5065",
    "scroll": "#3A444E", "scroll_arrow": "#9AA6B2",
    "field": "#262E36", "field_bd": "#46525E",
    "menu_active": "#2B3F52",
    "about_bg": "#1B2128", "about_brand": "#16324B",
    "about_brand2": "#1D4568", "about_ink": "#DDE6EE",
    "about_line": "#3A444E", "about_gold": "#D4A45A",
    "about_mute": "#9FB0BE",
    "shadow": "#0F1419", "frame": "#48545F", "entry_focus": "#5FA8DD",
}

# ui 模块 C_* 全局常量 <-> 语义色名
CONST_MAP = {
    "C_BG": "bg", "C_PANEL": "panel", "C_TOOLBAR": "toolbar",
    "C_CARD": "card", "C_LINE": "line", "C_LINE_SOFT": "line_soft",
    "C_TEXT": "text", "C_MUTE": "mute", "C_FADE": "fade",
    "C_ICON": "icon", "C_ICON_BG": "icon_bg", "C_ICON_BD": "icon_bd",
    "C_BRAND": "brand", "C_ACCENT": "accent", "C_ACCENT_H": "accent_h",
    "C_ACCENT_D": "accent_d", "C_BAND": "band", "C_SEL": "sel",
    "C_CANVAS": "canvas", "C_HOVER": "hover",
}

# ------------------------------------------------------------------ 重着色映射
# (浅色, 作为背景时的深色, 作为前景/文字时的深色)
_PAIRS = [
    ("#FFFFFF", "#1E242B", "#FFFFFF"), ("#ffffff", "#1E242B", "#FFFFFF"),
    ("#FAFBFC", "#232A31", "#D8E2EB"), ("#F4F5F6", "#262D34", "#D0DAE4"),
    ("#F3F7FB", "#252F38", "#E0E8F0"), ("#E9F0F6", "#2A3B4B", "#D6E6F5"),
    ("#DEE9F3", "#33485C", "#D6E6F5"), ("#D5E1EC", "#35485B", "#D6E6F5"),
    ("#DDE8F1", "#33465A", "#D8E2EB"), ("#E4EDF6", "#2B3F52", "#D8E2EB"),
    ("#E9EFF5", "#2A3540", "#D8E2EB"), ("#E7E9EB", "#323B44", "#D8E2EB"),
    ("#E9EBED", "#303941", "#D8E2EB"), ("#E3E8EC", "#2F3943", "#D8E2EB"),
    ("#E2E6EA", "#39434D", "#D8E2EB"), ("#F0F2F4", "#303941", "#D8E2EB"),
    ("#F1F5F9", "#29343E", "#D8E2EB"), ("#EEF5FB", "#293744", "#D8E2EB"),
    ("#D9DDE1", "#3A444E", "#D8E2EB"), ("#DBDFE3", "#3A444E", "#D8E2EB"),
    ("#D6DADE", "#3A444E", "#D8E2EB"), ("#D8E2EC", "#3A444E", "#B9C4CE"),
    ("#FDF3E8", "#3A3228", "#E8D9B8"), ("#EEF3F8", "#1B2128", "#D8E2EB"),
    ("#C7CDD4", "#46525E", "#B9C4CE"), ("#C8CFD6", "#6F7C88", "#B9C4CE"),
    ("#C9D2DB", "#7A8793", "#B9C4CE"), ("#BFC7CE", "#4A5661", "#B9C4CE"),
    ("#CBDCEA", "#3D5164", "#A8CBE8"), ("#B9CFE1", "#40566B", "#A8CBE8"),
    ("#C6D6E4", "#3D5164", "#A8CBE8"), ("#D8E4EE", "#33465A", "#A8CBE8"),
    ("#D8E6F2", "#31485C", "#A8CBE8"), ("#C2D6EA", "#3C4A58", "#A8CBE8"),
    ("#BFD4E6", "#2E4256", "#BFD4E6"), ("#8FB4D4", "#2A3E52", "#8FB4D4"),
    ("#8B9299", "#171C22", "#98A5B2"), ("#7C868F", "#7C868F", "#9AA6B2"),
    ("#1F252C", "#1F252C", "#E6EDF3"), ("#33404D", "#33404D", "#D8E2EB"),
    ("#2A333D", "#2A333D", "#DDE6EE"), ("#26313C", "#26313C", "#D5DFE8"),
    ("#1F2933", "#1F2933", "#E0E8F0"), ("#1f2937", "#1f2937", "#E0E8F0"),
    ("#33475B", "#33475B", "#C8D5E1"), ("#3C4F60", "#3C4F60", "#B9C7D4"),
    ("#41505E", "#41505E", "#B0BDC9"), ("#5D646C", "#5D646C", "#A9B4BE"),
    ("#6B7885", "#6B7885", "#9CA9B5"), ("#6A7C8C", "#6A7C8C", "#9FB0BE"),
    ("#6B7580", "#6B7580", "#9AA8B5"), ("#98A2AC", "#98A2AC", "#A8B4BF"),
    ("#46545F", "#46545F", "#C8D3DE"), ("#4E5964", "#4E5964", "#B9C4CE"),
    ("#35618A", "#2E6FA0", "#7FB4E0"), ("#3F7099", "#3D82B8", "#8FC2E8"),
    ("#2A4E70", "#254A70", "#8FBFE8"), ("#22496B", "#22496B", "#A8CBE8"),
    ("#2B6CA3", "#2B6CA3", "#6EA8D8"), ("#123A5A", "#16324B", "#BFD4E6"),
    ("#1C527D", "#1D4568", "#BFD4E6"), ("#B4762A", "#4A3A24", "#D4A45A"),
    ("#6B4A17", "#3A3020", "#D8B56A"), ("#B03A3A", "#5A2E2E", "#E57A7A"),
    ("#C0392B", "#5E2E2B", "#E06B5B"), ("#B03A2E", "#5A2E2E", "#E57373"),
    ("#1F8A4C", "#224B38", "#5CC08A"), ("#188258", "#1E4634", "#4CAF7D"),
    ("#1F6FB2", "#1F4A72", "#5FA8DD"),
]
BG_MAP = {a.lower(): b for a, b, _c in _PAIRS}
FG_MAP = {a.lower(): c for a, _b, c in _PAIRS}
# 反向映射：夜间 -> 浅色。切回日间时控件当前是深色，必须用反向表才能变回来。
REV_BG_MAP = {b.lower(): a for a, b, _c in _PAIRS}
REV_FG_MAP = {c.lower(): a for a, _b, c in _PAIRS}

# ------------------------------------------------------------------ 状态
CURRENT = "light"


def palette():
    return DARK if CURRENT == "dark" else LIGHT


def t(key: str) -> str:
    """当前主题下的语义色。"""
    return palette().get(key, LIGHT.get(key, "#000000"))


def is_dark() -> bool:
    return CURRENT == "dark"


def _cfg_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".yanchi_license", "theme.json")


def load() -> str:
    global CURRENT
    try:
        with open(_cfg_path(), "r", encoding="utf-8") as f:
            CURRENT = "dark" if json.load(f).get("mode") == "dark" else "light"
    except Exception:
        CURRENT = "light"
    return CURRENT


def save() -> None:
    try:
        p = _cfg_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"mode": CURRENT}, f)
    except Exception:
        pass


def set_mode(mode: str) -> None:
    global CURRENT
    CURRENT = "dark" if mode == "dark" else "light"
    save()


def toggle() -> str:
    set_mode("light" if is_dark() else "dark")
    return CURRENT


def apply_globals(ui_module) -> None:
    """把当前主题写回界面模块的 C_* 全局常量（新建控件自动用新色）。"""
    pal = palette()
    for const, key in CONST_MAP.items():
        if hasattr(ui_module, const):
            setattr(ui_module, const, pal[key])


def map_bg(color) -> str:
    """按当前(目标)主题映射背景色：目标夜间用浅->深，目标浅色用深->浅。"""
    try:
        key = str(color).lower()
        return (BG_MAP if is_dark() else REV_BG_MAP).get(key, color)
    except Exception:
        return color


def map_fg(color) -> str:
    """按当前(目标)主题映射前景色：目标夜间用浅->深，目标浅色用深->浅。"""
    try:
        key = str(color).lower()
        return (FG_MAP if is_dark() else REV_FG_MAP).get(key, color)
    except Exception:
        return color
