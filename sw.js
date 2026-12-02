/* W-BOT Hub lightweight offline app-shell Service Worker.
 * Strictly caches only static UI shell assets and NEVER caches /api/* responses.
 */
const CACHE_NAME = 'wbot-hub-shell-v1.0.2';
const SHELL_ASSETS = ['/', '/style.css', '/app.js', '/manifest.json', '/app-icon.svg'];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(SHELL_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys => Promise.all(
      keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k))
    )).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) return;
  event.respondWith(
    fetch(req).then(resp => {
      if (resp && resp.ok && SHELL_ASSETS.includes(url.pathname)) {
        const clone = resp.clone();
        caches.open(CACHE_NAME).then(cache => cache.put(req, clone)).catch(() => {});
      }
      return resp;
    }).catch(() => caches.match(req))
  );
});
