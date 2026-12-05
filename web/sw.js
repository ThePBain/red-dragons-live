// Keeps the last copy of the app and its data on the phone, so it opens instantly and still works
// with a weak signal at the rink. Live game feeds (other sites) are never cached.
//  - a script or style the app asks for by its version (?v=<a hash of what it holds>) that is already saved
//    is that exact file: shown at once, no network at all. Data is never answered that way: its ?v= is the
//    site's version, and a page opened from the saved copy asks for the old one, so data always asks the
//    network first (a phone whose saved page is behind still gets today's scores when the signal allows);
//  - the page and the first data (season, teams, league, players): the fresh copy if the network answers
//    within half a second, else the saved copy at once while the fresh one is saved in the background
//    (at a rink with bad signal the app opens in about half a second instead of waiting it out). When
//    the app asks for the page by a new version (?v= after an update, ?r= after a pull to refresh) it
//    waits for the network as before, up to 2.5 s, so an update or a refresh really brings the new copy;
//  - a saved page shown that way is checked when the fresh one arrives: if the site has a new version
//    since (its rdl-version differs), the new version's first data is saved right away and the open page
//    is told ({type: "new-version", v}), so it moves to the new page and data together (app.js reloads,
//    or offers to during a game) instead of pairing an old page with old data until its next check;
//  - other data (scoreboard, team pages): network first, the saved copy if the network hasn't answered
//    within 2.5 s;
//  - scripts, fonts and images not asked for by version: the saved copy at once, refreshed in the background.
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
const isPage = (url) => url.pathname.endsWith("/") || url.pathname.endsWith(".html");
// what the app needs before its first screen: shown from the saved copy when the signal is slow
const FIRST_DATA = ["data/season.json", "data/teams.json", "data/league.json", "data/players.json"];
const isFirstData = (url) => FIRST_DATA.some((f) => url.pathname.endsWith("/" + f));
const QUICK = 500, PATIENT = 2500;               // ms to wait for the network before the saved copy
const versioned = (url) => !!url.searchParams.get("v");
// the app asked for a fresh copy: a reload by version, a pull to refresh, or fetch(..., {cache: "reload"})
const wantsFresh = (req, url) => ["reload", "no-cache", "no-store"].includes(req.cache) ||
  (isPage(url) && (url.searchParams.has("v") || url.searchParams.has("r")));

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
// after(res): more work with the fresh copy (a copy of its own), kept alive the same way.
function fetchAndSave(req, cache, settle, after) {
  return fetch(req).then((res) => {
    const saving = res.ok ? save(cache, req, res.clone()) : null;
    settle(res.ok && after ? Promise.all([saving, after(res.clone())]) : saving);
    return res;
  }, (err) => { settle(null); throw err; });
}

// the exact version asked for is saved: a script or style can't have changed (its ?v= is a hash of what it
// holds). Not data: its ?v= is the site's version, which an out-of-date saved page still asks for.
async function exactCopy(req, url, cache) {
  return versioned(url) && !isData(url) ? cache.match(req) : undefined;
}

// the network if it answers within wait ms, else the saved copy (any version) while the network's
// answer is still saved when it comes; nothing saved yet: the network, however long it takes
function networkWithin(wait) {
  return async (req, settle) => {
    const cache = await caches.open(CACHE);
    const url = new URL(req.url);
    let shown;                                     // the saved page this answer used, when it used one
    const shownP = new Promise((resolve) => { shown = resolve; });
    // a page: once the fresh copy is here, catch the open page up if the saved one it got is behind
    const after = isPage(url) ? (fresh) => shownP.then((old) => old && catchUp(old, fresh, cache)) : null;
    const network = fetchAndSave(req, cache, settle, after);
    const timeout = new Promise((resolve) => setTimeout(resolve, wait, null));
    const first = await Promise.race([network.catch(() => null), timeout]);
    if (first) { shown(null); return first; }
    network.catch(() => {});                       // answered later or never: the save above still happens
    const saved = await cache.match(req, { ignoreSearch: true });
    shown(saved ? saved.clone() : null);
    return saved || network;                       // nothing saved yet: wait for the network after all
  };
}

// the version a page was built as (<meta name="rdl-version">), or "" when it has none
const versionOf = (page) => (/<meta name="rdl-version" content="([0-9a-f]+)"/.exec(page) || [])[1] || "";

// The saved page shown (old) and the network's fresh one: if the site has a new version since, save the new
// version's first data (the addresses the new page asks for: data/<file>?v=<its version>) and then tell the
// open pages, which move to it (app.js). A page that's current, or a fresh copy that can't be read, changes nothing.
async function catchUp(old, fresh, cache) {
  const [was, now] = await Promise.all([old.text(), fresh.text()]).then((t) => t.map(versionOf), () => ["", ""]);
  if (!was || !now || was === now) return;
  await Promise.allSettled(FIRST_DATA.map(async (f) => {
    const r = new Request(new URL(`${f}?v=${now}`, self.registration.scope).href);
    const res = await fetch(r);
    if (res.ok) await save(cache, r, res);
  }));
  for (const c of await self.clients.matchAll({ type: "window" })) c.postMessage({ type: "new-version", v: now });
}

async function savedFirst(req, settle) {
  const cache = await caches.open(CACHE);
  const url = new URL(req.url);
  const exact = await exactCopy(req, url, cache);
  if (exact) { settle(null); return exact; }      // this very version: nothing to refresh
  const saved = await cache.match(req);
  const network = fetchAndSave(req, cache, settle)
  // offline and this exact version was never saved (the page updated but its scripts didn't make
  // it): the previous version of the file beats an app stuck on "Loading"
    .catch(async () => saved || (await cache.match(req, { ignoreSearch: true })) || Response.error());
  return saved || network;
}

// which way each of this site's requests is answered (see the top of this file)
function strategyFor(req, url) {
  if (!isData(url)) return savedFirst;
  const quick = (isPage(url) || isFirstData(url)) && !wantsFresh(req, url);
  return networkWithin(quick ? QUICK : PATIENT);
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
  if (url.origin === location.origin) handle(strategyFor(req, url));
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
