# -*- coding: utf-8 -*-
"""水文绘后台端 · 授权管理控制台（电脑端）

与手机端后台、手机 APP(APK)、浏览器后台**共用同一个服务器**：

    http://160.202.241.97:8000   （自建服务器，可在设置页改）

本程序只干两件事：
    1. 登录（会话 Cookie 存在服务器侧，本机不留令牌）
    2. 调服务器上的 /api/* 接口，把结果画成表格

不再直连云库，也不在本机落任何业务数据——电脑端只有界面。
服务器换地址时，在「设置」页改一下即可，不用重新打包。
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import sys
import threading
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from tkinter import ttk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 2026-12-14：默认直连 WorkBuddy 云库，不再依赖自建服务器。
# 若本机配置里显式写了 server 地址（自建服务器），仍保留旧客户端作兼容。
try:
    from cloud_admin import CloudDirectClient
except Exception:
    CloudDirectClient = None

# Windows 任务栏图标统一（与主程序同一做法，须在窗口创建前设置）
if sys.platform == "win32":
    try:
        import ctypes as _ctypes
        try:
            _ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                _ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        _ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "HydroColumnCAD.HydroCol.Admin.1")
    except Exception:
        pass


def _set_window_icon(win) -> None:
    """给窗口挂上软件图标（与主程序同一枚），独立实现，不依赖 hydrocol.ui。"""
    try:
        from PIL import Image, ImageTk
        base = getattr(sys, "_MEIPASS",
                       os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        ico = os.path.join(base, "assets", "app.ico")
        png = os.path.join(base, "assets", "app.png")
        try:
            win.iconbitmap(ico)
        except Exception:
            pass
        im = Image.open(png).resize((64, 64), Image.LANCZOS)
        global _ICON_IMG
        _ICON_IMG = ImageTk.PhotoImage(im, master=win)
        win.iconphoto(True, _ICON_IMG)
    except Exception:
        pass


APP_NAME = "水文绘"
_ICON_IMG = None          # 全局持有窗口图标 PhotoImage，避免被 GC 回收

# 2026-11-23：默认指向自建服务器（可在设置页改）
DEFAULT_SERVER = "http://160.202.241.97:8000"
DEFAULT_SHARE = ""


def _cfg_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "HydroColumnAdmin")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


CFG_PATH = os.path.join(_cfg_dir(), "client.json")
LOG_PATH = os.path.join(_cfg_dir(), "actions.jsonl")


def load_cfg() -> dict:
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(cfg: dict) -> None:
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def log_local(action: str, detail: str = "", ok: bool = True) -> None:
    """本机操作日志。服务器新版本也有日志，但旧版本没有，
    所以这里始终留一份，操作记录不会因为服务器版本而丢。"""
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now().isoformat(),
                                "action": action, "detail": detail,
                                "ok": bool(ok)}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def load_local_logs(limit: int = 200) -> list:
    out = []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            for line in f.readlines()[-limit:]:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass
    return out


def csv_bytes(header, rows) -> bytes:
    """带 BOM 的 CSV，Excel 双击不乱码。"""
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(list(header))
    for r in rows:
        w.writerow(list(r))
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------- 配色
INK = "#162D4A"
ACC = "#1E5E9E"
OKC = "#188258"
WARNC = "#B4762A"
DANGER = "#B03A3A"
BG = "#F5F7FA"
CARD = "#FFFFFF"
LINE = "#DCE3EB"
MUTE = "#5F6E7C"
FADE = "#93A1AF"

PLANS = [("三天", 3), ("一周", 7), ("一个月", 30), ("一年", 365), ("永久", 36500)]
STATE_TEXT = {"unused": "未使用", "used": "已激活", "void": "已作废"}


# ================================================================ 服务器客户端
class ServerClient:
    """共享服务器的 HTTP 客户端。

    握手顺序：
      GET  /api/session?sharecode=…   → 领网关 Cookie（__wb_rsc）
      POST /api/login                 → 领后台会话 Cookie（admin_session）
    之后所有 /api/* 请求都带着这两枚 Cookie，服务器认这个会话。
    """

    def __init__(self, base: str = DEFAULT_SERVER, share: str = DEFAULT_SHARE):
        self.base = (base or DEFAULT_SERVER).rstrip("/")
        self.share = share or DEFAULT_SHARE
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.logged = False
        self.version = ""      # 服务器版本；"2" 开头 = 新版（功能更全）

    def is_v2(self) -> bool:
        return str(self.version or "").startswith("2")

    # -- 底层 ----------------------------------------------------------
    def _call(self, method: str, path: str, params=None, body=None,
              timeout: int = 25):
        url = self.base + path
        if params:
            clean = {}
            for k, v in params.items():
                if v is None or v == "":
                    continue
                clean[k] = v
            if clean:
                url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            url, data=data, method=method,
            headers={"Content-Type": "application/json",
                     "Accept": "application/json, text/plain, */*",
                     "User-Agent": "HydroColAdmin/2.0"})
        try:
            with self.opener.open(req, timeout=timeout) as r:
                raw = r.read()
                txt = raw.decode("utf-8", "ignore")
                if not txt.strip():
                    return True, None, ""
                try:
                    return True, json.loads(txt), ""
                except Exception:
                    return True, txt, ""
        except urllib.error.HTTPError as e:
            body_txt = ""
            try:
                body_txt = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                pass
            try:
                d = json.loads(body_txt)
                return False, d, str(d.get("msg") or "HTTP %s" % e.code)
            except Exception:
                return False, None, "HTTP %s %s" % (e.code, body_txt)
        except Exception as e:
            return False, None, "%s: %s" % (type(e).__name__, str(e)[:150])

    # -- 会话 ----------------------------------------------------------
    def handshake(self):
        """带分享码访问一次，领网关 Cookie。"""
        ok, data, err = self._call("GET", "/api/session",
                                   params={"sharecode": self.share})
        if ok and isinstance(data, dict):
            self.logged = bool(data.get("logged"))
            return True, data, ""
        return False, data, err

    def login(self, username: str, password: str):
        self.handshake()
        ok, data, err = self._call("POST", "/api/login",
                                   body={"username": username,
                                         "password": password})
        if ok and isinstance(data, dict) and data.get("ok"):
            self.logged = True
            self._detect_version()
            return True, "登录成功", ""
        msg = ""
        if isinstance(data, dict):
            msg = str(data.get("msg") or "")
        return False, msg or err or "登录失败", err

    # -- 手机号绑定 / 验证码登录 ----------------------------------------
    def phone_status(self):
        """读服务器上的手机号绑定状态（未登录也能读）。"""
        return self._call("GET", "/api/session")

    def phone_send_code(self, phone: str):
        return self._call("POST", "/api/phone/send-code", body={"phone": phone})

    def phone_login(self, phone: str, code: str):
        """手机号 + 验证码登录（须先在设置里绑定过手机号）。"""
        self.handshake()
        ok, data, err = self._call("POST", "/api/login/phone",
                                   body={"phone": phone, "code": code})
        if ok and isinstance(data, dict) and data.get("ok"):
            self.logged = True
            self._detect_version()
            return True, "登录成功", ""
        msg = str(data.get("msg") or "") if isinstance(data, dict) else ""
        return False, msg or err or "登录失败", err

    def phone_bind(self, phone: str, code: str):
        return self._call("POST", "/api/phone/bind",
                          body={"phone": phone, "code": code})

    def phone_unbind(self):
        return self._call("POST", "/api/phone/unbind", body={})

    def _detect_version(self):
        """探一次服务器版本。新版 /api/health 会带 version 字段，
        旧版没有 —— 据此决定日志 / 导出 / 批量 / 改密这些功能能不能用。"""
        ok, data, _err = self._call("GET", "/api/health")
        if ok and isinstance(data, dict):
            self.version = str(data.get("version") or "")

    def logout(self):
        self._call("POST", "/api/logout", body={})
        self.logged = False

    # -- 数据 ----------------------------------------------------------
    def health(self):
        return self._call("GET", "/api/health")

    def overview(self):
        return self._call("GET", "/api/overview")

    def devices(self, q="", state="", region="", page=1, size=50):
        return self._call("GET", "/api/devices",
                          params={"q": q, "state": state, "region": region,
                                  "page": page, "size": size})

    def cards(self, q="", status="", plan="", page=1, size=50):
        return self._call("GET", "/api/cards",
                          params={"q": q, "status": status, "plan": plan,
                                  "page": page, "size": size})

    def plans(self):
        return self._call("GET", "/api/plans")

    def logs(self, limit=200):
        return self._call("GET", "/api/logs", params={"limit": limit})

    def export_bytes(self, kind="devices", params=None):
        """下载服务器生成的 CSV（含 UTF-8 BOM，Excel 直接双击不乱码）。"""
        p = dict(params or {})
        p["type"] = kind
        url = self.base + "/api/export?" + urllib.parse.urlencode(p)
        req = urllib.request.Request(url, headers={"Accept": "text/csv"})
        try:
            with self.opener.open(req, timeout=40) as r:
                return True, r.read(), ""
        except Exception as e:
            return False, b"", "%s: %s" % (type(e).__name__, str(e)[:150])

    # -- 操作 ----------------------------------------------------------
    def ban(self, mid, reason=""):
        return self._call("POST", "/api/device/ban",
                          body={"machine_id": mid, "reason": reason})

    def unban(self, mid):
        return self._call("POST", "/api/device/unban", body={"machine_id": mid})

    def delete_device(self, mid):
        """彻底删除一台设备（含封禁记录、解绑卡密）。"""
        return self._call("POST", "/api/device/delete",
                          body={"machine_id": mid})

    def device_note(self, mid, note):
        return self._call("POST", "/api/device/note",
                          body={"machine_id": mid, "note": note})

    def card_note(self, code, note):
        return self._call("POST", "/api/card/note",
                          body={"code": code, "note": note})

    def card_renew(self, code, days, mode="add"):
        return self._call("POST", "/api/card/renew",
                          body={"code": code, "days": days, "mode": mode})

    def device_batch(self, mids, action="ban", reason=""):
        """批量停用 / 恢复。新版服务器一个请求搞定；旧版没有这个接口，
        就退回逐条调用（效果一样，只是多几个请求）。"""
        if self.is_v2():
            return self._call("POST", "/api/device/batch",
                              body={"machine_ids": list(mids), "action": action,
                                    "reason": reason})
        done, fail = 0, []
        for mid in list(mids)[:500]:
            ok, data, _err = (self.ban(mid, reason) if action == "ban"
                              else self.unban(mid))
            if ok:
                done += 1
            else:
                fail.append(mid)
        return True, {"ok": not fail, "done": done, "failed": fail,
                      "total": len(mids)}, ""

    def card_generate(self, plan, days, count, note=""):
        return self._call("POST", "/api/card/generate",
                          body={"plan": plan, "days": days, "count": count,
                                "note": note})

    def card_manage(self, code, action):
        return self._call("POST", "/api/card/manage",
                          body={"code": code, "action": action})

    def card_batch(self, codes, action):
        """批量卡密操作。同样兼容旧版服务器。"""
        if self.is_v2():
            return self._call("POST", "/api/card/batch",
                              body={"codes": list(codes), "action": action})
        done, fail = 0, []
        for code in list(codes)[:500]:
            ok, _data, _err = self.card_manage(code, action)
            if ok:
                done += 1
            else:
                fail.append(code)
        return True, {"ok": not fail, "done": done, "failed": fail,
                      "total": len(codes)}, ""

    def change_password(self, old, new):
        return self._call("POST", "/api/password",
                          body={"old": old, "new": new})


