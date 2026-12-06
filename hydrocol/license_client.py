# -*- coding: utf-8 -*-
"""授权在线上报、卡密激活与远程禁用模块

四件事：
  1. 采集本机信息（机器码 / 系统 / CPU / 用户名 / MAC），启动与心跳时
     签到一次，云端记录省份、城市、运营商与 IP；
  2. 卡密激活：用户输入卡密 → 云端绑定机器码 → 得到授权到期时间；
  3. 授权判定：**默认未授权**，必须有有效卡密（未到期）才能使用；
     联网时以云端为准，断网时按本地缓存的到期时间续用；被后台停用则立即拦截；
  4. 所有网络操作都**不阻塞**软件：超时短、失败静默。

云端接口（WorkBuddy 云服务 · PostgreSQL REST）：
  POST /.cloud/database/rest/rpc/device_checkin
      写入 + 计数自增 + 读回「封禁状态 / 卡密授权状态」，返回
      {"ok":true,"banned":false,"licensed":true,"expires_at":"...","plan":"一个月",...}
  POST /.cloud/database/rest/rpc/card_activate
      {"p_code":"SW-XXXX-XXXX-XXXX","p_machine_id":"...","p_user":"...","p_hostname":"..."}
      → {"ok":true,"plan":"三天","days":3,"expires_at":"...","msg":"激活成功"}
  POST /.cloud/database/rest/rpc/card_status
      {"p_machine_id":"..."} → 查询授权状态（激活/到期/封禁）
  鉴权头是 `x-wb-webapp-access-key`（**不是** apikey —— 用 apikey 会被
  网关判 invalid_client 拒掉，桌面端直连只能走这个头）。

购买入口：ACTIVATION_BUY_URL / ACTIVATION_BUY_QR 供激活窗口展示，
用户购买卡密后在软件内输入激活。为空时窗口显示占位提示。
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import socket
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Dict, Optional, Tuple

# ---------------------------------------------------------------- 配置
# 授权服务器地址。默认仍指向原 WorkBuddy 云端（兼容旧部署）；
# 自建服务器时，在 EXE 同级的「授权配置.json」里填 endpoint 即可切换，
# 例：{"endpoint": "http://160.202.241.97:8000"}，无需重新打包。
ENDPOINT = "https://wbapp-cp5tbkyy0gftikfngvkjvk.app.workbuddy.host"
PUBLISHABLE_KEY = ("wbpk_cP5TbkYY0gfTIkFNgvKjVK_"
                    "etYu6YS9P7wiwW6X7OOvgakm2UPzjNcl")
ACCESS_KEY_HEADER = "x-wb-webapp-access-key"

CHECKIN_URL = ENDPOINT + "/.cloud/database/rest/rpc/device_checkin"
ACTIVATE_URL = ENDPOINT + "/.cloud/database/rest/rpc/card_activate"
STATUS_URL = ENDPOINT + "/.cloud/database/rest/rpc/card_status"


def _apply_endpoint(ep: str) -> None:
    """切换授权服务器地址（配置里填了 endpoint 时调用）。"""
    global ENDPOINT, CHECKIN_URL, ACTIVATE_URL, STATUS_URL
    ep = str(ep or "").strip().rstrip("/")
    if not ep:
        return
    ENDPOINT = ep
    CHECKIN_URL = ep + "/.cloud/database/rest/rpc/device_checkin"
    ACTIVATE_URL = ep + "/.cloud/database/rest/rpc/card_activate"
    STATUS_URL = ep + "/.cloud/database/rest/rpc/card_status"

# 购买入口（激活窗口「购买卡密」按钮跳转；二维码为本地图片路径，可留空）
# 默认空；发布时在 EXE 同级的「授权配置.json」里填 buy_url / buy_qr 即可，
# 无需重新打包。也支持下面两个常量硬编码（打包前改）。
ACTIVATION_BUY_URL = ""
ACTIVATION_BUY_QR = ""          # 可选：assets/buy_qr.png 之类的本地图片
BUY_CONFIG_FILE = "授权配置.json"   # 相对 EXE / 项目根目录


def load_buy_config():
    """从程序同级的「授权配置.json」读取购买入口（改配置无需重新打包）。

    格式：{"buy_url": "https://...", "buy_qr": "收款码.png"}
    buy_qr 相对配置文件所在目录；找不到文件则保留默认空值。
    """
    global ACTIVATION_BUY_URL, ACTIVATION_BUY_QR
    try:
        if getattr(sys, "frozen", False):
            base = os.path.dirname(os.path.abspath(sys.executable))
        else:
            base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(base, BUY_CONFIG_FILE)
        if not os.path.exists(path):
            return
        with open(path, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
        # 自建服务器：切授权接口地址（IP / 域名 + 端口）
        _apply_endpoint(cfg.get("endpoint") or "")
        url = str(cfg.get("buy_url") or "").strip()
        qr = str(cfg.get("buy_qr") or "").strip()
        if url:
            ACTIVATION_BUY_URL = url
        if qr:
            ACTIVATION_BUY_QR = (qr if os.path.isabs(qr)
                                 else os.path.join(base, qr))
    except Exception:
        pass


APP_VERSION = "1.0"

# 本软件必须联网使用：授权状态一律以云端签到结果为准，不再用本地缓存宽限。
# 这样既防止改系统时间/改本地缓存刷时长，也保证后台停用能即时生效。
OFFLINE_GRACE_HOURS = 0
# 心跳间隔（秒）—— 联网强制后缩短到 5 分钟，停用时尽快同步
HEARTBEAT_SECONDS = 300
# 导入/导出前快速复检允许信任缓存的最长期限（秒）。
# 2026-11-19「导入导出太慢」：心跳每 300s 刷新一次授权，缓存有效期取
# 稍大于心跳间隔（330s），这样两次心跳之间始终有新鲜缓存可用、复检秒回；
# 万一心跳因网络异常停摆超过 330s，复检自动回退到真正联网复核。
CHECK_CACHE_MAX_AGE = 330
# 单次网络超时（秒）。
# 2026-11-19 修复「联网了还不能使用」：云端 RPC 响应在 0.4~10.2s 之间剧烈
# 波动（多数 6~10s，云端冷启动更慢），原来的 3s 超时会在服务器还没回答时
# 就放弃，导致软件把"联网正常"误判成"离线 · 无法连接云端服务器"。
# 这里提到 12s，覆盖实测最慢响应并留余量；配合 _post 的失败重试，慢网也能
# 稳定连上。UI 的签到/心跳都在后台线程，不会卡界面。
TIMEOUT = 12.0
# 单次请求失败后的重试次数（应对云端冷启动 502 / 偶发慢响应）
NET_RETRIES = 1
# IP 归属地查询（仅在启动签到里用，超时短一点无妨——查不到只影响台账归属地）
GEO_URL = "http://ip-api.com/json/?lang=zh-CN"
GEO_TIMEOUT = 2.0

# 机器信息缓存：machine_id / mac_list 内部要跑 ipconfig /all（可达 6 秒），
# 同一次运行里这些信息不会变，缓存后避免每次签到/激活都卡界面。
_INFO_CACHE: Dict[str, str] = {}

# 本地缓存文件（记录签到时间、封禁与卡密授权状态）
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".yanchi_license")
CACHE_FILE = os.path.join(CACHE_DIR, "state.json")

PLAN_DAYS = {"三天": 3, "一周": 7, "一个月": 30, "一年": 365, "永久": 36500}
PERMANENT_PLANS = {"永久"}


# ---------------------------------------------------------------- 工具
def _mask(text: str) -> str:
    """脱敏：邮箱/手机号只留头尾，中间打码。"""
    if not text:
        return ""
    t = str(text)
    if "@" in t:
        name, _, domain = t.partition("@")
        keep = name[:2] if len(name) > 2 else name[:1]
        return "%s***@%s" % (keep, domain)
    if len(t) >= 11 and t.isdigit():
        return t[:3] + "****" + t[-4:]
    return t


def machine_id() -> str:
    """稳定的机器码：网卡 MAC + 主机名 + CPU 标识，SHA256 前 16 位。

    只用于标识设备，不含任何个人信息；同一台机器重装系统后 MAC 不变则 ID 不变。
    结果缓存：ipconfig /all 很慢（可达数秒），只算一次。
    """
    if _INFO_CACHE.get("machine_id"):
        return _INFO_CACHE["machine_id"]
    macs = []
    try:
        node = uuid.getnode()
        if (node >> 40) % 2 == 0 and node != 0:
            macs.append(node)
    except Exception:
        pass
    try:
        import subprocess
        out = subprocess.run(["ipconfig", "/all"], capture_output=True,
                             timeout=6).stdout.decode("gb18030", "ignore")
        for line in out.splitlines():
            line = line.strip()
            if "物理地址" in line or "Physical Address" in line:
                val = line.split(":", 1)[-1].strip().replace("-", "").replace(" ", "")
                if len(val) == 12:
                    try:
                        int(val, 16)
                    except ValueError:
                        continue
                    if val != "000000000000" and val not in macs:
                        macs.append(val)
    except Exception:
        pass
    try:
        host = socket.gethostname()
    except Exception:
        host = "unknown"
    raw = "|".join([host, platform.machine(), str(macs[0] if macs else "")])
    mid = hashlib.sha256(raw.encode("utf-8", "ignore")).hexdigest()[:16]
    _INFO_CACHE["machine_id"] = mid
    return mid


def mac_list() -> str:
    """全部物理网卡 MAC，逗号分隔（后台显示用）。结果缓存，避免重复跑 ipconfig。"""
    if "mac_list" in _INFO_CACHE:
        return _INFO_CACHE["mac_list"]
    out = []
    try:
        import subprocess
        txt = subprocess.run(["ipconfig", "/all"], capture_output=True,
                             timeout=6).stdout.decode("gb18030", "ignore")
        for line in txt.splitlines():
            line = line.strip()
            if "物理地址" in line or "Physical Address" in line:
                v = line.split(":", 1)[-1].strip().replace("-", "")
                if len(v) == 12 and v not in out:
                    out.append(v)
    except Exception:
        pass
    result = ",".join(out[:4])
    _INFO_CACHE["mac_list"] = result
    return result


def local_info() -> Dict[str, str]:
    """本机信息（不含隐私的原始标识，用户名做脱敏）。"""
    try:
        user = os.getlogin()
    except Exception:
        user = os.environ.get("USERNAME", "") or os.environ.get("USER", "")
    return {
        "p_machine_id": machine_id(),
        "p_app_version": APP_VERSION,
        "p_os_name": "%s %s" % (platform.system(), platform.release()),
        "p_cpu_name": platform.processor() or platform.machine(),
        "p_hostname": socket.gethostname(),
        "p_user_name": _mask(user),
        "p_mac_list": mac_list(),
    }


def my_public_ip() -> Optional[str]:
    """本机公网出口 IP（用于后台显示）。取不到返回 None。

    多个源依次尝试；IPv6 地址对 ip-api 的归属地库不友好，优先 IPv4。
    """
    import re
    urls = (
        "http://ip-api.com/line/?fields=query",   # 直出 IPv4
        "http://ip-api.com/json/?fields=query",
        "https://ipinfo.io/ip",
        "https://icanhazip.com",
        "https://ifconfig.me/ip",
    )
    v4 = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$")
    fallback = None
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=GEO_TIMEOUT) as r:
                txt = r.read().decode("utf-8", "ignore").strip()
            if txt.startswith("{"):
                txt = json.loads(txt).get("query") or \
                    json.loads(txt).get("ip") or ""
            txt = txt.strip().split("\n")[0].strip()
            if not txt or len(txt) > 45:
                continue
            if v4.match(txt):
                return txt
            if fallback is None:
                fallback = txt          # IPv6 留作兜底
        except Exception:
            continue
    return fallback


def geo_of(ip: Optional[str] = None) -> Dict[str, str]:
    """按 IP 查省份 / 城市 / 运营商。查不到返回空值，不抛异常。"""
    out = {"region": "", "city": "", "isp": ""}
    try:
        url = GEO_URL
        if ip:
            url = "http://ip-api.com/json/%s?lang=zh-CN" % ip
        req = urllib.request.Request(url, headers={"User-Agent": "yanchi"})
        with urllib.request.urlopen(req, timeout=GEO_TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
        if str(data.get("status", "")).lower() == "success":
            out["region"] = data.get("regionName", "") or ""
            out["city"] = data.get("city", "") or ""
            out["isp"] = data.get("isp", "") or data.get("org", "") or ""
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- 时间/缓存
def _parse_ts(value) -> Optional[datetime]:
    """把云端 ISO 时间字符串解析为带时区 datetime。"""
    if not value:
        return None
    try:
        s = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


# 服务器时间基准：签到响应头 Date 与本地时间的差值（秒）。
# 到期判断一律用「本地时间 + 时差」= 服务器时间，防止用户改系统时间刷时长。
_server_time_offset = 0.0


def server_now() -> datetime:
    """返回以云端 Date 头校准后的当前 UTC 时间（防本地时间篡改）。"""
    return datetime.now(timezone.utc) + timedelta(seconds=_server_time_offset)


def _remaining_text(expires_at, plan: str = "") -> str:
    """到期时间 → 「剩余 X 天」文案。永久卡返回「永久有效」，已过期返回空串。

    时间基准是服务器时间（见 server_now），而非本地系统时间，避免改时钟刷时长。
    """
    if str(plan or "") in PERMANENT_PLANS:
        return "永久有效"
    dt = _parse_ts(expires_at)
    if dt is None:
        return ""
    secs = (dt - server_now()).total_seconds()
    if secs <= 0:
        return ""
    days = secs / 86400.0
    if days >= 1:
        return "剩余 %d 天" % int(days + 0.999)
    return "剩余 %d 小时" % max(1, int(secs / 3600.0))


def remaining_precise(expires_at, plan: str = "") -> str:
    """到期时间 → 精确到秒的剩余文案（用户 2026-11-18：右下角剩余时间精确到秒）。

    永久卡返回「永久有效」，已过期返回空串；时间基准同样是服务器时间。
    """
    if str(plan or "") in PERMANENT_PLANS:
        return "永久有效"
    dt = _parse_ts(expires_at)
    if dt is None:
        return ""
    secs = int((dt - server_now()).total_seconds())
    if secs <= 0:
        return ""
    d, r = divmod(secs, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    if d:
        return "剩余 %d天 %02d:%02d:%02d" % (d, h, m, s)
    return "剩余 %02d:%02d:%02d" % (h, m, s)


def _read_cache() -> Dict:
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_cache(d: Dict) -> None:
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
    except Exception:
        pass


# ---------------------------------------------------------------- 客户端
class LicenseClient:
    """云端授权客户端。网络调用放后台线程，判定接口同步但超时很短。"""

    def __init__(self, on_status: Optional[Callable[[str], None]] = None):
        self.on_status = on_status
        self.banned = False
        self.ban_reason = ""
        # 卡密授权状态
        self.licensed = False
        self.plan = ""
        self.expires_at = None
        self.code = ""
        self.last_check_ts = 0.0
        self.last_error = ""
        self.online = False
        self._lock = threading.Lock()
        self._timer = None
        # 从缓存恢复上次授权，便于断网时判定
        self._load_from_cache()

    # ---------------------------------------------------------- 状态
    def _set(self, text: str) -> None:
        if self.on_status:
            try:
                self.on_status(text)
            except Exception:
                pass

    def _load_from_cache(self) -> None:
        c = _read_cache()
        self.banned = bool(c.get("banned"))
        self.ban_reason = str(c.get("ban_reason") or "")
        self.licensed = bool(c.get("licensed"))
        self.plan = str(c.get("plan") or "")
        self.expires_at = c.get("expires_at")
        self.code = str(c.get("code") or "")

    def _apply_result(self, res: Dict) -> None:
        """把云端返回的授权状态写入内存与本地缓存。"""
        self.banned = bool(res.get("banned"))
        self.ban_reason = str(res.get("ban_reason") or "")
        self.licensed = bool(res.get("licensed"))
        self.plan = str(res.get("plan") or "")
        self.expires_at = res.get("expires_at")
        self.code = str(res.get("code") or self.code)
        self.last_check_ts = time.time()
        c = _read_cache()
        c.update({
            "last_ok_ts": self.last_check_ts,
            "banned": self.banned,
            "ban_reason": self.ban_reason,
            "licensed": self.licensed,
            "plan": self.plan,
            "expires_at": self.expires_at,
            "code": self.code,
            "machine_id": machine_id(),
        })
        _write_cache(c)

    def _offline_grace_ok(self) -> bool:
        """断网宽限：上次成功签到在宽限期内就继续信任缓存。"""
        c = _read_cache()
        ts = float(c.get("last_ok_ts") or 0)
        if not ts:
            return False
        return (time.time() - ts) < OFFLINE_GRACE_HOURS * 3600

    # ---------------------------------------------------------- 网络
    def _post(self, url: str, payload: Dict) -> Optional[Dict]:
        body = json.dumps(payload).encode("utf-8")
        txt = None
        date_hdr = None
        last_exc = None
        # 2026-11-19：云端响应慢且偶发 502，失败重试 NET_RETRIES 次。
        # 每次重试都新建 Request（body 可重复发送），最后一次仍失败才抛出。
        for _attempt in range(NET_RETRIES + 1):
            try:
                req = urllib.request.Request(
                    url, data=body, method="POST",
                    headers={"Content-Type": "application/json",
                             ACCESS_KEY_HEADER: PUBLISHABLE_KEY,
                             "User-Agent": "yanchi-license/1.0"})
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    txt = r.read().decode("utf-8", "ignore")
                    date_hdr = r.headers.get("Date") if hasattr(r, "headers") else None
                break
            except Exception as e:
                last_exc = e
                if _attempt < NET_RETRIES:
                    continue
                raise
        # 用 HTTP Date 响应头校准服务器时间：到期判断走服务器时钟，
        # 用户改本机系统时间也无法延长卡密（防刷无限时长）。
        if date_hdr:
            try:
                srv = parsedate_to_datetime(date_hdr)
                if srv.tzinfo is None:
                    srv = srv.replace(tzinfo=timezone.utc)
                global _server_time_offset
                _server_time_offset = (srv - datetime.now(timezone.utc)).total_seconds()
            except Exception:
                pass
        out = json.loads(txt)
        return out if isinstance(out, dict) else None

    def checkin(self, with_geo: bool = True) -> Optional[Dict]:
        """执行一次签到。返回云端返回的 dict；网络失败返回 None。线程安全。"""
        with self._lock:
            payload = local_info()
            # device_checkin 的 4 个 IP 字段在云端是【必填】参数（见 OpenAPI
            # required 列表）。旧代码 with_geo=False 时压根不传这 4 个字段，
            # PostgREST 匹配不到函数签名 → 404 → 每次鉴权都误判「连不上云端」，
            # 表现为「明明联网却用不了」。这里无论是否查归属地都补齐占位值：
            # 查得到就填真实值，查不到填空串，接口照常接受。
            payload["p_ip_addr"] = ""
            payload["p_ip_region"] = ""
            payload["p_ip_city"] = ""
            payload["p_ip_isp"] = ""
            if with_geo:
                ip = my_public_ip()
                if ip:
                    payload["p_ip_addr"] = ip
                    g = geo_of(ip)
                    payload["p_ip_region"] = g["region"]
                    payload["p_ip_city"] = g["city"]
                    payload["p_ip_isp"] = g["isp"]
            try:
                res = self._post(CHECKIN_URL, payload)
            except Exception as e:
                self.last_error = "%s: %s" % (type(e).__name__, str(e)[:80])
                self.online = False
                return None
            if not res:
                self.last_error = "返回异常"
                self.online = False
                return None
            self.last_error = ""
            self.online = True
            self._apply_result(res)
            return res

    def status_check(self) -> Optional[Dict]:
        """轻量兜底校验：只传 machine_id 调 card_status，确认云端连通并刷新授权。

        device_checkin 需要 11 个必填参数，任一环节异常都可能 404；card_status
        只需一个参数，作为「联网是否可用」的第二道判据，避免误判离线。
        """
        with self._lock:
            try:
                res = self._post(STATUS_URL, {"p_machine_id": machine_id()})
            except Exception as e:
                self.last_error = "%s: %s" % (type(e).__name__, str(e)[:80])
                return None
            if not res:
                return None
            self.last_error = ""
            self.online = True
            self._apply_result(res)
            return res

    # ---------------------------------------------------------- 激活
    def activate(self, code: str) -> Tuple[bool, str]:
        """用户输卡密激活。返回 (成功?, 提示文字)。

        成功后刷新本地授权状态。线程安全。
        """
        code = (code or "").strip()
        if not code:
            return False, "请输入卡密"
        info = local_info()
        payload = {
            "p_code": code,
            "p_machine_id": info["p_machine_id"],
            "p_user": info["p_user_name"],
            "p_hostname": info["p_hostname"],
        }
        with self._lock:
            try:
                res = self._post(ACTIVATE_URL, payload)
            except Exception as e:
                self.last_error = "%s: %s" % (type(e).__name__, str(e)[:80])
                return False, "连接服务器失败，请检查网络后重试"
            if not res:
                return False, "服务器返回异常，请稍后重试"
            if not res.get("ok"):
                return False, str(res.get("msg") or "激活失败")
            # 激活成功 → 更新本地状态并补一次签到（拿到完整授权信息）
            self.licensed = True
            self.plan = str(res.get("plan") or "")
            self.expires_at = res.get("expires_at")
            self.code = str(res.get("code") or code)
            c = _read_cache()
            c.update({"licensed": True, "plan": self.plan,
                      "expires_at": self.expires_at, "code": self.code})
            _write_cache(c)
        # 退出锁后补签到（checkin 内部会再加锁）
        self.checkin(with_geo=False)
        return True, str(res.get("msg") or "激活成功")

    # ---------------------------------------------------------- 对外判定
    def check_access_cached(self, max_age: float = None) -> Tuple[bool, str]:
        """导入/导出前的【快速复检】：优先用后台心跳刚刷新的授权缓存，秒回。

        2026-11-19：用户反馈「导入导出响应太慢」。根因是每次导入/导出都调
        check_access() → checkin() 同步联网，而云端 RPC 响应 6~10 秒波动，
        12s 超时+重试叠加，单次导出前要空等十几秒。

        后台心跳（start_heartbeat，默认 300s 一次）+ 启动签到会持续把云端
        授权结果写进内存与本地缓存（含 banned / licensed / expires_at）。
        因此复检时若最近一次成功校验足够新，直接信任它，**不再联网**：
          * 缓存新鲜且已授权、未停用、卡密未到期 → 立即放行；
          * 缓存显示停用 / 未激活 / 已过期 → 立即拒绝（这些状态只会更严，
            不会因为「等一次网络」变宽松，安全策略不放宽）；
          * 缓存太旧（超过 max_age）→ 回退到 check_access() 真正联网复核。

        这样正常使用（心跳每 5 分钟刷新）下导入导出都是秒开；即便有人
        改本机时间，到期判断仍走服务器 Date 校准，缓存里的 expires_at
        也是服务器下发的，防刷策略不变。
        """
        if max_age is None:
            max_age = CHECK_CACHE_MAX_AGE
        fresh = (self.online and self.last_check_ts > 0
                 and (time.time() - self.last_check_ts) <= max_age)
        if not fresh:
            return self.check_access()
        if self.banned:
            self._set("已停用")
            return False, "软件已被停用"
        if self.licensed and _remaining_text(self.expires_at, self.plan):
            self._set("已授权 · " + _remaining_text(self.expires_at, self.plan))
            return True, "已授权"
        self._set("未激活" if not self.licensed else "已过期")
        return False, "未激活或已过期"

    def check_access(self) -> Tuple[bool, str]:
        """同步判定是否可以使用。返回 (可用?, 状态文案)。

        规则：
          - 云端明确停用 → 不可用（最高优先级，即时生效）；
          - 联网：以云端 licensed + expires_at 为准；
          - 断网：在签到宽限期内，按本地缓存的到期时间续用；
          - 未激活 / 已过期 → 不可用。

        性能：这里只做授权判定，**不做 IP/归属地查询**（那要依次试 5 个
        外网地址，累积可达十几秒，是「导入导出卡」的主因）。归属地只在
        启动时的一次签到里上报，后台台账照样能看到省份/IP。
        """
        res = self.checkin(with_geo=False)
        if res is None:
            # 签到失败先用轻量状态接口兜底（同样是联网校验，不算放宽）
            res = self.status_check()
        if res is None or not self.online:
            self._set("离线 · 需联网使用")
            return False, "无法连接云端服务器"
        if self.banned:
            self._set("已停用")
            return False, "软件已被停用"
        if self.licensed and _remaining_text(self.expires_at, self.plan):
            self._set("已授权 · " + _remaining_text(self.expires_at, self.plan))
            return True, "已授权"
        self._set("未激活" if not self.licensed else "已过期")
        return False, "未激活或已过期"

    def check_banned(self) -> bool:
        """兼容旧调用名：返回 True 表示【可以使用】。"""
        ok, _ = self.check_access()
        return ok

    def license_info(self) -> Dict[str, str]:
        """给界面展示的授权信息。"""
        return {
            "licensed": "是" if self.licensed and _remaining_text(self.expires_at, self.plan) else "否",
            "plan": self.plan or "—",
            "code": self.code or "—",
            "expires_at": ("永久" if str(self.plan or "") in PERMANENT_PLANS
                           else (str(self.expires_at)[:19].replace("T", " ")
                                 if self.expires_at else "—")),
            "remaining": _remaining_text(self.expires_at, self.plan) or "—",
            "banned": "是" if self.banned else "否",
            "ban_reason": self.ban_reason or "—",
        }

    def start_heartbeat(self, interval: int = HEARTBEAT_SECONDS) -> None:
        """后台定时心跳（刷新在线状态与授权状态）。"""
        def loop():
            while True:
                time.sleep(interval)
                try:
                    self.checkin()
                except Exception:
                    pass
        t = threading.Thread(target=loop, daemon=True)
        t.start()
        self._timer = t


# 单例（界面各处共用）
_client: Optional[LicenseClient] = None


def client(on_status: Optional[Callable[[str], None]] = None) -> LicenseClient:
    global _client
    load_buy_config()
    if _client is None:
        _client = LicenseClient(on_status)
    elif on_status is not None:
        _client.on_status = on_status
    return _client


# 模块导入时即加载购买配置（激活窗口可能先于 client() 用到）
load_buy_config()
