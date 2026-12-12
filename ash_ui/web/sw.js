const CACHE = 'ash-beta-shell-v4';
const SHELL = [
  '/',
  '/app.js',
  '/manifest.webmanifest',
  '/icon-192.png',
  '/icon-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  // Live data must never be served from a stale cache.
  if (url.pathname.startsWith('/api/')) return;

  if (url.pathname === '/app.js') {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (!response.ok) return response;
          // Serve the fresh response even when the cache write fails.
          return caches.open(CACHE)
            .then((cache) => cache.put(event.request, response.clone()))
            .catch(() => undefined)
            .then(() => response);
        })
        .catch(() => caches.match(event.request))
    );
    return;
  }

  if (event.request.mode === 'navigate') {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (!response.ok) return response;
          return caches.open(CACHE)
            .then((cache) => cache.put('/', response.clone()))
            .then(() => response);
        })
        .catch(() => caches.match('/'))
    );
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request))
  );
});
