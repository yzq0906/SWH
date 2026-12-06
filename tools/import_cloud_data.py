# -*- coding: utf-8 -*-
"""把云端数据快照导入自建服务器的本地 SQLite 库。

用法：
    python tools/import_cloud_data.py [-i 快照.json] [--db 目标.db] [--reset]

默认目标库：payment_site/hydrocol_local.db
--reset 会先清空三张业务表再导入（首次迁移建议加，避免重复）。
导入前会自动备份原库到 *.bak。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "payment_site"))
import local_store as L  # noqa: E402

DEFAULT_DB = os.path.join(BASE, "payment_site", "hydrocol_local.db")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-i", "--infile", default=os.path.join(BASE, "output", "云端数据快照.json"))
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--reset", action="store_true", help="导入前清空业务表")
    args = ap.parse_args()

    with open(args.infile, "r", encoding="utf-8") as f:
        snap = json.load(f)

    # 备份现有库
    if os.path.exists(args.db):
        bak = args.db + ".bak"
        shutil.copy2(args.db, bak)
        print("已备份原库 -> %s" % bak)

    L.DB_PATH = args.db
    L.init_db()

    if args.reset:
        with L._WRITE_LOCK, L._db() as c:
            for t in ("devices", "device_bans", "cards"):
                c.execute("DELETE FROM %s" % t)
        print("已清空业务表")

    stats = L.import_snapshot(snap)
    print("导入完成: 设备 %d / 封禁 %d / 卡密 %d" %
          (stats["devices"], stats["device_bans"], stats["cards"]))
    if stats["errors"]:
        print("警告，部分行未导入:")
        for e in stats["errors"][:10]:
            print("  ", e)

    # 校验
    check = L.export_snapshot()
    print("校验: 设备 %d / 封禁 %d / 卡密 %d" %
          (len(check["devices"]), len(check["device_bans"]), len(check["cards"])))
    # 抽查卡密到期判定
    cards = check["cards"]
    if cards:
        print("示例卡密: %s (%s, %s)" %
              (cards[0].get("code"), cards[0].get("plan"), cards[0].get("status")))


if __name__ == "__main__":
    main()
