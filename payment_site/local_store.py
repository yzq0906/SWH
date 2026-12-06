# -*- coding: utf-8 -*-
"""本地授权存储（自建服务器模式）。

把原先跑在 WorkBuddy 云端的授权数据（设备台账 / 封禁 / 卡密）落到本机
SQLite 单文件，并复刻云端提供的 RPC 语义：

  device_checkin  设备签到（写台账 + 回读封禁/授权状态）
  card_activate   卡密激活（绑定机器码 + 写到期时间）
  card_status     授权状态查询
  card_generate   批量生成卡密
  card_manage     解绑 / 作废 / 删除卡密
  card_list       卡密列表

以及 REST 风格读写（供管理后台 /api/device/* 与概览使用）：
  devices / device_bans 的 GET(select/order/limit/eq 过滤) / POST / PATCH

时间统一用带 +08:00 的 ISO 字符串，与旧云端数据格式保持一致，
这样从云端导出的快照可以直接导入，桌面端无需任何改动即可判定到期。
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import string
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "hydrocol_local.db")
_TZ8 = timezone(timedelta(hours=8))
_WRITE_LOCK = threading.RLock()

PERMANENT_DAYS = 36500


def now_iso() -> str:
    return datetime.now(_TZ8).isoformat(timespec="microseconds")


def iso_after_days(days: int) -> str:
    try:
        d = int(days)
    except Exception:
        d = 30
    if d <= 0:
        d = 30
    return (datetime.now(_TZ8) + timedelta(days=d)).isoformat(timespec="microseconds")


@contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with _db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                machine_id TEXT NOT NULL UNIQUE,
                app_version TEXT,
                os_name TEXT,
                cpu_name TEXT,
                hostname TEXT,
                user_name TEXT,
                mac_list TEXT,
                ip_addr TEXT,
                ip_region TEXT,
                ip_city TEXT,
                ip_isp TEXT,
                banned INTEGER NOT NULL DEFAULT 0,
                ban_reason TEXT,
                banned_at TEXT,
                first_seen TEXT,
                last_seen TEXT,
                use_count INTEGER NOT NULL DEFAULT 0,
                note TEXT
            );
            CREATE TABLE IF NOT EXISTS device_bans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                machine_id TEXT NOT NULL UNIQUE,
                banned INTEGER NOT NULL DEFAULT 1,
                ban_reason TEXT,
                banned_at TEXT,
                banned_by TEXT,
                note TEXT
            );
            CREATE TABLE IF NOT EXISTS cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                days INTEGER NOT NULL DEFAULT 30,
                note TEXT,
                plan TEXT,
                status TEXT NOT NULL DEFAULT 'unused',
                bound_user TEXT,
                created_at TEXT,
                created_by TEXT,
                expires_at TEXT,
                activated_at TEXT,
                bound_machine TEXT,
                bound_hostname TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_cards_machine ON cards(bound_machine);
            CREATE INDEX IF NOT EXISTS idx_cards_code ON cards(code);
            """
        )


init_db()


# ---------------------------------------------------------------- 内部工具
def _row(r) -> dict:
    return dict(r) if r is not None else {}


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _ban_of(c, machine_id: str) -> tuple:
    r = c.execute("SELECT banned, ban_reason, banned_at FROM device_bans "
                  "WHERE machine_id=?", (machine_id,)).fetchone()
    if r and _bool(r["banned"]):
        return True, str(r["ban_reason"] or ""), str(r["banned_at"] or "")
    r = c.execute("SELECT banned, ban_reason, banned_at FROM devices "
                  "WHERE machine_id=?", (machine_id,)).fetchone()
    if r and _bool(r["banned"]):
        return True, str(r["ban_reason"] or ""), str(r["banned_at"] or "")
    return False, "", ""


def _license_of(c, machine_id: str) -> dict:
    """取该机器当前有效卡密：已绑定 + used + 未到期（永久卡除外）。"""
    rows = c.execute("SELECT * FROM cards WHERE bound_machine=? AND status='used' "
                     "ORDER BY expires_at DESC", (machine_id,)).fetchall()
    now = datetime.now(_TZ8)
    for r in rows:
        d = _row(r)
        exp = str(d.get("expires_at") or "")
        days = d.get("days") or 0
        if int(days or 0) >= PERMANENT_PLANS_DAYS:
            return d
        if exp:
            try:
                dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=_TZ8)
                if dt > now:
                    return d
            except Exception:
                continue
    return {}


