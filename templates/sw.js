// Daftar service worker: shows a real offline page and keeps static assets for repeat visits.
// Private areas (desk, accounts, admin, API, media) are never cached.
const VERSION = "{{ version }}";
const CACHE = `daftar-${VERSION}`;
const ASSETS = {{ assets|safe }};
const OFFLINE = {{ offline_urls|safe }};
const PRIVATE = {{ private|safe }};
const STATIC = "{{ static_url }}";
const HASHED = /\.[0-9a-f]{12}\.[a-z0-9]+$/;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll([...ASSETS, ...Object.values(OFFLINE)].map((url) => new Request(url, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key.startsWith("daftar-") && key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

function offlinePage(path) {
  const lang = Object.keys(OFFLINE).find((code) => code !== "en" && path.startsWith(`/${code}/`)) || "en";
  return caches.match(OFFLINE[lang]);
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Pages always come from the network; the cache only supplies the offline page when the network fails.
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => offlinePage(url.pathname)));
    return;
  }
  if (PRIVATE.some((prefix) => url.pathname.startsWith(prefix)) || !url.pathname.startsWith(STATIC)) return;

  // Fingerprinted files never change, so the cached copy is always right; others are refreshed from the network.
  if (HASHED.test(url.pathname)) {
    event.respondWith(
      caches.match(request).then((hit) => hit || fetch(request).then((response) => {
        if (response.ok) caches.open(CACHE).then((cache) => cache.put(request, response.clone()));
        return response;
      })),
    );
    return;
  }
  // Unversioned files keep their name when they change, so the HTTP cache must be revalidated every time.
  event.respondWith(
    fetch(request, { cache: "no-cache" })
      .then((response) => {
        if (response.ok) caches.open(CACHE).then((cache) => cache.put(request, response.clone()));
        return response;
      })
      .catch(() => caches.match(request)),
  );
});
