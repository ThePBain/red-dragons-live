// web/alerts.js in a fake page: goal alerts turned on and off team by team. No network and no browser: the
// database, the push service and the page are fakes that record what would happen.
//   node test_alerts_page.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const CODE = fs.readFileSync(path.resolve(__dirname, process.env.ALERTS_JS || path.join("web", "alerts.js")), "utf8");
const NAMES = { cortland: "Cortland", williams: "Williams", utica: "Utica" };

function page({ ready = true, follows = [], saved, sub = null, permission = "default", answer = 201, message = "" } = {}) {
  const store = new Map();
  if (saved !== undefined) store.set("alerts", JSON.stringify(saved));
  const calls = [];
  const phone = { sub, subscribed: 0, unsubscribed: 0 };
  const makeSub = (endpoint) => ({
    endpoint,
    toJSON: () => ({ endpoint, keys: { p256dh: "BPhoneKey", auth: "phone-secret" } }),
    unsubscribe: async () => { phone.unsubscribed++; phone.sub = null; return true; },
  });
  if (typeof sub === "string") phone.sub = makeSub(sub);
  const el = {
    isConnected: true, buttons: [], _html: "",
    get innerHTML() { return this._html; },
    set innerHTML(h) {
      this._html = h;
      this.buttons = [...h.matchAll(/<button[^>]*data-alert="([^"]+)" data-on="(\d)"[^>]*aria-label="([^"]+)"[^>]*>([^<]*)</g)]
        .map((m) => ({ id: m[1], label: m[3], text: m[4], dataset: { alert: m[1], on: m[2] }, disabled: false, onclick: null }));
    },
    querySelectorAll: (q) => (q === "[data-alert]" ? el.buttons : []),
    querySelector: () => null,
  };
  const timer = (f, ms) => { const t = setTimeout(f, ms); t.unref(); return t; };
  const Notification = { permission, requestPermission: async () => { Notification.permission = "granted"; return "granted"; } };
  const ctx = {
    console, JSON, Promise, Error, Uint8Array, RegExp, String, Array, Object, setTimeout: timer,
    atob: (s) => Buffer.from(s, "base64").toString("binary"),
    window: { PushManager: function () {}, Notification, navigator: {} },
    navigator: {
      userAgent: "Mozilla/5.0 (Linux; Android 14)", platform: "Linux", maxTouchPoints: 5,
      serviceWorker: { ready: Promise.resolve({ pushManager: {
        getSubscription: async () => phone.sub,
        subscribe: async () => { phone.subscribed++; phone.sub = makeSub("https://fcm.googleapis.com/fcm/send/new-" + phone.subscribed); return phone.sub; },
      } }) },
    },
    Notification,
    matchMedia: () => ({ matches: false }),
    S: ready ? { push: { url: "https://db.example.invalid", key: "sb_publishable_test", vapid_public_key: "BTestKeyOnly" } } : {},
    ST: {
      get: (k, d) => (store.has(k) ? JSON.parse(store.get(k)) : d),
      set: (k, v) => { store.set(k, JSON.stringify(v)); return true; },
      follows: () => follows.slice(),
      isFollowing: (id) => follows.indexOf(id) >= 0,
    },
    $: (q) => (q === "#alertsp" ? el : q === "#app" ? { insertAdjacentHTML: () => {} } : null),
    esc: (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
    backHome: () => "",
    nameOf: (id) => NAMES[id] || id,
    focusId: () => "cortland",
    fetch: async (url, opts) => {
      calls.push({ url, body: JSON.parse(opts.body) });
      const status = typeof answer === "function" ? answer(url) : answer;
      return { ok: status < 300, status, json: async () => ({ message }) };
    },
  };
  vm.createContext(ctx);
  vm.runInContext(CODE, ctx, { filename: "alerts.js" });
  const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };
  return {
    ctx, el, calls, phone, settle,
    record: () => (store.has("alerts") ? JSON.parse(store.get("alerts")) : undefined),
    status: () => ctx.alertsStatus(),
    draw: async () => { await ctx.drawAlerts(); await settle(); },
    click: async (id) => { const b = el.buttons.find((x) => x.id === id); assert.ok(b, `no switch for ${id}`); b.onclick(); await settle(); },
    saves: () => calls.filter((c) => c.url.endsWith("/rest/v1/push_subscriptions")).map((c) => c.body),
    drops: () => calls.filter((c) => c.url.endsWith("/rest/v1/rpc/push_unsubscribe")).map((c) => c.body),
  };
}

