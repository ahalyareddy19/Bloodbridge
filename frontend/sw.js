/* BloodBridge Service Worker: caches static app shell; NEVER caches /api or auth data */
const CACHE_NAME = "bloodbridge-shell-v1";
const STATIC_ASSETS = [
  "/",
  "/index.html",
  "/manifest.webmanifest",
  "/assets/icons/icon.svg",
  "/css/tokens.css",
  "/css/base.css",
  "/css/components.css",
  "/css/a11y.css",
  "/js/api.js",
  "/js/i18n.js",
  "/js/voice.js",
  "/js/a11y.js",
  "/js/auth.js",
  "/js/chatbot.js",
  "/js/realtime.js",
  "/js/bridge-tracker.js",
  "/js/blood-bag.js",
  "/locales/en.json",
  "/locales/te.json",
  "/locales/hi.json",
  "/locales/ta.json",
  "/locales/kn.json"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (
    event.request.method !== "GET" ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/socket.io")
  ) {
    return;
  }
  event.respondWith(
    fetch(event.request)
      .then((resp) => {
        if (resp.ok && url.origin === self.location.origin) {
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((c) => c.put(event.request, copy));
        }
        return resp;
      })
      .catch(() => caches.match(event.request).then((m) => m || caches.match("/index.html")))
  );
});
