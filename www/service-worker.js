// WOSB Vault — Service Worker для PWA (оффлайн-оболочка + установка)
const CACHE_NAME = "wosb-vault-v3";
const STATIC_ASSETS = [
  "/",
  "/index.html",
  "/mobile.js",
  "/manifest.json",
  "/icon-192.png",
  "/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      Promise.all(
        STATIC_ASSETS.map((url) =>
          cache.add(url).catch((err) => console.warn("SW: не закэшировано", url, err))
        )
      )
    )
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
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // API-запросы не кэшируем — только сеть.
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(
      fetch(request).catch(() =>
        new Response(
          JSON.stringify({ ok: false, error: "Нет соединения (оффлайн)" }),
          { status: 503, headers: { "Content-Type": "application/json" } }
        )
      )
    );
    return;
  }

  // Навигация: сеть, при офлайне — кэш оболочки.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(() => caches.match("/").then((r) => r || fetch(request)))
    );
    return;
  }

  // Статика — кэш с сетевым фолбэком.
  event.respondWith(
    caches.match(request).then((cached) => cached || fetch(request))
  );
});
