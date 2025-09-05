const CACHE_NAME = "agroconnect-cache-v1";

// cache important routes + static files
const urlsToCache = [
  "/",
  "/about",
  "/contact",
  "/crop-doctor",
  "/static/css/style.css",   // adjust to your css file
  "/static/js/app.js",       // adjust if you have custom js
  "/static/logo.png"         // app logo
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(urlsToCache))
  );
});

self.addEventListener("fetch", event => {
  event.respondWith(
    caches.match(event.request).then(response => {
      return response || fetch(event.request).catch(() =>
        new Response("⚠️ Offline: Content not available")
      );
    })
  );
});
