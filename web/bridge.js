/* 网页版桥接：在浏览器里模拟 Capacitor 的 HduBridge。
 *
 * 原安卓版 app.js 只认 window.Capacitor.Plugins.HduBridge，不区分平台；
 * 这里用同名同签名的方法把调用转到本机后端 /api/*，所以前端逻辑一行不用改。
 */
(function () {
  'use strict';

  window.__HDU_WEB__ = true;
  var listeners = {};

  function api(path, method, body) {
    var opt = { method: method || 'GET', headers: {} };
    if (body !== undefined) {
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body);
    }
    return fetch(path, opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) {
          // 会话过期：直接回登录页，别让页面停在「刷新失败：未登录」
          if (r.status === 401 && path.indexOf('/api/auth/') !== 0) {
            if (location.pathname !== '/login') {
              var all = new URLSearchParams(location.search).get('all') === '1';
              location.replace(all ? '/login?all=1' : '/login');
            }
            throw new Error('登录已失效，请重新登录');
          }
          throw new Error((j && (j.error || j.message)) || ('HTTP ' + r.status));
        }
        return j;
      });
    });
  }

  function setMeta(t) {
    var el = document.getElementById('meta');
    if (el) el.textContent = t;
  }

  function isIOS() {
    return /iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  }

  function isStandalone() {
    return navigator.standalone === true ||
      (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
  }

  function b64ToBytes(text) {
    var pad = '='.repeat((4 - (text.length % 4)) % 4);
    var raw = atob((text + pad).replace(/-/g, '+').replace(/_/g, '/'));
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  var HduBridge = {
    /* 读缓存；首次打开没有缓存时自动抓一次（手机端等一会儿就有内容） */
    getArticles: function () {
      return api('/api/state').then(function (s) {
        if (s && (s.refreshFailed || (s.sourceIssues && s.sourceIssues.length) ||
                  (s.articles && s.articles.length))) return s;
        setMeta('首次加载，正在抓取官网…');
        return api('/api/refresh', 'POST').catch(function () { return s; });
      });
    },

    refresh: function () {
      return api('/api/refresh', 'POST');
    },

    getSources: function () { return api('/api/sources'); },
    addSource: function (d) { return api('/api/sources', 'POST', d); },
    removeSource: function (d) {
      return api('/api/sources?url=' + encodeURIComponent(d.url), 'DELETE');
    },

    getNotifySettings: function () { return api('/api/notify'); },
    setNotifySettings: function (o) { return api('/api/notify', 'POST', o); },

    /* 网页版没有系统级定时通知：app.js 已用 __HDU_WEB__ 隐藏该设置区 */
    testNotify: function () {
      return Promise.reject(new Error('网页版不支持系统通知'));
    },

    /* ---------- Web Push（iOS 16.4+ 主屏 Web App / 桌面 Chrome 等） ---------- */
    pushState: function () {
      var supported = ('serviceWorker' in navigator) &&
        ('PushManager' in window) && ('Notification' in window);
      var subP = ('serviceWorker' in navigator)
        ? navigator.serviceWorker.getRegistration().then(function (reg) {
            return reg ? reg.pushManager.getSubscription() : null;
          }).then(function (sub) { return !!sub; }).catch(function () { return false; })
        : Promise.resolve(false);
      return subP.then(function (subscribed) {
        return {
          supported: supported,
          standalone: isStandalone(),
          ios: isIOS(),
          permission: ('Notification' in window) ? Notification.permission : 'unsupported',
          subscribed: subscribed
        };
      });
    },

    enablePush: function () {
      if (!('Notification' in window)) {
        return Promise.reject(new Error('这个页面不支持通知：iOS 请先「添加到主屏幕」，再从主屏图标打开'));
      }
      if (isIOS() && !isStandalone()) {
        return Promise.reject(new Error('iOS 需要先「添加到主屏幕」，并从主屏图标打开后才有推送'));
      }
      // 权限请求必须在用户手势里同步发起，不能先 await 别的
      var permP = Notification.requestPermission();
      return Promise.resolve(permP).then(function (perm) {
        if (perm !== 'granted') {
          throw new Error('通知权限被拒绝，可在系统设置里重新允许');
        }
        return navigator.serviceWorker.ready;
      }).then(function (reg) {
        return api('/api/push/key').then(function (k) {
          return reg.pushManager.getSubscription().then(function (sub) {
            if (sub) return sub;
            return reg.pushManager.subscribe({
              userVisibleOnly: true,
              applicationServerKey: b64ToBytes(k.publicKey)
            });
          });
        });
      }).then(function (sub) {
        var j = sub.toJSON();
        j.ua = navigator.userAgent;
        return api('/api/push/subscribe', 'POST', j).then(function () {
          return { ok: true, endpoint: sub.endpoint };
        });
      });
    },

    disablePush: function () {
      if (!('serviceWorker' in navigator)) return Promise.resolve({ ok: true });
      return navigator.serviceWorker.getRegistration().then(function (reg) {
        return reg ? reg.pushManager.getSubscription() : null;
      }).then(function (sub) {
        if (!sub) return { ok: true };
        var endpoint = sub.endpoint;
        return sub.unsubscribe().then(function () {
          return api('/api/push/unsubscribe', 'POST', { endpoint: endpoint });
        }).then(function () { return { ok: true }; });
      });
    },

    testPush: function () {
      return api('/api/push/test', 'POST', {});
    },

    openLogin: function () {
      return Promise.reject(new Error(
        '网页版不需要登录：只要运行服务的电脑能访问 cs.hdu.edu.cn 即可（校内直连，或先在电脑上把 WebVPN cookie 填进 private_config.json）'
      ));
    },

    /* 原文交给后端代理：手机上没有 WebVPN 会话，后端取正文后回一个纯文本页 */
    openOriginal: function (d) {
      window.open('/original?url=' + encodeURIComponent(d.url), '_blank');
      return Promise.resolve();
    },

    addListener: function (ev, cb) { listeners[ev] = cb; },
    removeListener: function (ev) { delete listeners[ev]; },
    notifyListeners: function (ev, data) {
      if (typeof listeners[ev] === 'function') listeners[ev](data);
    }
  };

  window.Capacitor = { Plugins: { HduBridge: HduBridge } };

  /* Service Worker 只在安全上下文可用：localhost / https。
     手机用局域网 http 访问时不会注册，但「添加到主屏幕」仍然可用。 */
  var secure = location.protocol === 'https:' ||
    location.hostname === 'localhost' || location.hostname === '127.0.0.1';
  if ('serviceWorker' in navigator && secure) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('sw.js').catch(function () { /* 忽略 */ });
    });
  }
})();
