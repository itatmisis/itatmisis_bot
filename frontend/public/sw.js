self.addEventListener("install", (event) => {
  event.waitUntil(Promise.resolve());
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith("itam-community-shell-"))
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.registration.unregister())
      .then(() => self.clients.claim())
  );
});
