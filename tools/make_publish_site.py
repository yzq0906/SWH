# -*- coding: utf-8 -*-
"""从 payment_site/index.html 生成纯静态发布版官网。

- 下载列表、套餐、联系方式改为内嵌数据（静态托管无后端也能显示）
- 修复移动端导航（折叠菜单）
- 新增「常见问题」区（内容取自软件帮助文档）
- 去除所有对授权数据库的依赖，产物可安全公开托管
"""
import os

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJ, "payment_site", "index.html")
OUT_DIR = os.path.join(PROJ, "_publish_site")
OUT = os.path.join(OUT_DIR, "index.html")

with open(SRC, encoding="utf-8") as f:
    html = f.read()

# ---------- 1) 追加 CSS：移动端导航 + FAQ + 环境说明 ----------
extra_css = r"""
    /* ---------- 移动端导航（修复） ---------- */
    @media(max-width:760px){
      .nav-in{flex-wrap:wrap;padding:10px 16px;}
      .menu-btn{display:block;}
      .nav-links{display:none;width:100%;margin-left:0;flex-direction:column;
        align-items:stretch;gap:2px;padding:8px 0 2px;border-top:1px solid var(--line-2);}
      .nav-links.open{display:flex;}
      .nav-links a{text-align:center;padding:10px;}
      .hero{padding:52px 18px 46px;}
      .hero h1{font-size:30px;line-height:1.3;}
      .hero p.lead{font-size:15px;}
      .hero-meta{gap:10px 18px;font-size:12px;}
      .sec-head h2{font-size:25px;}
      section{padding:48px 0 8px;}
    }
    @media(max-width:400px){
      .hero h1{font-size:26px;}
      .hero-meta{gap:8px 14px;}
      .hero-actions .btn{padding:11px 20px;font-size:14px;}
    }
    /* ---------- 运行环境 ---------- */
    .env{display:flex;gap:12px;flex-wrap:wrap;justify-content:center;
      margin-top:22px;}
    .env span{background:var(--surface);border:1px solid var(--line);
      border-radius:20px;padding:6px 15px;font-size:12.5px;color:var(--ink-2);}
    .env b{color:var(--brand-d);}
    /* ---------- 常见问题 ---------- */
    .faq{background:var(--surface);border:1px solid var(--line);border-radius:12px;
      box-shadow:var(--shadow);overflow:hidden;}
    .faq details{border-bottom:1px solid var(--line-2);}
    .faq details:last-child{border-bottom:0;}
    .faq summary{cursor:pointer;padding:15px 56px 15px 20px;font-size:14.5px;
      font-weight:600;color:var(--ink);list-style:none;position:relative;user-select:none;}
    .faq summary::-webkit-details-marker{display:none;}
    .faq summary:after{content:"+";position:absolute;right:22px;top:12px;
      color:var(--brand);font-size:20px;font-weight:400;line-height:1;}
    .faq details[open] summary:after{content:"\2212";}
    .faq .ans{padding:0 20px 16px;font-size:13.5px;color:var(--ink-2);line-height:1.78;}
    .faq .ans b{color:var(--ink);}
"""
html = html.replace("  </style>", extra_css + "\n  </style>", 1)

# ---------- 2) 导航加「常见问题」 ----------
html = html.replace(
    '        <a href="#buy">授权</a>\n        <a class="nav-cta" href="#download">立即下载</a>',
    '        <a href="#buy">授权</a>\n        <a href="#faq">常见问题</a>\n'
    '        <a class="nav-cta" href="#download">立即下载</a>', 1)

# ---------- 3) 下载区下加运行环境条 ----------
html = html.replace(
    '      <div class="downloads" id="dlList">\n        <div class="dl-empty">正在加载下载列表…</div>\n      </div>\n    </section>',
    '      <div class="downloads" id="dlList"></div>\n'
    '      <div class="env">\n'
    '        <span><b>Windows 7</b> 及以上 · 64 位</span>\n'
    '        <span>单文件<b>免安装</b>，解压即用</span>\n'
    '        <span>需<b>联网</b>激活与校验授权</span>\n'
    '        <span>手机端为 <b>Android</b> 安装包</span>\n'
    '      </div>\n    </section>', 1)

