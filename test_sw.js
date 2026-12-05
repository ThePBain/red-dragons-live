// The service worker (web/sw.js) in a fake phone: saved copies, a network that's slow, fast or gone.
//   node test_sw.js [path/to/sw.js]
// Time runs 20x fast (the worker's own timers and the fake network's delays alike), and every time below
// is in the worker's milliseconds.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const SW = process.argv[2] || path.join(__dirname, "web", "sw.js");
const SPEED = 20;
const ORIGIN = "https://fans.example";
const BASE = ORIGIN + "/app/";
const now = () => Number(process.hrtime.bigint() / 1000000n) * SPEED;
const later = (ms) => new Promise((r) => setTimeout(r, ms / SPEED));

class Res {
  constructor(body, status = 200) { this.body = body; this.status = status; this.ok = status >= 200 && status < 300; }
  clone() { return new Res(this.body, this.status); }
  async text() { return String(this.body); }
  static error() { return new Res("", 0); }
}
const strip = (u) => { const x = new URL(u); return x.origin + x.pathname; };
class Cache {
  constructor() { this.m = new Map(); }
  async match(req, o = {}) {
    const u = typeof req === "string" ? new URL(req, BASE).href : req.url;
    if (!o.ignoreSearch) return this.m.has(u) ? this.m.get(u).clone() : undefined;
    for (const [k, v] of this.m) if (strip(k) === strip(u)) return v.clone();
    return undefined;
  }
  async put(req, res) { this.m.set(req.url, res); }
  async keys() { return [...this.m.keys()].map((url) => ({ url })); }
  async delete(req) { return this.m.delete(req.url); }
  async add(u) { const url = new URL(u, BASE).href; this.m.set(url, new Res(`installed ${u}`)); }
}

function phone() {
  const store = new Cache();
  const net = { delay: 50, offline: false, calls: [], body: (u) => `fresh ${new URL(u).pathname}${new URL(u).search}` };
  const listeners = {};
  const told = [];                                  // what the worker told the open pages (postMessage), and when
  const t0 = now();
  const page = { postMessage: (m) => told.push({ m, at: now() - t0 }) };
  const ctx = {
    self: { addEventListener: (t, f) => { listeners[t] = f; }, skipWaiting() {},
            clients: { claim: async () => {}, matchAll: async () => [page] }, registration: { scope: BASE } },
    Request: class { constructor(url) { this.url = url; this.method = "GET"; this.cache = "default"; } },
    caches: { open: async () => store, keys: async () => ["rdl-v2"], delete: async () => true },
    fetch: (req) => {
      net.calls.push(req.url);
      if (net.offline) return Promise.reject(new TypeError("offline"));
      return later(net.delay).then(() => new Res(net.body(req.url)));
    },
    Response: Res, URL, location: new URL(BASE), Promise,
    setTimeout: (f, ms, ...a) => setTimeout(f, (ms || 0) / SPEED, ...a),
    console,
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(SW, "utf8"), ctx, { filename: SW });
  // a request the way the page makes it; resolves with what the page got, how long it took, and when the
  // fresh copy has been saved (the worker's waitUntil)
  const get = async (rel, cache = "default") => {
    const req = { url: new URL(rel, BASE).href, method: "GET", cache };
    let answer = null;
    const waits = [];
    const t0 = now();
    listeners.fetch({ request: req, respondWith: (p) => { answer = p; }, waitUntil: (p) => waits.push(p) });
    if (!answer) return { passed: true };
    const res = await answer;
    return { res, ms: now() - t0, saved: Promise.all(waits) };
  };
  const has = async (rel) => { const r = await store.match({ url: new URL(rel, BASE).href }); return r && r.body; };
  const put = (rel, body) => store.m.set(new URL(rel, BASE).href, new Res(body));
  return { get, net, has, put, told, t0 };
}

const tests = [];
const test = (name, f) => tests.push([name, f]);

test("bad signal: the saved page shows in about half a second, the fresh one is saved when it comes", async () => {
  const p = phone();
  p.put("./", "saved page");
  p.net.delay = 8000;
  const r = await p.get("./");
  assert.strictEqual(r.res.body, "saved page");
  assert.ok(r.ms < 1500, `took ${r.ms} ms`);
  await r.saved;
  assert.strictEqual(await p.has("./"), "fresh /app/");
});

