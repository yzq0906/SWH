# -*- coding: utf-8 -*-
"""从 WorkBuddy 云端只读导出授权数据快照 -> JSON 文件。

用法：
    python tools/export_cloud_data.py [-o 输出路径]

导出内容：devices（设备台账）、device_bans（封禁）、cards（卡密）。
导出后用 import_cloud_data.py 把快照导入自建服务器的本地库。
本脚本【只读】，不会修改云端任何数据。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE, "payment_site", "config.json")


def load_key():
    with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    cloud = cfg.get("cloud") or {}
    endpoint = str(cloud.get("endpoint") or "").strip().rstrip("/")
    key = str(cloud.get("access_key") or "").strip()
    if not endpoint or not key:
        raise SystemExit("config.json 缺少 cloud.endpoint / cloud.access_key")
    return endpoint, key


def req(endpoint, key, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"x-wb-webapp-access-key": key, "User-Agent": "hydrocol-export/1.0"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    url = endpoint + path
    r = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                               headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "ignore")
        return True, (json.loads(raw) if raw.strip() else [])
    except urllib.error.HTTPError as e:
        return False, e.read().decode("utf-8", "ignore")[:300]
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", default=os.path.join(BASE, "output", "云端数据快照.json"))
    args = ap.parse_args()

    endpoint, key = load_key()
    snapshot = {"_source": endpoint, "_note": "从 WorkBuddy 云端只读导出的授权数据快照"}

    ok1, devices = req(endpoint, key,
                       "/.cloud/database/rest/devices?select=*&order=id.asc&limit=10000")
    ok2, bans = req(endpoint, key,
                    "/.cloud/database/rest/device_bans?select=*&limit=10000")
    ok3, cards_res = req(endpoint, key,
                         "/.cloud/database/rest/rpc/card_list", {"p_limit": 10000})
    cards = cards_res.get("cards") or [] if ok3 and isinstance(cards_res, dict) else []

    if not ok1:
        raise SystemExit("导出设备失败: %s" % devices)
    if not ok2:
        raise SystemExit("导出封禁失败: %s" % bans)
    if not ok3:
        raise SystemExit("导出卡密失败: %s" % cards_res)

    snapshot["devices"] = devices
    snapshot["device_bans"] = bans
    snapshot["cards"] = cards

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)

    print("导出完成: %s" % args.out)
    print("  设备 %d 台 / 封禁 %d 条 / 卡密 %d 张" % (len(devices), len(bans), len(cards)))


if __name__ == "__main__":
    main()
