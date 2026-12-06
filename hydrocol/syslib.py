# -*- coding: utf-8 -*-
"""MapGIS 系统库 / 花纹库配置 + 地质描述推荐 + 可选项数据。

用户要求（2026-11-17）：
1. 导出 MapGIS 前，让用户自行配置本机 MapGIS 的「系统库目录」和「花纹库」；
2. 表格「花纹名称」列的数据读取用户花纹库（自动解析 FILLGRPH.txt），
   读不到时可用内置名称并允许手工补充；
3. 「水文地质及地质特征描述」根据花纹名称给出推荐描述，用户可修改；
4. 「含隔水层判断」「含水层岩组划分」提供可选项供用户选择。

MapGIS 6.7 系统库目录约定（见 MapGIS 帮助与系统库编辑资料）：
    slib/
      ├─ SUBGRAPH.LIB    子图（符号）库
      ├─ FILLGRPH.LIB    填充图案（花纹）库
      ├─ LINESTY.LIB     线型库
      ├─ COLORLib.LIB    颜色库
      └─ FILLGRPH.txt    花纹名称表（可选，按花纹编号顺序一行一个名称）
花纹名称表并非所有系统库都有（很多单位的花纹库"没有名字"），
因此本模块按「FILLGRPH.txt → 花纹库同目录 *.txt → 内置 PATTERN_CN → 手工补充」
的优先级汇总，保证任何情况下下拉都有可选数据。
"""
from __future__ import annotations

import json
import os
import sys
from typing import Dict, List, Optional, Tuple

from .model import PATTERN_CN, PATTERN_ALIAS, norm_pattern

# ------------------------------------------------------------------ 配置持久化
# 放在用户主目录的隐藏目录，避免 EXE 同级目录只读导致配置写不进去
# （与 license_client 的 ~/.yanchi_license 同一思路）。
CONFIG_DIR_NAME = ".hydrocol_syslib"
CONFIG_FILE_NAME = "config.json"

DEFAULT_CONFIG: Dict[str, object] = {
    "slib_dir": "",        # MapGIS 系统库目录（含 FILLGRPH.LIB 等）
    "fillgrph_lib": "",    # 花纹库文件 FILLGRPH.LIB 的完整路径（可选，可由 slib_dir 推导）
    "pattern_txt": "",     # 花纹名称表 FILLGRPH.txt 的完整路径（可选，可自动查找）
    "custom_patterns": [], # 用户手工补充的花纹名称
}


def _config_dir() -> str:
    try:
        return os.path.join(os.path.expanduser("~"), CONFIG_DIR_NAME)
    except Exception:
        base = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) \
            else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(base, CONFIG_DIR_NAME)


def config_path() -> str:
    return os.path.join(_config_dir(), CONFIG_FILE_NAME)


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        p = config_path()
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for k in DEFAULT_CONFIG:
                    if k in data:
                        cfg[k] = data[k]
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> str:
    d = _config_dir()
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, CONFIG_FILE_NAME)
    out = {k: cfg.get(k, v) for k, v in DEFAULT_CONFIG.items()}
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return p


# ------------------------------------------------------------------ 花纹名称读取
def _decode_lines(path: str) -> List[str]:
    """按常见编码尝试读取文本行（MapGIS 系统库多为 GBK/ANSI）。"""
    raw = None
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except Exception:
        return []
    for enc in ("utf-8-sig", "gb18030", "gbk", "utf-8", "latin-1"):
        try:
            return raw.decode(enc).splitlines()
        except Exception:
            continue
    return []


def parse_pattern_txt(path: str) -> List[str]:
    """解析花纹名称表：一行一个名称，允许"编号 名称"/"编号、名称"前缀。

    返回清洗后的名称列表（保序去重）。
    """
    names: List[str] = []
    seen = set()
    for line in _decode_lines(path):
        s = line.strip().lstrip("\ufeff").strip()
        if not s:
            continue
        # 去掉 "1 粘土" / "1、粘土" / "01.粘土" / "1,粘土" 等编号前缀
        import re
        s = re.sub(r"^\d{1,4}\s*[、.,．:：\-]\s*", "", s)
        s = re.sub(r"^\d{1,4}\s+", "", s).strip()
        if not s or len(s) > 40:
            continue
        # 跳过明显不是名称的行
        low = s.lower()
        if low in ("name", "花纹名称", "图案名称", "序号", "编号") or s.isdigit():
            continue
        if s not in seen:
            seen.add(s)
            names.append(s)
    return names


