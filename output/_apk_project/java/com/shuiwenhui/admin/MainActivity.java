package com.shuiwenhui.admin;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.DialogInterface;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.view.KeyEvent;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.ByteArrayOutputStream;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * 水文绘后台端（手机版）。
 *
 * 与电脑端后台、网页后台**共用同一个服务器**：
 *     https://wbapp-cp5tbkyy0gftikfngvkjvk.app.workbuddy.host
 *
 * APP 里不再自带一套管理逻辑，也不直连云库，就是把服务器上的后台页面
 * 原样搬到手机上显示：账号密码与电脑端通用，操作记录也在服务器上。
 *
 * 服务器地址和访问码存在本机（设置页可改），换服务器不用重新打包。
 */
public class MainActivity extends Activity {

    // 默认指向自建服务器；用户可在设置页改地址，改后存本机不再依赖此常量。
    private static final String DEF_SERVER =
            "http://160.202.241.97:8000";
    private static final String DEF_SHARE = "";   // 自建服务器无需分享码

    private static final String PREFS = "hydrocol_admin";
    private static final String K_SERVER = "server";
    private static final String K_SHARE = "share";
    private static final String K_USER = "login_user";
    private static final String K_PASS = "login_pass";
    private static final String K_REMEMBER = "login_remember";

