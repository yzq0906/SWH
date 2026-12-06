# -*- coding: utf-8 -*-
"""对比参考工程 ZK102.WT 与本软件导出 .wt 的关键注记坐标。

用法：python tools/cmp_ref.py
输出：标题、第三列表头 /深度/标高/、aqg 表头 /含水层/岩组划分/ 与
      该列表体文本的坐标/宽度对比。
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from hydrocol import render_mapgis  # noqa: E402

REF = r"C:\Users\82235\OneDrive\Desktop\32.ZK102水文柱状图\ZK102.WT"
OUR = os.path.join(BASE, "output", "ZK102_MapGIS", "ZK102.wt")


def dump(path, tag):
    notes, _ext = render_mapgis.read_back("wt", path)
    print(f"\n===== {tag}  ({os.path.basename(path)})  共 {len(notes)} 条注记 =====")
    for i, (m, _t) in enumerate(notes):
        s = m.text.replace("\n", "\\n")
        print(f"[{i:3d}] x={m.x:9.2f} y={m.y:9.2f} h={m.h:5.2f} w={m.w:5.2f} "
              f"trk={m.track:4.1f} v={int(m.vertical)} fc={m.font_code} "
              f"lay={int(m.is_layout)} | {s[:46]}")
    return notes


def find(notes, *keys):
    out = []
    for i, (m, _t) in enumerate(notes):
        s = m.text.replace("\n", "")
        if all(k in s for k in keys):
            out.append((i, m))
    return out


if __name__ == "__main__":
    ref = dump(REF, "参考工程")
    our = dump(OUR, "本软件导出")
    for tag, notes in (("参考", ref), ("本软件", our)):
        print(f"\n----- {tag} 关键注记 -----")
        for key in ("柱状图", "深度", "标高", "含水层", "岩组", "含隔水层"):
            for i, m in find(notes, key):
                print(f"  {key:>6} [{i:3d}] x={m.x:9.2f} y={m.y:9.2f} "
                      f"h={m.h:5.2f} w={m.w:5.2f} trk={m.track:4.1f} "
                      f"| {m.text.replace(chr(10), '/')[:40]}")