test("bad signal: the season data shows from the saved copy, not after 2.5 s", async () => {
  const p = phone();
  p.put("data/season.json?v=old", "saved season");
  p.net.delay = 8000;
  const r = await p.get("data/season.json?v=new");
  assert.strictEqual(r.res.body, "saved season");
  assert.ok(r.ms < 1500, `took ${r.ms} ms`);
  await r.saved;
  assert.strictEqual(await p.has("data/season.json?v=new"), "fresh /app/data/season.json?v=new");
  assert.strictEqual(await p.has("data/season.json?v=old"), undefined);     // one copy per file
});

test("good signal: the fresh page, not the saved one", async () => {
  const p = phone();
  p.put("./", "saved page");
  p.net.delay = 100;
  const r = await p.get("./");
  assert.strictEqual(r.res.body, "fresh /app/");
});

test("an update (?v=) or a pull to refresh (?r=) waits for the network, so it really brings the new page", async () => {
  for (const q of ["./?v=abc", "./?r=123"]) {
    const p = phone();
    p.put("./", "saved page");
    p.net.delay = 1500;
    const r = await p.get(q);
    assert.strictEqual(r.res.body, `fresh /app/${q.slice(2)}`, q);
  }
});

test("a script or style whose exact version is saved is used with no network at all", async () => {
  const p = phone();
  p.put("app.js?v=aaa", "saved app");
  p.put("look.css?v=bbb", "saved look");
  for (const [u, want] of [["app.js?v=aaa", "saved app"], ["look.css?v=bbb", "saved look"]]) {
    const r = await p.get(u);
    assert.strictEqual(r.res.body, want, u);
  }
  assert.deepStrictEqual(p.net.calls, []);
});

// a built page as the site serves it: its version (a hash) in <meta name="rdl-version">
const V1 = "0a1b2c3d4e5f", V2 = "9f8e7d6c5b4a";
const built = (v, what = "page") => `<head><meta name="rdl-version" content="${v}"></head>${what}`;

test("a saved page that is behind (signal answering in 1.2 s): it moves to the new page and data together", async () => {
  // The page opens from the saved copy after half a second and asks for its first data at its own old ?v=,
  // which is the saved copy too (the old page with its own old data, never the old page with half-new data).
  // When the fresh page arrives (1.2 s) the worker sees the site has a new version: it saves the new version's
  // first data and then tells the page, which moves to the new page and data at once (app.js) instead of
  // keeping the old ones until its next version check, minutes later
  const p = phone();
  p.put("./", built(V1, "saved page"));
  p.put(`data/season.json?v=${V1}`, "saved season V1");
  p.put(`data/teams.json?v=${V1}`, "saved teams V1");
  p.put(`data/scoreboard.json?v=${V1}`, "saved board V1");
  p.net.delay = 1200;
  p.net.body = (u) => (new URL(u).pathname === "/app/" ? built(V2, "fresh page") : `fresh ${new URL(u).pathname}${new URL(u).search}`);
  let r = await p.get("./");
  assert.strictEqual(r.res.body, built(V1, "saved page"));
  assert.ok(r.ms < 1000, `the page took ${r.ms} ms`);
  const pageSaved = r.saved;
  r = await p.get(`data/season.json?v=${V1}`);
  assert.strictEqual(r.res.body, "saved season V1");          // the old page's own data, at once
  assert.ok(r.ms < 1000, `the season took ${r.ms} ms`);
  r = await p.get(`data/scoreboard.json?v=${V1}`);              // other data: today's, as soon as the network answers
  assert.strictEqual(r.res.body, `fresh /app/data/scoreboard.json?v=${V1}`);
  await pageSaved;                                            // the worker's work after the fresh page (waitUntil)
  assert.deepStrictEqual(JSON.parse(JSON.stringify(p.told.map((t) => t.m))), [{ type: "new-version", v: V2 }]);   // (made in the worker's own context)
  // told once the new page and its data are both saved: about two network answers after opening, not minutes
  assert.ok(p.told[0].at < 3500, `told after ${p.told[0].at} ms`);
  assert.strictEqual(await p.has("./"), built(V2, "fresh page"));
  for (const f of ["season", "teams", "league", "players"]) {
    assert.strictEqual(await p.has(`data/${f}.json?v=${V2}`), `fresh /app/data/${f}.json?v=${V2}`, f);
    assert.strictEqual(await p.has(`data/${f}.json?v=${V1}`), undefined, `${f}: one copy per file`);
  }
  // the move: the new page by its version, then its data, all from what was just saved, on the same slow signal
  r = await p.get(`data/season.json?v=${V2}`);
  assert.strictEqual(r.res.body, `fresh /app/data/season.json?v=${V2}`);
  assert.ok(r.ms < 1000, `the new season took ${r.ms} ms`);
});