PERMANENT_PLANS_DAYS = PERMANENT_DAYS


def _status_payload(c, machine_id: str) -> dict:
    banned, reason, _ = _ban_of(c, machine_id)
    card = _license_of(c, machine_id)
    return {
        "ok": True,
        "banned": banned,
        "ban_reason": reason,
        "licensed": bool(card),
        "plan": str(card.get("plan") or ""),
        "code": str(card.get("code") or ""),
        "expires_at": str(card.get("expires_at") or ""),
        "days": card.get("days") or 0,
    }


# ---------------------------------------------------------------- 授权 RPC
def rpc_device_checkin(p: dict) -> dict:
    """设备签到：写/更新台账，回读封禁与授权状态。"""
    mid = str(p.get("p_machine_id") or "").strip()
    if not mid:
        return {"ok": False, "msg": "缺少机器码"}
    with _WRITE_LOCK, _db() as c:
        ts = now_iso()
        row = c.execute("SELECT use_count, first_seen FROM devices WHERE machine_id=?",
                        (mid,)).fetchone()
        fields = {
            "app_version": str(p.get("p_app_version") or ""),
            "os_name": str(p.get("p_os_name") or ""),
            "cpu_name": str(p.get("p_cpu_name") or ""),
            "hostname": str(p.get("p_hostname") or ""),
            "user_name": str(p.get("p_user_name") or ""),
            "mac_list": str(p.get("p_mac_list") or ""),
            "ip_addr": str(p.get("p_ip_addr") or ""),
            "ip_region": str(p.get("p_ip_region") or ""),
            "ip_city": str(p.get("p_ip_city") or ""),
            "ip_isp": str(p.get("p_ip_isp") or ""),
            "last_seen": ts,
        }
        if row:
            sets = ", ".join("%s=?" % k for k in fields)
            c.execute("UPDATE devices SET %s, use_count=? WHERE machine_id=?" % sets,
                      list(fields.values()) + [(row["use_count"] or 0) + 1, mid])
        else:
            cols = ["machine_id"] + list(fields.keys()) + ["first_seen", "use_count"]
            vals = [mid] + list(fields.values()) + [ts, 1]
            c.execute("INSERT INTO devices (%s) VALUES (%s)"
                      % (",".join(cols), ",".join("?" * len(cols))), vals)
        return _status_payload(c, mid)


def rpc_card_status(p: dict) -> dict:
    mid = str(p.get("p_machine_id") or "").strip()
    if not mid:
        return {"ok": False, "msg": "缺少机器码"}
    with _db() as c:
        return _status_payload(c, mid)


def rpc_card_activate(p: dict) -> dict:
    """卡密激活：一卡绑一机，写入到期时间。"""
    code = str(p.get("p_code") or "").strip().upper()
    mid = str(p.get("p_machine_id") or "").strip()
    if not code or not mid:
        return {"ok": False, "msg": "缺少卡密或机器码"}
    with _WRITE_LOCK, _db() as c:
        r = c.execute("SELECT * FROM cards WHERE code=?", (code,)).fetchone()
        if not r:
            return {"ok": False, "msg": "卡密不存在，请检查输入"}
        d = _row(r)
        if str(d.get("status") or "") == "void":
            return {"ok": False, "msg": "该卡密已作废"}
        bound = str(d.get("bound_machine") or "")
        if bound and bound != mid:
            return {"ok": False, "msg": "该卡密已被其它设备激活"}
        days = int(d.get("days") or 30)
        exp = iso_after_days(days)
        plan = str(d.get("plan") or "")
        c.execute(
            "UPDATE cards SET status='used', bound_machine=?, bound_hostname=?, "
            "bound_user=?, activated_at=?, expires_at=? WHERE code=?",
            (mid, str(p.get("p_hostname") or ""), str(p.get("p_user") or ""),
             now_iso(), exp, code))
        return {"ok": True, "plan": plan, "days": days,
                "expires_at": exp, "code": code, "msg": "激活成功"}


