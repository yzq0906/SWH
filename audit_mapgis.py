# -*- coding: utf-8 -*-
"""MapGIS 兼容性审计：确保导出的 DXF 转 MapGIS 后中文不乱码、图形不丢。

检查项（每一条都是实际踩过的坑）：
  1. 版本 R2000（AC1015）—— 老 MapGIS / 国产 CAD 对更新版本支持不稳；
  2. 头 $DWGCODEPAGE = ANSI_936 —— 声明 GBK，与字节一致；
  3. 文件字节整体可按 GBK 解码（且不是 UTF-8 双编码）；
  4. 没有 \\U+XXXX 转义 —— 这种转义在 MapGIS 里会原样显示成乱码；
  5. 所有文字内容都能 GBK 编码（无生僻字/上下标 Unicode）；
  6. 图层名、样式名、字体名、线型名、块名全部 ASCII；
  7. 实体类型只用 MapGIS 稳定支持的（LINE / POLYLINE / CIRCLE / ARC /
     TEXT / SOLID），不含 LWPOLYLINE / SPLINE / MTEXT / INSERT；
  8. 不出现 TrueColor（MapGIS 只认 ACI 索引色）；
  9. 每条 TEXT 都引用了 HZ（黑体）样式，且内容非空；
 10. 文字样式只保留 Standard + HZ，不残留 OpenSans/Liberation 等缺字体样式。

用法：python audit_mapgis.py [dxf路径]
"""
from __future__ import annotations

import re
import sys

import ezdxf

# MapGIS（及老版 CAD）稳定支持的实体类型
_OK_TYPES = {"LINE", "POLYLINE", "CIRCLE", "ARC", "TEXT", "SOLID", "POINT"}
_OK_TEXT_STYLES = {"HZ"}


def _ascii_ok(s: str) -> bool:
    return all(ord(c) < 128 for c in str(s))


