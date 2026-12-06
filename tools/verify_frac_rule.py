# -*- coding: utf-8 -*-
"""用参考工程 ZK102.WT 的实测数据验证「分数块」规则。

假设：MapGIS 把 "/A/B/" 渲染成【真分数】（分子在上 / 分母在下 / 中间一条线），
      分数块的【左端】= 注记记录的 x，块宽 = max(分子宽, 分母宽)。
验证：块中心是否落在所在列的列心上。
"""
from __future__ import annotations

# (名称, 文本, 记录x, 字高h, 字宽w, 字间距, 列心)
ROWS = [
    ("第三列表头分数", "/深 度/标 高/", 956.73, 3.5, 3.5, 0.0, 961.67),
    ("含水层列表头",   "/含水层/岩组划分/", 1159.97, 3.5, 3.5, 1.0, 1169.17),
    ("aqg表体1", "/松散岩类孔隙含水层/松散软弱岩组/", 1155.52, 3.0, 3.0, 0.0, 1169.17),
    ("aqg表体2", "/风化带网状裂隙含水层/坚硬花岗岩岩组/", 1154.08, 3.0, 3.0, 0.0, 1169.17),
    ("第三列表体", "/122.6/884.32/", 956.19, 3.5, 3.5, 0.0, 961.67),
    ("第三列表体2", "/4.5/884.32/", 956.21, 3.5, 3.5, 0.0, 961.67),
]


def w_cjk(s, w):
    """汉字串宽：字宽×字数 + 字间距×(字数-1)（汉字全角）。"""
    return len(s) * w


def w_mixed(s, w, h):
    """混合串宽：汉字 = 字宽，ASCII = 字高/2。"""
    t = 0.0
    for ch in s:
        t += w if ord(ch) > 0x2000 else h / 2.0
    return t


def run(label, wf):
    print(f"\n===== {label} =====")
    print(f"{'名称':<16}{'分子宽':>9}{'分母宽':>9}{'块宽':>9}"
          f"{'块中心':>10}{'列心':>10}{'偏差':>8}")
    worst = 0.0
    for name, txt, x, h, w, trk, colc in ROWS:
        body = txt.strip("/")
        a, _, b = body.partition("/")
        wa = wf(a, w, h) + trk * max(0, len(a) - 1)
        wb = wf(b, w, h) + trk * max(0, len(b) - 1)
        blk = max(wa, wb)
        c = x + blk / 2.0
        worst = max(worst, abs(c - colc))
        print(f"{name:<16}{wa:9.2f}{wb:9.2f}{blk:9.2f}{c:10.2f}"
              f"{colc:10.2f}{c - colc:+8.2f}")
    print(f"最大偏差 {worst:.2f} mm")
    return worst


if __name__ == "__main__":
    run("汉字全角（ASCII 也按字宽算）", lambda s, w, h: len(s) * w)
    run("ASCII 半角 = 字高/2", w_mixed)
