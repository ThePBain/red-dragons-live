// Keeps the last copy of the app and its data on the phone, so it opens instantly and still works
// with a weak signal at the rink. Live game feeds (other sites) are never cached.
//  - the page and data (season, team pages, scoreboard): network first, but if the network hasn't
//    answered within 2.5 s, the saved copy is shown (and the fresh one replaces it when it arrives);
//  - scripts, fonts and images: the saved copy at once, refreshed in the background.
// One saved copy per file: the app asks for files with ?v=<version>, so without this every update
// would add another copy and the phone's storage would keep growing.
const CACHE = "rdl-v2";

// saved at install, so the app opens with no signal even if you've only visited once (the versioned
// copies the app asks for replace these as you use it; offline, the saved one is used)
const FIRST = ["./", "look.js", "store.js", "look.css", "odds.js", "livefeed.js", "scorer.js", "app.js", "today.js", "game.js", "scoremode.js",
  "hub.js", "teams.js", "standings.js", "more.js", "alerts.js", "manifest.json", "data/season.json", "data/teams.json",
  "data/league.json", "data/players.json", "favicon.svg", "icons/icon-192.png", "icons/badge-96.png", ...["barlow-400", "barlow-500", "barlow-600",
  "barlow-condensed-500", "barlow-condensed-600", "barlow-condensed-700", "big-shoulders-display"].map((f) => `fonts/${f}.woff2`)];
self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then((c) => Promise.allSettled(FIRST.map((u) => c.add(u)))));
});
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  // earlier layouts of this app only: other sites on the same address share this storage
  for (const k of await caches.keys()) if (k.startsWith("rdl-") && k !== CACHE) await caches.delete(k);
  await self.clients.claim();
})()));

const isData = (url) => url.pathname.endsWith(".json") || url.pathname.endsWith("/") || url.pathname.endsWith(".html");

async function save(cache, req, res) {
  const file = (u) => u.origin + u.pathname;
  const mine = file(new URL(req.url));
  for (const k of await cache.keys()) {                 // drop older versions of the same file
    if (file(new URL(k.url)) === mine && k.url !== req.url) await cache.delete(k);
  }
  await cache.put(req, res);
}

// The page gets its answer first and the fresh copy is saved after: settle() hands that save to
// waitUntil, so the phone doesn't stop the worker halfway through it (iOS does) and keep an old copy.
function fetchAndSave(req, cache, settle) {
  return fetch(req).then((res) => {
    settle(res.ok ? save(cache, req, res.clone()) : null);
    return res;
  }, (err) => { settle(null); throw err; });
}

async function networkFirst(req, settle) {
  const cache = await caches.open(CACHE);
  const network = fetchAndSave(req, cache, settle);
  const timeout = new Promise((resolve) => setTimeout(resolve, 2500, null));
  const first = await Promise.race([network.catch(() => null), timeout]);
  if (first) return first;
  const saved = await cache.match(req, { ignoreSearch: true });
  return saved || network;                       // nothing saved yet: wait for the network after all
}

async function savedFirst(req, settle) {
  const cache = await caches.open(CACHE);
  const saved = await cache.match(req);
  const network = fetchAndSave(req, cache, settle)
  // offline and this exact version was never saved (the page updated but its scripts didn't make
  // it): the previous version of the file beats an app stuck on "Loading"
    .catch(async () => saved || (await cache.match(req, { ignoreSearch: true })) || Response.error());
  return saved || network;
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.pathname.endsWith("/version.json")) return;               // always the real answer
  const handle = (strategy) => {
    let settle;
    const saving = new Promise((resolve) => { settle = (p) => resolve(p && p.catch(() => {})); });
    e.respondWith(strategy(req, settle).catch((err) => { settle(null); throw err; }));
    e.waitUntil(saving);
  };
  if (url.origin === location.origin) handle(isData(url) ? networkFirst : savedFirst);
  // everything else (live stats feeds, NCAA pages) goes straight to the network
});

// Goal alerts (web/alerts.js, sent by alerts/tracker.py): the alert's title and text, and the page
// it opens. A notification always shows (browsers require it for every push).
self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch (err) { m = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(m.title || "%BRAND_NAME%", {
    body: m.body || "", tag: m.tag || undefined, renotify: !!m.tag, icon: "icons/icon-192.png",
    badge: "icons/badge-96.png", data: { url: m.url || "./#today" },
  }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const u = new URL((e.notification.data && e.notification.data.url) || "./#today", self.registration.scope);
  if (!u.hash) u.hash = "today";                 // the alerts send the bare address; #today lands on the game
  const url = u.href;
  e.waitUntil((async () => {
    for (const c of await self.clients.matchAll({ type: "window", includeUncontrolled: true })) {
      if (c.url.startsWith(self.registration.scope) && "focus" in c) { c.navigate && c.navigate(url).catch(() => {}); return c.focus(); }
    }
    return self.clients.openWindow(url);
  })());
});
