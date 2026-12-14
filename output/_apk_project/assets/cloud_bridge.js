/* 水文绘后台端（手机版）· 云库直连适配层
 *
 * 原理：页面里所有请求都走 fetch('/api/xxx')。本脚本在页面最前面替换
 * window.fetch：凡是 /api/ 开头的请求都不再发给自建服务器，而是经
 * WbCred.http(url, method, headers, body) 这个 Java 桥直连 WorkBuddy 云库，
 * 再把云库结果翻译成页面期望的 /api/* 响应结构。
 *
 * 这样页面下方的 UI / 渲染 / 交互代码一行都不用改。
 * 只有云库做不到的三项（删除设备、卡密备注、卡密续期）返回明确提示。
 */
(function () {
  "use strict";

  var ENDPOINT = "https://wbapp-cp5tbkyy0gftikfngvkjvk.app.workbuddy.host";
  var REST = ENDPOINT + "/.cloud/database/rest";
  var KEY = "wbpk_cP5TbkYY0gfTIkFNgvKjVK_etYu6YS9P7wiwW6X7OOvgakm2UPzjNcl";
  var KEY_HEADER = "x-wb-webapp-access-key";

  var PLAN_DAYS = {"三天": 3, "一周": 7, "一个月": 30, "一年": 365, "永久": 36500};
  var PERMANENT = {"永久": 1, "permanent": 1, "PERMANENT": 1};
  var DEFAULT_PWD = "YZQ121905";
  var DEFAULT_USER = "admin";
  var PHONE_CODE = "123456";
  var LS_STATE = "hydrocol_cloud_state";
  var LS_LOGS = "hydrocol_cloud_logs";
  var logged = false;
  var codes = {};

  function state() {
    try { return JSON.parse(localStorage.getItem(LS_STATE) || "{}"); }
    catch (e) { return {}; }
  }
  function saveState(s) {
    try { localStorage.setItem(LS_STATE, JSON.stringify(s)); } catch (e) {}
  }
  function hashPwd(p) {
    var s = "hw-admin|" + (p || ""), h = 0, i;
    // 简单稳定摘要（仅本地登录校验用，与电脑端 sha256 不互通也无妨）
    for (i = 0; i < s.length; i++) { h = ((h << 5) - h + s.charCodeAt(i)) | 0; }
    return String(h);
  }
  function maskPhone(p) {
    p = String(p || "");
    return p.length >= 7 ? p.slice(0, 3) + "****" + p.slice(-4) : "";
  }
  function nowIso() { return new Date().toISOString(); }
  function appendLog(action, detail, ok) {
    try {
      var arr = JSON.parse(localStorage.getItem(LS_LOGS) || "[]");
      arr.unshift({ts: nowIso(), action: action, detail: detail || "", ok: !!ok});
      if (arr.length > 300) arr = arr.slice(0, 300);
      localStorage.setItem(LS_LOGS, JSON.stringify(arr));
    } catch (e) {}
  }
  function loadLogs(limit) {
    try {
      var arr = JSON.parse(localStorage.getItem(LS_LOGS) || "[]");
      return arr.slice(0, limit || 200);
    } catch (e) { return []; }
  }
  function qs(obj) {
    var parts = [];
    for (var k in obj) {
      if (!Object.prototype.hasOwnProperty.call(obj, k)) continue;
      var v = obj[k];
      if (v === null || v === undefined || v === "") continue;
      parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(v));
    }
    return parts.length ? "?" + parts.join("&") : "";
  }

  // ---- 云库请求（经 Java 桥） ----
  function cloud(method, path, params, body) {
    var url = REST + "/" + String(path).replace(/^\//, "") + qs(params || {});
    var headers = {};
    headers[KEY_HEADER] = KEY;
    if (body !== undefined && body !== null) headers["Content-Type"] = "application/json";
    if (method === "PATCH" || method === "DELETE") headers["Prefer"] = "return=representation";
    var bodyStr = (body !== undefined && body !== null) ? JSON.stringify(body) : "";
    return new Promise(function (resolve) {
      var raw;
      try {
        raw = window.WbCred.http(url, method, JSON.stringify(headers), bodyStr);
      } catch (e) {
        return resolve({ok: false, data: null, err: String(e && e.message || e)});
      }
      var j;
      try { j = JSON.parse(raw || "{}"); }
      catch (e) { return resolve({ok: false, data: null, err: "桥接返回解析失败"}); }
      var status = j.status;
      var text = j.body || "";
      var data = null;
      if (text) { try { data = JSON.parse(text); } catch (e) { data = text; } }
      if (status >= 200 && status < 300) return resolve({ok: true, data: data, err: ""});
      var msg = (data && (data.message || data.msg)) || ("HTTP " + status);
      return resolve({ok: false, data: data, err: String(msg)});
    });
  }
  function eq(col, val) { var o = {}; o[col] = "eq." + val; return o; }
  function merge(obj, extra) {
    var out = {};
    for (var k in obj) out[k] = obj[k];
    for (var k2 in extra) out[k2] = extra[k2];
    return out;
  }
  function isoAfterDays(days) {
    return new Date(Date.now() + days * 86400000).toISOString();
  }
  function isOnline(last) {
    if (!last) return false;
    var t = new Date(String(last).replace("Z", "+00:00")).getTime();
    return !isNaN(t) && (Date.now() - t) < 3600000;
  }

  function allDevices() {
    return Promise.all([
      cloud("GET", "devices", {select: "*", order: "last_seen.desc", limit: "1000"}),
      cloud("GET", "device_bans", {select: "*", limit: "1000"}),
      cloud("POST", "rpc/card_list", null, {p_limit: 2000})
    ]).then(function (r) {
      var devs = r[0].ok ? (r[0].data || []) : [];
      var bans = r[1].ok ? (r[1].data || []) : [];
      var cards = (r[2].ok && r[2].data && r[2].data.cards) ? r[2].data.cards : [];
      var banMap = {}, cardMap = {}, i, b, c;
      for (i = 0; i < bans.length; i++) { b = bans[i]; banMap[b.machine_id] = b; }
      for (i = 0; i < cards.length; i++) {
        c = cards[i];
        if (!c.bound_machine) continue;
        var cur = cardMap[c.bound_machine];
        if (!cur || String(c.expires_at || "") > String(cur.expires_at || "")) {
          cardMap[c.bound_machine] = c;
        }
      }
      var rows = devs.map(function (d) {
        var mid = d.machine_id || "";
        var ban = banMap[mid] || {};
        var card = cardMap[mid] || {};
        return {
          machine_id: mid,
          banned: !!(ban.banned || d.banned),
          ban_reason: ban.ban_reason || d.ban_reason || "",
          region: d.ip_region || d.last_ip_region || "",
          city: d.ip_city || d.last_ip_city || "",
          ip: d.last_ip_addr || d.ip_addr || "",
          isp: d.ip_isp || d.last_ip_isp || "",
          hostname: d.hostname || "",
          user_name: d.user_name || "",
          app_version: d.app_version || "",
          use_count: d.use_count || 0,
          first_seen: d.first_seen || "",
          last_seen: d.last_seen || "",
          online: isOnline(d.last_seen),
          note: d.note || "",
          card_code: card.code || "",
          card_plan: card.plan || "",
          card_activated_at: card.activated_at || "",
          card_expires_at: card.expires_at || "",
          card_days: card.days || 0
        };
      });
      return {ok: r[0].ok, rows: rows, err: r[0].err};
    });
  }
  function allCards() {
    return cloud("POST", "rpc/card_list", null, {p_limit: 2000}).then(function (r) {
      return {ok: r.ok, rows: (r.ok && r.data && r.data.cards) || [], err: r.err};
    });
  }
  function hit(row, keys, q) {
    if (!q) return true;
    q = String(q).toLowerCase();
    for (var i = 0; i < keys.length; i++) {
      if (String(row[keys[i]] || "").toLowerCase().indexOf(q) >= 0) return true;
    }
    return false;
  }
  function filterDevices(rows, q, state, region) {
    return rows.filter(function (r) {
      if (state === "online" && !r.online) return false;
      if (state === "offline" && r.online) return false;
      if (state === "banned" && !r.banned) return false;
      if (state === "normal" && r.banned) return false;
      if (region && String(r.region || "").indexOf(region) < 0) return false;
      return hit(r, ["machine_id", "ip", "region", "city", "isp", "hostname",
                     "user_name", "card_code", "app_version", "note"], q);
    });
  }
  function filterCards(rows, q, status, plan) {
    return rows.filter(function (c) {
      if (status && String(c.status || "") !== status) return false;
      if (plan && String(c.plan || "") !== plan) return false;
      return hit(c, ["code", "bound_machine", "note", "plan"], q);
    });
  }
  function paginate(rows, page, size) {
    page = Math.max(1, parseInt(page || 1, 10) || 1);
    size = Math.max(1, Math.min(500, parseInt(size || 50, 10) || 50));
    var start = (page - 1) * size;
    return {rows: rows.slice(start, start + size), total: rows.length, page: page, size: size};
  }

  function jsonResponse(obj, status) {
    return Promise.resolve(new Response(JSON.stringify(obj), {
      status: status || 200,
      headers: {"Content-Type": "application/json; charset=utf-8"}
    }));
  }

  // ---- 虚拟 /api/* 路由 ----
  function handle(path, method, body, query) {
    var q = query || {};

    if (path === "/api/session") {
      var st = state();
      return Promise.resolve(jsonResponse({
        ok: true, logged: logged, username: DEFAULT_USER,
        password_set: true, phone_bound: !!st.phone,
        phone_masked: maskPhone(st.phone)
      }));
    }
    if (path === "/api/health") {
      return cloud("GET", "devices", {select: "machine_id", limit: "1"}).then(function (r) {
        return jsonResponse({
          ok: true, service: "hydrocol-admin-direct", version: "2.4",
          mode: "cloud-direct", cloud: r.ok ? "ok" : "unreachable",
          clients: ["电脑端后台", "手机端后台", "手机 APP(APK)", "网页浏览器"],
          error: r.err
        });
      });
    }
    if (path === "/api/plans") {
      var plans = [];
      for (var k in PLAN_DAYS) plans.push({plan: k, days: PLAN_DAYS[k]});
      return Promise.resolve(jsonResponse({ok: true, plans: plans}));
    }
    if (path === "/api/login") {
      var st2 = state();
      var userOk = String(body.username || "").trim() === DEFAULT_USER;
      var pwdOk = st2.pwd_hash ? (hashPwd(body.password) === st2.pwd_hash)
                               : (String(body.password || "") === DEFAULT_PWD);
      if (!userOk) { appendLog("登录失败", "账号错误", false); return Promise.resolve(jsonResponse({ok: false, msg: "账号错误"}, 401)); }
      if (!pwdOk) { appendLog("登录失败", "密码错误", false); return Promise.resolve(jsonResponse({ok: false, msg: "密码错误"}, 401)); }
      logged = true;
      appendLog("登录", "管理员 " + body.username, true);
      return Promise.resolve(jsonResponse({ok: true}));
    }
    if (path === "/api/logout") {
      logged = false;
      appendLog("退出登录", "", true);
      return Promise.resolve(jsonResponse({ok: true}));
    }
    if (path === "/api/login/phone") {
      var st3 = state();
      if (!st3.phone) return Promise.resolve(jsonResponse({ok: false, msg: "尚未绑定手机号"}, 400));
      if (String(body.phone || "").trim() !== st3.phone) return Promise.resolve(jsonResponse({ok: false, msg: "手机号与绑定号码不一致"}, 401));
      var item = codes[st3.phone];
      if (!item || item.exp < Date.now() || String(body.code || "").trim() !== item.code) {
        return Promise.resolve(jsonResponse({ok: false, msg: "验证码错误或已过期"}, 401));
      }
      delete codes[st3.phone];
      logged = true;
      appendLog("手机号登录", maskPhone(st3.phone), true);
      return Promise.resolve(jsonResponse({ok: true}));
    }
    if (path === "/api/phone/send-code") {
      var p = String(body.phone || "").trim();
      var st4 = state();
      if (!/^1\d{10}$/.test(p)) return Promise.resolve(jsonResponse({ok: false, msg: "请输入 11 位手机号"}, 400));
      if (!st4.phone) return Promise.resolve(jsonResponse({ok: false, msg: "尚未绑定手机号"}, 400));
      if (p !== st4.phone) return Promise.resolve(jsonResponse({ok: false, msg: "请输入已绑定的手机号"}, 400));
      codes[p] = {code: PHONE_CODE, exp: Date.now() + 300000};
      return Promise.resolve(jsonResponse({ok: true, msg: "验证码已生成", code: PHONE_CODE}));
    }
    if (path === "/api/phone/bind") {
      var bp = String(body.phone || "").trim();
      var bi = codes[bp];
      if (!/^1\d{10}$/.test(bp)) return Promise.resolve(jsonResponse({ok: false, msg: "请输入 11 位手机号"}, 400));
      if (!bi || bi.exp < Date.now() || String(body.code || "").trim() !== bi.code) {
        return Promise.resolve(jsonResponse({ok: false, msg: "验证码错误或已过期"}, 401));
      }
      var st5 = state();
      st5.phone = bp; st5.phone_bound_at = nowIso(); saveState(st5);
      delete codes[bp];
      appendLog("绑定手机号", maskPhone(bp), true);
      return Promise.resolve(jsonResponse({ok: true, msg: "手机号已绑定", phone_masked: maskPhone(bp)}));
    }
    if (path === "/api/phone/unbind") {
      var st6 = state();
      delete st6.phone; delete st6.phone_bound_at; saveState(st6);
      appendLog("解绑手机号", "", true);
      return Promise.resolve(jsonResponse({ok: true, msg: "手机号已解绑"}));
    }
    if (path === "/api/password") {
      var st7 = state();
      var oldOk = st7.pwd_hash ? (hashPwd(body.old) === st7.pwd_hash) : (String(body.old || "") === DEFAULT_PWD);
      if (!oldOk) return Promise.resolve(jsonResponse({ok: false, msg: "原密码不正确"}, 401));
      if (String(body.new || "").length < 6) return Promise.resolve(jsonResponse({ok: false, msg: "新密码至少 6 位"}, 400));
      st7.pwd_hash = hashPwd(body.new); saveState(st7);
      appendLog("改密码", "成功", true);
      return Promise.resolve(jsonResponse({ok: true, msg: "密码已修改（仅本机生效）"}));
    }

    if (path === "/api/overview") {
      return Promise.all([allDevices(), allCards()]).then(function (r) {
        var rows = r[0].rows, cards = r[1].rows;
        var trend = [];
        for (var i = 6; i >= 0; i--) {
          var d = new Date(Date.now() - i * 86400000).toISOString().slice(0, 10);
          var nd = rows.filter(function (x) { return String(x.first_seen || "").slice(0, 10) === d; }).length;
          var nc = cards.filter(function (x) { return String(x.activated_at || "").slice(0, 10) === d; }).length;
          trend.push({date: d, devices: nd, cards: nc});
        }
        var soon = [];
        cards.forEach(function (c) {
          if (!c.expires_at || PERMANENT[c.plan]) return;
          var left = Math.floor((new Date(String(c.expires_at).replace("Z", "+00:00")).getTime() - Date.now()) / 86400000);
          if (left >= 0 && left <= 7) soon.push({code: c.code, plan: c.plan, days_left: left, expires_at: c.expires_at});
        });
        soon.sort(function (a, b) { return a.days_left - b.days_left; });
        return jsonResponse({
          ok: r[0].ok, error: r[0].err,
          stats: {
            devices: rows.length,
            online: rows.filter(function (x) { return x.online; }).length,
            banned: rows.filter(function (x) { return x.banned; }).length,
            cards: cards.length,
            unused: cards.filter(function (x) { return x.status === "unused"; }).length,
            used: cards.filter(function (x) { return x.status === "used"; }).length,
            void: cards.filter(function (x) { return x.status === "void"; }).length,
            expiring: soon.length
          },
          trend: trend, expiring: soon.slice(0, 20), recent: loadLogs(12)
        });
      });
    }
    if (path === "/api/regions") {
      return allDevices().then(function (r) {
        var m = {};
        r.rows.forEach(function (x) {
          var k = x.region || "未知";
          if (!m[k]) m[k] = {region: k, devices: 0, online: 0};
          m[k].devices++;
          if (x.online) m[k].online++;
        });
        var list = Object.keys(m).map(function (k) { return m[k]; });
        list.sort(function (a, b) { return b.devices - a.devices; });
        return jsonResponse({ok: true, regions: list});
      });
    }
    if (path === "/api/revenue") {
      return allCards().then(function (r) {
        var map = {}, total = 0, activated = 0;
        r.rows.forEach(function (c) {
          var k = c.plan || "其它";
          if (!map[k]) map[k] = {name: k, plan: k, revenue: 0, used: 0};
          if (c.status === "used") { map[k].used++; activated++; map[k].revenue += (PLAN_DAYS[k] || 30); }
        });
        for (var k in map) total += map[k].revenue;
        var rows = Object.keys(map).map(function (k) { return map[k]; });
        return jsonResponse({ok: true, total_revenue: total, activated: activated,
                             total_cards: r.rows.length, rows: rows});
      });
    }
    if (path === "/api/devices") {
      return allDevices().then(function (r) {
        var filtered = filterDevices(r.rows, q.q, q.state, q.region);
        var pg = paginate(filtered, q.page, q.size);
        var regions = [];
        r.rows.forEach(function (x) { if (x.region && regions.indexOf(x.region) < 0) regions.push(x.region); });
        regions.sort();
        return jsonResponse({ok: r.ok, devices: pg.rows, total: pg.total, page: pg.page,
                             size: pg.size, regions: regions, error: r.err});
      });
    }
    if (path === "/api/cards") {
      return allCards().then(function (r) {
        var filtered = filterCards(r.rows, q.q, q.status, q.plan);
        var pg = paginate(filtered, q.page, q.size);
        return jsonResponse({ok: r.ok, cards: pg.rows, total: pg.total, page: pg.page,
                             size: pg.size, error: r.ok ? "" : r.err});
      });
    }
    if (path === "/api/logs") {
      var logs = loadLogs(parseInt(q.limit || 200, 10));
      var kw = String(q.q || "").toLowerCase(), tp = String(q.type || "");
      if (tp) logs = logs.filter(function (x) { return x.action && x.action.indexOf(tp) >= 0; });
      if (kw) logs = logs.filter(function (x) {
        return (String(x.action || "") + String(x.detail || "")).toLowerCase().indexOf(kw) >= 0;
      });
      return Promise.resolve(jsonResponse({ok: true, logs: logs, total: logs.length}));
    }

    if (path === "/api/device/ban" || path === "/api/device/unban") {
      var mid = String(body.machine_id || "").trim();
      if (!mid) return Promise.resolve(jsonResponse({ok: false, msg: "缺少机器码"}, 400));
      if (path === "/api/device/unban") {
        return cloud("PATCH", "device_bans", eq("machine_id", mid), {banned: false}).then(function (r) {
          appendLog("恢复设备", mid, r.ok);
          return jsonResponse({ok: r.ok, msg: r.ok ? "已恢复使用" : r.err});
        });
      }
      var reason = String(body.reason || "未授权使用");
      return cloud("GET", "device_bans", merge({select: "machine_id", limit: "1"}, eq("machine_id", mid)))
        .then(function (r) {
          var payload = {banned: true, ban_reason: reason, banned_by: "admin"};
          if (r.ok && r.data && r.data.length) {
            return cloud("PATCH", "device_bans", eq("machine_id", mid), payload);
          }
          payload.machine_id = mid;
          return cloud("POST", "device_bans", null, payload);
        }).then(function (r) {
          appendLog("停用设备", mid + "（" + reason + "）", r.ok);
          return jsonResponse({ok: r.ok, msg: r.ok ? "已停用" : r.err});
        });
    }
    if (path === "/api/device/note") {
      var dmid = String(body.machine_id || "").trim();
      if (!dmid) return Promise.resolve(jsonResponse({ok: false, msg: "缺少机器码"}, 400));
      return cloud("PATCH", "devices", eq("machine_id", dmid), {note: String(body.note || "").trim()})
        .then(function (r) {
          var ok2 = r.ok && Array.isArray(r.data) && r.data.length > 0;
          appendLog("设备备注", dmid, ok2);
          return jsonResponse({ok: ok2, msg: ok2 ? "备注已保存" : "设备不存在"});
        });
    }
    if (path === "/api/device/batch") {
      var ids = (body.machine_ids || []).slice(0, 500);
      var act = body.action, reason2 = body.reason || "批量停用";
      var chain = Promise.resolve({done: 0, failed: []});
      return ids.reduce(function (p, id) {
        return p.then(function (acc) {
          return handle(act === "ban" ? "/api/device/ban" : "/api/device/unban", "POST",
                        {machine_id: id, reason: reason2}, {}).then(function (res) {
            return res.json().then(function (j) {
              if (j.ok) acc.done++; else acc.failed.push(id);
              return acc;
            });
          });
        });
      }, chain).then(function (acc) {
        return jsonResponse({ok: !acc.failed.length, done: acc.done,
                             failed: acc.failed, total: ids.length});
      });
    }
    if (path === "/api/device/delete") {
      return Promise.resolve(jsonResponse({
        ok: false,
        msg: "云端数据库未开放设备删除权限，请改用「停用设备」。电脑后台端可本地移除显示。"
      }));
    }
    if (path === "/api/card/generate") {
      var days = PLAN_DAYS[body.plan] || parseInt(body.days || 30, 10) || 30;
      var count = Math.max(1, Math.min(200, parseInt(body.count || 1, 10) || 1));
      return cloud("POST", "rpc/card_generate", null, {
        p_plan: String(body.plan || ""), p_days: days, p_count: count,
        p_note: String(body.note || "").trim()
      }).then(function (r) {
        var good = r.ok && r.data && r.data.ok;
        appendLog("生成卡密", (body.plan || "自定义") + " × " + count, good);
        return jsonResponse({ok: !!good, codes: (good && r.data.codes) || [],
                             msg: good ? "" : r.err});
      });
    }
    if (path === "/api/card/manage") {
      var code = String(body.code || "").trim().toUpperCase();
      var action = body.action;
      if (["unbind", "void", "delete"].indexOf(action) < 0) {
        return Promise.resolve(jsonResponse({ok: false, msg: "未知操作"}, 400));
      }
      return cloud("POST", "rpc/card_manage", null, {p_code: code, p_action: action})
        .then(function (r) {
          var good = r.ok && r.data && r.data.ok;
          appendLog("卡密" + ({unbind: "解绑", void: "作废", delete: "删除"}[action]), code, good);
          return jsonResponse({ok: !!good, msg: (r.data && r.data.msg) || r.err || action});
        });
    }
    if (path === "/api/card/note") {
      return Promise.resolve(jsonResponse({
        ok: false, msg: "云端数据库未开放卡密备注权限，暂不可用。"
      }));
    }
    if (path === "/api/card/renew") {
      return Promise.resolve(jsonResponse({
        ok: false, msg: "云端数据库未开放卡密续期权限，请重新生成卡密。"
      }));
    }
    if (path === "/api/card/batch") {
      var codes2 = (body.codes || []).slice(0, 500);
      var action2 = body.action;
      var acc2 = {done: 0, failed: []};
      return codes2.reduce(function (p, code) {
        return p.then(function () {
          return handle("/api/card/manage", "POST", {code: code, action: action2}, {})
            .then(function (res) {
              return res.json().then(function (j) {
                if (j.ok) acc2.done++; else acc2.failed.push(code);
              });
            });
        });
      }, Promise.resolve()).then(function () {
        return jsonResponse({ok: !acc2.failed.length, done: acc2.done,
                             failed: acc2.failed, total: codes2.length});
      });
    }

    if (path === "/api/export") {
      var isCards = q.type === "cards";
      return (isCards ? allCards() : allDevices()).then(function (r) {
        var rows = isCards ? filterCards(r.rows, q.q, q.status, q.plan)
                           : filterDevices(r.rows, q.q, q.state, q.region);
        var header, data;
        if (isCards) {
          header = ["卡密", "套餐", "状态", "绑定机器码", "激活时间", "到期时间", "备注"];
          data = rows.map(function (c) {
            return [c.code, c.plan, c.status, c.bound_machine, c.activated_at, c.expires_at, c.note];
          });
        } else {
          header = ["机器码", "状态", "省份", "城市", "运营商", "IP", "主机名", "版本",
                    "使用次数", "首次上线", "最后上线", "绑定卡密", "到期时间", "备注"];
          data = rows.map(function (x) {
            return [x.machine_id, x.banned ? "已停用" : (x.online ? "在线" : "离线"),
                    x.region, x.city, x.isp, x.ip, x.hostname, x.app_version,
                    x.use_count, x.first_seen, x.last_seen, x.card_code, x.card_expires_at, x.note];
          });
        }
        var esc2 = function (v) {
          var s = String(v == null ? "" : v);
          return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
        };
        var csv = "\ufeff" + header.join(",") + "\r\n" +
          data.map(function (row) { return row.map(esc2).join(","); }).join("\r\n");
        appendLog("导出", (isCards ? "卡密" : "设备台账") + "（" + rows.length + " 条）", true);
        return new Response(csv, {status: 200,
          headers: {"Content-Type": "text/csv; charset=utf-8",
                    "Content-Disposition": "attachment; filename=export.csv"}});
      });
    }

    return Promise.resolve(jsonResponse({ok: false, msg: "接口不存在"}, 404));
  }

  // ---- 劫持 fetch：只接管 /api/ 请求 ----
  var nativeFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || String(input);
    var path = url.split("?")[0];
    if (path.indexOf("/api/") !== 0) {
      return nativeFetch(input, init);
    }
    var query = {};
    var qi = url.indexOf("?");
    if (qi >= 0) {
      url.slice(qi + 1).split("&").forEach(function (kv) {
        if (!kv) return;
        var p = kv.split("=");
        try { query[decodeURIComponent(p[0])] = decodeURIComponent((p[1] || "").replace(/\+/g, " ")); }
        catch (e) {}
      });
    }
    var method = ((init && init.method) || "GET").toUpperCase();
    var body = null;
    if (init && init.body) {
      try { body = JSON.parse(init.body); } catch (e) { body = {}; }
    }
    return handle(path, method, body || {}, query);
  };

  // 页面里 api(path) 会给相对路径拼 query，这里保证拼接后的 /api/... 仍被接管
  window.__WB_CLOUD_DIRECT__ = true;
})();