# ---------------------------------------------------------------- 小工具
def _fmt(ts):
    if not ts:
        return "—"
    try:
        return str(ts).replace("T", " ")[:19]
    except Exception:
        return str(ts)[:19]


def _ago(ts):
    if not ts:
        return "—"
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        now = datetime.now(t.tzinfo) if t.tzinfo else datetime.now()
        d = (now - t).total_seconds()
        if d < 60:
            return "刚刚"
        if d < 3600:
            return "%d 分钟前" % (d // 60)
        if d < 86400:
            return "%d 小时前" % (d // 3600)
        return "%d 天前" % (d // 86400)
    except Exception:
        return "—"


PERMANENT_PLANS = {"永久", "permanent", "PERMANENT"}


def _remaining_text(expires_at, plan=""):
    """到期时间 → 剩余文案。口径与手机后台 / 软件状态栏统一。"""
    if str(plan or "") in PERMANENT_PLANS:
        return "永久有效"
    if not expires_at:
        return "—"
    try:
        t = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        now = datetime.now(t.tzinfo) if t.tzinfo else datetime.now()
        d = (t - now).total_seconds()
        if d <= 0:
            return "已过期"
        if d < 3600:
            return "剩余 %d 分钟" % max(1, int(d // 60))
        if d < 86400:
            return "剩余 %d 小时" % int(d // 3600)
        return "剩余 %d 天" % int(d // 86400 + 1)
    except Exception:
        return "—"


# ================================================================ 主窗口
class AdminApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("水文绘后台端 · 授权管理控制台")
        self.geometry("1360x780")
        self.minsize(1080, 600)
        self.configure(bg=BG)
        _set_window_icon(self)
        try:
            self.state("zoomed")
        except Exception:
            self.attributes("-fullscreen", True)
        self._enable_scroll(self)

        cfg = load_cfg()
        # 直连云库为主；仅当配置里显式写了自建服务器地址且不是旧的默认值时才回退。
        # 旧的 DEFAULT_SERVER（160.202.241.97:8000）随服务器到期一并弃用。
        self._using_direct = True
        explicit = str(cfg.get("server") or "").strip()
        if (CloudDirectClient is not None and
                (not explicit or explicit.rstrip("/") == DEFAULT_SERVER.rstrip("/"))):
            self.client = CloudDirectClient()
        else:
            self.client = ServerClient(explicit or DEFAULT_SERVER,
                                       cfg.get("share") or DEFAULT_SHARE)
            self._using_direct = False
        self._last_user = cfg.get("username") or ""
        self._remember = bool(cfg.get("remember"))
        self._last_pwd = cfg.get("password") or ""

        self.devices = []
        self.cards = []
        self.regions = []
        self._ov = {}
        self._dev_page = 1
        self._dev_total = 0
        self._card_page = 1
        self._card_total = 0
        self._busy = False
        self._q_in = []

        self._style()
        self._show_login()

    # ------------------------------------------------ 滚动
    def _enable_scroll(self, w):
        def on_wheel(event):
            cur = event.widget
            while cur is not None:
                if isinstance(cur, (tk.Text, ttk.Treeview, tk.Listbox, tk.Canvas)):
                    try:
                        cur.yview_scroll(-1 if event.delta > 0 else 1, "units")
                        return
                    except Exception:
                        pass
                cur = getattr(cur, "master", None)
        try:
            w.bind_all("<MouseWheel>", on_wheel)
        except Exception:
            pass

    def _scroll_wrap(self, parent):
        """把一页内容包进【可滚动】容器（用户 2026-11-19：后台端的所有信息
        都要支持滑动查看 —— 窗口小 / 字大时内容不再被裁掉）。

        返回 (outer, canvas, inner)：outer 填满 parent；inner 里照常
        pack/grid 内容，高度超出时右侧出现滚动条，滚轮直接滚。
        滚轮走全局 _enable_scroll 的向上查找 —— 悬停内容上滚轮就会
        找到这个 Canvas 滚动它。
        """
        outer = tk.Frame(parent, bg=CARD)
        canvas = tk.Canvas(outer, bg=CARD, highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=CARD)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _on_inner_cfg(_e):
            canvas.configure(scrollregion=canvas.bbox("all"))

        inner.bind("<Configure>", _on_inner_cfg)

        def _on_canvas_cfg(_e):
            # 内容宽度始终撑满画布宽（只竖向滚，不出横向条）
            canvas.itemconfigure(win, width=max(1, canvas.winfo_width()))

        canvas.bind("<Configure>", _on_canvas_cfg)
        return outer, canvas, inner

    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("Treeview", background=CARD, fieldbackground=CARD,
                     foreground="#25313D", rowheight=30,
                     font=("Microsoft YaHei UI", 10), borderwidth=0)
        st.configure("Treeview.Heading", background="#E9EEF4", foreground=INK,
                     font=("Microsoft YaHei UI", 10, "bold"), relief="flat",
                     padding=(6, 6))
        st.map("Treeview", background=[("selected", "#D6E6F7")],
               foreground=[("selected", INK)])
        st.configure("TCombobox", fieldbackground=CARD, background=CARD)
        st.configure("TNotebook", background=BG, borderwidth=0)

    # ================================================ 登录页
    def _show_login(self):
        self._clear()
        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True)
        card = tk.Frame(wrap, bg=CARD, highlightbackground=LINE,
                        highlightthickness=1)
        # 只锁宽度，高度跟着内容走 —— 写死高度会在高 DPI 下把「登录」按钮裁掉
        card.place(relx=0.5, rely=0.46, anchor="center", width=440)

        tk.Label(card, text="水文绘后台端", bg=CARD, fg=INK,
                 font=("Microsoft YaHei UI", 20, "bold")).pack(pady=(24, 2))
        tk.Label(card, text="电脑端 / 手机端 / APP 共用同一台服务器", bg=CARD,
                 fg=MUTE, font=("Microsoft YaHei UI", 10)).pack()
        tk.Frame(card, bg=LINE, height=1).pack(fill="x", padx=36, pady=14)

        # 登录方式切换（2026-11-20：新增手机号验证码登录）
        tabs = tk.Frame(card, bg=CARD)
        tabs.pack(fill="x", padx=36)
        self._login_mode = tk.StringVar(value="pwd")
        self._tab_pwd = tk.Button(tabs, text="账号密码", command=lambda: self._switch_login("pwd"),
                                  bg=ACC, fg="#FFFFFF", relief="flat",
                                  font=("Microsoft YaHei UI", 10, "bold"), padx=10, pady=4,
                                  cursor="hand2")
        self._tab_phone = tk.Button(tabs, text="手机号验证", command=lambda: self._switch_login("phone"),
                                    bg="#EEF1F4", fg=MUTE, relief="flat",
                                    font=("Microsoft YaHei UI", 10), padx=10, pady=4,
                                    cursor="hand2")
        self._tab_pwd.pack(side="left", padx=(0, 4))
        self._tab_phone.pack(side="left")

        # ---- 账号密码登录 ----
        self._pwd_frame = tk.Frame(card, bg=CARD)
        self._pwd_frame.pack(fill="x")
        tk.Label(self._pwd_frame, text="账号", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10), anchor="w").pack(fill="x", padx=36,
                                                                  pady=(12, 0))
        self._u_var = tk.StringVar(value=self._last_user)
        tk.Entry(self._pwd_frame, textvariable=self._u_var,
                 font=("Microsoft YaHei UI", 11), relief="solid", bd=1).pack(
                     fill="x", padx=36, pady=(4, 8))
        tk.Label(self._pwd_frame, text="密码", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10), anchor="w").pack(fill="x", padx=36)
        self._p_var = tk.StringVar(value=self._last_pwd)
        e = tk.Entry(self._pwd_frame, textvariable=self._p_var, show="●",
                     font=("Microsoft YaHei UI", 11), relief="solid", bd=1)
        e.pack(fill="x", padx=36, pady=(4, 6))
        e.bind("<Return>", lambda _e: self._do_login())
        self._rmb = tk.BooleanVar(value=self._remember)
        tk.Checkbutton(self._pwd_frame, text="记住账号和密码", variable=self._rmb,
                       bg=CARD, fg=MUTE, activebackground=CARD,
                       activeforeground=MUTE, font=("Microsoft YaHei UI", 10),
                       selectcolor=CARD).pack(anchor="w", padx=34, pady=(2, 0))

        # ---- 手机号验证码登录 ----
        self._phone_frame = tk.Frame(card, bg=CARD)
        self._phone_info = tk.StringVar(value="")
        tk.Label(self._phone_frame, textvariable=self._phone_info, bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 9), anchor="w").pack(fill="x", padx=36,
                                                                  pady=(12, 2))
        tk.Label(self._phone_frame, text="已绑定的手机号", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10), anchor="w").pack(fill="x", padx=36)
        self._phone_var = tk.StringVar(value="")
        tk.Entry(self._phone_frame, textvariable=self._phone_var,
                 font=("Microsoft YaHei UI", 11), relief="solid", bd=1).pack(
                     fill="x", padx=36, pady=(4, 8))
        tk.Label(self._phone_frame, text="验证码", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10), anchor="w").pack(fill="x", padx=36)
        coderow = tk.Frame(self._phone_frame, bg=CARD)
        coderow.pack(fill="x", padx=36, pady=(4, 0))
        self._code_var = tk.StringVar(value="")
        ce = tk.Entry(coderow, textvariable=self._code_var,
                      font=("Microsoft YaHei UI", 11), relief="solid", bd=1)
        ce.pack(side="left", fill="x", expand=True)
        ce.bind("<Return>", lambda _e: self._do_phone_login())
        self._code_btn = tk.Button(coderow, text="获取验证码",
                                   command=self._do_send_code, bg="#EEF1F4",
                                   fg=INK, relief="flat",
                                   font=("Microsoft YaHei UI", 10), padx=8,
                                   cursor="hand2")
        self._code_btn.pack(side="left", padx=(6, 0))
        tk.Label(self._phone_frame, text="未绑定手机号？请先用账号密码登录，在「设置」里绑定",
                 bg=CARD, fg=FADE, font=("Microsoft YaHei UI", 9),
                 anchor="w").pack(fill="x", padx=36, pady=(8, 0))
        self._phone_frame.pack_forget()   # 默认账号密码页

        self._login_msg = tk.StringVar(value="")
        tk.Label(card, textvariable=self._login_msg, bg=CARD, fg=DANGER,
                 font=("Microsoft YaHei UI", 10)).pack(pady=(8, 0))
        self._login_btn = tk.Button(card, text="登 录", command=self._do_login,
                                    bg=ACC, fg="#FFFFFF", activebackground=INK,
                                    activeforeground="#FFFFFF", relief="flat",
                                    font=("Microsoft YaHei UI", 12, "bold"),
                                    padx=18, pady=7, cursor="hand2")
        self._login_btn.pack(pady=(6, 18))
        # 2026-11-20 用户：后台端界面不显示服务器网址
        self.after(120, self._load_phone_status)

    def _switch_login(self, mode):
        self._login_mode.set(mode)
        is_pwd = (mode == "pwd")
        self._pwd_frame.pack(fill="x") if is_pwd else self._pwd_frame.pack_forget()
        self._phone_frame.pack(fill="x") if not is_pwd else self._phone_frame.pack_forget()
        self._login_btn.configure(command=self._do_login if is_pwd else self._do_phone_login)
        self._tab_pwd.configure(bg=ACC if is_pwd else "#EEF1F4",
                                fg="#FFFFFF" if is_pwd else MUTE)
        self._tab_phone.configure(bg=ACC if not is_pwd else "#EEF1F4",
                                  fg="#FFFFFF" if not is_pwd else MUTE)
        self._login_msg.set("")

    def _load_phone_status(self):
        """异步读绑定状态，只在手机号登录页显示掩码，不显示网址。"""
        def work():
            ok, data, _err = self.client.phone_status()
            if ok and isinstance(data, dict):
                phone = str(data.get("phone_masked") or "")
                bound = bool(data.get("phone_bound"))
                self._q_in.append(("phone_status", bound, phone))
        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _clear(self):
        for c in self.winfo_children():
            c.destroy()

    def _do_login(self):
        u = self._u_var.get().strip()
        p = self._p_var.get()
        # Tk 变量只能在主线程读 —— 先取出来再进后台线程，
        # 否则 worker 里取勾选状态会抛 "main thread is not in main loop"
        remember = bool(self._rmb.get())
        if not u:
            self._login_msg.set("请输入账号")
            return
        self._login_btn.configure(state="disabled", text="登录中…")
        self._login_msg.set("")
        self.update_idletasks()

        def work():
            ok, msg, _err = self.client.login(u, p)
            if ok:
                # 直连模式不落任何服务器地址，避免下次启动误判回退到旧 IP
                save_cfg({"server": "" if self._using_direct else self.client.base,
                          "share": self.client.share,
                          "username": u,
                          "password": p if remember else "",
                          "remember": remember})
            self._q_in.append(("login", ok, msg))

        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _do_phone_login(self):
        phone = self._phone_var.get().strip()
        code = self._code_var.get().strip()
        if not phone:
            self._login_msg.set("请输入已绑定的手机号")
            return
        if not code:
            self._login_msg.set("请输入验证码")
            return
        self._login_btn.configure(state="disabled", text="登录中…")
        self._login_msg.set("")
        self.update_idletasks()

        def work():
            ok, msg, _err = self.client.phone_login(phone, code)
            self._q_in.append(("login", ok, msg))

        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _do_send_code(self):
        phone = self._phone_var.get().strip()
        if not phone:
            self._login_msg.set("请先输入手机号")
            return
        self._code_btn.configure(state="disabled", text="发送中…")
        self._login_msg.set("")

        def work():
            ok, data, err = self.client.phone_send_code(phone)
            msg = str(data.get("msg") or "") if isinstance(data, dict) else ""
            self._q_in.append(("code_sent", ok, msg or err or "已发送"))

        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _pump(self):
        """主线程轮询：把后台线程的结果落到 UI 上。"""
        try:
            while self._q_in:
                item = self._q_in.pop(0)
                tag = item[0]
                if tag == "login":
                    if item[1]:
                        self._show_main()
                    else:
                        self._login_btn.configure(state="normal", text="登 录")
                        self._login_msg.set(item[2] or "登录失败")
                elif tag == "code_sent":
                    self._code_btn.configure(state="normal", text="获取验证码")
                    self._login_msg.set(item[2] if not item[1] else "验证码已发送，请在 5 分钟内输入")
                else:
                    self._handle(item)
        except Exception:
            pass
        try:
            self.after(120, self._pump)
        except Exception:
            pass

    def _handle(self, item):
        tag = item[0]
        if tag == "msg":
            self._msg.set(item[1])
            if item[2]:
                self.refresh()
        elif tag == "phone_status":
            # 登录页：显示绑定状态提示（不显示网址）
            try:
                bound, masked = item[1], item[2]
                if bound:
                    self._phone_info.set("已绑定手机号：%s（验证码登录可用）" % masked)
                    self._phone_var.set("")   # 不预填，要求用户完整输入
                else:
                    self._phone_info.set("尚未绑定手机号 —— 请先用账号密码登录，在「设置」里绑定")
            except Exception:
                pass
        elif tag == "phone_bind":
            self._bind_msg.set(item[1] if item[2] else "绑定失败：%s" % item[1])
            if item[2]:
                self._load_bind_status()
        elif tag == "bind_status":
            bound, masked = item[1], item[2]
            self._bind_status.set("已绑定：%s" % masked if bound else "尚未绑定手机号")
        elif tag == "dev":
            self._apply_devices(item[1], item[2], item[3])
        elif tag == "card":
            self._apply_cards(item[1], item[2], item[3])
        elif tag == "card_msg":
            self._card_msg.set(item[1])
            if item[2] == "regen":
                self.refresh_cards()
        elif tag == "overview":
            self._apply_overview(item[1])
        elif tag == "logs":
            self._apply_logs(item[1], item[2])
        elif tag == "file":
            self._save_bytes(item[1], item[2])
        elif tag == "health":
            ok, data, err = item[1], item[2], item[3]
            if ok and isinstance(data, dict):
                ver = str(data.get("version") or "")
                if ver:
                    self.client.version = ver
                    self._health_lbl.set("服务器版本 %s　已运行 %d 秒　云库 %s"
                                         % (ver, data.get("uptime_sec", 0),
                                            "连通" if data.get("cloud") == "ok"
                                            else "不通"))
                else:
                    self._health_lbl.set("服务器已连通（早期版本，功能较少）")
            else:
                self._health_lbl.set("连不上服务器：%s" % (err or data))
        elif tag == "pwd":
            self._pwd_msg.set(item[2] if item[1] else "改密码失败：%s" % item[2])
            if item[1]:
                self._old_pwd.set("")
                self._new_pwd.set("")

    # ================================================ 主界面
    def _show_main(self):
        self._clear()
        self._header()

        self._nb = ttk.Notebook(self)
        self._nb.pack(fill="both", expand=True, padx=12, pady=(10, 0))
        self._tab_over = tk.Frame(self._nb, bg=CARD)
        self._tab_dev = tk.Frame(self._nb, bg=CARD)
        self._tab_card = tk.Frame(self._nb, bg=CARD)
        self._tab_log = tk.Frame(self._nb, bg=CARD)
        self._tab_set = tk.Frame(self._nb, bg=CARD)
        self._nb.add(self._tab_over, text="  概览  ")
        self._nb.add(self._tab_dev, text="  设备台账  ")
        self._nb.add(self._tab_card, text="  卡密管理  ")
        self._nb.add(self._tab_log, text="  操作日志  ")
        self._nb.add(self._tab_set, text="  设置  ")

        self._build_overview()
        self._build_device_tab()
        self._build_card_tab()
        self._build_log_tab()
        self._build_set_tab()

        self.after(200, self.refresh_overview)
        self.after(400, self.refresh)
        self.after(700, self.refresh_cards)
        self.after(1000, self.refresh_logs)

    def _header(self):
        top = tk.Frame(self, bg=INK)
        top.pack(fill="x")
        tk.Label(top, text="  水文绘后台端", bg=INK, fg="#FFFFFF",
                 font=("Microsoft YaHei UI", 16, "bold")).pack(side="left", pady=12)
        tk.Label(top, text="电脑端 · 手机端 · APP 共用服务器", bg=INK, fg="#7FA5C9",
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(10, 0))
        self._stat = tk.Label(top, text="", bg=INK, fg="#BBD3EA",
                              font=("Microsoft YaHei UI", 10))
        self._stat.pack(side="right", padx=16)

    # ================================================ 概览
    def _build_overview(self):
        t = self._tab_over
        # 用户 2026-11-19：整页包进滚动容器，小窗口也不裁内容
        outer, _cv, holder = self._scroll_wrap(t)
        outer.pack(fill="both", expand=True)
        self._cards_frame = tk.Frame(holder, bg=CARD)
        self._cards_frame.pack(fill="x", padx=14, pady=(14, 6))

        mid = tk.Frame(holder, bg=CARD)
        mid.pack(fill="x", padx=14, pady=6)

        # 左：趋势图
        left = tk.Frame(mid, bg=CARD)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="近 7 天：新增设备 / 激活卡密", bg=CARD, fg=INK,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        self._trend_canvas = tk.Canvas(left, bg=CARD, height=210,
                                       highlightthickness=0)
        self._trend_canvas.pack(fill="both", expand=True, pady=(6, 0))

        # 右：到期提醒 + 最近操作
        right = tk.Frame(mid, bg=CARD, width=380)
        right.pack(side="right", fill="both")
        right.pack_propagate(False)
        tk.Label(right, text="7 天内到期的卡密", bg=CARD, fg=INK,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        self._soon = tk.Listbox(right, font=("Microsoft YaHei UI", 9), bd=0,
                                highlightthickness=0, bg=CARD, height=7)
        self._soon.pack(fill="both", expand=False, pady=(4, 10))
        tk.Label(right, text="最近操作", bg=CARD, fg=INK,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        self._recent = tk.Listbox(right, font=("Microsoft YaHei UI", 9), bd=0,
                                  highlightthickness=0, bg=CARD)
        self._recent.pack(fill="both", expand=True, pady=(4, 0))

    def _apply_overview(self, data):
        self._ov = data if isinstance(data, dict) else {}
        self._render_overview()

    def _local_trend(self):
        """近 7 天新增设备 / 激活卡密。

        新版服务器直接给 trend；旧版服务器没有这个字段，就用本地已经
        拉到的设备与卡密自己算一遍，结果一样。"""
        trend = (self._ov or {}).get("trend")
        if trend:
            return trend
        from datetime import date, timedelta
        try:
            today = date.today()
            days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
        except Exception:
            return []
        dev_map = {d: 0 for d in days}
        card_map = {d: 0 for d in days}
        for r in self.devices:
            k = str(r.get("first_seen") or "")[:10]
            if k in dev_map:
                dev_map[k] += 1
        for c in self.cards:
            k = str(c.get("activated_at") or "")[:10]
            if k in card_map:
                card_map[k] += 1
        return [{"date": d, "devices": dev_map[d], "cards": card_map[d]}
                for d in days]

    def _local_expiring(self):
        """7 天内到期的卡密。同上：新版有就用服务器的，没有就本地算。"""
        exp = (self._ov or {}).get("expiring")
        if exp:
            return exp
        out = []
        now = datetime.now()
        for c in self.cards:
            e = str(c.get("expires_at") or "")
            if not e:
                continue
            try:
                t = datetime.fromisoformat(e.replace("Z", "+00:00"))
                now2 = datetime.now(t.tzinfo) if t.tzinfo else now
                left = (t - now2).days
            except Exception:
                continue
            if 0 <= left <= 7:
                out.append({"code": c.get("code") or "",
                            "plan": c.get("plan") or "",
                            "days_left": left, "expires_at": e})
        out.sort(key=lambda r: r["days_left"])
        return out

    def _render_overview(self):
        data = self._ov or {}
        st = data.get("stats") or {}
        stats = {
            "devices": st.get("devices", len(self.devices)),
            "online": st.get("online", sum(1 for d in self.devices
                                          if d.get("online"))),
            "banned": st.get("banned", sum(1 for d in self.devices
                                          if d.get("banned"))),
            "cards": st.get("cards", len(self.cards)),
            "unused": st.get("unused", sum(1 for c in self.cards
                                          if c.get("status") == "unused")),
            "used": st.get("used", sum(1 for c in self.cards
                                       if c.get("status") == "used")),
            "void": st.get("void", sum(1 for c in self.cards
                                       if c.get("status") == "void")),
        }
        expiring = self._local_expiring()
        stats["expiring"] = len(expiring)
        tiles = [("设备总数", stats["devices"], INK),
                 ("在线", stats["online"], OKC),
                 ("已停用", stats["banned"], DANGER),
                 ("卡密总数", stats["cards"], INK),
                 ("未使用", stats["unused"], OKC),
                 ("已激活", stats["used"], ACC),
                 ("已作废", stats["void"], MUTE),
                 ("7 天内到期", stats["expiring"], WARNC)]
        for c in self._cards_frame.winfo_children():
            c.destroy()
        for i, (name, val, color) in enumerate(tiles):
            cell = tk.Frame(self._cards_frame, bg=CARD)
            cell.grid(row=i // 4, column=i % 4, sticky="nsew", padx=4, pady=4)
            box = tk.Frame(cell, bg="#F8FAFC", highlightbackground=LINE,
                           highlightthickness=1)
            box.pack(fill="both", expand=True)
            tk.Label(box, text=name, bg="#F8FAFC", fg=MUTE,
                     font=("Microsoft YaHei UI", 9)).pack(pady=(10, 0))
            tk.Label(box, text=str(val), bg="#F8FAFC", fg=color,
                     font=("Microsoft YaHei UI", 20, "bold")).pack(pady=(2, 10))
            self._cards_frame.grid_columnconfigure(i % 4, weight=1)

        self._draw_trend(self._local_trend())
        self._soon.delete(0, "end")
        for r in expiring:
            self._soon.insert("end", "%s　%s　剩 %d 天" % (
                r.get("code", ""), r.get("plan", ""), r.get("days_left", 0)))
        if not self._soon.get(0, "end"):
            self._soon.insert("end", "近期没有要到期的卡密")
        self._recent.delete(0, "end")
        for r in load_local_logs(12)[::-1]:
            self._recent.insert("end", "%s　%s　%s" % (
                _fmt(r.get("ts"))[5:16], r.get("action", ""),
                r.get("detail", "")))
        for r in (data.get("recent") or [])[:12]:
            self._recent.insert("end", "%s　%s　%s" % (
                _fmt(r.get("ts"))[5:16], r.get("action", ""),
                r.get("detail", "")))
        if not self._recent.get(0, "end"):
            self._recent.insert("end", "暂无操作记录")
        self._stat.configure(text="设备 %s　在线 %s　卡密 %s" % (
            stats["devices"], stats["online"], stats["cards"]))

    def _draw_trend(self, trend):
        c = self._trend_canvas
        c.delete("all")
        w = max(320, c.winfo_width() or 620)
        h = max(160, c.winfo_height() or 200)
        c.config(width=w, height=h)
        if not trend:
            c.create_text(w / 2, h / 2, text="暂无数据", fill=FADE,
                          font=("Microsoft YaHei UI", 10))
            return
        pad_l, pad_b, pad_t = 34, 26, 14
        gw = w - pad_l - 16
        gh = h - pad_b - pad_t
        mx = 1
        for r in trend:
            mx = max(mx, int(r.get("devices") or 0), int(r.get("cards") or 0))
        # 横向网格
        for i in range(5):
            y = pad_t + gh * i / 4.0
            c.create_line(pad_l, y, pad_l + gw, y, fill="#EDF1F5")
            c.create_text(pad_l - 6, y, text=str(int(mx * (4 - i) / 4.0)),
                          anchor="e", fill=FADE, font=("Microsoft YaHei UI", 8))
        n = len(trend)
        bw = gw / max(1, n)
        for i, r in enumerate(trend):
            x0 = pad_l + i * bw + bw * 0.18
            x1 = pad_l + (i + 1) * bw - bw * 0.18
            dv = int(r.get("devices") or 0)
            cv = int(r.get("cards") or 0)
            for val, color, off in ((dv, ACC, 0), (cv, OKC, 1)):
                bh = gh * (val / float(mx))
                bx0 = x0 + off * (x1 - x0) * 0.5
                bx1 = bx0 + (x1 - x0) * 0.45
                if bh < 1 and val > 0:
                    bh = 1
                if val > 0:
                    c.create_rectangle(bx0, pad_t + gh - bh, bx1, pad_t + gh,
                                       fill=color, outline="")
                c.create_text((bx0 + bx1) / 2, pad_t + gh - bh - 9,
                              text=str(val), fill=MUTE,
                              font=("Microsoft YaHei UI", 8))
            c.create_text((x0 + x1) / 2, h - 12,
                          text=str(r.get("date", ""))[5:], fill=MUTE,
                          font=("Microsoft YaHei UI", 8))
        c.create_text(pad_l + gw, 8, anchor="ne",
                      text="■ 新增设备　■ 激活卡密", fill=FADE,
                      font=("Microsoft YaHei UI", 8))

    # ================================================ 设备台账
    def _build_device_tab(self):
        t = self._tab_dev
        bar = tk.Frame(t, bg=CARD)
        bar.pack(fill="x", padx=12, pady=(12, 8))
        tk.Frame(bar, bg=LINE, height=1).pack(fill="x", pady=(0, 10))

        tk.Label(bar, text="搜索", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(0, 6))
        self._q = tk.StringVar()
        e = tk.Entry(bar, textvariable=self._q, width=26,
                     font=("Microsoft YaHei UI", 10), relief="solid", bd=1)
        e.pack(side="left")
        e.bind("<Return>", lambda _e: self._dev_go(1))

        tk.Label(bar, text="  状态", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._dev_state = tk.StringVar(value="全部")
        cb = ttk.Combobox(bar, textvariable=self._dev_state, width=8,
                          state="readonly",
                          values=["全部", "在线", "离线", "正常", "已停用"])
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda _e: self._dev_go(1))

        tk.Label(bar, text="地区", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._dev_region = tk.StringVar(value="全部")
        self._region_cb = ttk.Combobox(bar, textvariable=self._dev_region,
                                       width=12, state="readonly",
                                       values=["全部"])
        self._region_cb.pack(side="left", padx=(4, 12))
        self._region_cb.bind("<<ComboboxSelected>>",
                              lambda _e: self._dev_go(1))

        ttk.Button(bar, text="查询", command=lambda: self._dev_go(1)).pack(
            side="left", padx=4)
        ttk.Button(bar, text="刷新", command=self.refresh).pack(side="right")
        ttk.Button(bar, text="导出 CSV", command=self.export_csv).pack(
            side="right", padx=6)

        wrap = tk.Frame(t, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=12)
        tk.Frame(wrap, bg=LINE, height=1).pack(fill="x")
        cols = ("status", "card", "plan", "remaining", "region", "city",
                "ip", "isp", "hostname", "user", "note", "ver", "count", "last",
                "ago", "mid")
        heads = ("状态", "卡密", "套餐", "剩余时间", "省份", "城市", "IP 地址",
                 "运营商", "计算机名", "使用者", "备注", "版本", "启动", "最后在线",
                 "距今", "机器码")
        widths = (66, 132, 60, 88, 62, 62, 132, 90, 118, 74, 110, 52, 46, 140, 70, 132)
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                 height=16, selectmode="extended")
        for c, h, w in zip(cols, heads, widths):
            self.tree.heading(c, text=h, anchor="center")
            self.tree.column(c, width=w, anchor="center",
                             stretch=(c in ("ip", "hostname", "mid", "card")))
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.tag_configure("banned", foreground=DANGER, background="#FDF0F0")
        self.tree.tag_configure("ok", foreground="#25313D")
        self.tree.bind("<Double-1>", lambda _e: self.show_detail())
        self.tree.bind("<Return>", lambda _e: self.show_detail())

        ft = tk.Frame(t, bg=CARD)
        ft.pack(fill="x", padx=12, pady=(8, 12))
        tk.Frame(ft, bg=LINE, height=1).pack(fill="x", pady=(0, 10))
        self._msg = tk.StringVar(value="双击一行查看详情；可按住 Ctrl 多选后批量操作")
        tk.Label(ft, textvariable=self._msg, bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._page_lbl = tk.StringVar(value="第 1 页")
        tk.Label(ft, textvariable=self._page_lbl, bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="right", padx=8)
        for text, cmd, color in (("上一页", lambda: self._dev_go(self._dev_page - 1), MUTE),
                                  ("下一页", lambda: self._dev_go(self._dev_page + 1), MUTE),
                                  ("批量停用", self.ban_selected, WARNC),
                                  ("恢复使用", self.unban_selected, OKC),
                                  ("设备备注", self.note_selected, ACC),
                                  ("删除设备", self.delete_selected, DANGER),
                                  ("详细信息…", self.show_detail, ACC)):
            tk.Button(ft, text=text, command=cmd, bg="#FFFFFF", fg=color,
                      activebackground=color, activeforeground="#FFFFFF",
                      font=("Microsoft YaHei UI", 10), relief="flat", bd=1,
                      highlightthickness=0, padx=13, pady=5).pack(side="right",
                                                                  padx=(6, 0))

    def refresh(self):
        if self._busy:
            return
        self._busy = True
        state = {"全部": "", "在线": "online", "离线": "offline",
                 "正常": "normal", "已停用": "banned"}.get(
                     self._dev_state.get(), "")
        region = self._dev_region.get()
        region = "" if region == "全部" else region
        q = self._q.get().strip()

        def work():
            ok, data, err = self.client.devices(q=q, state=state,
                                                 region=region,
                                                 page=self._dev_page, size=100)
            self._q_in.append(("dev", ok, data, err))
        threading.Thread(target=work, daemon=True).start()

    def _dev_go(self, page):
        try:
            page = max(1, int(page))
        except Exception:
            page = 1
        self._dev_page = page
        self.refresh()

    def _apply_devices(self, ok, data, err):
        self._busy = False
        if not ok:
            self._msg.set("读取设备列表失败：%s" % (err or data))
            return
        rows = (data or {}).get("devices") or []
        self.devices = rows
        self._dev_total = int((data or {}).get("total") or 0) or len(rows)
        regs = (data or {}).get("regions") or []
        if regs != self.regions:
            self.regions = regs
            self._region_cb.configure(values=["全部"] + list(regs))
            if self._dev_region.get() not in (["全部"] + list(regs)):
                self._dev_region.set("全部")
        for i in self.tree.get_children():
            self.tree.delete(i)
        for d in rows:
            mid = d.get("machine_id") or ""
            banned = bool(d.get("banned"))
            self.tree.insert("", "end", iid=mid,
                             tags=("banned" if banned else "ok",),
                             values=(
                                 "已停用" if banned else ("在线" if d.get("online")
                                                        else "正常"),
                                 d.get("card_code") or "—",
                                 d.get("card_plan") or "—",
                                 _remaining_text(d.get("card_expires_at"),
                                                 d.get("card_plan")),
                                 d.get("region") or "—",
                                 d.get("city") or "—",
                                 d.get("ip") or "—",
                                 d.get("isp") or "—",
                                 d.get("hostname") or "—",
                                 d.get("user_name") or "—",
                                 d.get("note") or "—",
                                 d.get("app_version") or "—",
                                 d.get("use_count") or 0,
                                 _fmt(d.get("last_seen")),
                                 _ago(d.get("last_seen")),
                                 mid))
        pages = max(1, (self._dev_total + 99) // 100)
        self._page_lbl.set("第 %d / %d 页　共 %d 台" % (self._dev_page, pages,
                                                        self._dev_total))
        n_b = sum(1 for d in self.devices if d.get("banned"))
        n_o = sum(1 for d in self.devices if d.get("online"))
        self._stat.configure(text="设备 %d　在线 %d　已停用 %d" % (
            self._dev_total, n_o, n_b))
        self._msg.set("已加载 %d 台（筛选后）" % len(self.devices))
        self._render_overview()

    # ================================================ 卡密管理
    def _build_card_tab(self):
        t = self._tab_card
        gen = tk.LabelFrame(t, text=" 生成卡密 ", bg=CARD, fg=INK,
                            font=("Microsoft YaHei UI", 10, "bold"), padx=12,
                            pady=10, highlightbackground=LINE,
                            highlightthickness=1)
        gen.pack(fill="x", padx=12, pady=(12, 6))
        tk.Label(gen, text="套餐", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._plan_var = tk.StringVar(value=PLANS[2][0])
        self._plan_cb = ttk.Combobox(gen, textvariable=self._plan_var,
                                     values=[p[0] for p in PLANS],
                                     state="readonly", width=10)
        self._plan_cb.pack(side="left", padx=(4, 14))
        tk.Label(gen, text="数量", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._qty_var = tk.StringVar(value="1")
        tk.Spinbox(gen, from_=1, to=200, textvariable=self._qty_var, width=6,
                   font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(4, 14))
        tk.Label(gen, text="备注（可选）", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._card_note = tk.StringVar()
        tk.Entry(gen, textvariable=self._card_note, width=20,
                 font=("Microsoft YaHei UI", 10), relief="solid",
                 bd=1).pack(side="left", padx=(4, 10))
        tk.Button(gen, text="生成", command=self.generate_cards, bg=ACC,
                  fg="#FFFFFF", activebackground=INK, activeforeground="#FFFFFF",
                  relief="flat", font=("Microsoft YaHei UI", 10, "bold"),
                  padx=16, pady=4).pack(side="right")

        bar = tk.Frame(t, bg=CARD)
        bar.pack(fill="x", padx=12, pady=(6, 4))
        tk.Label(bar, text="搜索", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(0, 6))
        self._cq = tk.StringVar()
        e = tk.Entry(bar, textvariable=self._cq, width=24,
                     font=("Microsoft YaHei UI", 10), relief="solid", bd=1)
        e.pack(side="left")
        e.bind("<Return>", lambda _e: self._card_go(1))
        tk.Label(bar, text="  状态", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._card_status = tk.StringVar(value="全部")
        cb = ttk.Combobox(bar, textvariable=self._card_status, width=8,
                          state="readonly",
                          values=["全部", "未使用", "已激活", "已作废"])
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda _e: self._card_go(1))
        tk.Label(bar, text="套餐", bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._card_plan = tk.StringVar(value="全部")
        cb2 = ttk.Combobox(bar, textvariable=self._card_plan, width=10,
                           state="readonly",
                           values=["全部"] + [p[0] for p in PLANS])
        cb2.pack(side="left", padx=(4, 12))
        cb2.bind("<<ComboboxSelected>>", lambda _e: self._card_go(1))
        ttk.Button(bar, text="查询", command=lambda: self._card_go(1)).pack(
            side="left", padx=4)
        ttk.Button(bar, text="刷新", command=self.refresh_cards).pack(side="right")
        ttk.Button(bar, text="导出 CSV", command=self.export_cards_csv).pack(
            side="right", padx=6)

        wrap = tk.Frame(t, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=12, pady=4)
        cols = ("code", "plan", "days", "status", "machine", "user",
                "activated", "expires", "note", "created")
        heads = ("卡密", "套餐", "天数", "状态", "绑定机器码", "使用者",
                 "激活时间", "到期时间", "备注", "生成时间")
        widths = (152, 62, 44, 66, 152, 92, 132, 132, 110, 132)
        self.card_tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                      height=12, selectmode="extended")
        for c, h, w in zip(cols, heads, widths):
            self.card_tree.heading(c, text=h, anchor="center")
            self.card_tree.column(c, width=w, anchor="center",
                                  stretch=(c in ("code", "machine", "note")))
        vsb = ttk.Scrollbar(wrap, orient="vertical",
                             command=self.card_tree.yview)
        self.card_tree.configure(yscrollcommand=vsb.set)
        self.card_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.card_tree.tag_configure("unused", foreground=OKC)
        self.card_tree.tag_configure("used", foreground="#25313D")
        self.card_tree.tag_configure("void", foreground=DANGER)
        self.card_tree.bind("<Double-1>", lambda _e: self.copy_card())

        ft = tk.Frame(t, bg=CARD)
        ft.pack(fill="x", padx=12, pady=(6, 12))
        tk.Frame(ft, bg=LINE, height=1).pack(fill="x", pady=(0, 8))
        self._card_msg = tk.StringVar(value="生成后可双击卡密行复制；可 Ctrl 多选后批量处理")
        tk.Label(ft, textvariable=self._card_msg, bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._card_page_lbl = tk.StringVar(value="第 1 页")
        tk.Label(ft, textvariable=self._card_page_lbl, bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="right", padx=8)
        for text, cmd, color in (("上一页", lambda: self._card_go(self._card_page - 1), MUTE),
                                  ("下一页", lambda: self._card_go(self._card_page + 1), MUTE),
                                  ("复制卡密", self.copy_card, ACC),
                                  ("续期", self.renew_card, ACC),
                                  ("备注", self.note_card, ACC),
                                  ("解绑", self.unbind_card, WARNC),
                                  ("作废", self.void_card, DANGER),
                                  ("删除", self.delete_card, DANGER),
                                  ("批量解绑", lambda: self._card_batch("unbind"), WARNC),
                                  ("批量作废", lambda: self._card_batch("void"), DANGER),
                                  ("批量删除", lambda: self._card_batch("delete"), DANGER)):
            tk.Button(ft, text=text, command=cmd, bg="#FFFFFF", fg=color,
                      activebackground=color, activeforeground="#FFFFFF",
                      font=("Microsoft YaHei UI", 10), relief="flat", bd=1,
                      highlightthickness=0, padx=12, pady=5).pack(side="right",
                                                                  padx=(6, 0))

    def refresh_cards(self):
        status = {"全部": "", "未使用": "unused", "已激活": "used",
                  "已作废": "void"}.get(self._card_status.get(), "")
        plan = self._card_plan.get()
        plan = "" if plan == "全部" else plan
        q = self._cq.get().strip()

        def work():
            ok, data, err = self.client.cards(q=q, status=status, plan=plan,
                                              page=self._card_page, size=100)
            self._q_in.append(("card", ok, data, err))
        threading.Thread(target=work, daemon=True).start()

    def _card_go(self, page):
        try:
            page = max(1, int(page))
        except Exception:
            page = 1
        self._card_page = page
        self.refresh_cards()

    def _apply_cards(self, ok, data, err):
        if not ok:
            self._card_msg.set("读取卡密失败：%s" % (err or data))
            return
        rows = (data or {}).get("cards") or []
        self.cards = rows
        self._card_total = int((data or {}).get("total") or 0) or len(rows)
        for i in self.card_tree.get_children():
            self.card_tree.delete(i)
        for c in rows:
            code = c.get("code") or ""
            status = c.get("status") or "unused"
            self.card_tree.insert(
                "", "end", iid=code,
                tags=(status if status in ("unused", "used", "void") else "unused",),
                values=(code, c.get("plan") or "—", c.get("days") or "—",
                        STATE_TEXT.get(status, status),
                        c.get("bound_machine") or "—",
                        c.get("bound_user") or "—",
                        _fmt(c.get("activated_at")), _fmt(c.get("expires_at")),
                        c.get("note") or "—", _fmt(c.get("created_at"))))
        pages = max(1, (self._card_total + 99) // 100)
        self._card_page_lbl.set("第 %d / %d 页　共 %d 张" % (
            self._card_page, pages, self._card_total))
        self._card_msg.set("未使用 %d / 已激活 %d / 作废 %d" % (
            sum(1 for c in rows if c.get("status") == "unused"),
            sum(1 for c in rows if c.get("status") == "used"),
            sum(1 for c in rows if c.get("status") == "void")))
        self._render_overview()

    def generate_cards(self):
        plan = self._plan_var.get()
        days = next((d for p, d in PLANS if p == plan), 30)
        try:
            qty = max(1, min(200, int(self._qty_var.get().strip())))
        except Exception:
            qty = 1
        note = self._card_note.get().strip()
        self._card_msg.set("正在生成 %d 张卡密…" % qty)

        def work():
            ok, data, err = self.client.card_generate(plan, days, qty, note)
            if ok and isinstance(data, dict) and data.get("ok"):
                codes = data.get("codes") or []
                log_local("生成卡密", "%s × %d" % (plan, qty), True)
                self._q_in.append(("card_msg",
                                   "已生成 %d 张：\n%s" % (len(codes),
                                                          "\n".join(codes)),
                                   "regen"))
            else:
                msg = (data.get("msg") if isinstance(data, dict) else str(data))
                log_local("生成卡密", "%s × %d" % (plan, qty), False)
                self._q_in.append(("card_msg", "生成失败：%s" % (msg or err),
                                   None))
        threading.Thread(target=work, daemon=True).start()

    def _card_sel(self):
        s = self.card_tree.selection()
        return s[0] if s else None

    def _card_manage(self, action, verb):
        code = self._card_sel()
        if not code:
            self._card_msg.set("请先在卡密列表里选中一张")
            return
        if action == "delete":
            from tkinter import messagebox
            if not messagebox.askyesno("确认删除",
                                       "确定删除卡密 %s？\n此操作不可恢复。" % code,
                                       parent=self):
                return

        def work():
            ok, data, err = self.client.card_manage(code, action)
            msg = (data.get("msg") if isinstance(data, dict) else str(data)) or verb
            log_local("卡密%s" % verb, code, ok)
            self._q_in.append(("card_msg", "%s：%s" % (verb, msg) if ok
                               else "%s失败：%s" % (verb, err or msg),
                               "regen" if ok else None))
        threading.Thread(target=work, daemon=True).start()

    def unbind_card(self):
        self._card_manage("unbind", "解绑")

    def void_card(self):
        self._card_manage("void", "作废")

    def _find_card(self, code):
        for c in self.cards:
            if c.get("code") == code:
                return c
        return {}

    def renew_card(self):
        code = self._card_sel()
        if not code:
            self._card_msg.set("请先在卡密列表里选中一张")
            return
        from tkinter import simpledialog
        cur_days = self._find_card(code).get("days") or 30
        days = simpledialog.askinteger(
            "卡密续期", "续期天数（在现有到期时间上顺延）：\n卡密 %s" % code,
            parent=self, initialvalue=int(cur_days or 30), minvalue=1, maxvalue=36500)
        if days is None:
            return

        def work():
            ok, data, err = self.client.card_renew(code, days, "add")
            msg = (data.get("msg") if isinstance(data, dict) else str(data)) or "已续期"
            log_local("卡密续期", "%s（%s 天）" % (code, days), ok)
            self._q_in.append(("card_msg", msg if ok else "续期失败：%s"
                               % (err or msg), "regen" if ok else None))
        threading.Thread(target=work, daemon=True).start()

    def note_card(self):
        code = self._card_sel()
        if not code:
            self._card_msg.set("请先在卡密列表里选中一张")
            return
        from tkinter import simpledialog
        cur = str(self._find_card(code).get("note") or "")
        note = simpledialog.askstring(
            "卡密备注", "给卡密 %s 添加备注：" % code,
            parent=self, initialvalue=cur)
        if note is None:
            return
        note = note.strip()

        def work():
            ok, data, err = self.client.card_note(code, note)
            msg = (data.get("msg") if isinstance(data, dict) else str(data)) or "备注已保存"
            log_local("卡密备注", code, ok)
            self._q_in.append(("card_msg", msg if ok else "备注失败：%s"
                               % (err or msg), "regen" if ok else None))
        threading.Thread(target=work, daemon=True).start()

    def delete_card(self):
        self._card_manage("delete", "删除")

    def _card_batch(self, action):
        codes = list(self.card_tree.selection())
        if not codes:
            self._card_msg.set("请先选中要处理的卡密（可 Ctrl 多选）")
            return
        verb = {"unbind": "解绑", "void": "作废", "delete": "删除"}[action]
        if action == "delete":
            from tkinter import messagebox
            if not messagebox.askyesno("确认删除",
                                       "确定删除选中的 %d 张卡密？\n此操作不可恢复。"
                                       % len(codes), parent=self):
                return
        self._card_msg.set("正在%s %d 张卡密…" % (verb, len(codes)))

        def work():
            ok, data, err = self.client.card_batch(codes, action)
            done = (data or {}).get("done") if isinstance(data, dict) else 0
            total = (data or {}).get("total") if isinstance(data, dict) else len(codes)
            log_local("批量卡密%s" % verb, "成功 %s / 共 %s" % (done, total), ok)
            self._q_in.append(("card_msg", "%s完成：成功 %s / 共 %s"
                               % (verb, done, total) if ok else
                               "%s失败：%s" % (verb, err or data), "regen" if ok
                               else None))
        threading.Thread(target=work, daemon=True).start()

    def copy_card(self):
        code = self._card_sel()
        if not code:
            self._card_msg.set("请先选中一张卡密")
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(code)
            self._card_msg.set("已复制卡密：" + code)
        except Exception as e:
            self._card_msg.set("复制失败：%s" % e)

    # ================================================ 操作日志
    def _build_log_tab(self):
        t = self._tab_log
        bar = tk.Frame(t, bg=CARD)
        bar.pack(fill="x", padx=12, pady=(12, 8))
        tk.Label(bar, text="本机操作记录 + 服务器上的后台操作（最近 500 条）",
                 bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        ttk.Button(bar, text="刷新", command=self.refresh_logs).pack(side="right")
        wrap = tk.Frame(t, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=12)
        cols = ("ts", "action", "detail", "ip", "ok")
        heads = ("时间", "操作", "详情", "来源 IP", "结果")
        widths = (170, 120, 560, 150, 80)
        self.log_tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                     height=18)
        for c, h, w in zip(cols, heads, widths):
            self.log_tree.heading(c, text=h, anchor="center")
            self.log_tree.column(c, width=w, anchor="w",
                                 stretch=(c == "detail"))
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.log_tree.yview)
        self.log_tree.configure(yscrollcommand=vsb.set)
        self.log_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.log_tree.tag_configure("fail", foreground=DANGER)

    def refresh_logs(self):
        def work():
            ok, data, err = self.client.logs(300)
            self._q_in.append(("logs", ok, data, err))
        threading.Thread(target=work, daemon=True).start()

    def _apply_logs(self, ok, data, err):
        """日志 = 本机记录 + 服务器记录。新版服务器有日志接口，
        旧版没有，就只剩本机那份。"""
        rows = []
        for r in load_local_logs(300):
            rows.append((_fmt(r.get("ts")), r.get("action") or "",
                         r.get("detail") or "", "本机",
                         "成功" if r.get("ok", True) else "失败"))
        if ok and isinstance(data, dict):
            for r in (data.get("logs") or []):
                rows.append((_fmt(r.get("ts")), r.get("action") or "",
                             r.get("detail") or "", r.get("ip") or "",
                             "成功" if r.get("ok", True) else "失败"))
        rows.sort(key=lambda x: x[0], reverse=True)
        for i in self.log_tree.get_children():
            self.log_tree.delete(i)
        for r in rows[:500]:
            self.log_tree.insert("", "end", values=r,
                                 tags=() if r[4] == "成功" else ("fail",))

    # ================================================ 设置
    def _build_set_tab(self):
        t = self._tab_set
        # 用户 2026-11-19：设置页整页可滚动
        outer, _cv, holder = self._scroll_wrap(t)
        outer.pack(fill="both", expand=True)
        wrap = tk.Frame(holder, bg=CARD)
        wrap.pack(fill="x", padx=12, pady=12)

        # 2026-11-20 用户：后台端界面不显示网址 —— 服务器地址/访问码
        # 输入框全部去掉，连接参数只从配置文件读取；这里只显示连通状态。
        box = tk.LabelFrame(wrap, text=" 服务器连接 ", bg=CARD, fg=INK,
                            font=("Microsoft YaHei UI", 10, "bold"), padx=12,
                            pady=10, highlightbackground=LINE,
                            highlightthickness=1)
        box.pack(fill="x", pady=(0, 12))
        self._server_var = tk.StringVar(value=self.client.base)   # 保留变量，界面不显示
        self._share_var = tk.StringVar(value=self.client.share)
        self._health_lbl = tk.StringVar(value="正在检查连接…")
        tk.Label(box, textvariable=self._health_lbl, bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 10), anchor="w").grid(
                     row=0, column=0, sticky="w", pady=4)
        tk.Button(box, text="检查连接", command=self._check_health, bg="#EEF1F4",
                  fg=INK, relief="flat", font=("Microsoft YaHei UI", 10),
                  padx=12, pady=3).grid(row=1, column=0, sticky="w", pady=(6, 0))

        # ---- 手机号绑定（2026-11-20 新增）----
        ph = tk.LabelFrame(wrap, text=" 绑定手机号（用于验证码登录）", bg=CARD, fg=INK,
                           font=("Microsoft YaHei UI", 10, "bold"), padx=12,
                           pady=10, highlightbackground=LINE, highlightthickness=1)
        ph.pack(fill="x", pady=(0, 12))
        self._bind_status = tk.StringVar(value="正在读取绑定状态…")
        tk.Label(ph, textvariable=self._bind_status, bg=CARD, fg=INK,
                 font=("Microsoft YaHei UI", 10), anchor="w").grid(
                     row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        tk.Label(ph, text="手机号", bg=CARD, fg=MUTE, width=10,
                 anchor="w").grid(row=1, column=0, sticky="w", pady=4)
        self._bind_phone_var = tk.StringVar()
        tk.Entry(ph, textvariable=self._bind_phone_var, width=24,
                 font=("Microsoft YaHei UI", 10), relief="solid", bd=1).grid(
                     row=1, column=1, sticky="w", pady=4)
        tk.Button(ph, text="获取验证码", command=self._do_bind_send_code,
                  bg="#EEF1F4", fg=INK, relief="flat",
                  font=("Microsoft YaHei UI", 10), padx=8).grid(
                      row=1, column=2, sticky="w", padx=(6, 0))
        tk.Label(ph, text="验证码", bg=CARD, fg=MUTE, width=10,
                 anchor="w").grid(row=2, column=0, sticky="w", pady=4)
        self._bind_code_var = tk.StringVar()
        tk.Entry(ph, textvariable=self._bind_code_var, width=24,
                 font=("Microsoft YaHei UI", 10), relief="solid", bd=1).grid(
                     row=2, column=1, sticky="w", pady=4)
        self._bind_msg = tk.StringVar(value="")
        tk.Label(ph, textvariable=self._bind_msg, bg=CARD, fg=MUTE,
                 font=("Microsoft YaHei UI", 9), anchor="w").grid(
                     row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        brow = tk.Frame(ph, bg=CARD)
        brow.grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
        tk.Button(brow, text="确认绑定", command=self._do_bind_phone, bg=ACC,
                  fg="#FFFFFF", relief="flat", font=("Microsoft YaHei UI", 10),
                  padx=12).pack(side="left")
        tk.Button(brow, text="解绑手机号", command=self._do_unbind_phone,
                  bg="#F6E9E7", fg=DANGER, relief="flat",
                  font=("Microsoft YaHei UI", 10), padx=12).pack(side="left", padx=8)
        self.after(200, self._load_bind_status)

        pwd = tk.LabelFrame(wrap, text=" 修改管理密码 ", bg=CARD, fg=INK,
                            font=("Microsoft YaHei UI", 10, "bold"), padx=12,
                            pady=10, highlightbackground=LINE,
                            highlightthickness=1)
        pwd.pack(fill="x", pady=(0, 12))
        tk.Label(pwd, text="原密码", bg=CARD, fg=MUTE, width=12, anchor="w",
                 font=("Microsoft YaHei UI", 10)).grid(row=0, column=0, sticky="w",
                                                      pady=4)
        self._old_pwd = tk.StringVar()
        tk.Entry(pwd, textvariable=self._old_pwd, show="●", width=40,
                 font=("Microsoft YaHei UI", 10), relief="solid",
                 bd=1).grid(row=0, column=1, sticky="w", pady=4)
        tk.Label(pwd, text="新密码", bg=CARD, fg=MUTE, width=12, anchor="w",
                 font=("Microsoft YaHei UI", 10)).grid(row=1, column=0, sticky="w",
                                                      pady=4)
        self._new_pwd = tk.StringVar()
        tk.Entry(pwd, textvariable=self._new_pwd, show="●", width=40,
                 font=("Microsoft YaHei UI", 10), relief="solid",
                 bd=1).grid(row=1, column=1, sticky="w", pady=4)
        tk.Label(pwd, text="新密码至少 6 位；改完电脑端、手机端、APP 同时生效",
                 bg=CARD, fg=MUTE, font=("Microsoft YaHei UI", 9)).grid(
                     row=2, column=1, sticky="w", pady=(2, 0))
        self._pwd_msg = tk.StringVar(value="")
        tk.Label(pwd, textvariable=self._pwd_msg, bg=CARD, fg=ACC,
                 font=("Microsoft YaHei UI", 10)).grid(row=3, column=1, sticky="w",
                                                      pady=(4, 0))
        tk.Button(pwd, text="保存新密码", command=self._change_pwd, bg=ACC,
                  fg="#FFFFFF", activebackground=INK, activeforeground="#FFFFFF",
                  relief="flat", font=("Microsoft YaHei UI", 10), padx=14,
                  pady=4).grid(row=4, column=1, sticky="w", pady=(6, 0))

        note = tk.LabelFrame(wrap, text=" 客户端说明 ", bg=CARD, fg=INK,
                             font=("Microsoft YaHei UI", 10, "bold"), padx=12,
                             pady=10, highlightbackground=LINE,
                             highlightthickness=1)
        note.pack(fill="both", expand=True)
        tk.Label(note, text=(
            "后台端已改为直连云端数据库，与软件激活走同一套服务，"
            "不再依赖自建服务器，服务器到期不影响使用。\n\n"
            "· 电脑端：本程序，直连云端管设备台账与卡密\n"
            "· 手机端后台 / APP：同一套云端数据，账号密码通用\n"
            "· 停用某台机器后，对方下次启动软件就会被拦下\n"
            "· 登录密码、绑定手机、操作日志保存在本机\n"
            "· 管理密码为本机设置，改密码只在本机生效"),
            bg=CARD, fg="#25313D", justify="left", anchor="nw",
            font=("Microsoft YaHei UI", 10)).pack(fill="both", expand=True)

        self.after(300, self._check_health)

    def _check_health(self):
        def work():
            ok, data, err = self.client.health()
            self._q_in.append(("health", ok, data, err))
        threading.Thread(target=work, daemon=True).start()

    def _load_bind_status(self):
        def work():
            ok, data, _err = self.client.phone_status()
            if ok and isinstance(data, dict):
                self._q_in.append(("bind_status",
                                   bool(data.get("phone_bound")),
                                   str(data.get("phone_masked") or "")))
        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _do_bind_send_code(self):
        phone = self._bind_phone_var.get().strip()
        if len(phone) != 11 or not phone.isdigit():
            self._bind_msg.set("请输入 11 位手机号")
            return
        self._bind_msg.set("正在获取验证码…")

        def work():
            ok, data, err = self.client.phone_send_code(phone)
            msg = str(data.get("msg") or "") if isinstance(data, dict) else ""
            self._q_in.append(("msg", msg if ok else ("获取失败：%s" % (msg or err)), False))
        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _do_bind_phone(self):
        phone = self._bind_phone_var.get().strip()
        code = self._bind_code_var.get().strip()
        if len(phone) != 11 or not phone.isdigit():
            self._bind_msg.set("请输入 11 位手机号")
            return
        if not code:
            self._bind_msg.set("请输入验证码")
            return
        self._bind_msg.set("正在绑定…")

        def work():
            ok, data, err = self.client.phone_bind(phone, code)
            msg = str(data.get("msg") or "") if isinstance(data, dict) else ""
            self._q_in.append(("phone_bind", msg if ok else (msg or err or "绑定失败"), ok))
        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _do_unbind_phone(self):
        from tkinter import messagebox
        if not messagebox.askyesno("解绑手机号", "确定解绑手机号？解绑后将无法用验证码登录。",
                                   parent=self):
            return
        self._bind_msg.set("正在解绑…")

        def work():
            ok, data, err = self.client.phone_unbind()
            msg = str(data.get("msg") or "") if isinstance(data, dict) else ""
            self._q_in.append(("phone_bind", msg if ok else (msg or err or "解绑失败"), ok))
        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._pump)

    def _save_server(self):
        base = self._server_var.get().strip().rstrip("/")
        share = self._share_var.get().strip()
        if not base.startswith("http"):
            self._health_lbl.set("地址要以 http:// 或 https:// 开头")
            return
        save_cfg({"server": base, "share": share, "username": self._last_user,
                  "password": self._last_pwd if self._remember else "",
                  "remember": bool(self._remember)})
        self.client = ServerClient(base, share)
        self._health_lbl.set("已保存，正在重新连接…")
        self._check_health()
    def _change_pwd(self):
        if not self.client.is_v2():
            self._pwd_msg.set("当前服务器是旧版，没有在线改密接口；"
                              "改密要在服务器上操作")
            return
        old = self._old_pwd.get()
        new = self._new_pwd.get()
        if not new or len(new) < 6:
            self._pwd_msg.set("新密码至少 6 位")
            return

        def work():
            ok, data, err = self.client.change_password(old, new)
            msg = (data.get("msg") if isinstance(data, dict) else "") or err
            log_local("改密码", "成功" if ok else str(msg), ok)
            self._q_in.append(("pwd", ok, msg))
        threading.Thread(target=work, daemon=True).start()

    # ================================================ 设备操作
    def _sel(self):
        s = self.tree.selection()
        return s[0] if s else None

    def _find(self, mid):
        for d in self.devices:
            if d.get("machine_id") == mid:
                return d
        return {}

    def ban_selected(self):
        mids = list(self.tree.selection())
        if not mids:
            self._msg.set("请先在列表里选中一台机器（可 Ctrl 多选）")
            return
        from tkinter import simpledialog
        reason = simpledialog.askstring(
            "停用软件",
            "停用选中的 %d 台机器\n\n请填写停用原因，对方启动时会看到这段说明："
            % len(mids), parent=self, initialvalue="未授权使用")
        if reason is None:
            return
        reason = reason.strip() or "未授权使用"

        def work():
            if len(mids) == 1:
                ok, data, err = self.client.ban(mids[0], reason)
                msg = (data.get("msg") if isinstance(data, dict) else str(data))
                log_local("停用设备", "%s（%s）" % (mids[0], reason), ok)
                self._q_in.append(("msg", msg if ok else "停用失败：%s"
                                   % (err or msg), mids[0] if ok else None))
            else:
                ok, data, err = self.client.device_batch(mids, "ban", reason)
                done = (data or {}).get("done") if isinstance(data, dict) else 0
                log_local("批量停用", "成功 %s / 共 %d" % (done, len(mids)), ok)
                self._q_in.append(("msg", "批量停用完成：成功 %s / 共 %d"
                                   % (done, len(mids)), "all" if ok else None))
        threading.Thread(target=work, daemon=True).start()

    def unban_selected(self):
        mids = list(self.tree.selection())
        if not mids:
            self._msg.set("请先在列表里选中一台机器（可 Ctrl 多选）")
            return

        def work():
            if len(mids) == 1:
                ok, data, err = self.client.unban(mids[0])
                msg = (data.get("msg") if isinstance(data, dict) else str(data))
                log_local("恢复设备", mids[0], ok)
                self._q_in.append(("msg", msg if ok else "恢复失败：%s"
                                   % (err or msg), mids[0] if ok else None))
            else:
                ok, data, err = self.client.device_batch(mids, "unban")
                done = (data or {}).get("done") if isinstance(data, dict) else 0
                log_local("批量恢复", "成功 %s / 共 %d" % (done, len(mids)), ok)
                self._q_in.append(("msg", "批量恢复完成：成功 %s / 共 %d"
                                   % (done, len(mids)), "all" if ok else None))
        threading.Thread(target=work, daemon=True).start()

    def delete_selected(self):
        mids = list(self.tree.selection())
        if not mids:
            self._msg.set("请先在列表里选中一台机器（可 Ctrl 多选）")
            return
        tip = ("确认彻底删除选中的 1 台设备？" if len(mids) == 1 else
               "确认彻底删除选中的 %d 台设备？" % len(mids))
        if not messagebox.askyesno(
                "删除设备",
                tip + "\n\n将同时清除封禁记录并解绑占用的卡密，删除后不可恢复。",
                parent=self):
            return

        def work():
            done, fail = 0, []
            for mid in mids[:500]:
                ok, data, err = self.client.delete_device(mid)
                if ok:
                    done += 1
                else:
                    fail.append(mid)
                log_local("删除设备", mid, ok)
            if fail:
                self._q_in.append(("msg", "删除完成：成功 %d / 共 %d，失败：%s"
                                   % (done, len(mids), ", ".join(fail)), "all"))
            else:
                self._q_in.append(("msg", "已彻底删除 %d 台设备" % done, "all"))
        threading.Thread(target=work, daemon=True).start()

    def note_selected(self):
        mid = self._sel()
        if not mid:
            self._msg.set("请先在列表里选中一台机器")
            return
        from tkinter import simpledialog
        cur = str(self._find(mid).get("note") or "")
        note = simpledialog.askstring(
            "设备备注", "给设备添加备注（客户名、单位等）：",
            parent=self, initialvalue=cur)
        if note is None:
            return
        note = note.strip()

        def work():
            ok, data, err = self.client.device_note(mid, note)
            msg = (data.get("msg") if isinstance(data, dict) else str(data))
            log_local("设备备注", mid, ok)
            self._q_in.append(("msg", msg if ok else "备注失败：%s"
                               % (err or msg), None))
        threading.Thread(target=work, daemon=True).start()

    def show_detail(self):
        mid = self._sel()
        if not mid:
            self._msg.set("请先在列表里选中一台机器")
            return
        d = self._find(mid)
        w = tk.Toplevel(self)
        w.title("设备详情")
        w.geometry("580x620")
        w.configure(bg=CARD)
        _set_window_icon(w)
        rows = [
            ("机器码", mid),
            ("状态", "已停用" if d.get("banned") else
             ("在线" if d.get("online") else "离线")),
            ("停用原因", d.get("ban_reason") or "—"),
            ("卡密", d.get("card_code") or "—"),
            ("套餐", d.get("card_plan") or "—"),
            ("激活时间", _fmt(d.get("card_activated_at"))),
            ("到期时间", _fmt(d.get("card_expires_at"))),
            ("剩余时间", _remaining_text(d.get("card_expires_at"),
                                        d.get("card_plan"))),
            ("省份", d.get("region") or "—"),
            ("城市", d.get("city") or "—"),
            ("运营商", d.get("isp") or "—"),
            ("IP 地址", d.get("ip") or "—"),
            ("计算机名", d.get("hostname") or "—"),
            ("使用者", d.get("user_name") or "—"),
            ("软件版本", d.get("app_version") or "—"),
            ("启动次数", d.get("use_count") or 0),
            ("首次在线", _fmt(d.get("first_seen"))),
            ("最后在线", _fmt(d.get("last_seen"))),
            ("距今", _ago(d.get("last_seen"))),
        ]
        tk.Label(w, text="设备详情", bg=CARD, fg=INK,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w",
                                                              padx=18,
                                                              pady=(16, 8))
        tk.Frame(w, bg=LINE, height=1).pack(fill="x", padx=18)
        # 用户 2026-11-19：详情信息也要能滚动查看（窗口矮 / 字大不裁行）
        _outer, _cv, body = self._scroll_wrap(w)
        _outer.pack(fill="both", expand=True, padx=18, pady=10)
        for i, (k, v) in enumerate(rows):
            tk.Label(body, text=k, bg=CARD, fg=MUTE, width=10, anchor="w",
                     font=("Microsoft YaHei UI", 10)).grid(row=i, column=0,
                                                          sticky="w", pady=3)
            tk.Label(body, text=str(v), bg=CARD, fg=INK, anchor="w",
                     wraplength=320, justify="left",
                     font=("Microsoft YaHei UI", 10)).grid(row=i, column=1,
                                                          sticky="w", pady=3)
        body.grid_columnconfigure(1, weight=1)
        tk.Button(w, text="关闭", command=w.destroy, bg=ACC, fg="#FFFFFF",
                  activebackground=INK, activeforeground="#FFFFFF", relief="flat",
                  font=("Microsoft YaHei UI", 10), padx=18,
                  pady=6).pack(anchor="e", padx=18, pady=(0, 16))

    # ================================================ 导出
    def _save_bytes(self, data: bytes, name: str) -> None:
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            defaultextension=".csv", filetypes=[("CSV 文件", "*.csv")],
            initialfile=name)
        if not path:
            return
        try:
            with open(path, "wb") as f:
                f.write(data)
            self._msg.set("已导出：%s" % path)
        except Exception as e:
            self._msg.set("导出失败：%s" % e)

    def export_csv(self):
        """设备台账导出。直接在本地生成 —— 导的就是当前看到的这份数据，
        服务器新旧版本都能用，也不受筛选影响。"""
        rows = []
        for d in self.devices:
            rows.append([
                d.get("machine_id") or "",
                "已停用" if d.get("banned") else ("在线" if d.get("online")
                                                  else "离线"),
                d.get("region") or "", d.get("city") or "", d.get("isp") or "",
                d.get("ip") or "", d.get("hostname") or "", d.get("user_name") or "",
                d.get("app_version") or "", d.get("use_count") or 0,
                _fmt(d.get("first_seen")), _fmt(d.get("last_seen")),
                d.get("card_code") or "", d.get("card_plan") or "",
                _fmt(d.get("card_expires_at")), d.get("ban_reason") or "",
            ])
        data = csv_bytes(
            ["机器码", "状态", "省份", "城市", "运营商", "IP", "主机名", "使用者",
             "版本", "使用次数", "首次上线", "最后上线", "绑定卡密", "套餐",
             "到期时间", "停用原因"], rows)
        name = "设备台账_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M")
        self._save_bytes(data, name)

    def export_cards_csv(self):
        rows = []
        for c in self.cards:
            rows.append([
                c.get("code") or "", c.get("plan") or "", c.get("days") or "",
                STATE_TEXT.get(c.get("status"), c.get("status") or ""),
                c.get("bound_machine") or "", c.get("bound_user") or "",
                _fmt(c.get("activated_at")), _fmt(c.get("expires_at")),
                c.get("note") or "", _fmt(c.get("created_at"))])
        data = csv_bytes(
            ["卡密", "套餐", "天数", "状态", "绑定机器码", "使用者",
             "激活时间", "到期时间", "备注", "生成时间"], rows)
        name = "卡密_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M")
        self._save_bytes(data, name)

    # ================================================ 概览刷新
    def refresh_overview(self):
        def work():
            ok, data, err = self.client.overview()
            self._q_in.append(("overview", data if ok else None))
        threading.Thread(target=work, daemon=True).start()


if __name__ == "__main__":
    AdminApp().mainloop()
