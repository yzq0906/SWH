# -*- coding: utf-8 -*-
"""工程数据模型：工程信息 + 分层 + RQD 明细 + 力学样，并完成所有派生计算。

关键规矩（按用户要求）：
1. 柱状图列宽固定，不随数据变化；
2. 图幅纵向长度 = 孔深 / 比例尺（1:200 时每米 5mm），一切深度按此比例定位；
3. RQD 横轴刻度按实测最大值自动取整到"好看"的刻度（如 25/50/75/100）；
4. RQD 每 10 条为一组算算术平均，标注在该组最后一条旁边；
5. 力学样按采样深度按比例定位。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Dict, Any


def _f(v, default=0.0) -> float:
    try:
        if v is None or (isinstance(v, str) and v.strip() == ""):
            return default
        return float(str(v).strip().replace("，", "").replace(",", ""))
    except Exception:
        return default


# ------------------------------------------------------------------ 花纹库
# key -> (中文名, 说明) ；实际绘制见 patterns.py
PATTERNS = {
    "soil":            "素填土/耕植土（斜短线+点）",
    "clay":            "粘土（水平短划）",
    "silty_clay":      "粉质粘土（短划+点）",
    "sand":            "砂（点阵）",
    "gravel":          "砾石/碎石（圆圈）",
    "eluvium":         "残坡积层（点+短划）",
    "weathered_fully": "全风化岩（密点）",
    "weathered_strong": "强风化岩（斜线+点）",
    "weathered_mid":   "中风化岩（交叉斜线+点）",
    "weathered_slight": "微风化岩（稀疏交叉线）",
    "granite":         "花岗岩（交叉线+点）",
    "limestone":       "灰岩（砖块）",
    "sandstone":       "砂岩（点线）",
    "mudstone":        "泥岩（水平虚线）",
    "phyllite":        "片岩/板岩（密集斜线）",
    "ore":             "矿体（网格+实心点）",
    "hatch45":         "45°斜线",
    "cross":           "交叉网格",
    "blank":           "空白",
}

PATTERN_ALIAS = {    "素填土": "soil", "填土": "soil", "耕植土": "soil", "腐殖土": "soil",
    "粘土": "clay", "黏土": "clay",
    "粉质粘土": "silty_clay", "粉质黏土": "silty_clay", "粉土": "silty_clay",
    "砂": "sand", "砂土": "sand", "细砂": "sand", "中砂": "sand", "粗砂": "sand",
    "砾": "gravel", "砾石": "gravel", "碎石": "gravel", "卵石": "gravel", "碎石土": "gravel",
    "残坡积": "eluvium", "残坡积层": "eluvium", "第四系": "eluvium", "坡积": "eluvium",
    "全风化": "weathered_fully", "全风化花岗岩": "weathered_fully",
    "强风化": "weathered_strong", "强风化花岗岩": "weathered_strong",
    "中风化": "weathered_mid", "中风化花岗岩": "weathered_mid",
    "微风化": "weathered_slight", "微风化花岗岩": "weathered_slight",
    "花岗岩": "granite", "未风化花岗岩": "granite",
    "灰岩": "limestone", "石灰岩": "limestone",
    "砂岩": "sandstone", "泥岩": "mudstone", "页岩": "mudstone",
    "片岩": "phyllite", "板岩": "phyllite", "千枚岩": "phyllite",
    "矿体": "ore", "矿": "ore",
    "斜线": "hatch45", "网格": "cross", "空白": "blank", "无": "blank",
}


# 花纹中文名（Excel 模板里给用户看和选的）
PATTERN_CN = {
    "soil": "素填土",
    "clay": "粘土",
    "silty_clay": "粉质粘土",
    "sand": "砂",
    "gravel": "砾石",
    "eluvium": "残坡积",
    "weathered_fully": "全风化岩",
    "weathered_strong": "强风化岩",
    "weathered_mid": "中风化岩",
    "weathered_slight": "微风化岩",
    "granite": "花岗岩",
    "limestone": "灰岩",
    "sandstone": "砂岩",
    "mudstone": "泥岩",
    "phyllite": "片岩",
    "ore": "矿体",
    "hatch45": "45°斜线",
    "cross": "交叉网格",
    "blank": "空白",
}


def norm_pattern(v: str) -> str:
    v = (v or "").strip()
    if v in PATTERNS:
        return v
    for k, p in PATTERN_ALIAS.items():
        if k and k in v:
            return p
    return "clay"


# ------------------------------------------------------------------ 分层
@dataclass
class Layer:
    bottom_depth: float = 0.0      # 层底深度 m
    code: str = ""                 # 地层代号
    lithology: str = ""            # 岩性名称
    pattern: str = "clay"          # 花纹 key（绘制用，由 pattern_name 归一化得到）
    pattern_name: str = ""         # 花纹名称（表格显示/用户花纹库里选的中文名）
    bore_dia: str = ""             # 钻孔/终孔直径 mm（本层）
    dia_from: str = ""             # 换径孔深 m：本层孔径从这个深度开始生效
                                   # （留空 = 随层顶；可填在地层中间，
                                   #   钻孔结构列的台阶就画在这个深度）
    casing: str = ""               # 套管、水泥护壁等结构说明
    description: str = ""          # 水文地质及工程地质特征
    aquifer: str = ""              # 含隔水层判断：含水层 / 隔水层 / 弱含水层
    aquifer_group: str = ""        # 含水层岩组划分
    remark: str = ""               # 备注

    # 派生
    top_depth: float = 0.0
    thickness: float = 0.0
    top_elev: float = 0.0
    bottom_elev: float = 0.0


@dataclass
class RQDItem:
    seq: int = 0
    depth_from: float = 0.0
    depth_to: float = 0.0
    value: Optional[float] = None

    # 派生（分组统计）
    group_index: int = 0
    group_avg: Optional[float] = None
    is_group_last: bool = False

    @property
    def mid(self) -> float:
        if self.depth_to > self.depth_from:
            return (self.depth_from + self.depth_to) / 2.0
        return self.depth_from


@dataclass
class Sample:
    no: str = ""
    depth: float = 0.0
    depth_to: Optional[float] = None
    note: str = ""


# ------------------------------------------------------------------ 工程
@dataclass
class Project:
    # —— 图面基本信息 ——
    company: str = ""              # 单位名称（图签首行）
    title: str = ""                # 图名
    hole_id: str = "ZK1"           # 孔号
    scale: int = 200               # 比例尺分母
    x: str = ""                    # 孔口坐标 X
    y: str = ""                    # 孔口坐标 Y
    h: str = ""                    # 孔口标高 H（m）
    start_date: str = ""
    end_date: str = ""
    final_depth: float = 0.0       # 终孔深度 m（0=取最后一层底深）
    azimuth: str = ""              # 开孔方位角
    dip: str = "90"                # 开孔倾角
    dia_open: str = ""             # 开孔直径 mm

    # —— 图签 ——
    author: str = ""               # 拟编（工程默认值，不预置人名）
    reviewer: str = ""             # 审核
    drafter: str = ""              # 制图
    chief: str = ""                # 总工程师
    legal: str = ""                # 法人代表
    drawing_no: str = ""           # 图号
    serial_no: str = ""            # 顺序号
    tb_date: str = ""              # 日期
    source: str = ""               # 资料来源

    # —— 版式选项 ——
    paper_width: float = 280.0     # 图幅宽下限 mm（列宽固定；实际出图宽由表格+图签决定）
    rqd_group: int = 10            # RQD 每几组算平均
    rqd_axis_max: float = 0.0      # RQD 横轴上限，0=按数据自动
    show_rqd_ticks: bool = True

    # —— 数据 ——
    layers: List[Layer] = field(default_factory=list)
    rqd: List[RQDItem] = field(default_factory=list)
    samples: List[Sample] = field(default_factory=list)

    extra_note: str = ""

    # ------------------------------------------------ 派生
    def prepare(self) -> "Project":
        """按深度排序并计算层厚、标高、RQD 分组与横轴刻度。"""
        self.layers = [l for l in self.layers if _f(l.bottom_depth) > 0]
        self.layers.sort(key=lambda l: _f(l.bottom_depth))
        h0 = _f(self.h, 0.0)
        top = 0.0
        for l in self.layers:
            l.bottom_depth = _f(l.bottom_depth)
            l.top_depth = top
            l.thickness = round(l.bottom_depth - top, 3)
            l.top_elev = round(h0 - top, 3)
            l.bottom_elev = round(h0 - l.bottom_depth, 3)
            # 花纹名称优先：用户从花纹库选的中文名 → 归一化成绘制 key；
            # 旧工程/Excel 只写 key 或写自定义花纹名时都保留显示名称，保证兼容。
            name = (l.pattern_name or "").strip()
            raw = (l.pattern or "").strip()
            if name:
                # 界面里已明确设置了花纹名称
                l.pattern = norm_pattern(name)
            elif raw in PATTERNS:
                # 内部 key（旧工程 / 新增空白层）
                l.pattern = raw
                l.pattern_name = PATTERN_CN.get(raw, raw)
            else:
                # Excel 导入进来的花纹名称：保留原名，尽力推导绘制 key
                l.pattern_name = raw
                l.pattern = norm_pattern(raw)
            top = l.bottom_depth

        if self.final_depth <= 0:
            self.final_depth = self.layers[-1].bottom_depth if self.layers else 0.0
        if self.layers and self.layers[-1].bottom_depth < self.final_depth:
            # 数据未覆盖到终孔深度时补一层空白，保证图幅与孔深一致
            l = Layer(bottom_depth=self.final_depth, code="", lithology="",
                      pattern="blank")
            l.top_depth = self.layers[-1].bottom_depth
            l.thickness = round(self.final_depth - l.top_depth, 3)
            l.top_elev = round(h0 - l.top_depth, 3)
            l.bottom_elev = round(h0 - self.final_depth, 3)
            self.layers.append(l)

        # RQD 排序 + 分组
        # 不再录入起始深度：回次连续，起始深度 = 上一回次终止深度（首条从 0 起）
        self.rqd = [r for r in self.rqd if r.value is not None]
        for r in self.rqd:
            r.depth_to = _f(r.depth_to, 0.0)
        self.rqd = [r for r in self.rqd if r.depth_to > 0]
        self.rqd.sort(key=lambda r: r.depth_to)
        prev = 0.0
        for r in self.rqd:
            df = _f(r.depth_from, 0.0)
            if df <= 0 or df >= r.depth_to:
                r.depth_from = prev
            prev = r.depth_to
        g = max(1, int(self.rqd_group or 10))
        for i, r in enumerate(self.rqd):
            r.seq = i + 1
            r.group_index = i // g
            r.is_group_last = (i % g == g - 1) or (i == len(self.rqd) - 1)
        for gi in range(0, len(self.rqd), g):
            grp = self.rqd[gi:gi + g]
            vals = [x.value for x in grp if x.value is not None]
            avg = round(sum(vals) / len(vals), 1) if vals else None
            if grp:
                grp[-1].group_avg = avg
                grp[-1].is_group_last = True
        return self

    @property
    def h0(self) -> float:
        return _f(self.h, 0.0)

    def rqd_axis(self, col_w: float = 20.0) -> tuple:
        """返回 (上限, 刻度列表)。按【实测数值大小 + 列宽】自动设计比例尺。

        设计目标（用户 2026-11-11 要求）：
          ① 比例尺跟着数值走 —— 上限取「好看的整数刻度」的整数倍，最大值
             至少占满列宽 65%，不让整片剖面挤在左边一条缝里；
          ② 刻度数量跟着列宽走 —— 20mm 列宽最多 4 等分（表头只写 3 个内刻度
             数字），列更窄就自动减到 3 等分、2 等分，数字不会挤成一团；
          ③ 刻度优先取整数（1/2/5/10/20/25/50/100），数值很小时才用 0.5，
             保证表头里读得出「5 10 15」而不是「4.25 8.5 12.75」。

        col_w 缺省 20mm（RQD 列标准宽度），自检/审计不传参时行为一致。
        """
        vals = [r.value for r in self.rqd if r.value is not None]
        vmax = max(vals) if vals else 100.0
        if vmax <= 0:
            vmax = 100.0
        fixed = float(self.rqd_axis_max or 0.0)
        top = fixed if fixed > 0 else None

        # 候选步长：1-2-5 系列；数值 ≥4 时只用整步长，避免 2.5/7.5 这类刻度
        steps = ([1.0, 2.0, 5.0, 10.0, 20.0, 25.0, 50.0, 100.0, 200.0,
                  250.0, 500.0]
                 if vmax >= 4 else [0.5, 1.0, 2.0, 5.0, 10.0])
        # 列宽能容纳几等分：表头只写「内刻度」数字（0 与上限不写），
        # 相邻数字之间至少留 1.2mm，否则自动减少等分数。
        def _fits(t, div):
            inner = t * (div - 1) / div          # 最大的那个内刻度值
            lab_w = 0.62 * 2.5 * len(f"{inner:g}") + 1.2
            return div * lab_w <= col_w

        if top is not None:
            div = 4
            while div > 2 and not _fits(top, div):
                div -= 1
            step = top / div
            return top, [step * i for i in range(div + 1)]

        best = None                       # (top, -div, step, div)
        for div in range(2, 5):
            for st in steps:
                t = st * div
                if t < vmax - 1e-9 or t > vmax * 2.2 or not _fits(t, div):
                    continue
                key = (t, -div)
                if best is None or key < best[0]:
                    best = (key, st, div, t)
        if best is None:                  # 列太窄排不下内刻度：只分 2 等分
            for div in (2, 1):
                st = max(1.0, round(vmax / div))
                t = st * div
                if t >= vmax - 1e-9:
                    return t, [st * i for i in range(div + 1)]
            return 100.0, [50.0 * i for i in range(3)]
        _key, step, div, top = best
        return top, [step * i for i in range(div + 1)]

    # ------------------------------------------------ 序列化
    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        p = cls()
        for k, v in (d or {}).items():
            if k == "layers":
                p.layers = [Layer(**{kk: vv for kk, vv in x.items()
                                     if kk in Layer.__dataclass_fields__}) for x in v]
            elif k == "rqd":
                p.rqd = [RQDItem(**{kk: vv for kk, vv in x.items()
                                    if kk in RQDItem.__dataclass_fields__}) for x in v]
            elif k == "samples":
                p.samples = [Sample(**{kk: vv for kk, vv in x.items()
                                       if kk in Sample.__dataclass_fields__}) for x in v]
            elif k in cls.__dataclass_fields__:
                setattr(p, k, v)
        return p.prepare()

    def save(self, path: str):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


# ------------------------------------------------------------------ 示例工程
def demo_project() -> Project:
    """示例工程 ZK102（隐私信息已用 xxx 占位，可直接出图看效果）。

    坐标 X/Y 为占位文本；孔口标高 H 保留数值，示例才能演示
    层底标高 = H − 层底深度 的自动计算。
    """
    p = Project(
        company="xxx",
        title="xxx建筑用花岗岩矿ZK102水文地质工程地质柱状图",
        hole_id="ZK102", scale=200,
        x="xxx", y="xxx", h="1000.00",
        start_date="2026年4月17日", end_date="2026年4月22日",
        final_depth=122.60, azimuth="", dip="90°", dia_open="91",
        author="xxx", reviewer="xxx", drafter="xxx",
        chief="xxx", legal="xxx",
        drawing_no="12", serial_no="32", tb_date="2026.5", source="实地编录",
    )
    L = p.layers
    # 注意：一律用关键字传参，避免以后再加字段时位置错位
    L.append(Layer(
        bottom_depth=4.50, code="Q_4^{es}", lithology="第四系残坡积层",
        pattern="eluvium", bore_dia="130", dia_from="", casing="水泥",
        description="褐红色、褐黄色粉质粘土，含石英砂砾及植物根系，结构松散，稍湿，可塑。"
                    "属孔隙潜水含水层，富水性弱，透水性较差。",
        aquifer="含水层", aquifer_group="松散岩类孔隙含水层\n松散软弱岩组",
        remark="孔口段，下 φ110 套管护壁"))
    L.append(Layer(
        bottom_depth=14.00, code="γ_5^3", lithology="全风化花岗岩",
        pattern="weathered_fully", bore_dia="110", dia_from="", casing="泥球封孔",
        description="褐黄、灰白色，原岩结构基本破坏，岩芯呈土状、砂状，手捏易碎，遇水易软化崩解；"
                    "岩芯采取率低，RQD 值小，属极破碎岩体。",
        aquifer="弱含水层", aquifer_group="基岩风化裂隙含水层\n较软岩组", remark=""))
    L.append(Layer(
        bottom_depth=26.50, code="γ_5^3", lithology="强风化花岗岩",
        pattern="weathered_strong", bore_dia="91", dia_from="", casing="",
        description="灰白、浅肉红色，中粗粒花岗结构，风化裂隙很发育，裂隙面多见铁锰质浸染，"
                    "岩芯呈碎块状、短柱状，锤击易碎，岩石质量极差。",
        aquifer="含水层", aquifer_group="基岩风化裂隙含水层\n较硬岩组",
        remark="风化裂隙带，为主要含水段"))
    L.append(Layer(
        bottom_depth=48.00, code="γ_5^3", lithology="中风化花岗岩",
        pattern="weathered_mid", bore_dia="91", dia_from="", casing="",
        description="浅肉红色，中粗粒花岗结构，块状构造，主要矿物为钾长石、斜长石、石英及黑云母；"
                    "裂隙较发育，岩芯呈短柱状、柱状，锤击声脆，RQD 一般。",
        aquifer="弱含水层", aquifer_group="基岩构造裂隙含水层\n较硬岩组", remark=""))
    L.append(Layer(
        bottom_depth=82.00, code="γ_5^3", lithology="微风化花岗岩",
        pattern="weathered_slight", bore_dia="91", dia_from="", casing="",
        description="肉红色，中粗粒花岗结构，岩质坚硬，裂隙不发育，岩芯多呈长柱状，"
                    "锤击声清脆，RQD 值较高，属较完整岩体。",
        aquifer="隔水层", aquifer_group="相对隔水层\n坚硬岩组", remark=""))
    L.append(Layer(
        bottom_depth=122.60, code="γ_5^3", lithology="未风化花岗岩",
        pattern="granite", bore_dia="91", dia_from="", casing="",
        description="肉红色，中粗粒花岗结构，块状构造，岩质新鲜坚硬，裂隙不发育，"
                    "岩芯呈长柱状，采取率高，RQD 值高，可作建筑用花岗岩矿体。",
        aquifer="隔水层", aquifer_group="相对隔水层\n坚硬岩组",
        remark="矿体主要赋存段，质量满足建筑用石料要求"))

    # RQD 明细：自 4.50m 起按 2.00m 回次编录
    vals = [0, 0, 12, 18, 15, 22, 26, 20, 28, 24, 30, 27,
            35, 42, 38, 45, 40, 48, 52, 44, 50, 55,
            58, 62, 60, 66, 64, 70, 68, 72, 66, 74,
            78, 76, 80, 74, 82, 79, 85, 81, 86, 83,
            88, 84, 90, 86, 89, 92, 87, 91, 88, 90,
            93, 90, 94, 91, 95, 92, 96, 93, 95, 94]
    # 起始深度不再录入：回次从孔口 0m 连续编录，上部土层段 RQD 记 0（不上图）
    d0, step = 0.00, 2.00
    for i, v in enumerate(vals):
        a = round(d0 + i * step, 2)
        b = round(min(a + step, p.final_depth), 2)
        p.rqd.append(RQDItem(seq=i + 1, depth_from=a, depth_to=b, value=float(v)))

    # 力学样（照参考图：只写编号、按取样深度定位，画成列内通栏小格）
    p.samples = [
        Sample("XY1-1", 12.5, None, "全风化花岗岩"),
        Sample("XY1-2", 30.0, None, "强风化花岗岩"),
        Sample("XY2-1", 55.0, None, "中风化花岗岩"),
        Sample("XY2-2", 88.0, None, "微风化花岗岩"),
        Sample("XY3-1", 112.0, None, "未风化花岗岩"),
    ]
    return p.prepare()
