// web/errors.js in a fake page: off until configured, what a report holds (and doesn't), the limits, and
// that it never throws. No network: fetch is a fake that records what would be sent.
//   node test_errors.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const CODE = fs.readFileSync(path.join(__dirname, "web", "errors.js"), "utf8");

function page({ withS, storage, fetchThrows, version = "abc123def456" } = {}) {
  const listeners = {};
  const posts = [];
  const store = storage || new Map();
  const win = {
    addEventListener: (t, f) => { (listeners[t] = listeners[t] || []).push(f); },
  };
  const ctx = {
    window: win, URL, URLSearchParams, JSON, Date, Number, String, Set, Object, RegExp,
    location: { href: "https://example.test/app/#game/12168", origin: "https://example.test", hash: "#game/12168" },
    document: {
      querySelector: (q) => (q.includes("rdl-version") ? { content: version } : null),
      addEventListener: (t, f) => { (listeners["doc:" + t] = listeners["doc:" + t] || []).push(f); },
      visibilityState: "visible",
    },
    navigator: { userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", sendBeacon: () => true },
    localStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v) },
    fetch: (url, opts) => {
      if (fetchThrows) throw new Error("offline");
      posts.push({ url, opts, row: JSON.parse(opts.body) });
      return Promise.resolve({ ok: true });
    },
  };
  ctx.addEventListener = win.addEventListener;
  if (withS) ctx.S = { errors: withS };
  vm.createContext(ctx);
  vm.runInContext(CODE, ctx);
  const fire = (type, ev) => (listeners[type] || []).forEach((f) => f(ev));
  const error = (message, file = "https://example.test/app/game.js?v=1a2b", line = 120, col = 7) =>
    fire("error", { target: win, message, filename: file, lineno: line, colno: col });
  return { ctx, win, posts, fire, error, store, listeners };
}

const CFG = { url: "https://proj.supabase.co/", key: "sb_publishable_test" };
let n = 0;
function test(name, fn) { fn(); n++; console.log("ok -", name); }

test("off until the build configures it: nothing leaves the phone", () => {
  const p = page();
  p.error("TypeError: x is undefined");
  assert.strictEqual(p.posts.length, 0);
});

test("a report holds only the message, our file and line, the version and the screen", () => {
  const p = page({ withS: CFG });
  p.error("TypeError: can't read 'score' of undefined");
  assert.strictEqual(p.posts.length, 1);
  const { url, opts, row } = p.posts[0];
  assert.strictEqual(url, "https://proj.supabase.co/rest/v1/client_errors");
  assert.strictEqual(opts.keepalive, true);
  assert.strictEqual(opts.headers.apikey, CFG.key);
  assert.deepStrictEqual(Object.keys(row).sort(), ["col", "line", "message", "screen", "source", "version"]);
  assert.strictEqual(row.source, "game.js");             // no address, no query
  assert.strictEqual(row.line, 120);
  assert.strictEqual(row.version, "abc123def456");
  assert.strictEqual(row.screen, "game");                // not the game's id
  assert.ok(!JSON.stringify(row).includes("iPhone"));    // nothing about the phone
});

test("addresses, emails and long numbers are taken out of the message", () => {
  const p = page({ withS: CFG });
  p.error("Failed https://other.example/path?token=secret for someone@example.com id 5551234567");
  const m = p.posts[0].row.message;
  assert.ok(!m.includes("other.example") && !m.includes("token"), m);
  assert.ok(!m.includes("someone@") && m.includes("[email]"), m);
  assert.ok(!m.includes("5551234567") && m.includes("[number]"), m);
});

test("other sites' scripts and hidden 'Script error.' are left out", () => {
  const p = page({ withS: CFG });
  p.error("boom", "https://cdn.other.example/x.js");
  p.error("Script error.", "");
  p.error("boom", "chrome-extension://abc/content.js");
  assert.strictEqual(p.posts.length, 0);
});