def _gen_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return "SW-" + "-".join(groups)


def rpc_card_generate(p: dict) -> dict:
    plan = str(p.get("p_plan") or "").strip()
    try:
        days = int(p.get("p_days") or 30)
    except Exception:
        days = 30
    try:
        count = max(1, min(200, int(p.get("p_count") or 1)))
    except Exception:
        count = 1
    note = str(p.get("p_note") or "").strip()
    created_by = str(p.get("p_created_by") or "admin")
    codes = []
    with _WRITE_LOCK, _db() as c:
        for _ in range(count):
            for _try in range(50):
                code = _gen_code()
                if not c.execute("SELECT 1 FROM cards WHERE code=?", (code,)).fetchone():
                    break
            c.execute("INSERT INTO cards (code, days, plan, note, status, created_at, created_by) "
                      "VALUES (?,?,?,?, 'unused', ?, ?)",
                      (code, days, plan, note, now_iso(), created_by))
            codes.append(code)
    return {"ok": True, "codes": codes}


def rpc_card_manage(p: dict) -> dict:
    code = str(p.get("p_code") or "").strip().upper()
    action = str(p.get("p_action") or "").strip()
    if not code:
        return {"ok": False, "msg": "缺少卡密"}
    if action not in ("unbind", "void", "delete"):
        return {"ok": False, "msg": "未知操作"}
    with _WRITE_LOCK, _db() as c:
        if not c.execute("SELECT 1 FROM cards WHERE code=?", (code,)).fetchone():
            return {"ok": False, "msg": "卡密不存在"}
        if action == "delete":
            c.execute("DELETE FROM cards WHERE code=?", (code,))
        elif action == "void":
            c.execute("UPDATE cards SET status='void' WHERE code=?", (code,))
        elif action == "unbind":
            c.execute("UPDATE cards SET status='unused', bound_machine=NULL, "
                      "bound_hostname=NULL, bound_user=NULL, activated_at=NULL, "
                      "expires_at=NULL WHERE code=?", (code,))
    return {"ok": True, "msg": {"unbind": "已解绑", "void": "已作废",
                                "delete": "已删除"}[action]}


def rpc_device_delete(p: dict) -> dict:
    """彻底删除一台设备：删台账 + 删封禁记录 + 解绑其占用的卡密。

    放在一个事务里完成，避免出现「设备没了但封禁/绑定还在」的脏数据。
    解绑卡密与 card_manage(unbind) 语义一致：状态回到 unused，清空绑定字段。
    """
    mid = str(p.get("p_machine_id") or "").strip()
    if not mid:
        return {"ok": False, "msg": "缺少机器码"}
    with _WRITE_LOCK, _db() as c:
        dev_deleted = c.execute(
            "DELETE FROM devices WHERE machine_id=?", (mid,)).rowcount
        c.execute("DELETE FROM device_bans WHERE machine_id=?", (mid,))
        cards = c.execute(
            "UPDATE cards SET status='unused', bound_machine=NULL, "
            "bound_hostname=NULL, bound_user=NULL, activated_at=NULL, "
            "expires_at=NULL WHERE bound_machine=?", (mid,)).rowcount
    if not dev_deleted:
        return {"ok": False, "msg": "设备不存在或已被删除"}
    return {"ok": True, "msg": "已删除设备",
            "unbound_cards": cards}


def rpc_device_note(p: dict) -> dict:
    """给设备写备注（客户名、单位等）。"""
    mid = str(p.get("p_machine_id") or "").strip()
    note = str(p.get("p_note") or "").strip()
    if not mid:
        return {"ok": False, "msg": "缺少机器码"}
    with _WRITE_LOCK, _db() as c:
        cur = c.execute("SELECT 1 FROM devices WHERE machine_id=?", (mid,)).fetchone()
        if not cur:
            return {"ok": False, "msg": "设备不存在"}
        # note 列可能不存在（老库），做兼容迁移
        cols = [r[1] for r in c.execute("PRAGMA table_info(devices)").fetchall()]
        if "note" not in cols:
            c.execute("ALTER TABLE devices ADD COLUMN note TEXT")
        c.execute("UPDATE devices SET note=? WHERE machine_id=?", (note, mid))
    return {"ok": True, "msg": "备注已保存"}


