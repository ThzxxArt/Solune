// Solune PWA service worker: caches the app shell (hashed assets) for fast repeat visits.
// API responses and media streams are never cached here. Works under sub-path deployments by
// deriving the public base from the registration scope (e.g. /solune/).
const CACHE = 'solune-shell-v0.1.19'
const BASE = new URL(self.registration.scope).pathname.replace(/\/$/, '')

self.addEventListener('install', (event) => {
  self.skipWaiting()
  event.waitUntil(
    caches
      .open(CACHE)
      // Cache the app shell and manifest independently so one failed request never drops the offline page.
      .then((cache) => Promise.all([cache.add(`${BASE}/`).catch(() => undefined), cache.add(`${BASE}/manifest.webmanifest`).catch(() => undefined)]))
      .catch(() => undefined),
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', (event) => {
  const request = event.request
  if (request.method !== 'GET') return
  const url = new URL(request.url)
  if (url.origin !== self.location.origin) return
  if (!url.pathname.startsWith(`${BASE}/`) && url.pathname !== `${BASE}`) return
  const rest = url.pathname.slice(BASE.length) || '/'
  if (rest.startsWith('/api/') || rest.startsWith('/admin')) return
  if (rest.startsWith('/assets/')) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) return cached
        return fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone()
            caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => undefined)
          }
          return response
        })
      }),
    )
    return
  }
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          // Never overwrite the offline shell with a 4xx/5xx or non-HTML proxy error page.
          const contentType = response.headers.get('content-type') || ''
          if (response.ok && response.type === 'basic' && contentType.toLowerCase().includes('text/html')) {
            const copy = response.clone()
            caches.open(CACHE).then((cache) => cache.put(`${BASE}/`, copy)).catch(() => undefined)
          }
          return response
        })
        .catch(() => caches.match(`${BASE}/`).then((cached) => cached || Response.error())),
    )
  }
})