test("the same error once a page, at most 5 a page", () => {
  const p = page({ withS: CFG });
  for (let i = 0; i < 3; i++) p.error("same");
  assert.strictEqual(p.posts.length, 1);
  for (let i = 0; i < 10; i++) p.error("different " + "abcdefghij"[i]);
  assert.strictEqual(p.posts.length, 5);
});

test("at most 20 a day per phone, across page loads", () => {
  const storage = new Map();
  let total = 0;
  for (let load = 0; load < 6; load++) {
    const p = page({ withS: CFG, storage });
    for (let i = 0; i < 5; i++) p.error(`err ${"abcde"[i]} load ${"abcdef"[load]}`);
    total += p.posts.length;
  }
  assert.strictEqual(total, 20);
});

test("unhandled promise rejections are reported with their file", () => {
  const p = page({ withS: CFG });
  p.fire("unhandledrejection", { reason: { message: "fetch failed", stack: "Error: fetch failed\n    at load (https://example.test/app/teams.js:35:12)" } });
  p.fire("unhandledrejection", { reason: { name: "AbortError", message: "aborted" } });
  assert.strictEqual(p.posts.length, 1);
  assert.strictEqual(p.posts[0].row.source, "teams.js");
  assert.strictEqual(p.posts[0].row.line, 35);
  assert.ok(p.posts[0].row.message.startsWith("Unhandled: fetch failed"));
});

test("errors before the settings arrive are sent once they do", () => {
  const p = page();
  p.error("early");
  assert.strictEqual(p.posts.length, 0);
  p.ctx.window.RDLErrors.configure(CFG);
  assert.strictEqual(p.posts.length, 1);
  assert.strictEqual(p.posts[0].row.message, "early");
});

test("reporting never throws, even offline", () => {
  const p = page({ withS: CFG, fetchThrows: true });
  assert.doesNotThrow(() => p.error("offline error"));
  assert.doesNotThrow(() => p.fire("unhandledrejection", { reason: undefined }));
});

// the database's own checks (supabase/005_client_errors.sql), read from the file so the two can't drift
const SQL = fs.readFileSync(path.join(__dirname, "supabase", "005_client_errors.sql"), "utf8");
const sqlRe = (col) => new RegExp(new RegExp(`${col} ~ '([^']+)'`).exec(SQL)[1]);
const sqlNot = new RegExp(/message !~\* '([^']+)'/.exec(SQL)[1], "i");
function acceptedByDatabase(row) {
  return row.message.length >= 1 && row.message.length <= 200 && !sqlNot.test(row.message) &&
    (row.source === "" || sqlRe("source").test(row.source)) && sqlRe("version").test(row.version) &&
    sqlRe("screen").test(row.screen);
}

test("any build's version goes out as is and the database accepts it (all digits too)", () => {
  // 1 build in 9 or so has a version with 7 or more digits in a row; those reports were all refused
  for (const v of ["1234567abcde", "a9876543210f", "123456789012", "abc123def456"]) {
    const p = page({ withS: CFG, version: v });
    p.error("TypeError: x is undefined");
    assert.strictEqual(p.posts[0].row.version, v);
    assert.ok(acceptedByDatabase(p.posts[0].row), JSON.stringify(p.posts[0].row));
  }
  const odd = page({ withS: CFG, version: "%VERSION%" });   // not a build's hash: left out, still accepted
  odd.error("TypeError: y is undefined");
  assert.strictEqual(odd.posts[0].row.version, "");
  assert.ok(acceptedByDatabase(odd.posts[0].row));
});

test("no web address of any kind survives to the database", () => {
  const p = page({ withS: CFG });
  p.error("Visit www.spam.example/now or https://spam.example/x now");
  const m = p.posts[0].row.message;
  assert.ok(!/spam/.test(m), m);
  assert.ok(acceptedByDatabase(p.posts[0].row), m);
});

console.log(`${n} passed`);