def rpc_card_note(p: dict) -> dict:
    """给卡密写备注。"""
    code = str(p.get("p_code") or "").strip().upper()
    note = str(p.get("p_note") or "").strip()
    if not code:
        return {"ok": False, "msg": "缺少卡密"}
    with _WRITE_LOCK, _db() as c:
        if not c.execute("SELECT 1 FROM cards WHERE code=?", (code,)).fetchone():
            return {"ok": False, "msg": "卡密不存在"}
        c.execute("UPDATE cards SET note=? WHERE code=?", (note, code))
    return {"ok": True, "msg": "备注已保存"}


def rpc_card_renew(p: dict) -> dict:
    """卡密续期。mode=set 从今天起重设 days 天；mode=add 在现有到期时间上顺延。

    未激活卡密直接改 days（激活时按新天数算）；已激活卡密改到期时间。
    """
    code = str(p.get("p_code") or "").strip().upper()
    try:
        days = int(p.get("p_days") or 30)
    except Exception:
        days = 30
    days = max(1, min(36500, days))
    mode = str(p.get("p_mode") or "add").strip()
    if mode not in ("set", "add"):
        mode = "add"
    if not code:
        return {"ok": False, "msg": "缺少卡密"}
    with _WRITE_LOCK, _db() as c:
        r = c.execute("SELECT * FROM cards WHERE code=?", (code,)).fetchone()
        if not r:
            return {"ok": False, "msg": "卡密不存在"}
        d = _row(r)
        used = str(d.get("status") or "") == "used"
        base = None
        if used and mode == "add" and d.get("expires_at"):
            try:
                base = datetime.fromisoformat(str(d["expires_at"]).replace("Z", "+00:00"))
                if base.tzinfo is None:
                    base = base.replace(tzinfo=_TZ8)
            except Exception:
                base = None
        if base is not None:
            exp = (base + timedelta(days=days)).isoformat(timespec="microseconds")
        else:
            exp = iso_after_days(days)
        c.execute("UPDATE cards SET days=?, expires_at=? WHERE code=?", (days, exp, code))
    verb = "重设" if mode == "set" else "续期"
    return {"ok": True, "msg": "已%s %d 天" % (verb, days),
            "days": days, "expires_at": exp}


