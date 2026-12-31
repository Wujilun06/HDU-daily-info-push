/* 离线壳缓存 + Web Push 接收。只在安全上下文（https / localhost）注册。
 *
 * 资源策略是「网络优先」：在线时永远拿服务器最新的文件，断网才回退到缓存。
 * 这样改了前端代码，手机上重新打开就是新版，不需要重新「添加到主屏幕」。
 */
const CACHE = 'hdu-web-v3';
const ASSETS = [
  '/',
  '/index.html',
  '/styles.css',
  '/app.js',
  '/bridge.js',
  '/manifest.webmanifest',
  '/icons/icon-192.png',
  '/icons/icon-512.png'
];

self.addEventListener('install', (e) => {
  e.waitUntil(
    caches.open(CACHE)
      .then((c) => c.addAll(ASSETS.map((path) => new Request(path, { redirect: 'error' }))))
      .then(() => self.skipWaiting())
      .catch(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith('hdu-web-') && k !== CACHE)
        .map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  // 仅缓存应用外壳。其他路径始终交由服务端判断权限，不回退到旧缓存。
  if (!ASSETS.includes(url.pathname)) return;

  e.respondWith(
    fetch(req).then((resp) => {
      if (resp && resp.ok && !resp.redirected) {
        const copy = resp.clone();
        caches.open(CACHE).then((c) => c.put(url.pathname, copy));
      }
      return resp;
    }).catch(async () => {
      const cache = await caches.open(CACHE);
      return (await cache.match(url.pathname)) || Response.error();
    })
  );
});

/* ---------- Web Push（iOS 16.4+ 主屏 Web App / Android Chrome 等） ---------- */
self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (err) {
    data = { title: 'HDU 信息整合', body: event.data ? event.data.text() : '有更新' };
  }
  const title = data.title || 'HDU 信息整合';
  const options = {
    body: data.body || '今日有新文章',
    icon: '/icons/icon-192.png',
    badge: '/icons/icon-192.png',
    tag: data.tag || 'hdu-daily',
    renotify: true,
    data: { url: data.url || '/' }
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = event.notification.data?.url === '/?all=1' ? '/?all=1' : '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(async (clients) => {
      for (const c of clients) {
        if (new URL(c.url).origin === self.location.origin && 'navigate' in c) {
          const opened = await c.navigate(target).catch(() => null);
          if (opened) return opened.focus();
        }
      }
      if (self.clients.openWindow) return self.clients.openWindow(target);
    })
  );
});