def audit(path: str) -> tuple[bool, list[str]]:
    """返回 (是否通过, 报告行列表)"""
    out: list[str] = []
    ok = True

    def check(cond: bool, good: str, bad: str, detail: str = "") -> None:
        nonlocal ok
        if cond:
            out.append(f"  [OK]   {good}")
        else:
            ok = False
            out.append(f"  [FAIL] {bad}" + (f"  ({detail})" if detail else ""))

    raw = open(path, "rb").read()
    doc = ezdxf.readfile(path)
    hd = doc.header

    out.append(f"文件：{path}  ({len(raw)/1024:.0f} KB)")

    # ---- 1/2 版本与代码页
    ver = hd.get("$ACADVER", "")
    check(ver == "AC1015", f"版本 R2000（{ver}）",
          f"版本不是 R2000（{ver}），老软件可能读不了")
    cp = hd.get("$DWGCODEPAGE", "")
    check(cp == "ANSI_936", f"头代码页 {cp}",
          f"头代码页是 {cp}，应为 ANSI_936", cp)

    # ---- 3 字节编码
    try:
        raw.decode("gbk")
        gbk_ok = True
    except UnicodeDecodeError as ex:
        gbk_ok = False
        gbk_err = str(ex)
    check(gbk_ok, "整个文件可按 GBK 解码", "文件含非 GBK 字节，中文会乱码",
          "" if gbk_ok else gbk_err)
    try:
        raw.decode("utf-8")
        utf8_also = True
    except UnicodeDecodeError:
        utf8_also = False
    check(not utf8_also, "不是 UTF-8 字节（不会双重编码）",
          "文件同时是合法 UTF-8，MapGIS 可能按 UTF-8 解错")

    # ---- 4 \U+ 转义
    esc = re.findall(rb"\\U\+[0-9A-Fa-f]{4}", raw)
    check(not esc, "无 \\U+XXXX 转义",
          f"存在 {len(esc)} 处 \\U+ 转义，MapGIS 会显示成乱码",
          str(esc[:3]))

    # ---- 5 文字 GBK 可编码
    msp = doc.modelspace()
    texts = [e for e in msp if e.dxftype() in ("TEXT", "MTEXT", "ATTRIB")]
    bad_chars = []
    for e in texts:
        s = e.dxf.text if e.dxftype() == "TEXT" else e.text
        try:
            s.encode("gbk")
        except UnicodeEncodeError:
            bad_chars.append(s)
    check(not bad_chars, f"全部 {len(texts)} 条文字均可 GBK 编码",
          f"{len(bad_chars)} 条文字含 GBK 之外的字符", str(bad_chars[:3]))

    # ---- 6 名称 ASCII
    names = {
        "图层": [l.dxf.name for l in doc.layers],
        "文字样式": [s.dxf.name for s in doc.styles],
        "字体": [s.dxf.font for s in doc.styles],
        "大字体": [s.dxf.bigfont for s in doc.styles if s.dxf.hasattr("bigfont")],
        "线型": [lt.dxf.name for lt in doc.linetypes],
        "块": [b.name for b in doc.blocks],
    }
    for kind, lst in names.items():
        badn = [n for n in lst if n and not _ascii_ok(n)]
        check(not badn, f"{kind}名全部 ASCII（{len(lst)} 个）",
              f"{kind}名含中文，部分软件会乱码", str(badn[:3]))

    # ---- 7 实体类型
    kinds: dict[str, int] = {}
    for e in msp:
        kinds[e.dxftype()] = kinds.get(e.dxftype(), 0) + 1
    badk = {k: v for k, v in kinds.items() if k not in _OK_TYPES}
    check(not badk, "实体类型均稳定支持：" + "、".join(
        f"{k}x{v}" for k, v in sorted(kinds.items())),
          "含 MapGIS 支持不稳的实体", str(badk))

    # ---- 8 TrueColor
    tc = [e for e in msp if e.dxf.hasattr("true_color")]
    check(not tc, "无 TrueColor（只用 ACI 索引色）",
          f"{len(tc)} 个实体用了 TrueColor，MapGIS 会变色或丢色")

    # ---- 9 TEXT 样式与内容
    badsty = []
    empty = []
    for e in texts:
        if e.dxftype() != "TEXT":
            continue
        if e.dxf.style not in _OK_TEXT_STYLES:
            badsty.append(e.dxf.style)
        if not str(e.dxf.text).strip():
            empty.append(e.dxf.text)
    check(not badsty, f"所有 TEXT 均用 HZ（黑体）样式",
          "有文字用了其它样式", str(set(badsty)))
    check(not empty, "无空文字实体", f"{len(empty)} 条空文字")

    # ---- 10 残留字体样式
    extra = [s.dxf.name for s in doc.styles
             if s.dxf.name not in ("Standard", "HZ")]
    check(not extra, "无多余字体样式（不会弹缺字体提示）",
          "残留未清理的字体样式", str(extra[:5]))

    # ---- 11 图形范围（1e20 会让 MapGIS 打开后一片空白）
    emin = hd.get("$EXTMIN", ())
    emax = hd.get("$EXTMAX", ())
    ext_ok = bool(emin) and bool(emax) and all(
        abs(float(v)) < 1e12 for v in list(emin)[:2] + list(emax)[:2])
    check(ext_ok, f"图形范围有效：{emin} ~ {emax}",
          "图形范围是 ±1e20，打开后可能缩放异常", f"{emin} {emax}")

    # ---- 附带信息：几何统计
    out.append("")
    out.append(f"  实体统计：{kinds}")
    out.append(f"  图层：{[l.dxf.name for l in doc.layers]}")
    out.append(f"  文字样式：{[(s.dxf.name, s.dxf.font) for s in doc.styles]}")
    xs, ys = [], []
    for e in msp:
        if e.dxftype() == "LINE":
            for p in (e.dxf.start, e.dxf.end):
                xs.append(p.x)
                ys.append(p.y)
    if xs:
        out.append(f"  图形范围：X {min(xs):.1f}~{max(xs):.1f}  "
                   f"Y {min(ys):.1f}~{max(ys):.1f} mm")
    return ok, out


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else "output/ZK102_柱状图.dxf"
    ok, lines = audit(path)
    print("MapGIS 兼容性审计")
    print("=" * 60)
    for ln in lines:
        print(ln)
    print("=" * 60)
    print("结论：", "通过，转 MapGIS 中文不会乱码" if ok else "不通过，见上面 [FAIL] 项")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
