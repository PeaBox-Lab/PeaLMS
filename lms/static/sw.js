/* PeaLMS app-shell service worker (v0.8.0).
   Caches the static shell so the app opens offline; API and media traffic
   always goes to the network (learning evidence is never served stale).
   Queued offline actions live in localStorage and replay through the
   idempotent /sync/batch endpoint (see app.js). */
const CACHE = 'pealms-shell-v1';
const SHELL = ['/', '/index.html', '/styles.css', '/app.js'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

/* Background Sync (v0.9.0): when the browser fires the one-shot sync --
   e.g. after connectivity returns with the tab still open in the
   background -- ask any open page to replay its localStorage queue
   through /sync/batch (the page holds the session; the worker cannot
   authenticate API calls itself). */
self.addEventListener('sync', (event) => {
  if (event.tag !== 'pealms-sync') return;
  event.waitUntil(
    self.clients.matchAll({ includeUncontrolled: true }).then((clients) => {
      clients.forEach((client) => client.postMessage({ type: 'flush-sync' }));
    })
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/media/')) return;
  if (event.request.mode === 'navigate') {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put('/', copy));
          return response;
        })
        .catch(() => caches.match('/'))
    );
    return;
  }
  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request).then((response) => {
      const copy = response.clone();
      caches.open(CACHE).then((cache) => cache.put(event.request, copy));
      return response;
    }))
  );
});
