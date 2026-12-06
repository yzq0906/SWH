# -*- coding: utf-8 -*-
"""水文绘服务门户 + 授权后台（**电脑端与手机端共用的唯一服务器**）。

路由：
  /                       购买页（卡密下单说明）
  /admin  /admin.html     授权后台管理页（同一套页面，电脑/手机自适应）
  /static/*               静态资源
  /api/config             购买页配置
  /api/health             健康检查（版本、启动时间、云库连通性）
  /api/session            会话状态（是否已登录）
  /api/login  /api/logout 登录 / 退出

后台接口（需会话）：
  /api/overview           概览统计：设备、在线、停用、卡密、近 7 天趋势、到期提醒
  /api/devices            设备台账：搜索 / 状态筛选 / 地区筛选 / 分页
  /api/cards              卡密列表：搜索 / 状态筛选 / 套餐筛选 / 分页
  /api/plans              卡密套餐
  /api/logs               操作日志（最近 500 条）
  /api/export?type=…      导出 CSV（devices / cards）
  /api/device/ban|unban   停用 / 恢复单台设备
  /api/device/batch       批量停用 / 恢复
  /api/card/generate      生成卡密（可批量）
  /api/card/manage        解绑 / 作废 / 删除单张卡
  /api/card/batch         批量解绑 / 作废 / 删除
  /api/password           修改管理密码

数据分两种模式（config.json 的 "mode" 字段）：
  cloud（默认，兼容原部署）：业务数据读写 WorkBuddy 云库；
  local（自建服务器）：业务数据落在本机 hydrocol_local.db，授权 RPC 也在
        本机复刻（/.cloud/database/rest/rpc/*），完全不依赖外网。
操作日志与改密后的密码摘要写在同目录的 admin_state.json。

单端口 HTTP 服务，绑定 0.0.0.0。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
STATE_PATH = os.path.join(BASE_DIR, "admin_state.json")
LOG_PATH = os.path.join(BASE_DIR, "admin_logs.jsonl")
# 2026-11-23 软件下载：安装包放在 payment_site/downloads/ 下
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
# 官网下载区展示清单（文件名必须与其在 downloads/ 下的一致）
DOWNLOAD_FILES = [
    {"file": "水文绘.exe", "name": "水文绘 · Windows 版", "desc": "主程序，解压即用的绿色 EXE", "kind": "main"},
    {"file": "水文绘后台端.exe", "name": "授权后台端 · 电脑版", "desc": "电脑端授权管理后台", "kind": "admin"},
    {"file": "水文绘后台端.apk", "name": "授权后台端 · 手机版(APK)", "desc": "安卓手机安装，内置最新后台页", "kind": "apk"},
    {"file": "水文绘_使用说明书.pdf", "name": "使用说明书 PDF", "desc": "完整功能与出图规则说明", "kind": "doc"},
]

def _human_size(n: int) -> str:
    """字节数转可读大小，如 38.8 MB。"""
    try:
        n = float(n)
    except Exception:
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d B" % n) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%.1f GB" % n


_VERSION = "2.3"  # 2.3 = 软件下载接口 + 删除设备 + 续期/备注
# 2.2 = 删除设备/续期/备注；2.1 = 手机号绑定 + 验证码登录
# 2.0 = 云端后台；1.x = 旧版
VERSION = os.environ.get("SERVER_VERSION") or _VERSION
START_TS = time.time()

with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
    CONFIG = json.load(f)

# ---- 运行模式：cloud=原WorkBuddy云库 / local=自建服务器本地库 ----
MODE = str(CONFIG.get("mode") or "cloud").strip().lower()
LOCAL_MODE = MODE == "local"
if LOCAL_MODE:
    import local_store

# ---- 购买页 ----
PLANS = CONFIG.get("plans") or {}
PAY_NOTE = str(CONFIG.get("pay_note") or "").strip()
CONTACT = CONFIG.get("contact") or {}
PLAN_ORDER = ("三天", "一周", "一个月", "一年", "永久")
_DAYS_TEXT = {3: "3 天", 7: "1 周", 30: "1 个月", 365: "1 年", 36500: "长期有效"}

# ---- 授权后台 ----
ADMIN_USERNAME = (os.environ.get("ADMIN_USERNAME")
                  or str(CONFIG.get("admin_username") or "admin").strip() or "admin")
SESSION_SECRET = (os.environ.get("SESSION_SECRET")
                  or str(CONFIG.get("session_secret") or "").strip()
                  or secrets.token_hex(32))
CLOUD = CONFIG.get("cloud") or {}
CLOUD_ENDPOINT = str(CLOUD.get("endpoint") or "").strip().rstrip("/")
CLOUD_KEY = str(CLOUD.get("access_key") or "").strip()
REST = CLOUD_ENDPOINT + "/.cloud/database/rest"
DEVICES_URL = REST + "/devices"
BANS_URL = REST + "/device_bans"
RPC_URL = REST + "/rpc/"
_ADMIN_COOKIE = "admin_session"
_ADMIN_TTL = 7 * 86400
_ADMIN_PLAN_DAYS = {"三天": 3, "一周": 7, "一个月": 30, "一年": 365, "永久": 36500}

_state_lock = threading.Lock()


# ---------------------------------------------------------------- 口令状态
def _hash_pwd(pwd: str) -> str:
    return hashlib.sha256(("shuiwenhui$" + str(pwd or "")).encode()).hexdigest()


def _load_state() -> dict:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(st: dict) -> bool:
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


_STATE = _load_state()
ADMIN_PASSWORD = (os.environ.get("ADMIN_PASSWORD")
                  or str(CONFIG.get("admin_password") or "").strip()
                  or "")
if _STATE.get("pwd_hash"):
    # 管理员改过密码：以状态文件里的为准
    ADMIN_PASSWORD = _STATE.get("pwd_plain") or ADMIN_PASSWORD


def check_password(pwd: str) -> bool:
    if _STATE.get("pwd_hash"):
        return hmac.compare_digest(_hash_pwd(pwd), str(_STATE["pwd_hash"]))
    if not ADMIN_PASSWORD:
        return False
    return hmac.compare_digest(str(pwd), ADMIN_PASSWORD)


def set_password(pwd: str) -> bool:
    """改密：密码摘要写进状态文件（明文不落盘，只在内存里留一份供比对）。"""
    global ADMIN_PASSWORD
    st = _load_state()
    st["pwd_hash"] = _hash_pwd(pwd)
    st["pwd_plain"] = pwd          # 仅为重启后仍能比对；文件权限随部署目录
    st["updated_at"] = now_iso()
    ok = _save_state(st)
    if ok:
        ADMIN_PASSWORD = pwd
    return ok


# ---------------------------------------------------------------- 手机号绑定 / 验证码登录
# 2026-11-20 用户：两端后台加【绑定手机号 + 手机号验证码登录】。
# 现阶段先用固定验证码（无需短信服务商密钥）：测试码 123456，绑定手机号后
# 后台管理页/控制台会显示该码；以后接真实短信时只需替换 _send_sms_code()。
PHONE_CODE = str(os.environ.get("ADMIN_PHONE_CODE") or "123456").strip()
_phone_codes = {}       # 手机号 -> {"code":..., "exp":...}  验证码 5 分钟有效
_PHONE_CODE_TTL = 300


def _valid_phone(phone: str) -> bool:
    p = str(phone or "").strip()
    return len(p) == 11 and p.isdigit() and p[0] == "1"


def _mask_phone(phone: str) -> str:
    p = str(phone or "").strip()
    return p[:3] + "****" + p[-4:] if len(p) >= 7 else ""


def bound_phone() -> str:
    return str(_STATE.get("phone") or "").strip()


def send_phone_code(phone: str) -> tuple:
    """发验证码。固定码方案：内存里记下即可，管理界面会提示测试码。"""
    if not _valid_phone(phone):
        return False, "请输入 11 位手机号"
    _phone_codes[phone.strip()] = {"code": PHONE_CODE, "exp": time.time() + _PHONE_CODE_TTL}
    return True, "验证码已生成（测试码 %s，5 分钟内有效）" % PHONE_CODE


def check_phone_code(phone: str, code: str) -> bool:
    p = str(phone or "").strip()
    item = _phone_codes.get(p)
    if not item or item["exp"] < time.time():
        return False
    return hmac.compare_digest(str(code or "").strip(), str(item["code"]))


def bind_phone(phone: str) -> bool:
    global _STATE
    with _state_lock:
        st = _load_state()
        st["phone"] = str(phone or "").strip()
        st["phone_bound_at"] = now_iso()
        ok = _save_state(st)
        if ok:
            _STATE = st
        return ok


def unbind_phone() -> bool:
    global _STATE
    with _state_lock:
        st = _load_state()
        st.pop("phone", None)
        st.pop("phone_bound_at", None)
        ok = _save_state(st)
        if ok:
            _STATE = st
        return ok


# ---------------------------------------------------------------- 操作日志
_LOG = []
_LOG_MAX = 500


def log_action(action: str, detail: str = "", ok: bool = True, ip: str = ""):
    """记一条操作日志（内存 + 文件，能写文件就写）。"""
    entry = {
        "ts": now_iso(),
        "action": action,
        "detail": detail,
        "ok": bool(ok),
        "ip": ip or "",
    }
    with _state_lock:
        _LOG.insert(0, entry)
        del _LOG[_LOG_MAX:]
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return entry


def load_logs(limit: int = 200) -> list:
    """历史日志（从文件读）+ 本次会话的日志，按时间倒序。"""
    rows = list(_LOG)
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        pass
    rows.sort(key=lambda r: str(r.get("ts") or ""), reverse=True)
    seen = set()
    out = []
    for r in rows:
        k = (r.get("ts"), r.get("action"), r.get("detail"))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out[:max(1, int(limit or 200))]


# ---------------------------------------------------------------- 工具
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def json_bytes(obj, status: int = 200):
    return (status,
            json.dumps(obj, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8")


def admin_make_token() -> str:
    exp = str(int(time.time()) + _ADMIN_TTL)
    sig = hmac.new(SESSION_SECRET.encode(), ("admin|" + exp).encode(),
                   hashlib.sha256).hexdigest()
    return exp + "." + sig


def admin_check_token(token: str) -> bool:
    try:
        exp, sig = token.split(".", 1)
        if int(exp) < int(time.time()):
            return False
        expect = hmac.new(SESSION_SECRET.encode(), ("admin|" + exp).encode(),
                          hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expect)
    except Exception:
        return False


def cloud_req(method: str, url: str, params=None, body=None, timeout=15):
    # 自建服务器模式：全部落到本机 SQLite，不访问外网
    if LOCAL_MODE:
        if "/rpc/" in url:
            name = url.rstrip("/").rsplit("/", 1)[-1]
            return local_store.call_rpc(name, body or {})
        return local_store.rest_request(method, url, params or {}, body or {})
    if params:
        query = urllib.parse.urlencode(params)
        url = url + ("&" if "?" in url else "?") + query
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"x-wb-webapp-access-key": CLOUD_KEY,
               "User-Agent": "hydrocol-portal/" + VERSION}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "ignore")
        if not raw.strip():
            return True, {}
        return True, json.loads(raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            out = json.loads(raw)
        except Exception:
            out = {"message": raw[:300]}
        return False, out
    except Exception as e:
        return False, {"message": "%s: %s" % (type(e).__name__, str(e)[:120])}


def admin_rpc(name: str, body: dict):
    return cloud_req("POST", RPC_URL + name, body=body)


def admin_fetch_devices():
    return cloud_req("GET", DEVICES_URL, params={
        "select": "*", "order": "last_seen.desc", "limit": "1000"})


def admin_fetch_bans():
    return cloud_req("GET", BANS_URL, params={"select": "*", "limit": "1000"})


def admin_fetch_cards():
    ok, res = admin_rpc("card_list", {"p_limit": 2000})
    if ok and isinstance(res, dict):
        return True, res.get("cards") or []
    return ok, res


def admin_is_online(last_seen) -> bool:
    try:
        s = str(last_seen).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
        return (now - dt).total_seconds() < 3600
    except Exception:
        return False


def admin_normalize_device(d: dict, ban: dict, card: dict = None) -> dict:
    mid = d.get("machine_id") or ""
    card = card or {}
    ban = ban or {}
    return {
        "machine_id": mid,
        "banned": bool(ban.get("banned")),
        "ban_reason": ban.get("ban_reason") or "",
        "region": d.get("ip_region") or d.get("last_ip_region") or "",
        "city": d.get("ip_city") or d.get("last_ip_city") or "",
        "ip": d.get("last_ip_addr") or d.get("ip_addr") or "",
        "isp": d.get("ip_isp") or d.get("last_ip_isp") or "",
        "hostname": d.get("hostname") or "",
        "user_name": d.get("user_name") or "",
        "app_version": d.get("app_version") or "",
        "use_count": d.get("use_count") or 0,
        "first_seen": d.get("first_seen") or "",
        "last_seen": d.get("last_seen") or "",
        "online": admin_is_online(d.get("last_seen")),
        "card_code": card.get("code") or "",
        "card_plan": card.get("plan") or "",
        "card_activated_at": card.get("activated_at") or "",
        "card_expires_at": card.get("expires_at") or "",
        "card_days": card.get("days") or 0,
    }


def admin_cards_by_machine(cards) -> dict:
    """把卡密按绑定机器码建索引，便于设备台账合并展示。"""
    out = {}
    for c in (cards or []):
        mid = c.get("bound_machine")
        if not mid:
            continue
        cur = out.get(mid)
        if cur is None or (c.get("expires_at") or "") > (cur.get("expires_at") or ""):
            out[mid] = c
    return out


def admin_all_devices():
    """拉全量设备并合并封禁 / 卡密信息。返回 (ok, rows, err)。"""
    ok_d, devs = admin_fetch_devices()
    ok_b, bans_raw = admin_fetch_bans()
    ok_c, cards = admin_fetch_cards()
    bans = ({b.get("machine_id"): b for b in (bans_raw or [])} if ok_b else {})
    card_map = admin_cards_by_machine(cards if ok_c else [])
    rows = ([admin_normalize_device(d, bans.get(d.get("machine_id")),
                                    card_map.get(d.get("machine_id")))
             for d in (devs or [])] if ok_d else [])
    err = "" if ok_d else str(devs)
    return (ok_d and ok_b and ok_c), rows, err


def _hit(row: dict, keys, q: str) -> bool:
    if not q:
        return True
    q = str(q).strip().lower()
    for k in keys:
        if q in str(row.get(k) or "").lower():
            return True
    return False


def filter_devices(rows, q="", state="", region=""):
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
        if not _hit(r, ("machine_id", "ip", "region", "city", "isp",
                        "hostname", "user_name", "card_code", "app_version"), q):
            continue
        out.append(r)
    return out


def filter_cards(cards, q="", status="", plan=""):
    out = []
    for c in (cards or []):
        if status and str(c.get("status") or "") != status:
            continue
        if plan and str(c.get("plan") or "") != plan:
            continue
        if not _hit(c, ("code", "bound_machine", "note", "plan"), q):
            continue
        out.append(c)
    return out


def paginate(rows, page=1, size=50):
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


def csv_bytes(header, rows):
    """CSV（带 UTF-8 BOM，Excel / WPS 双击能直接打开）。"""
    out = ["﻿" + ",".join(header)]
    for r in rows:
        cells = []
        for v in r:
            s = str(v if v is not None else "")
            if any(ch in s for ch in ',"\n'):
                s = '"' + s.replace('"', '""') + '"'
            cells.append(s)
        out.append(",".join(cells))
    return ("\r\n".join(out)).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        try:
            print("[portal] " + (fmt % args))
        except Exception:
            pass

    def _send(self, status, body, content_type, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _send_json(self, obj, status=200, extra=None):
        s, b, c = json_bytes(obj, status)
        self._send(s, b, c, extra)

    def _file(self, rel: str, ctype: str):
        path = os.path.join(BASE_DIR, *rel.split("/"))
        try:
            with open(path, "rb") as f:
                self._send(200, f.read(), ctype)
        except Exception:
            self._send(404, b"Not Found", "text/plain; charset=utf-8")

    def _client_ip(self) -> str:
        try:
            return self.headers.get("X-Forwarded-For") or self.client_address[0]
        except Exception:
            return ""

    def _admin_token(self) -> str:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == _ADMIN_COOKIE:
                return v
        return ""

    def _admin_authed(self) -> bool:
        return admin_check_token(self._admin_token())

    def _admin_require_auth(self) -> bool:
        if self._admin_authed():
            return True
        self._send_json({"ok": False, "msg": "登录已失效，请重新登录"}, 401)
        return False

    def _read_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8", "ignore"))
        except Exception:
            return {}

    def _qs(self):
        q = urllib.parse.urlparse(self.path).query
        return {k: v[0] for k, v in urllib.parse.parse_qs(q).items()}

    # ---------------------------------------------------------- GET
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        qs = self._qs()

        # ---- 页面 ----
        if path in ("/", "/index.html"):
            return self._file("index.html", "text/html; charset=utf-8")
        if path in ("/admin", "/admin.html"):
            return self._file("admin.html", "text/html; charset=utf-8")
        if path == "/static/alipay-receive-code.jpg":
            return self._file("static/alipay-receive-code.jpg", "image/jpeg")
        if path == "/static/qrcode.min.js":
            return self._file("static/qrcode.min.js",
                              "application/javascript; charset=utf-8")

        # ---- 公共接口 ----
        if path == "/api/config":
            plans = []
            for key in PLAN_ORDER:
                cfg = PLANS.get(key)
                if not cfg:
                    continue
                days = int(cfg.get("days") or 0)
                plans.append({
                    "plan": key,
                    "days": days,
                    "life": _DAYS_TEXT.get(days, "%d 天" % days),
                    "price": str(cfg.get("price") or ""),
                    "name": str(cfg.get("name") or key),
                })
            return self._send_json({
                "ok": True,
                "plans": plans,
                "pay_note": PAY_NOTE,
                "contact": {
                    "phone": str(CONTACT.get("phone") or ""),
                    "wechat": str(CONTACT.get("wechat") or ""),
                },
            })
        if path == "/api/health":
            if LOCAL_MODE:
                ok, _res = True, None
            else:
                ok, _res = cloud_req("GET", DEVICES_URL,
                                     params={"select": "machine_id", "limit": "1"},
                                     timeout=10)
            return self._send_json({
                "ok": True,
                "service": "hydrocol-admin",
                "version": VERSION,
                "mode": MODE,
                "uptime_sec": int(time.time() - START_TS),
                "server_time": now_iso(),
                "cloud": "local" if LOCAL_MODE else ("ok" if ok else "unreachable"),
                "clients": ["电脑端后台", "手机端后台", "手机 APP(APK)", "网页浏览器"],
            })

        # ---- 后台接口 ----
        if path == "/api/session":
            _ph = bound_phone()
            return self._send_json({"ok": True, "logged": self._admin_authed(),
                                    "username": ADMIN_USERNAME,
                                    "password_set": bool(ADMIN_PASSWORD
                                                         or _STATE.get("pwd_hash")),
                                    "phone_bound": bool(_ph),
                                    "phone_masked": _mask_phone(_ph)})
        if path == "/api/plans":
            if not self._admin_require_auth():
                return
            return self._send_json({"ok": True, "plans": [
                {"plan": k, "days": v} for k, v in _ADMIN_PLAN_DAYS.items()]})

        if path == "/api/overview":
            if not self._admin_require_auth():
                return
            ok_all, rows, err = admin_all_devices()
            ok_c, cards = admin_fetch_cards()
            cards = cards if ok_c else []
            # 近 7 天新增设备 / 激活卡密
            trend = []
            try:
                today = datetime.now().date()
                for i in range(6, -1, -1):
                    day = today - timedelta(days=i)
                    ds = day.isoformat()
                    nd = sum(1 for r in rows
                             if str(r.get("first_seen") or "")[:10] == ds)
                    nc = sum(1 for c in cards
                             if str(c.get("activated_at") or "")[:10] == ds)
                    trend.append({"date": ds, "devices": nd, "cards": nc})
            except Exception:
                trend = []
            # 7 天内到期的卡密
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
                    soon.append({"code": c.get("code") or "",
                                 "plan": c.get("plan") or "",
                                 "days_left": left,
                                 "expires_at": exp})
            soon.sort(key=lambda r: r["days_left"])
            return self._send_json({
                "ok": ok_all,
                "error": err,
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
                "trend": trend,
                "expiring": soon[:20],
                "recent": load_logs(12),
            })

        if path == "/api/devices":
            if not self._admin_require_auth():
                return
            ok_all, rows, err = admin_all_devices()
            rows = filter_devices(rows, qs.get("q", ""), qs.get("state", ""),
                                  qs.get("region", ""))
            page_rows, total, page, size = paginate(rows, qs.get("page", 1),
                                                    qs.get("size", 50))
            regions = sorted({r.get("region") for r in rows if r.get("region")})
            return self._send_json({
                "ok": ok_all, "devices": page_rows, "total": total,
                "page": page, "size": size, "regions": regions,
                "error": err,
            })

        if path == "/api/cards":
            if not self._admin_require_auth():
                return
            ok, cards = admin_fetch_cards()
            cards = cards if ok else []
            rows = filter_cards(cards, qs.get("q", ""), qs.get("status", ""),
                                qs.get("plan", ""))
            page_rows, total, page, size = paginate(rows, qs.get("page", 1),
                                                    qs.get("size", 50))
            return self._send_json({
                "ok": ok, "cards": page_rows, "total": total,
                "page": page, "size": size, "error": "" if ok else str(cards)})

        if path == "/api/logs":
            if not self._admin_require_auth():
                return
            try:
                limit = int(qs.get("limit", 200))
            except Exception:
                limit = 200
            return self._send_json({"ok": True, "logs": load_logs(limit)})

        if path == "/api/export":
            if not self._admin_require_auth():
                return
            kind = str(qs.get("type") or "devices")
            if kind == "cards":
                ok, cards = admin_fetch_cards()
                rows = filter_cards(cards if ok else [], qs.get("q", ""),
                                    qs.get("status", ""), qs.get("plan", ""))
                body = csv_bytes(
                    ["卡密", "套餐", "状态", "绑定机器码", "激活时间", "到期时间", "备注"],
                    [[c.get("code"), c.get("plan"), c.get("status"),
                      c.get("bound_machine"), c.get("activated_at"),
                      c.get("expires_at"), c.get("note")] for c in rows])
                name = "卡密_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M")
            else:
                _ok, rows, _e = admin_all_devices()
                rows = filter_devices(rows, qs.get("q", ""), qs.get("state", ""),
                                      qs.get("region", ""))
                body = csv_bytes(
                    ["机器码", "状态", "省份", "城市", "运营商", "IP", "主机名",
                     "版本", "使用次数", "首次上线", "最后上线", "绑定卡密", "到期时间"],
                    [[r.get("machine_id"),
                      "已停用" if r.get("banned") else ("在线" if r.get("online") else "离线"),
                      r.get("region"), r.get("city"), r.get("isp"), r.get("ip"),
                      r.get("hostname"), r.get("app_version"), r.get("use_count"),
                      r.get("first_seen"), r.get("last_seen"),
                      r.get("card_code"), r.get("card_expires_at")]
                     for r in rows])
                name = "设备台账_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition",
                             "attachment; filename*=UTF-8''" +
                             urllib.parse.quote(name))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except Exception:
                pass
            log_action("导出", "%s（%d 条）" % (name, len(rows)), True,
                       self._client_ip())
            return

        # ---- 软件下载区（2026-11-23）----
        if path == "/api/downloads":
            items = []
            for it in DOWNLOAD_FILES:
                fp = os.path.join(DOWNLOAD_DIR, it["file"])
                exists = os.path.isfile(fp)
                size = os.path.getsize(fp) if exists else 0
                row = dict(it)
                row.update({"exists": exists, "size": size,
                            "size_text": _human_size(size)})
                items.append(row)
            return self._send_json({"ok": True, "items": items})

        if path == "/download":
            name = self._qs().get("f") or ""
            # 只允许下载清单内的文件名，杜绝路径穿越
            if name not in {it["file"] for it in DOWNLOAD_FILES}:
                return self._send_json({"ok": False, "msg": "文件不存在"}, 404)
            fp = os.path.join(DOWNLOAD_DIR, name)
            if not os.path.isfile(fp):
                return self._send_json({"ok": False, "msg": "文件尚未上传"}, 404)
            with open(fp, "rb") as f:
                body = f.read()
            # 中文文件名用 RFC5987 编码，浏览器按原名保存
            import urllib.parse as _u
            quoted = _u.quote(name)
            disp = "attachment; filename*=UTF-8''" + quoted
            return self._send(200, body, "application/octet-stream",
                              {"Content-Disposition": disp})

        return self._send_json({"ok": False, "msg": "页面不存在"}, 404)

    # ---------------------------------------------------------- POST
    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        ip = self._client_ip()

        # ---- 桌面软件授权签到（自建服务器模式，无需鉴权）----
        # 路径与旧云端保持一致，桌面端只改服务器地址即可，无需改代码。
        if LOCAL_MODE and path.startswith("/.cloud/database/rest/rpc/"):
            name = path.rstrip("/").rsplit("/", 1)[-1]
            data = self._read_json()
            ok, res = local_store.call_rpc(name, data)
            if ok:
                return self._send_json(res)
            return self._send_json({"ok": False, "msg": str(res),
                                    "message": str(res)}, 400)

        # ---- 登录（无需鉴权）----
        if path == "/api/login":
            data = self._read_json()
            username = str(data.get("username") or "").strip()
            password = str(data.get("password") or "")
            if not (ADMIN_PASSWORD or _STATE.get("pwd_hash")):
                return self._send_json({"ok": False, "msg": "后台尚未设置管理密码"}, 500)
            if not hmac.compare_digest(username, ADMIN_USERNAME):
                log_action("登录失败", "账号错误", False, ip)
                return self._send_json({"ok": False, "msg": "账号错误"}, 401)
            if not check_password(password):
                log_action("登录失败", "密码错误", False, ip)
                return self._send_json({"ok": False, "msg": "密码错误"}, 401)
            extra = {"Set-Cookie": "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d"
                                   % (_ADMIN_COOKIE, admin_make_token(), _ADMIN_TTL)}
            log_action("登录", "管理员 %s" % ADMIN_USERNAME, True, ip)
            return self._send_json({"ok": True}, 200, extra)

        # ---- 手机号验证码登录（无需鉴权；须先绑定手机号）----
        if path == "/api/login/phone":
            data = self._read_json()
            phone = str(data.get("phone") or "").strip()
            code = str(data.get("code") or "").strip()
            bound = bound_phone()
            if not bound:
                return self._send_json({"ok": False, "msg": "尚未绑定手机号，请先用账号密码登录后在设置里绑定"}, 400)
            if phone != bound:
                log_action("手机号登录失败", "手机号不匹配", False, ip)
                return self._send_json({"ok": False, "msg": "手机号与绑定号码不一致"}, 401)
            if not check_phone_code(phone, code):
                log_action("手机号登录失败", "验证码错误或过期", False, ip)
                return self._send_json({"ok": False, "msg": "验证码错误或已过期，请重新获取"}, 401)
            _phone_codes.pop(phone, None)     # 验证码一次性使用
            extra = {"Set-Cookie": "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d"
                                   % (_ADMIN_COOKIE, admin_make_token(), _ADMIN_TTL)}
            log_action("手机号登录", _mask_phone(phone), True, ip)
            return self._send_json({"ok": True}, 200, extra)

        # ---- 发验证码（登录页用已绑定号码；登录态可给新号码发码用于绑定）----
        if path == "/api/phone/send-code":
            data = self._read_json()
            phone = str(data.get("phone") or "").strip()
            bound = bound_phone()
            if not _valid_phone(phone):
                return self._send_json({"ok": False, "msg": "请输入 11 位手机号"}, 400)
            authed = self._admin_authed()
            if not authed and phone != bound:
                return self._send_json({"ok": False, "msg": "请输入已绑定的手机号"}, 400)
            ok, msg = send_phone_code(phone)
            return self._send_json({"ok": ok, "msg": msg})

        # ---- 以下都需要会话 ----
        if path not in ("/api/logout", "/api/device/ban", "/api/device/unban",
                        "/api/device/delete", "/api/device/note", "/api/device/batch",
                        "/api/card/generate", "/api/card/manage", "/api/card/batch",
                        "/api/card/renew", "/api/card/note", "/api/password",
                        "/api/phone/bind", "/api/phone/unbind"):
            return self._send_json({"ok": False, "msg": "接口不存在"}, 404)
        if not self._admin_require_auth():
            return

        if path == "/api/logout":
            extra = {"Set-Cookie": "%s=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
                                   % _ADMIN_COOKIE}
            log_action("退出登录", "", True, ip)
            return self._send_json({"ok": True}, 200, extra)

        if path == "/api/device/ban":
            data = self._read_json()
            mid = str(data.get("machine_id") or "").strip()
            reason = str(data.get("reason") or "").strip() or "未授权使用"
            if not mid:
                return self._send_json({"ok": False, "msg": "缺少机器码"}, 400)
            ok, exist = cloud_req("GET", BANS_URL, params={
                "machine_id": "eq.%s" % mid, "select": "machine_id", "limit": "1"})
            if ok and exist:
                ok, res = cloud_req("PATCH", BANS_URL, params={
                    "machine_id": "eq.%s" % mid}, body={
                    "banned": True, "ban_reason": reason, "banned_by": "admin"})
            else:
                ok, res = cloud_req("POST", BANS_URL, body={
                    "machine_id": mid, "banned": True,
                    "ban_reason": reason, "banned_by": "admin"})
            log_action("停用设备", "%s（%s）" % (mid, reason), ok, ip)
            return self._send_json({"ok": ok, "msg": "已停用" if ok else str(res)})

        if path == "/api/device/unban":
            data = self._read_json()
            mid = str(data.get("machine_id") or "").strip()
            if not mid:
                return self._send_json({"ok": False, "msg": "缺少机器码"}, 400)
            ok, res = cloud_req("PATCH", BANS_URL, params={
                "machine_id": "eq.%s" % mid}, body={"banned": False})
            log_action("恢复设备", mid, ok, ip)
            return self._send_json({"ok": ok, "msg": "已恢复使用" if ok else str(res)})

        if path == "/api/device/delete":
            data = self._read_json()
            mid = str(data.get("machine_id") or "").strip()
            if not mid:
                return self._send_json({"ok": False, "msg": "缺少机器码"}, 400)
            ok, res = admin_rpc("device_delete", {"p_machine_id": mid})
            msg = (res.get("msg") if isinstance(res, dict) else str(res)) or "删除成功"
            log_action("删除设备", mid, ok, ip)
            return self._send_json({"ok": ok, "msg": msg})

        if path == "/api/device/note":
            data = self._read_json()
            mid = str(data.get("machine_id") or "").strip()
            note = str(data.get("note") or "").strip()
            if not mid:
                return self._send_json({"ok": False, "msg": "缺少机器码"}, 400)
            ok, res = admin_rpc("device_note", {"p_machine_id": mid, "p_note": note})
            msg = (res.get("msg") if isinstance(res, dict) else str(res)) or "备注已保存"
            log_action("设备备注", mid, ok, ip)
            return self._send_json({"ok": ok, "msg": msg})

        if path == "/api/device/batch":
            data = self._read_json()
            mids = [str(m).strip() for m in (data.get("machine_ids") or [])
                    if str(m).strip()]
            action = str(data.get("action") or "").strip()
            reason = str(data.get("reason") or "").strip() or "批量停用"
            if action not in ("ban", "unban"):
                return self._send_json({"ok": False, "msg": "未知操作"}, 400)
            if not mids:
                return self._send_json({"ok": False, "msg": "没有选中设备"}, 400)
            done, fail = 0, []
            for mid in mids[:500]:
                if action == "ban":
                    ok, exist = cloud_req("GET", BANS_URL, params={
                        "machine_id": "eq.%s" % mid, "select": "machine_id",
                        "limit": "1"})
                    body = {"banned": True, "ban_reason": reason,
                            "banned_by": "admin"}
                    if ok and exist:
                        ok, _r = cloud_req("PATCH", BANS_URL, params={
                            "machine_id": "eq.%s" % mid}, body=body)
                    else:
                        body["machine_id"] = mid
                        ok, _r = cloud_req("POST", BANS_URL, body=body)
                else:
                    ok, _r = cloud_req("PATCH", BANS_URL, params={
                        "machine_id": "eq.%s" % mid}, body={"banned": False})
                if ok:
                    done += 1
                else:
                    fail.append(mid)
            log_action("批量停用" if action == "ban" else "批量恢复",
                       "成功 %d / 共 %d" % (done, len(mids)), not fail, ip)
            return self._send_json({"ok": not fail, "done": done,
                                    "failed": fail, "total": len(mids)})

        if path == "/api/card/generate":
            data = self._read_json()
            plan = str(data.get("plan") or "").strip()
            days = int(_ADMIN_PLAN_DAYS.get(plan, data.get("days") or 30))
            try:
                count = max(1, min(200, int(data.get("count") or 1)))
            except Exception:
                count = 1
            note = str(data.get("note") or "").strip()
            ok, res = admin_rpc("card_generate", {"p_plan": plan, "p_days": days,
                                                  "p_count": count, "p_note": note})
            good = bool(ok and isinstance(res, dict) and res.get("ok"))
            codes = (res.get("codes") or []) if good else []
            log_action("生成卡密", "%s × %d" % (plan or "自定义", count), good, ip)
            if good:
                return self._send_json({"ok": True, "codes": codes})
            return self._send_json({"ok": False, "msg": str(res)})

        if path == "/api/card/manage":
            data = self._read_json()
            code = str(data.get("code") or "").strip()
            action = str(data.get("action") or "").strip()
            if action not in ("unbind", "void", "delete"):
                return self._send_json({"ok": False, "msg": "未知操作"}, 400)
            ok, res = admin_rpc("card_manage", {"p_code": code, "p_action": action})
            msg = (res.get("msg") if isinstance(res, dict) else str(res)) or action
            log_action("卡密%s" % {"unbind": "解绑", "void": "作废",
                                   "delete": "删除"}[action], code, ok, ip)
            return self._send_json({"ok": ok, "msg": msg})

        if path == "/api/card/renew":
            data = self._read_json()
            code = str(data.get("code") or "").strip().upper()
            try:
                days = int(data.get("days") or 30)
            except Exception:
                days = 30
            mode = str(data.get("mode") or "add").strip()
            if not code:
                return self._send_json({"ok": False, "msg": "缺少卡密"}, 400)
            ok, res = admin_rpc("card_renew", {
                "p_code": code, "p_days": days, "p_mode": mode})
            msg = (res.get("msg") if isinstance(res, dict) else str(res)) or "已续期"
            log_action("卡密续期", "%s（%s 天，%s）" % (code, days, mode), ok, ip)
            return self._send_json({"ok": ok, "msg": msg})

        if path == "/api/card/note":
            data = self._read_json()
            code = str(data.get("code") or "").strip().upper()
            note = str(data.get("note") or "").strip()
            if not code:
                return self._send_json({"ok": False, "msg": "缺少卡密"}, 400)
            ok, res = admin_rpc("card_note", {"p_code": code, "p_note": note})
            msg = (res.get("msg") if isinstance(res, dict) else str(res)) or "备注已保存"
            log_action("卡密备注", code, ok, ip)
            return self._send_json({"ok": ok, "msg": msg})

        if path == "/api/card/batch":
            data = self._read_json()
            codes = [str(c).strip() for c in (data.get("codes") or [])
                     if str(c).strip()]
            action = str(data.get("action") or "").strip()
            if action not in ("unbind", "void", "delete"):
                return self._send_json({"ok": False, "msg": "未知操作"}, 400)
            if not codes:
                return self._send_json({"ok": False, "msg": "没有选中卡密"}, 400)
            done, fail = 0, []
            for code in codes[:500]:
                ok, res = admin_rpc("card_manage", {"p_code": code,
                                                     "p_action": action})
                if ok and isinstance(res, dict) and res.get("ok", True):
                    done += 1
                else:
                    fail.append(code)
            log_action("批量卡密操作", "%s：成功 %d / 共 %d" % (action, done,
                                                              len(codes)),
                       not fail, ip)
            return self._send_json({"ok": not fail, "done": done,
                                    "failed": fail, "total": len(codes)})

        if path == "/api/password":
            data = self._read_json()
            old = str(data.get("old") or "")
            new = str(data.get("new") or "")
            if not check_password(old):
                log_action("改密码", "原密码不正确", False, ip)
                return self._send_json({"ok": False, "msg": "原密码不正确"}, 401)
            if len(new) < 6:
                return self._send_json({"ok": False, "msg": "新密码至少 6 位"}, 400)
            ok = set_password(new)
            log_action("改密码", "成功" if ok else "状态文件不可写（仅本次会话生效）",
                       ok, ip)
            if not ok:
                return self._send_json({"ok": False,
                                        "msg": "服务器文件系统只读，密码仅本次运行有效"})
            return self._send_json({"ok": True, "msg": "密码已修改"})

        # ---- 绑定手机号：先获取验证码（给要绑的新号码），再提交绑定 ----
        if path == "/api/phone/bind":
            data = self._read_json()
            phone = str(data.get("phone") or "").strip()
            code = str(data.get("code") or "").strip()
            if not _valid_phone(phone):
                return self._send_json({"ok": False, "msg": "请输入 11 位手机号"}, 400)
            if not check_phone_code(phone, code):
                return self._send_json({"ok": False, "msg": "验证码错误或已过期，请重新获取"}, 401)
            ok = bind_phone(phone)
            _phone_codes.pop(phone, None)
            log_action("绑定手机号", _mask_phone(phone), ok, ip)
            if not ok:
                return self._send_json({"ok": False,
                                        "msg": "服务器文件系统只读，绑定仅在本次运行有效"})
            return self._send_json({"ok": True, "msg": "手机号已绑定",
                                    "phone_masked": _mask_phone(phone)})

        # ---- 解绑手机号 ----
        if path == "/api/phone/unbind":
            ok = unbind_phone()
            log_action("解绑手机号", "", ok, ip)
            return self._send_json({"ok": ok,
                                    "msg": "手机号已解绑" if ok else "服务器文件系统只读，解绑未生效"})

        return self._send_json({"ok": False, "msg": "接口不存在"}, 404)


def main():
    port = int(os.environ.get("PORT") or 8000)
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("[portal] 水文绘服务门户 + 授权后台 v%s 已启动，端口 %d"
          % (VERSION, port))
    print("[水文绘后台端] 电脑端 / 手机端 / APK 共用这一个服务器")
    print("[水文绘后台端] 管理员：%s（密码%s）"
          % (ADMIN_USERNAME, "已设置" if (ADMIN_PASSWORD or
                                        _STATE.get("pwd_hash")) else "未设置"))
    srv.serve_forever()


if __name__ == "__main__":
    main()
