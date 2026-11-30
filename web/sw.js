const CACHE = "sahayak-shell-v6";
const SHELL = [
  "/",
  "/static/styles.css",
  "/static/app.js",
  "/static/icon-192.png",
  "/static/icon-512.png",
  "/static/sample-form.png",
  "/manifest.webmanifest",
  "/sw.js",
  "/api/offline",
  "/api/bootstrap?lang=en",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => Promise.allSettled(SHELL.map((path) => cache.add(path))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

async function networkFirst(request, cache, fallback) {
  try {
    const response = await fetch(request);
    if (response.ok) await cache.put(request, response.clone()).catch(() => undefined);
    return response;
  } catch (_) {
    return (await cache.match(request)) || (fallback ? cache.match(fallback) : Response.error());
  }
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never cache conversations or personal data.
  if (url.pathname.startsWith("/api/sessions")) return;

  if (url.pathname === "/api/offline" || url.pathname === "/api/bootstrap") {
    event.respondWith(caches.open(CACHE).then((cache) => networkFirst(request, cache, null)));
    return;
  }

  if (url.pathname.startsWith("/static/") || request.mode === "navigate") {
    event.respondWith(
      caches.open(CACHE).then((cache) => networkFirst(request, cache, request.mode === "navigate" ? "/" : null)),
    );
  }
});
