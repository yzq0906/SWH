# -*- coding: utf-8 -*-
"""水文绘后台端 · 直连云库客户端（零自建服务器）

2026-12-14：用户自建服务器即将到期，后台端改为**直连 WorkBuddy 云库**，
和主程序授权走同一个地址、同一把 key，不再依赖 160.202.241.97:8000。

设计要点
    1. 接口与 tools/admin_console.py 里的 ServerClient 完全一致（方法名、参数、
       返回 (ok, data, err) 三元组），UI 层一行不用改。
    2. 数据操作走云库 REST/RPC：
         devices / device_bans / license_cards 三张表 + card_list/card_generate/
         card_manage 三个云库函数。
       云库没有 device_delete / device_note / card_note / card_renew 四个函数，
       改用 REST 的 DELETE / PATCH 直接操作表，语义与 local_store.py 对齐。
    3. 服务器本地逻辑（登录、验证码、改密、绑定手机、日志、导出、概览统计）
       全部搬到客户端本地，状态落在 %APPDATA%/HydroColumnAdmin/。
    4. 云库 key 与软件内置的是同一把（wbpk_…），它本来就在分发的 EXE 里，
       内置到后台端不增加新的泄露面；用户已明确接受这一取舍。

安全提醒
    本模块内的 key 是"可发布 key"（软件授权也在用），不是后台私密口令。
    真正保护后台的是本地登录密码；它只存本机，不再由服务器统一保管。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------- 常量
CLOUD_ENDPOINT = "https://wbapp-cp5tbkyy0gftikfngvkjvk.app.workbuddy.host"
REST = CLOUD_ENDPOINT + "/.cloud/database/rest"
ACCESS_KEY = ("wbpk_cP5TbkYY0gfTIkFNgvKjVK_"
              "etYu6YS9P7wiwW6X7OOvgakm2UPzjNcl")
KEY_HEADER = "x-wb-webapp-access-key"

VERSION = "2.4"
DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "YZQ121905"      # 与原服务器 config.json 一致
PHONE_CODE = "123456"               # 与原服务器一致的固定测试码
CODE_TTL = 300

_PLAN_DAYS = {"三天": 3, "一周": 7, "一个月": 30, "一年": 365, "永久": 36500}
_PLAN_ORDER = ("三天", "一周", "一个月", "一年", "永久")
_DAYS_TEXT = {3: "3 天", 7: "1 周", 30: "1 个月", 365: "1 年", 36500: "长期有效"}
_PERMANENT = {"永久", "permanent", "PERMANENT"}
_TZ8 = timezone(timedelta(hours=8))


def _cfg_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "HydroColumnAdmin")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


STATE_PATH = os.path.join(_cfg_dir(), "cloud_state.json")
LOG_PATH = os.path.join(_cfg_dir(), "actions.jsonl")


def _now_iso() -> str:
    return datetime.now(_TZ8).isoformat(timespec="seconds")


def _hash_pwd(p: str) -> str:
    return hashlib.sha256(("hw-admin|" + str(p or "")).encode("utf-8")).hexdigest()


def _mask_phone(phone: str) -> str:
    p = str(phone or "").strip()
    return p[:3] + "****" + p[-4:] if len(p) >= 7 else ""


def _load_state() -> dict:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(st: dict) -> bool:
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def _append_log(action: str, detail: str = "", ok: bool = True) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": _now_iso(), "action": action,
                                "detail": detail, "ok": bool(ok)},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


def _load_logs(limit: int = 200) -> list:
    out = []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            for line in f.readlines()[-max(1, int(limit or 200)):]:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass
    out.sort(key=lambda r: str(r.get("ts") or ""), reverse=True)
    return out


def _csv_bytes(header, rows) -> bytes:
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(list(header))
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def _iso_after_days(days: int) -> str:
    return (datetime.now(_TZ8) + timedelta(days=int(days))).isoformat(timespec="microseconds")


# ---------------------------------------------------------------- 云库底层
def _cloud(method: str, path: str, params=None, body=None, timeout: int = 25):
    """统一云库请求。path 传 REST 下的相对路径，例如 'devices' 或 'rpc/card_list'。"""
    url = REST + "/" + str(path).lstrip("/")
    if params:
        clean = {}
        for k, v in params.items():
            if v is None or v == "":
                continue
            clean[k] = v
        if clean:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {KEY_HEADER: ACCESS_KEY,
               "Accept": "application/json",
               "User-Agent": "HydroColAdminDirect/2.4"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if method in ("PATCH", "DELETE"):
        # 回代表达式：云库对不存在的行也返回 200，必须靠返回行数判断是否真改到
        headers["Prefer"] = "return=representation"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "ignore")
            if not raw.strip():
                return True, None, ""
            try:
                return True, json.loads(raw), ""
            except Exception:
                return True, raw, ""
    except urllib.error.HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", "ignore")[:400]
        except Exception:
            pass
        try:
            d = json.loads(raw)
            return False, d, str(d.get("message") or d.get("msg") or raw)
        except Exception:
            return False, None, "HTTP %s %s" % (e.code, raw)
    except Exception as e:
        return False, None, "%s: %s" % (type(e).__name__, str(e)[:150])


def _eq(col: str, val) -> dict:
    """生成一个 PostgREST 等值过滤参数，便于合并进 params 字典。"""
    return {col: "eq.%s" % str(val)}


# ---------------------------------------------------------------- 客户端
class CloudDirectClient:
    """与 ServerClient 接口一致的直连云库客户端。"""

    def __init__(self, base: str = "", share: str = ""):
        # base/share 仅为兼容旧配置；直连模式下不再使用
        self.base = ""
        self.share = ""
        self.jar = None
        self.opener = None
        self.logged = False
        self.version = VERSION
        self._codes = {}          # phone -> (code, expire_ts)

    # -- 版本/会话 -----------------------------------------------------
    def is_v2(self) -> bool:
        return True

    def handshake(self):
        st = _load_state()
        return True, {"ok": True, "logged": self.logged,
                      "password_set": bool(st.get("pwd_hash") or DEFAULT_PASSWORD),
                      "phone_bound": bool(st.get("phone")),
                      "phone_masked": _mask_phone(st.get("phone"))}, ""

    def login(self, username: str, password: str):
        st = _load_state()
        user_ok = hmac.compare_digest(str(username or "").strip(), DEFAULT_USERNAME)
        if st.get("pwd_hash"):
            pwd_ok = hmac.compare_digest(_hash_pwd(password), str(st["pwd_hash"]))
        else:
            pwd_ok = hmac.compare_digest(str(password or ""), DEFAULT_PASSWORD)
        if not user_ok:
            _append_log("登录失败", "账号错误", False)
            return False, "账号错误", ""
        if not pwd_ok:
            _append_log("登录失败", "密码错误", False)
            return False, "密码错误", ""
        self.logged = True
        _append_log("登录", "管理员 %s" % username, True)
        return True, "登录成功", ""

    def logout(self):
        self.logged = False
        _append_log("退出登录", "", True)
        return True, {"ok": True}, ""

    def _detect_version(self):
        self.version = VERSION

    # -- 手机号 -------------------------------------------------------
    def phone_status(self):
        st = _load_state()
        return True, {"ok": True, "logged": self.logged,
                      "username": DEFAULT_USERNAME,
                      "password_set": bool(st.get("pwd_hash") or DEFAULT_PASSWORD),
                      "phone_bound": bool(st.get("phone")),
                      "phone_masked": _mask_phone(st.get("phone"))}, ""

    def phone_send_code(self, phone: str):
        p = str(phone or "").strip()
        if len(p) != 11 or not p.isdigit() or not p.startswith("1"):
            return False, {"msg": "请输入 11 位手机号"}, ""
        st = _load_state()
        bound = str(st.get("phone") or "")
        if not bound:
            return False, {"msg": "尚未绑定手机号，请先用账号密码登录后在设置里绑定"}, ""
        if p != bound:
            return False, {"msg": "请输入已绑定的手机号"}, ""
        self._codes[p] = (PHONE_CODE, time.time() + CODE_TTL)
        return True, {"msg": "验证码已生成（测试码 %s，5 分钟内有效）" % PHONE_CODE}, ""

    def _check_code(self, phone: str, code: str) -> bool:
        p = str(phone or "").strip()
        item = self._codes.get(p)
        if not item or item[1] < time.time():
            return False
        return hmac.compare_digest(str(code or "").strip(), item[0])

    def phone_login(self, phone: str, code: str):
        st = _load_state()
        bound = str(st.get("phone") or "")
        if not bound:
            return False, "尚未绑定手机号，请先用账号密码登录后在设置里绑定", ""
        if str(phone or "").strip() != bound:
            return False, "手机号与绑定号码不一致", ""
        if not self._check_code(phone, code):
            return False, "验证码错误或已过期，请重新获取", ""
        self._codes.pop(str(phone or "").strip(), None)
        self.logged = True
        _append_log("手机号登录", _mask_phone(bound), True)
        return True, "登录成功", ""

    def phone_bind(self, phone: str, code: str):
        p = str(phone or "").strip()
        if len(p) != 11 or not p.isdigit() or not p.startswith("1"):
            return False, {"msg": "请输入 11 位手机号"}, ""
        if not self._check_code(p, code):
            return False, {"msg": "验证码错误或已过期，请重新获取"}, ""
        st = _load_state()
        st["phone"] = p
        st["phone_bound_at"] = _now_iso()
        ok = _save_state(st)
        if ok:
            self._codes.pop(p, None)
        _append_log("绑定手机号", _mask_phone(p), ok)
        return ok, {"msg": "手机号已绑定" if ok else "本机状态文件不可写",
                    "phone_masked": _mask_phone(p)}, ""

    def phone_unbind(self):
        st = _load_state()
        st.pop("phone", None)
        st.pop("phone_bound_at", None)
        ok = _save_state(st)
        _append_log("解绑手机号", "", ok)
        return ok, {"msg": "手机号已解绑" if ok else "本机状态文件不可写"}, ""

    # -- 只读数据 -----------------------------------------------------
    def health(self):
        ok, _d, err = _cloud("GET", "devices", {"select": "machine_id", "limit": "1"})
        return ok, {"ok": ok, "service": "hydrocol-admin-direct", "version": VERSION,
                    "mode": "cloud-direct", "cloud": "ok" if ok else "unreachable",
                    "clients": ["电脑端后台", "手机端后台", "手机 APP(APK)", "网页浏览器"],
                    "error": err}, err

    def plans(self):
        return True, {"ok": True, "plans": [
            {"plan": k, "days": v} for k, v in _PLAN_DAYS.items()]}, ""

    def _all_devices(self):
        ok_d, devs, err = _cloud("GET", "devices", {
            "select": "*", "order": "last_seen.desc", "limit": "1000"})
        ok_b, bans, _e1 = _cloud("GET", "device_bans", {"select": "*", "limit": "1000"})
        ok_c, res, _e2 = _cloud("POST", "rpc/card_list", None, {"p_limit": 2000})
        cards = (res.get("cards") or []) if (ok_c and isinstance(res, dict)) else []
        if not ok_d:
            return False, [], err or "读取设备失败"
        ban_map = ({b.get("machine_id"): b for b in (bans or [])}
                   if ok_b else {})
        card_map = {}
        for c in cards:
            mid = c.get("bound_machine")
            if not mid:
                continue
            cur = card_map.get(mid)
            if cur is None or str(c.get("expires_at") or "") > str(cur.get("expires_at") or ""):
                card_map[mid] = c
        rows = []
        for d in (devs or []):
            mid = d.get("machine_id") or ""
            ban = ban_map.get(mid) or {}
            card = card_map.get(mid) or {}
            last = str(d.get("last_seen") or "")
            online = False
            if last:
                try:
                    dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
                    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
                    online = (now - dt).total_seconds() < 3600
                except Exception:
                    online = False
            rows.append({
                "machine_id": mid,
                "banned": bool(ban.get("banned") or d.get("banned")),
                "ban_reason": ban.get("ban_reason") or d.get("ban_reason") or "",
                "region": d.get("ip_region") or d.get("last_ip_region") or "",
                "city": d.get("ip_city") or d.get("last_ip_city") or "",
                "ip": d.get("last_ip_addr") or d.get("ip_addr") or "",
                "isp": d.get("ip_isp") or d.get("last_ip_isp") or "",
                "hostname": d.get("hostname") or "",
                "user_name": d.get("user_name") or "",
                "app_version": d.get("app_version") or "",
                "use_count": d.get("use_count") or 0,
                "first_seen": d.get("first_seen") or "",
                "last_seen": last,
                "online": online,
                "note": d.get("note") or "",
                "card_code": card.get("code") or "",
                "card_plan": card.get("plan") or "",
                "card_activated_at": card.get("activated_at") or "",
                "card_expires_at": card.get("expires_at") or "",
                "card_days": card.get("days") or 0,
            })
        return True, rows, ""

    def _all_cards(self):
        ok, res, err = _cloud("POST", "rpc/card_list", None, {"p_limit": 2000})
        if ok and isinstance(res, dict):
            return True, res.get("cards") or [], ""
        return False, [], err or "读取卡密失败"

    @staticmethod
    def _hit(row, keys, q):
        if not q:
            return True
        q = str(q).strip().lower()
        return any(q in str(row.get(k) or "").lower() for k in keys)

    def _filter_devices(self, rows, q="", state="", region=""):
        out = []
        for r in rows:
            if state == "online" and not r["online"]:
                continue
            if state == "offline" and r["online"]:
                continue
            if state == "banned" and not r["banned"]:
                continue
            if state == "normal" and r["banned"]:
                continue
            if region and region not in (r.get("region") or ""):
                continue
            if not self._hit(r, ("machine_id", "ip", "region", "city", "isp",
                                 "hostname", "user_name", "card_code",
                                 "app_version", "note"), q):
                continue
            out.append(r)
        return out

    def _filter_cards(self, cards, q="", status="", plan=""):
        out = []
        for c in (cards or []):
            if status and str(c.get("status") or "") != status:
                continue
            if plan and str(c.get("plan") or "") != plan:
                continue
            if not self._hit(c, ("code", "bound_machine", "note", "plan"), q):
                continue
            out.append(c)
        return out

    @staticmethod
    def _paginate(rows, page=1, size=50):
        try:
            page = max(1, int(page or 1))
        except Exception:
            page = 1
        try:
            size = max(1, min(500, int(size or 50)))
        except Exception:
            size = 50
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total, page, size

    def devices(self, q="", state="", region="", page=1, size=50):
        ok, rows, err = self._all_devices()
        rows = self._filter_devices(rows, q, state, region)
        page_rows, total, page, size = self._paginate(rows, page, size)
        regions = sorted({r.get("region") for r in rows if r.get("region")})
        return ok, {"ok": ok, "devices": page_rows, "total": total, "page": page,
                    "size": size, "regions": regions, "error": err}, err

    def cards(self, q="", status="", plan="", page=1, size=50):
        ok, cards, err = self._all_cards()
        cards = self._filter_cards(cards, q, status, plan)
        page_rows, total, page, size = self._paginate(cards, page, size)
        return ok, {"ok": ok, "cards": page_rows, "total": total, "page": page,
                    "size": size, "error": "" if ok else err}, err

    def logs(self, limit=200):
        return True, {"ok": True, "logs": _load_logs(limit)}, ""

    def overview(self):
        ok_d, rows, err = self._all_devices()
        ok_c, cards, _ce = self._all_cards()
        if not ok_c:
            cards = []
        trend = []
        try:
            today = datetime.now(_TZ8).date()
            for i in range(6, -1, -1):
                day = (today - timedelta(days=i)).isoformat()
                trend.append({
                    "date": day,
                    "devices": sum(1 for r in rows if str(r.get("first_seen") or "")[:10] == day),
                    "cards": sum(1 for c in cards if str(c.get("activated_at") or "")[:10] == day),
                })
        except Exception:
            trend = []
        soon = []
        for c in cards:
            exp = str(c.get("expires_at") or "")
            if not exp:
                continue
            try:
                dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
                left = (dt - now).days
            except Exception:
                continue
            if 0 <= left <= 7:
                soon.append({"code": c.get("code") or "", "plan": c.get("plan") or "",
                             "days_left": left, "expires_at": exp})
        soon.sort(key=lambda r: r["days_left"])
        return ok_d, {
            "ok": ok_d, "error": err,
            "stats": {
                "devices": len(rows),
                "online": sum(1 for r in rows if r["online"]),
                "banned": sum(1 for r in rows if r["banned"]),
                "cards": len(cards),
                "unused": sum(1 for c in cards if c.get("status") == "unused"),
                "used": sum(1 for c in cards if c.get("status") == "used"),
                "void": sum(1 for c in cards if c.get("status") == "void"),
                "expiring": len(soon),
            },
            "trend": trend, "expiring": soon[:20], "recent": _load_logs(12),
        }, err

    def export_bytes(self, kind="devices", params=None):
        p = dict(params or {})
        if kind == "cards":
            ok, cards, _ce = self._all_cards()
            rows = self._filter_cards(cards, p.get("q", ""), p.get("status", ""), p.get("plan", ""))
            body = _csv_bytes(
                ["卡密", "套餐", "状态", "绑定机器码", "激活时间", "到期时间", "备注"],
                [[c.get("code"), c.get("plan"), c.get("status"), c.get("bound_machine"),
                  c.get("activated_at"), c.get("expires_at"), c.get("note")] for c in rows])
            _append_log("导出", "卡密（%d 条）" % len(rows), ok)
            return ok, body, ""
        ok, devs, _de = self._all_devices()
        rows = self._filter_devices(devs, p.get("q", ""), p.get("state", ""), p.get("region", ""))
        body = _csv_bytes(
            ["机器码", "状态", "省份", "城市", "运营商", "IP", "主机名", "版本",
             "使用次数", "首次上线", "最后上线", "绑定卡密", "到期时间", "备注"],
            [[r.get("machine_id"),
              "已停用" if r.get("banned") else ("在线" if r.get("online") else "离线"),
              r.get("region"), r.get("city"), r.get("isp"), r.get("ip"),
              r.get("hostname"), r.get("app_version"), r.get("use_count"),
              r.get("first_seen"), r.get("last_seen"), r.get("card_code"),
              r.get("card_expires_at"), r.get("note")] for r in rows])
        _append_log("导出", "设备台账（%d 条）" % len(rows), ok)
        return ok, body, ""

    # -- 写操作 -------------------------------------------------------
    def ban(self, mid, reason=""):
        mid = str(mid or "").strip()
        if not mid:
            return False, {"msg": "缺少机器码"}, ""
        reason = str(reason or "").strip() or "未授权使用"
        ok, exist, _e = _cloud("GET", "device_bans", dict(
            {"select": "machine_id", "limit": "1"}, **_eq("machine_id", mid)))
        body = {"banned": True, "ban_reason": reason, "banned_by": "admin"}
        if ok and exist:
            ok, affected, err = _cloud("PATCH", "device_bans", _eq("machine_id", mid), body)
            if ok and isinstance(affected, list) and not affected:
                ok = False
                err = "设备不存在或已被删除"
        else:
            body["machine_id"] = mid
            ok, affected, err = _cloud("POST", "device_bans", None, body)
        _append_log("停用设备", "%s（%s）" % (mid, reason), ok)
        return ok, {"msg": "已停用" if ok else err}, err

    def unban(self, mid):
        mid = str(mid or "").strip()
        if not mid:
            return False, {"msg": "缺少机器码"}, ""
        ok, affected, err = _cloud("PATCH", "device_bans", _eq("machine_id", mid),
                                   {"banned": False})
        if ok and isinstance(affected, list) and not affected:
            ok, err = False, "封禁记录不存在"
        _append_log("恢复设备", mid, ok)
        return ok, {"msg": "已恢复使用" if ok else err}, err

    def delete_device(self, mid):
        """删设备 + 删封禁 + 解绑占用卡密（对齐 local_store.rpc_device_delete）。"""
        mid = str(mid or "").strip()
        if not mid:
            return False, {"msg": "缺少机器码"}, ""
        ok, exist, err = _cloud("GET", "devices", dict(
            {"select": "machine_id", "limit": "1"}, **_eq("machine_id", mid)))
        if not ok:
            return False, {"msg": err}, err
        if not exist:
            return False, {"msg": "设备不存在或已被删除"}, ""
        ok1, aff1, e1 = _cloud("DELETE", "devices", _eq("machine_id", mid))
        ok2, aff2, e2 = _cloud("DELETE", "device_bans", _eq("machine_id", mid))
        ok3, aff3, e3 = _cloud("PATCH", "license_cards", _eq("bound_machine", mid), {
            "status": "unused", "bound_machine": None, "bound_hostname": None,
            "bound_user": None, "activated_at": None, "expires_at": None})
        ok = ok1 and ok2 and ok3
        msg = "已删除设备" if ok else "删除未完全成功：%s" % (e1 or e2 or e3)
        _append_log("删除设备", mid, ok)
        return ok, {"msg": msg}, ""

    def device_note(self, mid, note):
        mid = str(mid or "").strip()
        if not mid:
            return False, {"msg": "缺少机器码"}, ""
        ok, affected, err = _cloud("PATCH", "devices", _eq("machine_id", mid),
                                   {"note": str(note or "").strip()})
        if ok and isinstance(affected, list) and not affected:
            ok, err = False, "设备不存在"
        _append_log("设备备注", mid, ok)
        return ok, {"msg": "备注已保存" if ok else err}, err

    def card_note(self, code, note):
        code = str(code or "").strip().upper()
        if not code:
            return False, {"msg": "缺少卡密"}, ""
        ok, affected, err = _cloud("PATCH", "license_cards", _eq("code", code),
                                   {"note": str(note or "").strip()})
        if ok and isinstance(affected, list) and not affected:
            ok, err = False, "卡密不存在"
        _append_log("卡密备注", code, ok)
        return ok, {"msg": "备注已保存" if ok else err}, err

    def card_renew(self, code, days, mode="add"):
        code = str(code or "").strip().upper()
        if not code:
            return False, {"msg": "缺少卡密"}, ""
        try:
            days = max(1, min(36500, int(days or 30)))
        except Exception:
            days = 30
        mode = str(mode or "add").strip()
        if mode not in ("set", "add"):
            mode = "add"
        ok, rows, err = _cloud("GET", "license_cards", dict(
            {"select": "*", "limit": "1"}, **_eq("code", code)))
        if not ok:
            return False, {"msg": err}, err
        if not rows:
            return False, {"msg": "卡密不存在"}, ""
        c = rows[0]
        base = None
        if str(c.get("status") or "") == "used" and mode == "add" and c.get("expires_at"):
            try:
                base = datetime.fromisoformat(str(c["expires_at"]).replace("Z", "+00:00"))
                if base.tzinfo is None:
                    base = base.replace(tzinfo=_TZ8)
            except Exception:
                base = None
        exp = ((base + timedelta(days=days)).isoformat(timespec="microseconds")
               if base is not None else _iso_after_days(days))
        ok2, affected, err2 = _cloud("PATCH", "license_cards", _eq("code", code),
                                     {"days": days, "expires_at": exp})
        if ok2 and isinstance(affected, list) and not affected:
            ok2, err2 = False, "卡密不存在"
        verb = "重设" if mode == "set" else "续期"
        _append_log("卡密续期", "%s（%s 天，%s）" % (code, days, mode), ok2)
        return ok2, {"msg": "已%s %d 天" % (verb, days) if ok2 else err2,
                     "days": days, "expires_at": exp}, err2

    def device_batch(self, mids, action="ban", reason=""):
        ok_all = True
        fail = []
        for mid in list(mids)[:500]:
            ok, _d, _e = (self.ban(mid, reason) if action == "ban"
                          else self.unban(mid))
            if ok:
                continue
            ok_all = False
            fail.append(mid)
        return True, {"ok": not fail, "done": len(list(mids)[:500]) - len(fail),
                      "failed": fail, "total": len(list(mids))}, ""

    def card_generate(self, plan, days, count, note=""):
        try:
            days = int(days or _PLAN_DAYS.get(plan) or 30)
        except Exception:
            days = 30
        try:
            count = max(1, min(200, int(count or 1)))
        except Exception:
            count = 1
        ok, res, err = _cloud("POST", "rpc/card_generate", None, {
            "p_plan": str(plan or ""), "p_days": days,
            "p_count": count, "p_note": str(note or "").strip()})
        good = bool(ok and isinstance(res, dict) and res.get("ok"))
        codes = (res.get("codes") or []) if good else []
        _append_log("生成卡密", "%s × %d" % (plan or "自定义", count), good)
        return good, {"ok": good, "codes": codes,
                      "msg": "" if good else str(res)}, err

    def card_manage(self, code, action):
        code = str(code or "").strip().upper()
        if action not in ("unbind", "void", "delete"):
            return False, {"msg": "未知操作"}, ""
        ok, res, err = _cloud("POST", "rpc/card_manage", None, {
            "p_code": code, "p_action": action})
        if ok and isinstance(res, dict):
            ok = bool(res.get("ok"))
            if err and res.get("msg"):
                err = str(res["msg"])
        msg = (res.get("msg") if isinstance(res, dict) else str(res)) or action
        label = {"unbind": "解绑", "void": "作废", "delete": "删除"}[action]
        _append_log("卡密%s" % label, code, ok)
        return ok, {"ok": ok, "msg": msg}, err

    def card_batch(self, codes, action):
        done, fail = 0, []
        codes = [str(c).strip() for c in (codes or []) if str(c).strip()][:500]
        for code in codes:
            ok, _d, _e = self.card_manage(code, action)
            if ok:
                done += 1
            else:
                fail.append(code)
        _append_log("批量卡密操作", "%s：成功 %d / 共 %d" % (action, done, len(codes)),
                    not fail)
        return True, {"ok": not fail, "done": done, "failed": fail,
                      "total": len(codes)}, ""

    def change_password(self, old, new):
        st = _load_state()
        if st.get("pwd_hash"):
            old_ok = hmac.compare_digest(_hash_pwd(old), str(st["pwd_hash"]))
        else:
            old_ok = hmac.compare_digest(str(old or ""), DEFAULT_PASSWORD)
        if not old_ok:
            return False, {"msg": "原密码不正确"}, ""
        if len(str(new or "")) < 6:
            return False, {"msg": "新密码至少 6 位"}, ""
        st["pwd_hash"] = _hash_pwd(new)
        ok = _save_state(st)
        _append_log("改密码", "成功" if ok else "状态文件不可写", ok)
        return ok, {"msg": "密码已修改" if ok else "本机状态文件不可写"}, ""