# ---------- 4) 购买区之后插入 FAQ ----------
faq_items = [
    ("软件必须联网吗？",
     "必须联网。授权状态以服务器为准，右下角出现蓝色云端标识才表示已连上；"
     "未激活或过期时即使联网也只能看界面，导入与导出会被禁用。"),
    ("一张卡密可以绑几台电脑？",
     "一卡绑定一台电脑。有效期从<b>激活当天</b>开始计算，到期时间按服务器时钟计算，"
     "修改本机时间无效。套餐分三天、一周、一个月、一年与永久。"),
    ("支持哪些导出格式？",
     "DXF（AutoCAD 可编辑图元）、MapGIS 四文件（<b>.mpj + .wt + .wl + .wp</b>）、"
     "PDF、PNG，另有 Excel 模板导出。批量导出可按孔号分文件夹。"),
    ("Excel 模板的表头能改吗？",
     "不要改深蓝色的表头行。若导入时报「没读到分层数据」，多半是表头被改动；"
     "用软件里的「导出模板」重新生成一份，把数据复制过去即可。"),
    ("导出的 DXF 在 CAD 里字很小 / 很大？",
     "DXF 是 <b>1:1 真实尺寸（单位 mm）</b>，按 1:1 出图才对。在模型空间看着小，"
     "用 <b>Z → E</b> 缩放到范围即可，不要改缩放比例。"),
    ("图上少了某一层，或标高列是空的？",
     "层底深度若超过终孔深度，该层不画；图上不足 1mm 的薄层会自动省略文字只留花纹。"
     "标高列为空是因为没填「孔口标高 H」，填上后层底标高会自动算出。"),
    ("图纸很大，能分页查看吗？",
     "可以。预览按页显示，图面上方标注「第 X / N 页」，可输入页码或点翻页按钮；"
     "缩放、适应宽度与分页互不影响。"),
    ("能出 1:100 或 1:500 的图吗？",
     "可以。把「比例尺分母」改成 100 或 500 即可，列宽与表头不变，"
     "只是纵向每米的毫米数随之变化。"),
]
faq_html = ['    <!-- 常见问题 -->\n    <section id="faq">',
            '      <div class="sec-head"><div class="sec-tag">FAQ</div>',
            '        <h2>常见问题</h2><p>出图前后最容易遇到的几个问题</p></div>',
            '      <div class="faq">']
for q, a in faq_items:
    faq_html.append('        <details><summary>%s</summary><div class="ans">%s</div></details>' % (q, a))
faq_html.append('      </div>\n    </section>\n')
html = html.replace('  </div>\n\n  <footer class="foot">',
                    '  </div>\n\n' + ''.join(faq_html) + '\n  <footer class="foot">', 1)

# 页脚导航也加常见问题
html = html.replace('<a href="#download">下载</a><a href="#buy">授权</a><a href="#contact">联系</a>',
                    '<a href="#download">下载</a><a href="#buy">授权</a>'
                    '<a href="#faq">常见问题</a><a href="#contact">联系</a>', 1)