def rpc_card_list(p: dict) -> dict:
    try:
        limit = max(1, min(10000, int(p.get("p_limit") or 2000)))
    except Exception:
        limit = 2000
    with _db() as c:
        rows = c.execute("SELECT * FROM cards ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"ok": True, "cards": [_row(r) for r in rows]}


RPCS = {
    "device_checkin": rpc_device_checkin,
    "card_status": rpc_card_status,
    "card_activate": rpc_card_activate,
    "card_generate": rpc_card_generate,
    "card_manage": rpc_card_manage,
    "card_list": rpc_card_list,
    "device_delete": rpc_device_delete,
    "device_note": rpc_device_note,
    "card_note": rpc_card_note,
    "card_renew": rpc_card_renew,
}


def call_rpc(name: str, body: dict) -> tuple:
    fn = RPCS.get(name)
    if not fn:
        return False, {"message": "unknown rpc: %s" % name}
    try:
        return True, fn(body or {})
    except Exception as e:
        return False, {"message": "%s: %s" % (type(e).__name__, e)}


# ---------------------------------------------------------------- REST 读写
def rest_request(method: str, url: str, params: dict = None, body: dict = None) -> tuple:
    """模拟 PostgREST 的 devices / device_bans 表读写，返回 (ok, data)。"""
    params = params or {}
    tail = url.split("/")[-1].strip().rstrip("/")
    table = tail.split("?")[0]
    if table not in ("devices", "device_bans"):
        return False, {"message": "unknown table: %s" % table}

    # eq 过滤条件：machine_id=eq.XXXX
    eq = {}
    for k, v in params.items():
        s = str(v)
        if s.startswith("eq."):
            eq[k] = s[3:]

    if method == "GET":
        with _db() as c:
            select = str(params.get("select") or "*")
            where, args = [], []
            for k, v in eq.items():
                if k in ("machine_id", "id", "status"):
                    where.append("%s=?" % k)
                    args.append(v)
            sel = select if select.replace(",", "").replace(" ", "").isalnum() else "*"
            if select.strip() == "count":
                sql = "SELECT COUNT(*) AS n FROM %s" % table
                if where:
                    sql += " WHERE " + " AND ".join(where)
                n = c.execute(sql, args).fetchone()["n"]
                return True, [{"count": n}]
            sql = "SELECT %s FROM %s" % (sel, table)
            if where:
                sql += " WHERE " + " AND ".join(where)
            order = str(params.get("order") or "")
            if order.endswith(".desc"):
                col = order[:-5]
                if col.replace("_", "").isalnum():
                    sql += " ORDER BY %s DESC" % col
            try:
                limit = int(params.get("limit") or 1000)
            except Exception:
                limit = 1000
            sql += " LIMIT %d" % limit
            rows = c.execute(sql, args).fetchall()
            return True, [_row(r) for r in rows]

    if method in ("POST", "PATCH"):
        with _WRITE_LOCK, _db() as c:
            b = dict(body or {})
            b.pop("id", None)
            if method == "POST":
                cols = list(b.keys())
                vals = [b[k] for k in cols]
                if not cols:
                    return False, {"message": "empty body"}
                c.execute("INSERT OR REPLACE INTO %s (%s) VALUES (%s)"
                          % (table, ",".join(cols), ",".join("?" * len(cols))), vals)
                return True, b
            # PATCH
            if not eq:
                return False, {"message": "PATCH requires eq filter"}
            sets = ", ".join("%s=?" % k for k in b.keys())
            where = " AND ".join("%s=?" % k for k in eq.keys())
            c.execute("UPDATE %s SET %s WHERE %s" % (table, sets, where),
                      list(b.values()) + list(eq.values()))
            return True, {}

    return False, {"message": "unsupported method: %s" % method}


# ---------------------------------------------------------------- 迁移
def import_snapshot(snapshot: dict) -> dict:
    """导入从云端导出的快照：{devices, device_bans, cards}。"""
    stats = {"devices": 0, "device_bans": 0, "cards": 0, "errors": []}
    with _WRITE_LOCK, _db() as c:
        for key in ("devices", "device_bans", "cards"):
            rows = snapshot.get(key) or []
            for r in rows:
                d = dict(r)
                d.pop("id", None)
                cols = [k for k in d.keys() if k in _TABLE_COLS[key]]
                if not cols:
                    continue
                vals = [_norm(d[k]) for k in cols]
                try:
                    c.execute("INSERT OR REPLACE INTO %s (%s) VALUES (%s)"
                              % (key, ",".join(cols), ",".join("?" * len(cols))), vals)
                    stats[key] += 1
                except Exception as e:
                    stats["errors"].append("%s: %s" % (key, e))
    return stats


def _norm(v):
    if isinstance(v, bool):
        return 1 if v else 0
    return v


_TABLE_COLS = {
    "devices": ["machine_id", "app_version", "os_name", "cpu_name", "hostname",
                "user_name", "mac_list", "ip_addr", "ip_region", "ip_city", "ip_isp",
                "banned", "ban_reason", "banned_at", "first_seen", "last_seen", "use_count"],
    "device_bans": ["machine_id", "banned", "ban_reason", "banned_at", "banned_by", "note"],
    "cards": ["code", "days", "note", "plan", "status", "bound_user", "created_at",
              "created_by", "expires_at", "activated_at", "bound_machine", "bound_hostname"],
}


def export_snapshot() -> dict:
    with _db() as c:
        return {
            "devices": [_row(r) for r in c.execute("SELECT * FROM devices").fetchall()],
            "device_bans": [_row(r) for r in c.execute("SELECT * FROM device_bans").fetchall()],
            "cards": [_row(r) for r in c.execute("SELECT * FROM cards").fetchall()],
        }


if __name__ == "__main__":
    init_db()
    print("本地授权库初始化完成:", DB_PATH)
    print(json.dumps({k: len(v) for k, v in export_snapshot().items()}, ensure_ascii=False))
