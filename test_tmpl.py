# -*- coding: utf-8 -*-
"""模板版式 + 往返导入自检"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from openpyxl import load_workbook

from hydrocol import excel_io as E
from hydrocol.model import demo_project, PATTERN_CN


def cmp_project(a, b, tag):
    bad = []
    for k in ("company", "title", "hole_id", "scale", "x", "y", "h",
              "start_date", "end_date", "final_depth", "dia_open", "dip",
              "azimuth", "drawing_no", "serial_no", "author", "reviewer",
              "drafter", "chief", "legal", "tb_date", "source",
              "paper_width", "rqd_group"):
        va, vb = getattr(a, k), getattr(b, k)
        if str(va).strip() != str(vb).strip():
            bad.append(f"  {k}: {va!r} != {vb!r}")
    if len(a.layers) != len(b.layers):
        bad.append(f"  layers: {len(a.layers)} != {len(b.layers)}")
    else:
        for i, (x, y) in enumerate(zip(a.layers, b.layers)):
            for k in ("bottom_depth", "code", "lithology", "pattern",
                      "bore_dia", "casing", "description", "aquifer",
                      "aquifer_group", "remark"):
                if str(getattr(x, k)).strip() != str(getattr(y, k)).strip():
                    bad.append(f"  层{i + 1}.{k}: {getattr(x, k)!r} != {getattr(y, k)!r}")
    if len(a.rqd) != len(b.rqd):
        bad.append(f"  rqd: {len(a.rqd)} != {len(b.rqd)}")
    else:
        for i, (x, y) in enumerate(zip(a.rqd, b.rqd)):
            if abs(x.depth_to - y.depth_to) > 1e-6 or abs((x.value or 0) - (y.value or 0)) > 1e-6:
                bad.append(f"  rqd{i}: {x.depth_to}/{x.value} != {y.depth_to}/{y.value}")
                break
    if len(a.samples) != len(b.samples):
        bad.append(f"  samples: {len(a.samples)} != {len(b.samples)}")
    else:
        for i, (x, y) in enumerate(zip(a.samples, b.samples)):
            if str(x.no) != str(y.no) or abs(x.depth - y.depth) > 1e-6:
                bad.append(f"  smp{i}: {x.no}/{x.depth} != {y.no}/{y.depth}")
                break
    print(f"[{'OK ' if not bad else 'BAD'}] {tag}")
    for line in bad:
        print(line)
    return not bad


# 测试产物放系统临时目录，不在 output 里留下带后缀的模板副本
import tempfile
out_dir = tempfile.mkdtemp(prefix="HydroColumnCAD_tmpl_")

# ---------- 带示例数据
f1 = os.path.join(out_dir, E.TEMPLATE_NAME)
E.write_template(f1)
src = demo_project().prepare()
got = E.load(f1)
ok1 = cmp_project(src, got, "带示例：写出→读回")

# ---------- 空模板
f2 = os.path.join(out_dir, "空表模板.xlsx")
E.write_template(f2, with_demo=False)
p2 = E.load(f2)
print(f"[OK ] 空模板可读：{len(p2.layers)} 层 / {len(p2.rqd)} 条 RQD（兜底不崩）")

# ---------- 表结构
wb = load_workbook(f1)
print("工作表：", wb.sheetnames)
for ws in wb.worksheets:
    miss = []
    ncol = ws.max_column
    for r in range(1, 6):
        hs = [ws.cell(row=r, column=c).value for c in range(1, ncol + 1)]
        ne = [h for h in hs if h not in (None, "")]
        if ne and all(isinstance(h, str) for h in ne):
            pass
    print(f"  {ws.title}: {ws.max_row} 行 x {max(ncol, 1)} 列, "
          f"冻结={ws.freeze_panes}, 网格={ws.sheet_view.showGridLines}, "
          f"批注={sum(1 for row in ws.iter_rows() for c in row if c.comment)}")

# ---------- 表头识别（新版两行表头是否仍能匹配）
print("\n--- 表头匹配检查 ---")
for ws in wb.worksheets[:4]:
    for r in range(1, 8):
        hs = ["" if ws.cell(row=r, column=c).value is None
              else str(ws.cell(row=r, column=c).value)
              for c in range(1, ws.max_column + 1)]
        for kind, aliases, req, minc in E._HDR_SPECS:
            sp = E._find_cols(hs, aliases)
            if E._spec_ok(sp, req, minc):
                print(f"  {ws.title} 第{r}行 → {kind} {sp}  OK")
                break

sys.exit(0 if ok1 else 1)