const tests = {
  async "nothing to turn on until the site has a push key"() {
    const p = page({ ready: false, follows: ["williams"] });
    assert.strictEqual(p.status(), "Goal alerts from the app aren't available yet. This page will offer them once they are.");
    await p.draw();
    assert.strictEqual(p.el.buttons.length, 0);
  },
  async "every followed team can have them, not just one"() {
    const p = page({ follows: ["williams", "utica"] });
    assert.strictEqual(p.status(), "Available for every team you follow. Turn them on team by team.");
    assert.strictEqual(p.ctx.alertsFor(), "Williams and Utica");          // the bell shows
    await p.draw();
    assert.deepStrictEqual(p.el.buttons.map((b) => [b.id, b.text, b.label]),
      [["williams", "Turn on", "Turn on goal alerts for Williams"], ["utica", "Turn on", "Turn on goal alerts for Utica"]]);
  },
  async "following nobody: how to start, no bell, no switches"() {
    const p = page({ follows: [] });
    assert.strictEqual(p.status(), "Follow a team to get alerts for its games.");
    assert.strictEqual(p.ctx.alertsFor(), null);
    await p.draw();
    assert.strictEqual(p.el.buttons.length, 0);
  },
  async "turning one team on saves that team only"() {
    const p = page({ follows: ["williams", "cortland"] });
    await p.draw();
    await p.click("williams");
    assert.deepStrictEqual(p.saves(), [{ endpoint: "https://fcm.googleapis.com/fcm/send/new-1", p256dh: "BPhoneKey", auth: "phone-secret", team: "williams" }]);
    assert.deepStrictEqual(p.record().teams, ["williams"]);               // not the build team as well
    assert.strictEqual(p.status(), "On for Williams games. You can turn them on for Cortland too.");
    assert.match(p.el.innerHTML, /Done: alerts for Williams games are on/);
    await p.click("cortland");
    assert.deepStrictEqual(p.saves().map((r) => [r.endpoint, r.team]),
      [["https://fcm.googleapis.com/fcm/send/new-1", "williams"], ["https://fcm.googleapis.com/fcm/send/new-1", "cortland"]]);
    assert.strictEqual(p.phone.subscribed, 1);                             // one address for the phone
    assert.strictEqual(p.status(), "On for Williams and Cortland games.");
  },
  async "turning one off removes only its row; the last one ends the address"() {
    const ep = "https://web.push.apple.com/abc";
    const p = page({ follows: ["williams", "cortland"], sub: ep, permission: "granted", saved: { endpoint: ep, teams: ["williams", "cortland"] } });
    await p.draw();
    const off = p.el.buttons.find((b) => b.id === "williams");
    assert.strictEqual(off.label, "Turn off goal alerts for Williams");
    await p.click("williams");
    assert.deepStrictEqual(p.drops(), [{ p_endpoint: ep, p_auth: "phone-secret", p_team: "williams" }]);
    assert.strictEqual(p.phone.unsubscribed, 0);
    assert.deepStrictEqual(p.record().teams, ["cortland"]);
    await p.click("cortland");
    assert.deepStrictEqual(p.drops()[1], { p_endpoint: ep, p_auth: "phone-secret", p_team: null });
    assert.strictEqual(p.phone.unsubscribed, 1);
    assert.deepStrictEqual(p.record().teams, []);
    assert.strictEqual(p.status(), "Available for every team you follow. Turn them on team by team.");
  },
  async "a team still on after it's unfollowed keeps its switch"() {
    const ep = "https://web.push.apple.com/abc";
    const p = page({ follows: ["williams"], sub: ep, permission: "granted", saved: { endpoint: ep, teams: ["utica"] } });
    await p.draw();
    assert.deepStrictEqual(p.el.buttons.map((b) => [b.id, b.text]), [["williams", "Turn on"], ["utica", "Turn off"]]);
  },
  async "an address that's gone means nothing is on"() {
    const p = page({ follows: ["williams"], sub: null, permission: "granted", saved: { endpoint: "https://web.push.apple.com/old", teams: ["williams"] } });
    await p.draw();
    assert.deepStrictEqual(p.record().teams, []);
    assert.doesNotMatch(p.status(), /^On for/);
  },
  async "a renewed address is saved again for each team"() {
    const p = page({ follows: ["williams", "utica"], sub: "https://fcm.googleapis.com/fcm/send/renewed", permission: "granted",
                     saved: { endpoint: "https://fcm.googleapis.com/fcm/send/old", teams: ["williams", "utica"] } });
    await p.draw();
    assert.deepStrictEqual(p.saves().map((r) => [r.endpoint, r.team]),
      [["https://fcm.googleapis.com/fcm/send/renewed", "williams"], ["https://fcm.googleapis.com/fcm/send/renewed", "utica"]]);
    assert.strictEqual(p.record().endpoint, "https://fcm.googleapis.com/fcm/send/renewed");
  },
  async "a phone signed up before alerts went team by team has the build team's on"() {
    const p = page({ follows: ["cortland"], sub: "https://web.push.apple.com/early", permission: "granted" });
    await p.draw();
    assert.deepStrictEqual(p.record(), { endpoint: "https://web.push.apple.com/early", teams: ["cortland"] });
    assert.strictEqual(p.status(), "On for Cortland games.");
    assert.deepStrictEqual(p.saves(), []);
  },
  async "the database's own words when it says no"() {
    const p = page({ follows: ["williams"], answer: 400, message: "too many sign-ups from this network; try again in an hour" });
    await p.draw();
    await p.click("williams");
    assert.match(p.el.innerHTML, /Couldn&#39;t turn alerts on \(too many sign-ups from this network; try again in an hour\)|Couldn't turn alerts on \(too many sign-ups from this network; try again in an hour\)/);
    assert.deepStrictEqual(p.record().teams, []);
  },
};

(async () => {
  let bad = 0;
  for (const [name, t] of Object.entries(tests)) {
    try { await t(); console.log("ok  ", name); } catch (e) { bad++; console.log("FAIL", name, "\n     ", e.message.split("\n").slice(0, 6).join("\n      ")); }
  }
  console.log(bad ? `${bad} of ${Object.keys(tests).length} failed` : `all ${Object.keys(tests).length} passed`);
  process.exit(bad ? 1 : 0);
})();