    private WebView web;
    private View loading;
    private SharedPreferences prefs;
    private boolean loadFailed = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        setupFullscreen();

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.WHITE);

        // 2026-11-23 用户要求：删掉顶部标题条，APP 全屏只显示后台网页。
        // 原「设置 / 刷新」入口改为在网页区长按弹出（见下方 web.setOnLongClickListener）。

        // ---------------- 网页区 ----------------
        FrameHolder holder = new FrameHolder(this);
        web = new WebView(this);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        ws.setSupportZoom(true);
        ws.setBuiltInZoomControls(true);
        ws.setDisplayZoomControls(false);
        ws.setAllowFileAccess(true);   // 内置后台页从 assets 读取，需允许
        ws.setCacheMode(WebSettings.LOAD_DEFAULT);
        if (Build.VERSION.SDK_INT >= 21) {
            ws.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
            CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);
        }
        CookieManager.getInstance().setAcceptCookie(true);

        // 记住账号密码：网页里勾了就由 JS 调这里，存到本机 SharedPreferences。
        // 服务端页面是旧版时没有勾选框，下面的 injectRemember() 会补一个。
        web.addJavascriptInterface(new CredBridge(), "WbCred");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                if (url != null && url.startsWith("http")) {
                    v.loadUrl(url);
                    return true;
                }
                return true;
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                hideLoading();
                loadFailed = false;
                // 页面脚本执行完后再注入；延迟两次，兼容慢网与脚本晚绑定。
                v.postDelayed(new Runnable() {
                    @Override public void run() { injectSafeTop(); injectRemember(); }
                }, 300);
                v.postDelayed(new Runnable() {
                    @Override public void run() { injectSafeTop(); injectRemember(); }
                }, 1400);
            }

            @Override
            public void onReceivedError(WebView v, int errCode, String desc,
                                        String failingUrl) {
                loadFailed = true;
                hideLoading();
                showError("连不上服务器：" + desc);
            }
        });

        holder.addView(web, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));

        // 顶部栏去掉后，长按网页任意处弹出「刷新 / 后台设置 / 清除账号」。
        web.setOnLongClickListener(new View.OnLongClickListener() {
            @Override public boolean onLongClick(View v) {
                final String[] items = {"刷新页面", "后台设置", "清除记住的账号密码"};
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("水文绘后台端")
                        .setItems(items, new DialogInterface.OnClickListener() {
                            @Override public void onClick(DialogInterface d, int which) {
                                if (which == 0) {
                                    loadServer(true);
                                } else if (which == 1) {
                                    showSettings();
                                } else {
                                    new CredBridge().clear();
                                    Toast.makeText(MainActivity.this,
                                            "已清除，下次登录需重新输入", Toast.LENGTH_SHORT).show();
                                    loadServer(true);
                                }
                            }
                        })
                        .setNegativeButton("取消", null)
                        .show();
                return true;
            }
        });

        loading = buildLoading(holder);
        holder.addView(loading, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));

        root.addView(holder, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(root);

        loadServer(false);
    }

    /**
     * 沉浸式全屏：状态栏透明、内容延伸到状态栏下方，图标用深色（页面是浅色）。
     * 顶部留白由 injectSafeTop() 注入到网页，避免标题/搜索框被状态栏盖住。
     */
    private void setupFullscreen() {
        Window w = getWindow();
        if (Build.VERSION.SDK_INT >= 21) {
            w.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
            w.setStatusBarColor(Color.TRANSPARENT);
            w.setNavigationBarColor(Color.WHITE);
            View decor = w.getDecorView();
            int flags = View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN;
            if (Build.VERSION.SDK_INT >= 23) {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR; // 浅色底 → 深色图标
            }
            decor.setSystemUiVisibility(flags);
        }
    }

    /** 把状态栏高度注入网页作顶部留白，刘海屏 / 普通屏都不会被遮挡。 */
    private void injectSafeTop() {
        int statusH = 0;
        int resId = getResources().getIdentifier("status_bar_height", "dimen", "android");
        if (resId > 0) {
            statusH = getResources().getDimensionPixelSize(resId);
        }
        final int top = Math.max(0, statusH);
        if (web != null) {
            web.evaluateJavascript(
                    "document.documentElement.style.setProperty('--wb-safe-top','"
                            + top + "px');", null);
        }
    }

    /**
     * 网页 ↔ APP 的账号密码桥。方法名会暴露给页面 JS，只在本机存取值，
     * 不上传、不联网，页面拿到的也只有一个布尔结果。
     */
    private class CredBridge {
        @JavascriptInterface
        public String load() {
            return prefs.getString(K_USER, "") + "\n" + prefs.getString(K_PASS, "");
        }

        @JavascriptInterface
        public void save(String user, String pass) {
            prefs.edit()
                    .putString(K_USER, user == null ? "" : user)
                    .putString(K_PASS, pass == null ? "" : pass)
                    .putBoolean(K_REMEMBER, true)
                    .apply();
        }

        @JavascriptInterface
        public void clear() {
            prefs.edit()
                    .remove(K_USER)
                    .remove(K_PASS)
                    .putBoolean(K_REMEMBER, false)
                    .apply();
        }

        /**
         * 云库直连桥：JS 在 WebView 里 fetch 云库会被 CORS 拦截，
         * 由 Java 层用 HttpURLConnection 代发请求，绕开同源策略。
         * 返回 JSON 字符串 {"status":int,"body":string,"error":string}。
         * method: GET/POST/PATCH/DELETE；headersJson 是 JSON 对象字符串。
         */
        @JavascriptInterface
        public String http(String url, String method, String headersJson, String body) {
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(url).openConnection();
                conn.setRequestMethod(method == null ? "GET" : method.toUpperCase());
                conn.setConnectTimeout(20000);
                conn.setReadTimeout(30000);
                conn.setDoInput(true);
                if (headersJson != null && headersJson.length() > 0) {
                    org.json.JSONObject h = new org.json.JSONObject(headersJson);
                    java.util.Iterator<?> it = h.keys();
                    while (it.hasNext()) {
                        String k = (String) it.next();
                        conn.setRequestProperty(k, h.getString(k));
                    }
                }
                if (body != null && body.length() > 0
                        && !"GET".equalsIgnoreCase(conn.getRequestMethod())) {
                    conn.setDoOutput(true);
                    byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                    conn.setFixedLengthStreamingMode(bytes.length);
                    OutputStream os = conn.getOutputStream();
                    try {
                        os.write(bytes);
                    } finally {
                        os.close();
                    }
                }
                int status = conn.getResponseCode();
                InputStream is = (status >= 200 && status < 300)
                        ? conn.getInputStream() : conn.getErrorStream();
                StringBuilder sb = new StringBuilder();
                if (is != null) {
                    BufferedReader br = new BufferedReader(
                            new InputStreamReader(is, StandardCharsets.UTF_8));
                    String line;
                    while ((line = br.readLine()) != null) sb.append(line);
                    br.close();
                }
                org.json.JSONObject out = new org.json.JSONObject();
                out.put("status", status);
                out.put("body", sb.toString());
                return out.toString();
            } catch (Exception e) {
                try {
                    org.json.JSONObject out = new org.json.JSONObject();
                    out.put("status", -1);
                    out.put("error", String.valueOf(e.getMessage()));
                    return out.toString();
                } catch (Exception ignore) {
                    return "{\"status\":-1,\"error\":\"unknown\"}";
                }
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
    }

    /**
     * 给后台页补上「记住账号密码」。
     *
     * 服务器上的后台页有两个版本：
     *   · 新版自带勾选框（#remember）—— 这里不再重复加，只同步它的值到本机；
     *   · 线上旧版只有 #pwd —— 这里插入一个勾选框，并接管登录按钮读取账号密码。
     * 两种情况都在页面脚本跑完之后执行，不改动服务器任何文件。
     */
    private void injectRemember() {
        // JS 里的 \n 要写成 \\n，避免被 Java 当成换行断掉字符串。
        final String js =
            "(function(){"
          + "if(window.__wbRememberDone)return;"
          + "var pwd=document.getElementById('pwd');"
          + "var btn=document.getElementById('loginBtn');"
          + "if(!pwd||!btn)return;"
          // 2026-11-20：服务端新增「手机号验证码登录」，此时 #loginPwd 隐藏，
          // 不能再把登录按钮的 onclick 接管去存账号密码（会串到手机号页）。
          + "var pwdBox=document.getElementById('loginPwd');"
          + "if(pwdBox&&pwdBox.classList.contains('hidden'))return;"
          + "window.__wbRememberDone=true;"
          + "var box=pwd.parentNode;"
          + "var user=document.getElementById('username');"
          + "var rem=document.getElementById('remember');"
          + "if(!rem){"
          + "var row=document.createElement('div');"
          + "row.style.cssText='display:flex;align-items:center;gap:7px;margin-top:10px;"
          + "font-size:13px;color:#5F6E7C;cursor:pointer';"
          + "var cb=document.createElement('input');"
          + "cb.type='checkbox';cb.id='wbRemember';"
          + "cb.style.cssText='width:15px;height:15px;margin:0;flex:none';"
          + "var lb=document.createElement('span');lb.textContent='记住账号密码';"
          + "row.appendChild(cb);row.appendChild(lb);box.insertBefore(row,pwd.nextSibling);"
          + "rem=cb;"
          + "}"
          + "var saved='';try{saved=WbCred.load()||''}catch(e){}"
          + "var parts=saved.split('\\\\n');"
          + "var su=parts.length>0?parts[0]:'';"
          + "var sp=parts.length>1?parts[1]:'';"
          + "if(su){if(user)user.value=su;else window.__wbSavedUser=su;}"
          + "if(sp){pwd.value=sp;rem.checked=true;}"
          + "var old=btn.onclick;"
          + "btn.onclick=function(){"
          + "var box2=document.getElementById('loginPwd');"
          + "if(box2&&box2.classList.contains('hidden'))"
          + "{return old?old.apply(this,arguments):undefined;}"  // 手机号登录模式：不碰账号密码
          + "if(rem.checked){"
          + "var u=user?user.value.trim():(window.__wbSavedUser||'admin');"
          + "try{WbCred.save(u,pwd.value)}catch(e){}"
          + "}else{try{WbCred.clear()}catch(e){}}"
          + "return old?old.apply(this,arguments):undefined;"
          + "};"
          + "})();";
        web.evaluateJavascript(js, null);
    }

    /** 一个简单容器，方便把「加载中 / 出错提示」盖在网页上面。 */
    private static class FrameHolder extends android.widget.FrameLayout {
        FrameHolder(Context c) { super(c); }
    }

    private View buildLoading(ViewGroup parent) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.WHITE);
        TextView tv = new TextView(this);
        tv.setText("正在连接后台服务器…");
        tv.setTextColor(Color.rgb(95, 110, 124));
        tv.setTextSize(13);
        box.addView(tv);
        return box;
    }

    private void hideLoading() {
        if (loading != null) loading.setVisibility(View.GONE);
    }

    private void showLoading() {
        if (loading != null) loading.setVisibility(View.VISIBLE);
    }

    private String server() {
        String s = prefs.getString(K_SERVER, DEF_SERVER);
        if (s == null || s.trim().length() == 0) s = DEF_SERVER;
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        return s;
    }

    private String share() {
        String s = prefs.getString(K_SHARE, DEF_SHARE);
        return s == null ? "" : s.trim();
    }

    /**
     * 2026-11-23：后台页已随 APK 内置（从服务器拉的最新版，放在 assets/index.html）。
     * 不再联网拉取页面本身，只用 loadDataWithBaseURL 把内置 HTML 显示出来；
     * baseURL 指向服务器的 /admin —— 这样页面里所有 /api/... 相对请求仍打到
     * 同一个服务器、location.origin 与 cookie 域也正确，登录与数据完全正常。
     */
    private void loadServer(boolean userTriggered) {
        String base = server();
        String code = share();
        String baseUrl = base + "/admin" + (code.length() > 0 ? "?sharecode=" + code : "");
        showLoading();
        if (userTriggered) {
            Toast.makeText(this, "正在重新加载…", Toast.LENGTH_SHORT).show();
        }
        String html = readAsset("index.html");
        if (html == null) {
            showError("内置后台页读取失败，请重装 APP");
            return;
        }
        // 2026-12-14：注入云库直连适配层，必须排在原页面 <script> 之前，
        // 让它先劫持 fetch。这样页面所有 /api/* 请求都改走云库，不再依赖自建服务器。
        String bridge = readAsset("cloud_bridge.js");
        if (bridge != null) {
            String tag = "<script src=\"cloud_bridge.js\"></script>";
            String inline = "<script>\n" + bridge + "\n</script>";
            int headEnd = html.indexOf("</head>");
            if (headEnd > 0) {
                html = html.substring(0, headEnd) + inline + "\n" + html.substring(headEnd);
            } else {
                html = inline + "\n" + html;
            }
            // 防止 assets 里那份被重复加载（内联已经带了）
            html = html.replace(tag, "");
        }
        web.loadDataWithBaseURL(baseUrl, html, "text/html", "utf-8", null);
    }

    /** 从 APK assets 读取内置后台页源码。 */
    private String readAsset(String name) {
        InputStream in = null;
        try {
            in = getAssets().open(name);
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
            return new String(bos.toByteArray(), "UTF-8");
        } catch (IOException e) {
            return null;
        } finally {
            if (in != null) {
                try { in.close(); } catch (IOException ignored) { }
            }
        }
    }

    /** 服务器连不上时，给个能看见、能操作的提示，而不是一片白。 */
    private void showError(String msg) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(dp(28), dp(28), dp(28), dp(28));
        box.setBackgroundColor(Color.WHITE);

        TextView t1 = new TextView(this);
        t1.setText("后台服务器暂时连不上");
        t1.setTextColor(Color.rgb(22, 45, 74));
        t1.setTextSize(16);
        t1.setGravity(Gravity.CENTER);
        box.addView(t1);

        TextView t2 = new TextView(this);
        t2.setText(msg);
        t2.setTextColor(Color.rgb(95, 110, 124));
        t2.setTextSize(12);
        t2.setGravity(Gravity.CENTER);
        t2.setPadding(0, dp(10), 0, dp(18));
        box.addView(t2);

        Button retry = new Button(this);
        retry.setText("重试");
        retry.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { loadServer(true); }
        });
        box.addView(retry);

        Button cfg = new Button(this);
        cfg.setText("检查服务器地址");
        cfg.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { showSettings(); }
        });
        box.addView(cfg);

        ViewGroup parent = (ViewGroup) web.getParent();
        if (parent != null) {
            parent.addView(box, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT));
        }
    }

    /** 设置页：改服务器地址与访问码。 */
    private void showSettings() {
        final EditText srv = new EditText(this);
        final EditText shr = new EditText(this);
        srv.setText(server());
        shr.setText(share());
        srv.setSingleLine(true);
        shr.setSingleLine(true);
        srv.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        shr.setInputType(InputType.TYPE_CLASS_TEXT);

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int p = dp(16);
        box.setPadding(p, dp(10), p, 0);
        box.addView(lbl("服务器地址"));
        box.addView(srv);
        box.addView(lbl("访问码（分享码）"));
        box.addView(shr);
        TextView tip = new TextView(this);
        tip.setText("默认不用改。换了服务器才需要填，填错会连不上。");
        tip.setTextColor(Color.rgb(95, 110, 124));
        tip.setTextSize(11);
        tip.setPadding(0, dp(8), 0, 0);
        box.addView(tip);

        new AlertDialog.Builder(this)
                .setTitle("后台设置")
                .setView(box)
                .setPositiveButton("保存", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface dialog, int which) {
                        String s = srv.getText().toString().trim();
                        if (s.length() == 0) s = DEF_SERVER;
                        if (!s.startsWith("http")) {
                            s = "https://" + s;
                        }
                        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
                        prefs.edit()
                                .putString(K_SERVER, s)
                                .putString(K_SHARE, shr.getText().toString().trim())
                                .apply();
                        loadServer(true);
                    }
                })
                .setNeutralButton("清除记住的账号密码", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface dialog, int which) {
                        new CredBridge().clear();
                        Toast.makeText(MainActivity.this,
                                "已清除，下次登录需重新输入", Toast.LENGTH_SHORT).show();
                        loadServer(true);
                    }
                })
                .setNegativeButton("取消", null)
                .show();
    }

    private TextView lbl(String s) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextColor(Color.rgb(95, 110, 124));
        t.setTextSize(12);
        t.setPadding(0, dp(8), 0, dp(4));
        return t;
    }

    private int dp(int v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v,
                getResources().getDisplayMetrics());
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
            return;
        }
        super.onBackPressed();
    }
}
