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
  const ctx = {
    self: { addEventListener: (t, f) => { listeners[t] = f; }, skipWaiting() {}, clients: { claim: async () => {} },
            registration: { scope: BASE } },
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
  return { get, net, has, put };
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

test("a saved page that is behind (signal answering in 1.2 s): its data still comes from the network", async () => {
  // the page opens from the saved copy after half a second and asks for data at its own old ?v=;
  // that data's saved copy is not taken as final, so today's scores arrive as soon as the network does
  const p = phone();
  p.put("./", "saved page V1");
  p.put("data/season.json?v=V1", "saved season V1");
  p.put("data/scoreboard.json?v=V1", "saved board V1");
  p.net.delay = 1200;
  let r = await p.get("./");
  assert.strictEqual(r.res.body, "saved page V1");
  r = await p.get("data/scoreboard.json?v=V1");
  assert.strictEqual(r.res.body, "fresh /app/data/scoreboard.json?v=V1");
  p.net.delay = 300;
  r = await p.get("data/season.json?v=V1");
  assert.strictEqual(r.res.body, "fresh /app/data/season.json?v=V1");
  assert.ok(p.net.calls.some((u) => u.endsWith("data/season.json?v=V1")), "the season data never asked the network");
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
