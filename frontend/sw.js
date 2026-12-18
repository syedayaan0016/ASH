const CACHE = 'ash-beta-shell-v10';
const SHELL = [
  '/',
  '/js/theme-init.js',
  '/js/api.js',
  '/js/chat.js',
  '/js/app.js',
  '/css/theme.css',
  '/css/glass.css',
  '/css/responsive.css',
  '/css/components.css',
  '/manifest.json',
  '/assets/icons/icon-192.png',
  '/assets/icons/icon-512.png'
];

// F2 (SAGE): the shell HTML carries the live session token in a meta tag.
// Never persist it: replace its value with the placeholder before caching,
// so Cache Storage cannot leak the token after the tab closes.
function stripToken(response) {
  return response.text().then((text) => {
    const stripped = text.replace(
      /(<meta name="ash-token" content=")[^"]*(")/,
      '$1__ASH_TOKEN__$2'
    );
    const headers = new Headers(response.headers);
    headers.delete('content-encoding');
    headers.delete('content-length');
    return new Response(stripped, {
      status: response.status,
      statusText: response.statusText,
      headers,
    });
  });
}

function networkFirst(request) {
  return fetch(request)
    .then((response) => {
      if (!response.ok) return response;
      // Serve the fresh response even when the cache write fails.
      return caches.open(CACHE)
        .then((cache) => cache.put(request, response.clone()))
        .catch(() => undefined)
        .then(() => response);
    })
    .catch(() => caches.match(request));
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL.filter((path) => path !== '/')))
      .then(() => fetch('/').then((response) => {
        if (!response.ok) return undefined;
        return stripToken(response).then((clean) => caches.open(CACHE)
          .then((cache) => cache.put('/', clean)));
      }))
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

  // F1 (SAGE): every JS/CSS asset is network-first (cache fallback offline),
  // so security fixes in any of them reach installed clients immediately
  // instead of being pinned to the cache until a manual bump.
  if (url.pathname.startsWith('/js/') || url.pathname.startsWith('/css/')) {
    event.respondWith(networkFirst(event.request));
    return;
  }

  // F3 (SAGE): only the app shell itself is cached. Other same-origin
  // navigations (e.g. the Razorpay checkout at /pay/*) must never overwrite
  // the offline shell.
  if (event.request.mode === 'navigate'
      && (url.pathname === '/' || url.pathname === '/index.html')) {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (!response.ok) return response;
          return stripToken(response.clone())
            .then((clean) => caches.open(CACHE)
              .then((cache) => cache.put('/', clean))
              .catch(() => undefined)
              .then(() => response));
        })
        .catch(() => caches.match('/'))
    );
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request))
  );
});