test("a saved page that is current, or a page that came from the network, is never told to move", async () => {
  for (const delay of [1200, 100]) {
    const p = phone();
    p.put("./", built(V1, "saved page"));
    p.net.delay = delay;
    p.net.body = (u) => (new URL(u).pathname === "/app/" ? built(V1, "fresh page") : "fresh data");
    const r = await p.get("./");
    await r.saved;
    assert.deepStrictEqual(p.told, [], `delay ${delay}`);
    assert.ok(!p.net.calls.some((u) => u.includes("season.json")), `delay ${delay}: fetched data for nothing`);
  }
  const p = phone();                                          // fresh from the network: nothing shown was behind
  p.put("./", built(V1, "saved page"));
  p.net.delay = 100;
  p.net.body = () => built(V2, "fresh page");
  const r = await p.get("./");
  await r.saved;
  assert.strictEqual(r.res.body, built(V2, "fresh page"));
  assert.deepStrictEqual(p.told, []);
});

test("a script whose version changed is fetched; offline, the previous version beats a stuck app", async () => {
  const p = phone();
  p.put("app.js?v=aaa", "saved app");
  let r = await p.get("app.js?v=bbb");
  assert.strictEqual(r.res.body, "fresh /app/app.js?v=bbb");
  await r.saved;
  assert.strictEqual(await p.has("app.js?v=aaa"), undefined);
  p.net.offline = true;
  r = await p.get("app.js?v=ccc");
  assert.strictEqual(r.res.body, "fresh /app/app.js?v=bbb");
});

test("offline: the page and data open from the saved copies at once", async () => {
  const p = phone();
  p.put("./", "saved page");
  p.put("data/teams/cortland.json?v=V1", "saved team");
  p.net.offline = true;
  for (const [u, want] of [["./", "saved page"], ["./?v=new", "saved page"], ["data/teams/cortland.json?v=V2", "saved team"]]) {
    const r = await p.get(u);
    assert.strictEqual(r.res.body, want, u);
    assert.ok(r.ms < 500, `${u} took ${r.ms} ms`);
  }
});

test("other data (scoreboard, team pages) still waits up to 2.5 s for the fresh copy", async () => {
  const p = phone();
  p.put("data/scoreboard.json?v=V1", "saved board");
  p.net.delay = 1500;
  let r = await p.get("data/scoreboard.json?v=V2");
  assert.strictEqual(r.res.body, "fresh /app/data/scoreboard.json?v=V2");
  p.net.delay = 8000;
  r = await p.get("data/scoreboard.json?v=V3");
  assert.strictEqual(r.res.body, "fresh /app/data/scoreboard.json?v=V2");      // the saved one, after 2.5 s
  assert.ok(r.ms >= 2000 && r.ms < 4000, `took ${r.ms} ms`);
});

test("asking for a fresh copy (cache: reload) never gets the saved one while the network answers", async () => {
  const p = phone();
  p.put("data/scoreboard.json?v=V1", "saved board");
  p.net.delay = 1000;
  const r = await p.get("data/scoreboard.json?v=V1&r=5", "reload");
  assert.strictEqual(r.res.body, "fresh /app/data/scoreboard.json?v=V1&r=5");
});

test("first visit with nothing saved: the network, however slow", async () => {
  const p = phone();
  p.net.delay = 6000;
  const r = await p.get("./");
  assert.strictEqual(r.res.body, "fresh /app/");
});

test("version.json and other sites are never answered by the worker", async () => {
  const p = phone();
  assert.ok((await p.get("version.json?t=1")).passed);
  assert.ok((await p.get("https://stats.example/feed.json")).passed);
});

(async () => {
  let failed = 0;
  for (const [name, f] of tests) {
    try { await f(); console.log(`ok   ${name}`); } catch (e) { failed++; console.log(`FAIL ${name}\n     ${e.message}`); }
  }
  console.log(failed ? `${failed} of ${tests.length} failed` : `all ${tests.length} passed`);
  process.exit(failed ? 1 : 0);
})();
