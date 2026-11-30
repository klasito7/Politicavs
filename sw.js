// Sin caché: siempre trae lo último de la red (solo existe para que se pueda instalar).
self.addEventListener("install", e => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
