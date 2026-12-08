/*
 * AURA HMS — Healthcare-Safe Progressive Web App Service Worker
 *
 * SECURITY GUARANTEE:
 * - Caches ONLY immutable static frontend shell assets (JS/CSS/icons/manifest).
 * - NEVER caches any /api/ endpoint, Supabase Auth/REST call, patient record,
 *   prescription, lab report, invoice, or authenticated JSON response.
 */

const CACHE_NAME = 'aura-hms-static-v1';
const STATIC_SHELL = [
  '/manifest.webmanifest',
  '/icon-192.png',
  '/icon-512.png',
  '/apple-touch-icon.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_SHELL)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);

  // STRICT HEALTHCARE PRIVACY GUARD:
  // Never cache API calls, backend routes, Supabase requests, or auth tokens
  if (
    url.pathname.startsWith('/api/') ||
    url.hostname.includes('supabase.co') ||
    url.hostname.includes('onrender.com') && url.pathname.startsWith('/api')
  ) {
    return;
  }

  // Only cache same-origin static bundled assets (/assets/, icons, manifest)
  const isStaticAsset =
    url.origin === self.location.origin &&
    (url.pathname.startsWith('/assets/') ||
      url.pathname.endsWith('.png') ||
      url.pathname.endsWith('.svg') ||
      url.pathname.endsWith('.webmanifest'));

  if (!isStaticAsset) return;

  event.respondWith(
    caches.match(req).then((cached) => {
      if (cached) return cached;
      return fetch(req).then((res) => {
        if (res && res.status === 200 && res.type === 'basic') {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone)).catch(() => {});
        }
        return res;
      });
    })
  );
});
