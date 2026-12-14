# -*- coding: utf-8 -*-
"""授权兼容层（卡密系统已移除）

水文绘自 v2.4 起不再使用卡密授权：软件下载后即可完整使用，
不联网、不签到、不校验设备，也不写入任何授权缓存。

本模块只保留原接口名，供历史调用方兼容：
  - check_access() / check_access_cached() 一律放行；
  - activate() 直接返回成功提示；
  - checkin() / status_check() 不再发起网络请求；
  - license_info() 返回「免费使用」。

这样即使界面某处仍残留旧调用，也不会再弹「未激活 / 需要联网」拦截。
"""
from __future__ import annotations

import threading
from typing import Callable, Dict, Optional, Tuple

APP_VERSION = "1.0"

# 保留这些常量，兼容可能的外部引用；已不再参与任何判定。
ENDPOINT = ""
PUBLISHABLE_KEY = ""
ACCESS_KEY_HEADER = "x-wb-webapp-access-key"
CHECKIN_URL = ""
ACTIVATE_URL = ""
STATUS_URL = ""
ACTIVATION_BUY_URL = ""
ACTIVATION_BUY_QR = ""
BUY_CONFIG_FILE = "授权配置.json"
OFFLINE_GRACE_HOURS = 0
HEARTBEAT_SECONDS = 300
CHECK_CACHE_MAX_AGE = 330
TIMEOUT = 12.0
PLAN_DAYS = {}
PERMANENT_PLANS = set()


def load_buy_config():
    """兼容旧调用：卡密系统已移除，无需读取购买配置。"""
    return None


def _apply_endpoint(ep: str) -> None:
    """兼容旧调用：授权地址已不再使用。"""
    return None


def _remaining_text(expires_at=None, plan: str = "") -> str:
    return "永久有效"


def remaining_precise(expires_at=None, plan: str = "") -> str:
    return "永久有效"


class LicenseClient:
    """无需网络的授权兼容客户端：所有判定一律放行。"""

    def __init__(self, on_status: Optional[Callable[[str], None]] = None):
        self.on_status = on_status
        self.banned = False
        self.ban_reason = ""
        self.licensed = True
        self.plan = "免费使用"
        self.expires_at = None
        self.code = ""
        self.last_check_ts = 0.0
        self.last_error = ""
        self.online = True
        self._lock = threading.Lock()
        self._timer = None

    def _set(self, text: str) -> None:
        if self.on_status:
            try:
                self.on_status(text)
            except Exception:
                pass

    def checkin(self, with_geo: bool = True) -> Optional[Dict]:
        """兼容旧调用：不再签到、不再上报机器信息。"""
        self.online = True
        self.last_check_ts = 0.0
        return {"ok": True, "banned": False, "licensed": True, "free": True}

    def status_check(self) -> Optional[Dict]:
        return self.checkin(with_geo=False)

    def activate(self, code: str) -> Tuple[bool, str]:
        """兼容旧调用：卡密系统已移除，无需激活。"""
        return True, "卡密系统已移除，软件可直接免费使用"

    def check_access_cached(self, max_age: float = None) -> Tuple[bool, str]:
        self._set("已授权")
        return True, "已授权"

    def check_access(self) -> Tuple[bool, str]:
        self._set("已授权")
        return True, "已授权"

    def check_banned(self) -> bool:
        """兼容旧调用名：返回 True 表示可以使用。"""
        return True

    def license_info(self) -> Dict[str, str]:
        return {
            "licensed": "是",
            "plan": "免费使用",
            "code": "—",
            "expires_at": "永久",
            "remaining": "永久有效",
            "banned": "否",
            "ban_reason": "—",
        }

    def start_heartbeat(self, interval: int = HEARTBEAT_SECONDS) -> None:
        """兼容旧调用：不再启动任何后台网络心跳。"""
        return None


_client: Optional[LicenseClient] = None


def client(on_status: Optional[Callable[[str], None]] = None) -> LicenseClient:
    global _client
    if _client is None:
        _client = LicenseClient(on_status)
    elif on_status is not None:
        _client.on_status = on_status
    return _client