# ---------- 5) 替换整个 script 为纯静态版 ----------
new_script = r"""  <script>
  (function () {
    var $ = function(id){ return document.getElementById(id); };

    // 打包时就确定的数据（静态托管无需后端）
    var DOWNLOADS = [
      {kind:'main', name:'水文绘 主程序', desc:'Windows 单文件版，解压即用',
       file:'downloads/shuiwenhui.exe', size:40890000},
      {kind:'admin', name:'水文绘后台端（电脑）', desc:'授权管理：设备 / 卡密 / 日志',
       file:'downloads/admin-console.exe', size:19900000},
      {kind:'apk', name:'水文绘后台端（手机）', desc:'Android 安装包，随时管理授权',
       file:'downloads/admin-console.apk', size:152414},
      {kind:'doc', name:'水文绘 使用说明书', desc:'PDF 版，含功能说明与常见问题',
       file:'downloads/manual.pdf', size:3980000}
    ];
    var PLANS = [
      {plan:'三天', days:3, price:'9.90', name:'水文绘卡密 3 天'},
      {plan:'一周', days:7, price:'19.90', name:'水文绘卡密 1 周'},
      {plan:'一个月', days:30, price:'49.00', name:'水文绘卡密 1 个月'},
      {plan:'一年', days:365, price:'299.00', name:'水文绘卡密 1 年'},
      {plan:'永久', days:36500, price:'699.00', name:'水文绘卡密 永久'}
    ];
    var PHONE = '18087464520';
    var WECHAT = '18087464520（微信同号）';
    var PAY_NOTE = '卡密有效期自<b>激活当天</b>开始计算，<b>一卡绑定一台电脑</b>。'
                 + '永久卡一次激活长期有效。';

    function fmtBytes(n){
      var u=['B','KB','MB','GB'],i=0,x=Number(n);
      if(!x) return '';
      while(x>=1024 && i<u.length-1){ x/=1024; i++; }
      return (i===0?Math.round(x):x.toFixed(1))+' '+u[i];
    }
    function toast(t){
      var el=$('toast'); el.textContent=t; el.classList.add('show');
      clearTimeout(toast._t);
      toast._t=setTimeout(function(){ el.classList.remove('show'); },1800);
    }

    // 下载列表
    (function(){
      var colors={main:'#0d6e6e',admin:'#2f6fa8',apk:'#3c8c40',doc:'#b23a2e'};
      var glyph={main:'水',admin:'管',apk:'安',doc:'书'};
      $('dlList').innerHTML = DOWNLOADS.map(function(it){
        return '<div class="dl">'
          + '<div class="dl-ic" style="background:'+(colors[it.kind]||'#0d6e6e')+'">'
          + (glyph[it.kind]||'载')+'</div>'
          + '<div class="dl-main"><div class="dl-name">'+it.name+'</div>'
          + '<div class="dl-desc">'+it.desc+'</div>'
          + '<div class="dl-size">'+fmtBytes(it.size)+'</div></div>'
          + '<a class="dl-btn" href="'+it.file+'" download>&#8681; 下载</a></div>';
      }).join('');
    })();

    // 套餐表
    (function(){
      var DAYS={3:'3 天',7:'1 周',30:'1 个月',365:'1 年',36500:'长期有效'};
      $('planRows').innerHTML = PLANS.map(function(p){
        var perm=p.days>=36500;
        return '<tr'+(perm?" class='permanent'":"")+'>'
          + '<td class="plan-name">'+p.plan+(perm?"<span class='tag'>推荐</span>":"")
          + '<small>'+p.name+'</small></td>'
          + '<td>'+(DAYS[p.days]||(p.days+' 天'))+'</td>'
          + '<td class="plan-price"><span class="cur">\uffe5</span>'+p.price+'</td></tr>';
      }).join('');
      $('payNote').innerHTML = PAY_NOTE;
      $('phoneText').textContent = PHONE;
      $('phoneSub').textContent = WECHAT;
      $('btnCall').setAttribute('href','tel:'+PHONE);
    })();

    // 复制号码
    $('btnCopy').onclick=function(){
      var done=function(){ toast('号码已复制'); };
      function fallback(){
        var ta=document.createElement('textarea');
        ta.value=PHONE; document.body.appendChild(ta); ta.select();
        try{ document.execCommand('copy'); done(); }
        catch(e){ toast('请长按号码复制'); }
        document.body.removeChild(ta);
      }
      if(navigator.clipboard) navigator.clipboard.writeText(PHONE).then(done).catch(fallback);
      else fallback();
    };
    $('phoneText').onclick=function(){ window.location.href='tel:'+PHONE; };

    // 移动端菜单
    $('menuBtn').onclick=function(){
      $('navLinks').classList.toggle('open');
    };
    // 点击导航后收起菜单
    Array.prototype.forEach.call(document.querySelectorAll('.nav-links a'),function(a){
      a.addEventListener('click',function(){ $('navLinks').classList.remove('open'); });
    });
  })();
  </script>"""
start = html.index('  <script>')
end = html.index('  </script>', start) + len('  </script>')
html = html[:start] + new_script + html[end:]

# ---------- 6) 写出 ----------
os.makedirs(OUT_DIR, exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    f.write(html)
print("已生成:", OUT)
print("大小: %d 字节" % os.path.getsize(OUT))
