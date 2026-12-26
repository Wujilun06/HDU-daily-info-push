(function () {
  'use strict';
  var $ = function (s) { return document.querySelector(s); };
  var bridge = window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.HduBridge;
  // 网页版（web/ + bridge.js）：没有原生能力，通知 / 登录相关 UI 需要降级
  var WEB = window.__HDU_WEB__ === true;

  // 应用版本：安卓版与 android/app/build.gradle 的 versionName / versionCode 保持一致
  var APP_VERSION = WEB ? '1.0-web' : '1.0';
  var APP_BUILD = 1;

  var state = {
    articles: [], filter: 'all', site: 'all', kw: '', loggedIn: true, lastUpdate: '',
    dateFrom: '', dateTo: '', debug: false,
    notify: { enabled: true, hour: 9, minute: 0 },
    // 用户自定义数据源（[{name, url, vpn}]，与原生 hdu_prefs 里的 custom_sources 同步）
    sources: [],
    // 手动刷新后的结果提示（'新增 x 篇文章' / '当前已是最新信息'）；空串 = 常态显示「已登录」
    refreshNote: ''
  };

  // 自定义数据源的本地镜像（浏览器预览 / 原生不可用时兜底）
  var SRC_KEY = 'hdu_custom_sources';

  // 滚轮选择器常量：单项高度 / 时(0-23) / 分(0-59)
  var WHEEL_ITEM_H = 36;
  var WHEEL_HOURS = 24;
  var WHEEL_MINUTES = 60;
  var wheelPending = { hour: 9, minute: 0 };

  // ---------- 分类配色（按板块名固定；未知来源用哈希兜底，便于以后扩展新源） ----------
  var CAT_COLORS = {
    '通知公告': ['#fee2e2', '#b91c1c'],
    '学院新闻': ['#dbeafe', '#1d4ed8'],
    '本科教学': ['#dcfce7', '#15803d'],
    '研究生教育': ['#ede9fe', '#6d28d9'],
    '招生就业': ['#cffafe', '#0e7490'],
    '党建思政': ['#ffe4e6', '#be123c'],
    '科研信息': ['#e0e7ff', '#4338ca'],
    '学生工作': ['#ffedd5', '#c2410c']
  };
  var PALETTE = Object.keys(CAT_COLORS).map(function (k) { return CAT_COLORS[k]; });
  function catColor(name) {
    name = name || '';
    if (CAT_COLORS[name]) return CAT_COLORS[name];
    var h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % 100000;
    return PALETTE[h % PALETTE.length];
  }

  function esc(s) {
    return (s == null ? '' : String(s)).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // 复刻 HduFetcher.toWebvpn：校内 *.hdu.edu.cn -> Sangfor 主机改写式 WebVPN 代理。
  // 泛化到整个 hdu.edu.cn（不只是 cs.hdu.edu.cn），这样自定义的校内数据源文章链接
  // 在 App 内 WebView 打开时同样能复用已登录的 webvpn 会话；公网域名原样返回。
  function isHduHost(h) {
    return h === 'hdu.edu.cn' || (h.length > 12 && h.slice(-12) === '.hdu.edu.cn');
  }

  function toWebvpn(url) {
    try {
      var u = new URL(url);
      if (!isHduHost(u.hostname)) return url;
      var port = (u.port && u.port !== '') ? u.port : '443';
      var proxyHost = 'https-' + u.hostname.replace(/\./g, '-') + '-' + port + '.webvpn.hdu.edu.cn';
      var path = u.pathname || '/';
      var q = u.search || '';
      return 'https://' + proxyHost + path + q;
    } catch (e) {
      return url;
    }
  }

  function todayStr() {
    var d = new Date();
    return d.getFullYear() + '-' +
      ('0' + (d.getMonth() + 1)).slice(-2) + '-' +
      ('0' + d.getDate()).slice(-2);
  }

  function pad2(n) { return ('0' + n).slice(-2); }
  function hhmm(h, m) { return pad2(h) + ':' + pad2(m); }

  // ---------- 顶部元信息 ----------
  // 常态：`已登录 ｜ 更新于 …`
  // 手动点「刷新」后：左半段换成本次结果 —— `新增 3 篇文章 ｜ 更新于 …`
  //                  无新增时成 —— `当前已是最新信息 ｜ 更新于 …`
  // （登录失效优先级最高，此时整行只显示登录提示，见下方 loginBar）
  function setMeta() {
    if (!state.loggedIn) {
      $('#meta').textContent = '登录已失效，请重新登录';
    } else {
      var left = state.refreshNote || '已登录';
      $('#meta').textContent = left + ' ｜ 更新于 ' + (state.lastUpdate || '—');
    }
    $('#loginBar').style.display = state.loggedIn ? 'none' : 'flex';
    if (!$('#settingsPanel').hidden) renderSettings();
  }

  // ---------- 刷新结果统计（按 link 身份比对刷新前后的集合） ----------
  function artKey(a) { return (a && (a.link || a.title)) || ''; }

  function keySet(list) {
    var s = Object.create(null);
    (list || []).forEach(function (a) { var k = artKey(a); if (k) s[k] = 1; });
    return s;
  }

  /** 本次刷新「新增」的篇数 = 结果里、而刷新前本地没有的文章数 */
  function countNew(list, prevSet) {
    var n = 0;
    (list || []).forEach(function (a) {
      var k = artKey(a);
      if (k && !prevSet[k]) n++;
    });
    return n;
  }

  // ---------- 分类筛选胶囊 ----------
  // 两行：第一行「来源站点」（计算机学院 / 教务处），第二行「板块」随站点收窄。
  // 教务处和学院都有「通知公告」，单行筛选会撞名，所以拆成两级。
  function siteShort(name) {
    name = name || '';
    if (name.indexOf('计算机') >= 0) return '学院';
    if (name.indexOf('教务') >= 0) return '教务';
    return name.length > 4 ? name.slice(0, 4) : name;
  }

  function buildFilters() {
    var sites = {}, cats = {};
    state.articles.forEach(function (a) {
      var s = a.site || '其他';
      sites[s] = (sites[s] || 0) + 1;
      if (state.site === 'all' || s === state.site) {
        var c = a.source || a.category || '其他';
        cats[c] = (cats[c] || 0) + 1;
      }
    });

    // 第一行：来源
    var sh = '<button data-s="all" class="' + (state.site === 'all' ? 'active' : '') + '">全部来源</button>';
    Object.keys(sites).forEach(function (s) {
      sh += '<button data-s="' + esc(s) + '" class="' + (state.site === s ? 'active' : '') + '">' +
        esc(s) + '</button>';
    });
    $('#siteFilters').innerHTML = sh;
    Array.prototype.forEach.call($('#siteFilters').querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () {
        state.site = b.getAttribute('data-s');
        state.filter = 'all';
        buildFilters(); render();
      });
    });

    // 第二行：板块（计算机学院下多一个「教务处相关」= 学院转发的教务处通知）
    var hasJwc = state.site === '计算机学院' && state.articles.some(function (a) {
      return a.site === '计算机学院' && a.jwc_related === true;
    });
    var ch = '<button data-f="all" class="' + (state.filter === 'all' ? 'active' : '') + '">全部</button>';
    if (hasJwc) {
      ch += '<button data-f="__jwc__" class="' + (state.filter === '__jwc__' ? 'active' : '') +
        '">教务处相关</button>';
    }
    Object.keys(cats).forEach(function (c) {
      ch += '<button data-f="' + esc(c) + '" class="' + (state.filter === c ? 'active' : '') + '">' +
        esc(c) + '</button>';
    });
    $('#filters').innerHTML = ch;
    Array.prototype.forEach.call($('#filters').querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () {
        state.filter = b.getAttribute('data-f');
        buildFilters(); render();
      });
    });
  }

  // ---------- 日期范围 ----------
  // 唯一判定依据 = 文章的**发布日期 published**（和卡片上显示的日期完全一致）。
  // 不能再用「入库日」：列表页常年挂着几个月前的历史文章，按入库日筛会把老文
  // 全判成今天 —— 表现出来的症状就是「筛『今天』却冒出 3 月的文章」。
  // 原生侧已把 published 归一化为 yyyy-MM-dd；这里再截 10 位，兼容 'yyyy-MM-dd HH:mm'。
  function pubDate(a) {
    var d = (a.published || '').trim();
    if (d.length > 10) d = d.slice(0, 10);   // 兼容 'yyyy-MM-dd HH:mm'
    // 兜底补零：站点格式不统一（2026-3-2 / 2026.3.2 / 2026年3月2日），
    // 不补零直接比字符串时 '2026-3-2' 会因 '3' > '1' 被判成晚于 '2026-10-03'。
    var m = /^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})/.exec(d);
    if (!m) return d;
    return m[1] + '-' + ('0' + m[2]).slice(-2) + '-' + ('0' + m[3]).slice(-2);
  }

  function inDateRange(a) {
    if (!state.dateFrom && !state.dateTo) return true;
    var d = pubDate(a);
    if (!d) return false;   // 取不到发布日期的文章只在「全部」里出现，不冒充今天
    if (state.dateFrom && d < state.dateFrom) return false;
    if (state.dateTo && d > state.dateTo) return false;
    return true;
  }

  function syncDateInputs() {
    $('#dateFrom').value = state.dateFrom || '';
    $('#dateTo').value = state.dateTo || '';
    // 快捷按钮选中态：默认（打开即）为「今天」，即只看今日新增
    var bt = $('#dateToday'), ba = $('#dateAll');
    if (bt) bt.classList.toggle('active', isTodayRange());
    if (ba) ba.classList.toggle('active', !state.dateFrom && !state.dateTo);
  }

  function setRange(from, to) {
    state.dateFrom = from || '';
    state.dateTo = to || '';
    syncDateInputs();
    render();
  }

  function isTodayRange() {
    var t = todayStr();
    return state.dateFrom === t && state.dateTo === t;
  }

  // ---------- 列表可见集（含日期筛选 + 按发布日从近到远排序） ----------
  function visible() {
    var list = state.articles.filter(function (a) {
      var f = state.filter === 'all' ||
        (state.filter === '__jwc__'
          ? a.jwc_related === true
          : (a.source || a.category) === state.filter);
      var s = state.site === 'all' || (a.site || '') === state.site;
      var k = !state.kw || (a.title || '').indexOf(state.kw) >= 0 || (a.summary || '').indexOf(state.kw) >= 0;
      return f && s && k && inDateRange(a);
    });
    list.sort(function (x, y) {
      var ax = pubDate(x), ay = pubDate(y);
      if (ax === ay) return 0;
      if (!ax) return 1;   // 无日期的排到最后
      if (!ay) return -1;
      return ax < ay ? 1 : -1; // published 降序：发布更新的排在更上面
    });
    return list;
  }

  // ---------- 渲染 ----------
  function render() {
    var list = visible();
    var main = $('#list');
    if (!list.length) {
      var today = isTodayRange();
      main.innerHTML = '<div class="empty">' + (today ? '今天暂无新文章' : '当前条件下暂无文章') +
        (today ? '<br><button id="showAll">查看全部文章</button>' : '') +
        (bridge ? '<br><button id="retry">手动刷新</button>' : '') + '</div>';
      var sa = $('#showAll'); if (sa) sa.addEventListener('click', function () { setRange('', ''); });
      // 空列表里的「手动刷新」同属用户主动行为，同样报告本次结果
      var r = $('#retry'); if (r) r.addEventListener('click', function () { doRefresh(true); });
      return;
    }
    main.innerHTML = list.map(function (a, i) {
      var src = a.source || a.category || '';
      // 混在一起时用「学院·通知公告 / 教务·考试管理」区分来源；站点和板块同名时只显示一次
      var tag = (a.site && a.site !== src ? siteShort(a.site) + '·' : '') + src;
      var c = catColor(src);
      return '<article class="card" data-i="' + i + '">' +
        '<div class="chead"><div class="ctitle">' + esc(a.title) + '</div></div>' +
        '<div class="csub">' +
        '<span class="ctag" style="background:' + c[0] + ';color:' + c[1] + '">' + esc(tag) + '</span>' +
        (a.jwc_related ? '<span class="jwcdot" title="学院转发的教务处通知">转</span>' : '') +
        '<span class="date">' + esc(a.published || '') + '</span>' +
        '</div>' +
        '<div class="cdetail"><p>' + esc(a.summary || '') + '</p>' +
        '<a class="orig" href="' + esc(toWebvpn(a.link)) + '" target="_blank" rel="noopener">前往原文</a></div>' +
        '</article>';
    }).join('');
    Array.prototype.forEach.call(main.querySelectorAll('.card'), function (c) {
      c.querySelector('.chead').addEventListener('click', function () { c.classList.toggle('open'); });
    });
  }

  // ---------- 数据注入 ----------
  function applyData(res) {
    if (!res) return;
    state.articles = res.articles || [];
    state.loggedIn = res.loggedIn !== false;
    state.lastUpdate = res.lastUpdate || '';
    state.debug = res.debug === true;
    setMeta(); buildFilters(); render();
  }

  function showLogin() { state.loggedIn = false; setMeta(); }

  // ---------- 设置面板 ----------
  function renderSettings() {
    // 网页版没有 WebVPN 会话概念：抓取由后端完成，标题改成「后端状态」
    if (WEB) {
      var vt = $('#vpnTitle');
      if (vt) vt.textContent = '后端状态';
    }
    // 1) 数据源连通情况（按 site 聚合；自定义源即便还没抓到文章也要出现）
    var sites = {};
    (state.articles || []).forEach(function (a) {
      var name = a.site || a.source || '未知来源';
      if (!sites[name]) sites[name] = { count: 0, latest: '' };
      sites[name].count++;
      var d = a.published || '';
      if (d > sites[name].latest) sites[name].latest = d;
    });
    (state.sources || []).forEach(function (s) {
      if (!sites[s.name]) sites[s.name] = { count: 0, latest: '' };
      sites[s.name].custom = true;
      sites[s.name].url = s.url;
    });
    var names = Object.keys(sites);
    var html = '';
    if (!names.length) {
      html = '<div class="prow"><span class="dot warn"></span><div class="pinfo">' +
        '<b>暂无数据</b><small>点右上角「刷新」抓取，或点下方「+」新增数据源</small></div></div>';
    } else {
      names.forEach(function (n) {
        var it = sites[n];
        // 连通 = 已登录且确实抓到了文章；自定义源尚未抓到文章时显示「待抓取」
        var ok = state.loggedIn && it.count > 0;
        var pill = !state.loggedIn ? '待登录' : (it.count > 0 ? '连通' : '待抓取');
        html += '<div class="prow">' +
          '<span class="dot ' + (ok ? 'ok' : 'warn') + '"></span>' +
          '<div class="pinfo"><b>' + esc(n) + '</b><small>' +
          (it.count > 0 ? it.count + ' 篇' : '尚未抓到文章') +
          (it.latest ? ' · 最近 ' + esc(it.latest) : '') + '</small></div>' +
          (it.custom ? '<button class="delbtn" type="button" data-url="' + esc(it.url) +
            '" title="移除该数据源">✕</button>' : '') +
          '<span class="pill ' + (ok ? 'ok' : 'warn') + '">' + pill + '</span>' +
          '</div>';
      });
    }
    $('#srcList').innerHTML = html;
    Array.prototype.forEach.call($('#srcList').querySelectorAll('.delbtn'), function (b) {
      b.onclick = function () { removeSource(b.getAttribute('data-url')); };
    });

    // 2) WebVPN 登录状态
    if (WEB) {
      $('#vpnRow').innerHTML =
        '<div class="prow"><span class="dot ok"></span><div class="pinfo"><b>后端正常</b>' +
        '<small>抓取由运行本页的电脑完成（' + esc(state.lastUpdate || '—') + '）</small></div></div>';
    } else if (state.loggedIn) {
      $('#vpnRow').innerHTML =
        '<div class="prow"><span class="dot ok"></span><div class="pinfo"><b>已登录</b>' +
        '<small>WebVPN 会话有效（' + esc(state.lastUpdate || '—') + '）</small></div></div>';
    } else {
      $('#vpnRow').innerHTML =
        '<div class="prow"><span class="dot warn"></span><div class="pinfo"><b>未登录</b>' +
        '<small>会话已失效，抓取已暂停</small></div>' +
        '<button id="vpnLogin" class="lbtn">去登录</button></div>';
      var vl = $('#vpnLogin');
      if (vl) vl.addEventListener('click', function () { closeSettings(); doLogin(); });
    }

    // 3) 关于
    $('#aboutRow').innerHTML =
      '<div class="prow"><div class="pinfo"><b>应用版本</b><small>v' + APP_VERSION + ' (build ' + APP_BUILD + ')</small></div></div>' +
      '<div class="prow"><div class="pinfo"><b>数据来源</b><small>杭电计算机学院官网 · 教务处' +
      (WEB ? ' · 本机后端抓取' : ' · WebVPN 代理') +
      (state.sources.length ? ' · 自定义 ' + state.sources.length + ' 个' : '') + '</small></div></div>' +
      '<div class="prow"><div class="pinfo"><b>' + (WEB ? '运行方式' : '包名') + '</b><small>' +
      (WEB ? '网页版（PWA）' : 'com.hdu.digest') + '</small></div></div>';

    // 4) 调试工具（仅 debug 版本显示）：测试本地通知能力
    var dbg = state.debug === true;
    $('#debugSec').style.display = dbg ? 'block' : 'none';
    if (dbg) {
      var tn = $('#testNotify');
      tn.onclick = scheduleTestNotify; // 用 onclick 避免重复绑定（renderSettings 会多次触发）
    }

    // 5) 通知设置（正式版也显示）
    renderNotify();
  }

  /** 计算今日各来源文章数量，并调度 10 秒后的本地通知（debug 版专用） */
  function scheduleTestNotify() {
    if (!bridge || !bridge.testNotify) return;
    var today = todayStr();
    var counts = {};
    state.articles.forEach(function (a) {
      if (pubDate(a) !== today) return;   // 口径与列表一致：按发布日期
      var src = a.source || a.category || '其他';
      counts[src] = (counts[src] || 0) + 1;
    });
    var arr = Object.keys(counts).map(function (k) {
      return { source: k, count: counts[k] };
    });
    var tn = $('#testNotify');
    bridge.testNotify({ data: JSON.stringify(arr) }).then(function () {
      if (tn) { tn.textContent = '已安排（10秒）'; tn.disabled = true; }
      setTimeout(function () { if (tn) { tn.textContent = '测试通知'; tn.disabled = false; } }, 11000);
    }).catch(function (e) {
      alert('测试通知调度失败：' + (e && e.message ? e.message : e));
      if (tn) tn.disabled = false;
    });
  }

  function openSettings() { renderSettings(); $('#settingsPanel').hidden = false; }
  function closeSettings() { $('#settingsPanel').hidden = true; }

  // ---------- 数据源管理：新增 / 移除 ----------
  // 一个「数据源」在设备端 = 一个列表页 URL（可选经 WebVPN 代理）。
  // 因此建立一个新数据源只需要用户提供三样东西：名称、列表页网址、是否校内站点。
  var srcVpn = true;   // 弹窗内当前选中的访问方式

  function loadLocalSources() {
    try { return JSON.parse(localStorage.getItem(SRC_KEY) || '[]') || []; } catch (e) { return []; }
  }

  function saveLocalSources(list) {
    try { localStorage.setItem(SRC_KEY, JSON.stringify(list || [])); } catch (e) {}
  }

  /** 启动时读取已保存的自定义数据源（优先原生，兜底本地镜像） */
  function loadSources() {
    if (bridge && bridge.getSources) {
      bridge.getSources().then(function (r) {
        if (r && r.sources) {
          state.sources = r.sources;
          saveLocalSources(state.sources);
          if (!$('#settingsPanel').hidden) renderSettings();
        }
      }).catch(function () { state.sources = loadLocalSources(); });
    } else {
      state.sources = loadLocalSources();
    }
  }

  function setSrcVpn(v) {
    srcVpn = !!v;
    Array.prototype.forEach.call($('#srcVpn').querySelectorAll('button'), function (b) {
      b.classList.toggle('active', (b.getAttribute('data-v') === '1') === srcVpn);
    });
  }

  function openSrcModal() {
    $('#srcName').value = '';
    $('#srcUrl').value = '';
    setSrcVpn(true);
    $('#srcErr').textContent = '';
    $('#srcModal').hidden = false;
    setTimeout(function () { try { $('#srcName').focus(); } catch (e) {} }, 30);
  }

  function closeSrcModal() { $('#srcModal').hidden = true; }

  /** 校验并保存新数据源；保存成功后立刻刷新一次，让新源尽快出现在数据源列表里 */
  function confirmSrc() {
    var name = ($('#srcName').value || '').trim();
    var url = ($('#srcUrl').value || '').trim();
    var err = $('#srcErr');
    if (!name) { err.textContent = '请填写数据源名称'; return; }
    if (!/^https?:\/\//i.test(url)) { err.textContent = '请填写以 http:// 或 https:// 开头的列表页网址'; return; }
    if (state.sources.some(function (s) { return s.name === name; })) {
      err.textContent = '已存在同名数据源'; return;
    }
    if (state.sources.some(function (s) { return s.url === url; })) {
      err.textContent = '该网址已添加过'; return;
    }
    var def = { name: name, url: url, vpn: srcVpn };
    state.sources.push(def);
    saveLocalSources(state.sources);
    if (bridge && bridge.addSource) {
      bridge.addSource(def).then(function (r) {
        if (r && r.sources) { state.sources = r.sources; saveLocalSources(state.sources); }
        finishAddSource();
      }).catch(function (e) {
        state.sources = state.sources.filter(function (s) { return s.url !== def.url; });
        saveLocalSources(state.sources);
        err.textContent = '保存失败：' + (e && e.message ? e.message : e);
      });
    } else {
      finishAddSource();
    }
  }

  function finishAddSource() {
    closeSrcModal();
    renderSettings();
    if (bridge) doRefresh(true);   // 立即抓一次新源（顶部会回执「新增 x 篇文章」）
  }

  function removeSource(url) {
    if (!url) return;
    var def = state.sources.filter(function (s) { return s.url === url; })[0];
    var label = def ? def.name : url;
    if (!window.confirm('移除数据源「' + label + '」？已抓到的文章会一并从列表移除。')) return;
    state.sources = state.sources.filter(function (s) { return s.url !== url; });
    // 连同该源已抓到的文章一起从本地列表移除，避免剩下一行无法再操作的「连通」记录
    // （下一次抓取原生侧也不会再返回它，口径一致）
    state.articles = state.articles.filter(function (a) {
      return (a.site || '') !== label && (a.source || '') !== label;
    });
    saveLocalSources(state.sources);
    if (bridge && bridge.removeSource) bridge.removeSource({ url: url }).catch(function () {});
    renderSettings(); buildFilters(); render();
  }

  function wireSrcModal() {
    var add = $('#addSrc');
    if (add) add.addEventListener('click', openSrcModal);
    var ok = $('#srcOk');
    if (ok) ok.addEventListener('click', confirmSrc);
    var cancel = $('#srcCancel');
    if (cancel) cancel.addEventListener('click', closeSrcModal);
    var mask = $('#srcModalMask');
    if (mask) mask.addEventListener('click', closeSrcModal);
    var seg = $('#srcVpn');
    if (seg) {
      Array.prototype.forEach.call(seg.querySelectorAll('button'), function (b) {
        b.addEventListener('click', function () { setSrcVpn(b.getAttribute('data-v') === '1'); });
      });
    }
    // 输入框里回车 = 保存
    ['#srcName', '#srcUrl'].forEach(function (sel) {
      var el = $(sel);
      if (el) el.addEventListener('keydown', function (e) { if (e.key === 'Enter') confirmSrc(); });
    });
  }

  // ---------- 通知设置（开关 + 时分滚轮） ----------
  function buildWheel(el, count) {
    var html = '';
    for (var i = 0; i < count; i++) {
      html += '<div class="wheel-item" data-v="' + i + '">' + pad2(i) + '</div>';
    }
    el.innerHTML = html;
  }

  function wheelIndex(el) {
    var n = el.children.length;
    if (!n) return 0;
    var i = Math.round(el.scrollTop / WHEEL_ITEM_H);
    return Math.max(0, Math.min(n - 1, i));
  }

  function syncWheelSel(el) {
    var idx = wheelIndex(el);
    for (var i = 0; i < el.children.length; i++) {
      el.children[i].classList.toggle('sel', i === idx);
    }
  }

  function renderNotify() {
    var on = state.notify.enabled === true;
    var tg = $('#notifyToggle');
    if (tg) tg.checked = on;
    // 关闭时：时间行**保留但整行置灰**（不再隐藏），时间胶囊 disabled 不可点
    var row = $('#notifTimeRow');
    if (row) {
      row.hidden = false;
      row.classList.toggle('disabled', !on);
    }
    var chip = $('#notifTime');
    if (chip) {
      chip.textContent = hhmm(state.notify.hour, state.notify.minute);
      chip.disabled = !on;
    }
    if (!on) closeWheel();
    // 页脚：左侧固定应用名；右侧「· 每日 HH:mm 自动推送」在关闭时整段隐藏
    var fl = $('#footLeft'), fr = $('#footRight');
    if (fl) fl.textContent = 'HDU信息整合';
    if (fr) {
      fr.textContent = ' · 每日 ' + hhmm(state.notify.hour, state.notify.minute) +
        (WEB ? ' 推送' : ' 自动推送');
      fr.hidden = !on;
    }
  }

  function openWheel() {
    wheelPending.hour = state.notify.hour;
    wheelPending.minute = state.notify.minute;
    var pop = $('#wheelPop');
    pop.hidden = false;
    var wh = $('#wheelHour'), wm = $('#wheelMinute');
    // 需在弹层可见、布局完成后才能正确定位滚动位置
    setTimeout(function () {
      wh.scrollTop = wheelPending.hour * WHEEL_ITEM_H;
      wm.scrollTop = wheelPending.minute * WHEEL_ITEM_H;
      syncWheelSel(wh); syncWheelSel(wm);
    }, 0);
  }

  function closeWheel() {
    var pop = $('#wheelPop');
    if (pop) pop.hidden = true;
  }

  function confirmWheel() {
    state.notify.hour = wheelIndex($('#wheelHour'));
    state.notify.minute = wheelIndex($('#wheelMinute'));
    closeWheel();
    renderNotify();
    saveNotify();
  }

  function saveNotify() {
    if (!bridge || !bridge.setNotifySettings) return;
    bridge.setNotifySettings({
      enabled: state.notify.enabled,
      hour: state.notify.hour,
      minute: state.notify.minute
    }).catch(function (e) {
      $('#meta').textContent = '通知设置保存失败：' + (e && e.message ? e.message : e);
    });
  }

  function wireNotify() {
    var tg = $('#notifyToggle');
    if (tg) {
      tg.addEventListener('change', function () {
        if (WEB) {
          // 网页版：开关 = 订阅 Web Push。iOS 必须在主屏 Web App 里、用户手势中申请权限
          if (tg.checked) {
            tg.disabled = true;
            bridge.enablePush().then(function () {
              state.notify.enabled = true;
              renderNotify();
              openWheel();
              saveNotify();
              showPushHint('已开启每日推送（' + hhmm(state.notify.hour, state.notify.minute) + '）');
            }).catch(function (e) {
              tg.checked = false;
              state.notify.enabled = false;
              renderNotify();
              showPushHint('开启失败：' + (e && e.message ? e.message : e));
            }).then(function () {
              tg.disabled = false;
              refreshPushHint();
            });
          } else {
            state.notify.enabled = false;
            renderNotify();
            saveNotify();
            if (bridge.disablePush) bridge.disablePush().catch(function () {});
            refreshPushHint();
          }
          return;
        }
        state.notify.enabled = tg.checked;
        renderNotify();
        if (tg.checked) openWheel();   // 开启即弹出时间框（滚轮）
        saveNotify();
      });
    }
    var chip = $('#notifTime');
    if (chip) {
      chip.addEventListener('click', function () {
        if (chip.disabled) return;      // 每日通知关闭时不可改时间
        if ($('#wheelPop').hidden) openWheel(); else closeWheel();
      });
    }
    var ok = $('#wheelOk');
    if (ok) ok.addEventListener('click', confirmWheel);
    var cancel = $('#wheelCancel');
    if (cancel) cancel.addEventListener('click', closeWheel);

    ['#wheelHour', '#wheelMinute'].forEach(function (sel) {
      var el = $(sel);
      if (!el) return;
      buildWheel(el, sel === '#wheelHour' ? WHEEL_HOURS : WHEEL_MINUTES);
      var t = null;
      el.addEventListener('scroll', function () {
        if (t) clearTimeout(t);
        t = setTimeout(function () { syncWheelSel(el); }, 60);
      });
    });
  }

  // ---------- 网页版推送状态提示 ----------
  function showPushHint(text) {
    var el = $('#pushHint');
    if (!el) return;
    el.hidden = false;
    el.textContent = text;
  }

  function refreshPushHint() {
    if (!WEB || !bridge || !bridge.pushState) return;
    bridge.pushState().then(function (s) {
      if (!s.supported) {
        showPushHint(s.ios
          ? 'iOS 需要「添加到主屏幕」并从主屏图标打开；iOS 16.4 以上才支持通知'
          : '当前浏览器不支持 Web Push');
      } else if (s.ios && !s.standalone) {
        showPushHint('iOS：先在 Safari 里「添加到主屏幕」，再从主屏图标打开本页来开启推送');
      } else if (s.permission === 'denied') {
        showPushHint('通知权限被拒绝：去 系统设置 → 通知 里允许本应用');
      } else if (s.subscribed) {
        showPushHint('本设备已订阅每日推送');
      } else {
        showPushHint('打开开关后会请求通知权限');
      }
    }).catch(function () {});
  }

  function wirePushTest() {
    var btn = $('#pushTest');
    if (!btn) return;
    btn.addEventListener('click', function () {
      btn.disabled = true;
      bridge.testPush().then(function (r) {
        showPushHint('已发送：' + (r.ok || 0) + ' 个设备成功' +
          ((r.failed || 0) ? '，' + r.failed + ' 个失败' : ''));
      }).catch(function (e) {
        showPushHint('发送失败：' + (e && e.message ? e.message : e));
      }).then(function () { btn.disabled = false; });
    });
  }

  // ---------- 动作 ----------
  /**
   * 刷新结果统一落盘：写数据 + 决定顶部左侧文案。
   * @param {object}  res    原生/兜底返回的 {articles, loggedIn, lastUpdate, needLogin?}
   * @param {boolean} manual 是否为用户手动刷新（手动才显示结果文案，自动刷新只更新数据）
   * @param {object}  prev   刷新前的文章身份快照（keySet 结果）
   */
  function applyRefreshResult(res, manual, prev) {
    if (res && res.needLogin) { state.refreshNote = ''; showLogin(); return; }
    applyData(res);
    if (manual) {
      var n = countNew(res && res.articles, prev);
      state.refreshNote = n > 0 ? ('新增 ' + n + ' 篇文章') : '当前已是最新信息';
    } else {
      // 自动刷新（切回前台 / 登录后补抓）不报告新增，同时把上次的手动结果复位成「已登录」
      state.refreshNote = '';
    }
    setMeta();
  }

  /**
   * @param {boolean} [announce] true = 用户手动点刷新：结束后在顶部显示本次结果
   *                             （新增 x 篇文章 / 当前已是最新信息）
   *                             缺省 = 静默刷新（切回前台、登录后自动补抓）：只更新数据，不改文案
   */
  function doRefresh(announce) {
    var manual = announce === true;
    var prev = keySet(state.articles);   // 必须在 refresh 之前取快照（原生会反推新列表）
    if (!bridge) { loadFallback(manual, prev); return; }
    if (manual) {
      state.refreshNote = '';
      $('#meta').textContent = '刷新中…';
    }
    bridge.refresh().then(function (res) {
      applyRefreshResult(res, manual, prev);
    }).catch(function (e) {
      state.refreshNote = '';
      $('#meta').textContent = '刷新失败：' + (e && e.message ? e.message : e);
    });
  }

  function doLogin() {
    if (!bridge) return;
    bridge.openLogin().then(function () {
      // native will notify loginState after success; trigger a refresh too
      doRefresh();
    }).catch(function (e) {
      $('#meta').textContent = '登录失败：' + (e && e.message ? e.message : e);
    });
  }

  function loadFallback(manual, prev) {
    fetch('articles.json').then(function (r) { return r.json(); }).then(function (arr) {
      applyRefreshResult({ articles: arr, loggedIn: true, lastUpdate: '（本地预览）' }, manual, prev);
    }).catch(function () { applyData({ articles: [] }); });
  }

  // ---------- 初始化 ----------
  function init() {
    // 默认日期范围 = 今天
    state.dateFrom = todayStr();
    state.dateTo = todayStr();
    syncDateInputs();

    // 手动刷新：报告本次抓取结果（新增 x 篇 / 已是最新）
    $('#refresh').addEventListener('click', function () { doRefresh(true); });
    $('#login').addEventListener('click', doLogin);
    $('#search').addEventListener('input', function (e) { state.kw = e.target.value.trim(); render(); });

    // 日期筛选
    $('#dateFrom').addEventListener('change', function (e) {
      state.dateFrom = e.target.value;
      if (state.dateFrom && state.dateTo && state.dateFrom > state.dateTo) state.dateTo = state.dateFrom;
      syncDateInputs(); render();
    });
    $('#dateTo').addEventListener('change', function (e) {
      state.dateTo = e.target.value;
      if (state.dateFrom && state.dateTo && state.dateFrom > state.dateTo) state.dateFrom = state.dateTo;
      syncDateInputs(); render();
    });
    $('#dateToday').addEventListener('click', function () { setRange(todayStr(), todayStr()); });
    $('#dateAll').addEventListener('click', function () { setRange('', ''); });

    // 设置面板
    $('#settings').addEventListener('click', openSettings);
    $('#panelClose').addEventListener('click', closeSettings);
    $('#panelMask').addEventListener('click', closeSettings);

    // 数据源管理（新增 / 移除）
    wireSrcModal();
    loadSources();

    // 通知设置：安卓版走 WorkManager，网页版走 Web Push
    if (WEB) {
      wireNotify();
      wirePushTest();
      refreshPushHint();
      bridge.getNotifySettings().then(function (s) {
        if (!s) return;
        state.notify.enabled = s.enabled === true;
        state.notify.hour = (typeof s.hour === 'number') ? s.hour : 9;
        state.notify.minute = (typeof s.minute === 'number') ? s.minute : 0;
        renderNotify();
        refreshPushHint();
      }).catch(function () {});
    } else {
      wireNotify();
      if (bridge && bridge.getNotifySettings) {
        bridge.getNotifySettings().then(function (s) {
          if (!s) return;
          state.notify.enabled = s.enabled !== false;
          state.notify.hour = (typeof s.hour === 'number') ? s.hour : 9;
          state.notify.minute = (typeof s.minute === 'number') ? s.minute : 0;
          renderNotify();
        }).catch(function () {});
      } else {
        renderNotify();
      }
    }

    if (bridge) {
      // native -> JS push channels
      if (bridge.addListener) {
        bridge.addListener('articles', function (e) { applyData(e); });
        bridge.addListener('loginState', function (e) { if (e && e.loggedIn === false) showLogin(); });
      }
      bridge.getArticles().then(applyData).catch(function () { setMeta(); });
    } else {
      loadFallback();
    }

    // 系统级保活：App 切回前台（点开/从后台返回）即静默刷新一次
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden && bridge) doRefresh();
    });
    window.addEventListener('focus', function () { if (bridge) doRefresh(); });

    // 前往原文：URL 已改写为 WebVPN 代理形式；在 App 内 WebView 打开以复用已登录的 webvpn cookie
    document.addEventListener('click', function (e) {
      var t = e.target;
      var a = t && t.closest ? t.closest('.orig') : null;
      if (!a) return;
      var href = a.getAttribute('href');
      if (!href) return;
      if (bridge && bridge.openOriginal) {
        e.preventDefault();
        bridge.openOriginal({ url: href });
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else { init(); }
})();