def find_pattern_txt(cfg: dict) -> str:
    """按配置定位花纹名称表文件，返回找到的路径（找不到返回空串）。"""
    explicit = str(cfg.get("pattern_txt") or "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit

    candidates = []
    fill = str(cfg.get("fillgrph_lib") or "").strip()
    slib = str(cfg.get("slib_dir") or "").strip()
    if fill:
        d = fill if os.path.isdir(fill) else os.path.dirname(fill)
        candidates.append(d)
    if slib:
        candidates.append(slib)
        candidates.append(os.path.join(slib, "slib"))
    seen = set()
    for d in candidates:
        if not d or d in seen or not os.path.isdir(d):
            continue
        seen.add(d)
        try:
            for fn in os.listdir(d):
                if fn.lower() in ("fillgrph.txt", "fillgraph.txt", "pattern.txt", "花纹.txt"):
                    return os.path.join(d, fn)
        except Exception:
            continue
    return ""


def read_user_pattern_names(cfg: dict) -> Tuple[List[str], str]:
    """读取用户花纹库中的花纹名称。

    返回 (名称列表, 来源说明)。来源说明用于界面提示。
    """
    names: List[str] = []
    sources: List[str] = []
    txt = find_pattern_txt(cfg)
    if txt:
        got = parse_pattern_txt(txt)
        if got:
            names.extend(got)
            sources.append(os.path.basename(txt) + "（%d 项）" % len(got))
    # 用户手工补充
    custom = cfg.get("custom_patterns") or []
    if isinstance(custom, str):
        custom = [x for x in custom.replace("，", ",").split(",")]
    for n in custom:
        n = str(n).strip()
        if n and n not in names:
            names.append(n)
    if custom:
        sources.append("手工补充")
    if not names:
        sources.append("未发现花纹名称表，已加载内置名称")
    return names, " + ".join(sources)


def all_pattern_names(cfg: dict) -> List[str]:
    """表格/Excel 花纹名称下拉的最终选项 = 用户花纹库名称 + 内置名称。

    用户花纹库名称优先展示；内置名称保底，确保任何情况下下拉非空且绘制可解析。
    """
    user, _ = read_user_pattern_names(cfg)
    out: List[str] = []
    for n in user:
        if n not in out:
            out.append(n)
    for n in PATTERN_CN.values():
        if n not in out:
            out.append(n)
    return out


def name_to_key(name: str) -> str:
    """花纹名称 → 绘制引擎可识别的 key（复用 model 的归一化规则）。"""
    return norm_pattern(name)


# ------------------------------------------------------------------ 推荐描述
# 规则表：(匹配关键词元组, 推荐描述)。命中多个时取匹配词最长者。
_DESC_RULES: List[Tuple[Tuple[str, ...], str]] = [
    (("全风化",),
     "原岩结构基本破坏，仅残余少量原生矿物，岩芯呈土状、砂状，手捏易碎，遇水易软化崩解；"
     "岩芯采取率低，RQD 值小，属极破碎岩体，透水性较弱。"),
    (("强风化",),
     "风化裂隙很发育，裂隙面多见铁锰质浸染，岩芯呈碎块状、短柱状，锤击易碎，岩石质量极差；"
     "属基岩风化裂隙含水层，富水性不均。"),
    (("中风化",),
     "裂隙较发育，岩芯呈短柱状、柱状，锤击声脆，岩石质量一般；"
     "为基岩构造裂隙含水层，富水性弱～中等。"),
    (("微风化", "未风化", "新鲜"),
     "岩质坚硬，裂隙不发育，岩芯多呈长柱状，锤击声清脆，RQD 值较高，属较完整岩体；"
     "为相对隔水层，透水性差。"),
    (("淤泥", "淤泥质"),
     "灰黑色、流塑～软塑，含有机质及臭味，高压缩性，强度低，属软弱土层，透水性差，不宜作持力层。"),
    (("粉质粘土", "粉质黏土"),
     "黄褐、褐红色，可塑，含少量石英砂砾，切面较光滑，无摇振反应，干强度中等，韧性中等；"
     "属孔隙潜水含水层，富水性弱。"),
    (("粘土", "黏土"),
     "褐黄、棕红色，硬塑～可塑，切面光滑，干强度高，韧性高，含少量铁锰质结核；"
     "透水性差，为相对隔水层。"),
    (("粉土",),
     "灰黄色，稍密，摇振反应迅速，干强度低，韧性低，含云母片；属弱透水层。"),
    (("砾石", "碎石", "卵石", "砾"),
     "杂色，中密～密实，砾石成分以石英、长石为主，磨圆度较好，粒径 2～20mm，孔隙发育；"
     "属孔隙潜水含水层，富水性强，透水性好。"),
    (("细砂", "中砂", "粗砂", "砂"),
     "灰黄、浅灰色，松散～稍密，颗粒均匀，分选较好，含少量泥质；"
     "属孔隙含水层，富水性中等。"),
    (("残坡积", "残积", "坡积", "第四系"),
     "褐红、褐黄色粉质粘土，含石英砂砾及植物根系，结构松散，稍湿，可塑；"
     "属孔隙潜水含水层，富水性弱，透水性较差。"),
    (("素填土", "填土", "耕植土"),
     "灰黄、褐色，松散，由粘性土夹碎石、建筑垃圾组成，含植物根系，均匀性差；"
     "属人工填土层，透水性不均。"),
    (("花岗岩", "花岗"),
     "浅肉红、灰白色，中粗粒花岗结构，块状构造，主要矿物为钾长石、斜长石、石英及黑云母，"
     "岩质坚硬，岩芯完整。"),
    (("灰岩", "石灰岩", "白云岩"),
     "灰白、深灰色，隐晶～细晶结构，块状构造，岩溶裂隙较发育，岩芯呈柱状；"
     "属岩溶裂隙含水层，富水性不均。"),
    (("砂岩",),
     "灰黄、灰白色，细粒砂状结构，层状构造，泥质胶结，岩芯呈柱状，锤击声哑；"
     "属碎屑岩裂隙含水层，富水性弱。"),
    (("泥岩", "页岩"),
     "灰绿、紫红色，泥质结构，薄层状构造，遇水易软化崩解，岩芯呈碎块状；"
     "为相对隔水层。"),
    (("片岩", "板岩", "千枚岩", "片麻岩"),
     "灰绿色，鳞片变晶结构，片理发育，岩芯呈片状、碎块状，工程性质较差；"
     "属变质岩裂隙含水层，富水性弱。"),
    (("矿体", "矿石"),
     "矿体呈脉状、透镜状产出，矿石结构致密，金属矿物呈浸染状、细脉状分布，"
     "岩芯采取率高，具工业利用价值。"),
    (("45°斜线", "斜线", "交叉网格", "网格", "空白", "无"),
     ""),  # 纯图例花纹，不给地质描述
]

_FALLBACK_DESC = (
    "颜色、结构构造及矿物成分按岩性定名；岩芯较完整，锤击声脆，强度中等；"
    "地下水类型为基岩裂隙水，富水性弱，透水性较差。"
)


def recommend_description(pattern_name: str, lithology: str = "") -> str:
    """根据花纹名称（可结合岩性名称）给出推荐描述；用户可再修改。"""
    text = (pattern_name or "").strip() or (lithology or "").strip()
    if not text:
        return ""
    best_kw = ""
    best_desc = ""
    for kws, desc in _DESC_RULES:
        for kw in kws:
            if kw in text and len(kw) > len(best_kw):
                best_kw, best_desc = kw, desc
    if best_kw:
        return best_desc
    # 岩性名称兜底匹配
    if lithology:
        for kws, desc in _DESC_RULES:
            for kw in kws:
                if kw in lithology and len(kw) > len(best_kw):
                    best_kw, best_desc = kw, desc
        if best_kw:
            return best_desc
    return _FALLBACK_DESC


# ------------------------------------------------------------------ 可选项数据
AQUIFER_OPTIONS: List[str] = ["含水层", "弱含水层", "隔水层", "相对隔水层"]

# 岩组划分：示例工程里是"含水层类型\n岩组"两行写法，这里给出成套选项，
# 也保留单行岩性名称选项，用户可在编辑框内自由修改。
AQUIFER_GROUP_OPTIONS: List[str] = [
    "松散岩类孔隙含水层\n松散软弱岩组",
    "基岩风化裂隙含水层\n较软岩组",
    "基岩风化裂隙含水层\n较硬岩组",
    "基岩构造裂隙含水层\n较硬岩组",
    "岩溶裂隙含水层\n较硬岩组",
    "相对隔水层\n坚硬岩组",
    "松散岩类孔隙含水层",
    "基岩风化裂隙含水层",
    "基岩构造裂隙含水层",
    "岩溶裂隙含水层",
    "相对隔水层",
    "松散软弱岩组",
    "较软岩组",
    "较硬岩组",
    "坚硬岩组",
]


def export_note(cfg: dict) -> str:
    """生成随 MapGIS 导出目录保存的系统库配置说明文本。"""
    slib = str(cfg.get("slib_dir") or "").strip() or "（未配置）"
    fill = str(cfg.get("fillgrph_lib") or "").strip() or "（未配置，按系统库目录推导）"
    txt, src = read_user_pattern_names(cfg)
    return (
        "水文绘 · MapGIS 导出所用系统库 / 花纹库配置\n"
        "==========================================\n"
        "系统库目录：%s\n"
        "花纹库文件：%s\n"
        "花纹名称来源：%s\n"
        "花纹名称（前 30 项）：%s\n\n"
        "说明：导出的 .wt/.wl/.wp/.mpj 为 MapGIS 6.7 工程文件。\n"
        "若在 MapGIS 中打开后图例显示异常，请将本机的系统库目录\n"
        "设置为上面记录的目录（MapGIS：系统设置 → 系统库目录）。\n"
        % (slib, fill, src, "、".join(txt[:30]))
    )
