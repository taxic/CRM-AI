/*
 * Service worker for the home-screen app. It has one job: when a page cannot
 * be loaded because the home server is out of reach, show offline.html.
 *
 * Nothing else is cached, so pages are never out of date and no personal data
 * is stored on the phone. Bump CACHE after changing offline.html.
 */
const CACHE = "offline-v1";
const OFFLINE_URL = "/offline.html";
// A switched-off server answers nothing at all, so don't wait for the browser
// to give up. Longer than the 10 s the app allows its own backend calls.
const TIMEOUT_MS = 20_000;
// Sent by a proxy such as `tailscale serve` when the app behind it is stopped.
const UNREACHABLE = [502, 503, 504];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.add(new Request(OFFLINE_URL, { cache: "reload" })))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

async function loadPage(request) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let response;
  try {
    response = await fetch(request, { signal: controller.signal });
  } catch {
    // No connection, or timed out.
  } finally {
    clearTimeout(timer);
  }
  if (response && !UNREACHABLE.includes(response.status)) return response;
  return (await caches.match(OFFLINE_URL)) ?? response ?? Response.error();
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  // Only whole-page loads. Data, assets and form submissions go straight to
  // the network, as does the one-time Google sign-in callback, which can be slow.
  if (request.mode !== "navigate" || request.method !== "GET") return;
  if (new URL(request.url).pathname.startsWith("/integrations/google/")) return;
  event.respondWith(loadPage(request));
});
