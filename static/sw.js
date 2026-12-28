const CACHE_NAME = "tua-shell-v3";
const SHELL_ASSETS = [
  "/static/manifest.json",
  "/static/css/app.css",
  "/static/js/app.js",
  "/static/images/tua-icon.svg",
  "/static/images/tua-icon-192.png",
  "/static/images/tua-icon-512.png",
  "/static/offline.html",
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(SHELL_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(
        keys.filter(key => key.startsWith("tua-shell-") && key !== CACHE_NAME)
          .map(key => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(() =>
        caches.match("/static/offline.html").then(response => response || Response.error())
      )
    );
    return;
  }

  if (!url.pathname.startsWith("/static/") || url.pathname.startsWith("/static/uploads/")) return;

  const cachePromise = caches.open(CACHE_NAME);
  const updatePromise = cachePromise.then(cache =>
    fetch(request).then(response => {
      if (response.ok && response.type === "basic") {
        cache.put(request, response.clone());
      }
      return response;
    })
  );
  event.waitUntil(updatePromise.then(() => undefined).catch(() => undefined));
  event.respondWith(
    cachePromise.then(cache => cache.match(request)).then(cached => cached || updatePromise)
  );
});

self.addEventListener("push", event => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch (error) {
    payload = {body: event.data ? event.data.text() : ""};
  }
  if (!payload || typeof payload !== "object") payload = {};
  const title = typeof payload.title === "string" ? payload.title.slice(0, 80) : "TUA";
  const body = typeof payload.body === "string" ? payload.body.slice(0, 240) : "You have new activity.";
  const notificationUrl = new URL(
    typeof payload.url === "string" ? payload.url : "/notifications",
    self.location.origin
  );
  const url = notificationUrl.origin === self.location.origin
    ? notificationUrl.pathname + notificationUrl.search + notificationUrl.hash
    : "/notifications";

  event.waitUntil(self.registration.showNotification(title, {
    body: body,
    icon: "/static/images/tua-icon-192.png",
    badge: "/static/images/tua-icon-192.png",
    data: {url: url},
    tag: typeof payload.tag === "string" ? payload.tag.slice(0, 120) : "tua-activity"
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const target = new URL(event.notification.data && event.notification.data.url || "/notifications", self.location.origin);
  const url = target.origin === self.location.origin
    ? target.pathname + target.search + target.hash
    : "/notifications";
  event.waitUntil(
    clients.matchAll({type: "window", includeUncontrolled: true}).then(windowClients => {
      for (const client of windowClients) {
        if (new URL(client.url).origin === self.location.origin) {
          return client.navigate(new URL(url, self.location.origin).href).then(() => client.focus());
        }
      }
      return clients.openWindow(new URL(url, self.location.origin).href);
    })
  );
});
