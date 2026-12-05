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

// rpcTeams: what the database's push_my_teams answers for this phone (null: it can't be reached or doesn't have it;
// p.db.rpcTeams changes it mid-test, and a function answers each ask in turn);
// slowWorker: the app's helper never answers (worker() gives up at once here instead of after 4 s)
function page({ ready = true, follows = [], saved, sub = null, permission = "default", answer = 201, message = "",
                rpcTeams = [], slowWorker = false, offline = false } = {}) {
  const store = new Map();
  if (saved !== undefined) store.set("alerts", JSON.stringify(saved));
  const calls = [];
  const db = { rpcTeams };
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
  const timer = (f) => setTimeout(f, 0);           // no real waiting
  const Notification = { permission, requestPermission: async () => { Notification.permission = "granted"; return "granted"; } };
  const ctx = {
    console, JSON, Promise, Error, Uint8Array, RegExp, String, Array, Object, setTimeout: timer,
    atob: (s) => Buffer.from(s, "base64").toString("binary"),
    window: { PushManager: function () {}, Notification, navigator: {} },
    navigator: {
      userAgent: "Mozilla/5.0 (Linux; Android 14)", platform: "Linux", maxTouchPoints: 5,
      serviceWorker: { ready: slowWorker ? new Promise(() => {}) : Promise.resolve({ pushManager: {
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
      if (offline) throw new TypeError("Failed to fetch");
      if (url.endsWith("/rest/v1/rpc/push_my_teams")) {
        const v = typeof db.rpcTeams === "function" ? db.rpcTeams() : db.rpcTeams;
        return v ? { ok: true, status: 200, json: async () => v.slice() }
          : { ok: false, status: 404, json: async () => ({ message: "Could not find the function" }) };
      }
      const status = typeof answer === "function" ? answer(url) : answer;
      return { ok: status < 300, status, json: async () => ({ message }) };
    },
  };
  vm.createContext(ctx);
  vm.runInContext(CODE, ctx, { filename: "alerts.js" });
  const settle = async () => {
    for (let k = 0; k < 4; k++) {
      for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r));
      await new Promise((r) => setTimeout(r, 3));          // lets the page's own timers (worker()'s give-up) run
    }
  };
  return {
    ctx, el, calls, phone, settle, db,
    record: () => (store.has("alerts") ? JSON.parse(store.get("alerts")) : undefined),
    status: () => ctx.alertsStatus(),
    draw: async () => { await ctx.drawAlerts(); await settle(); },
    click: async (id) => { const b = el.buttons.find((x) => x.id === id); assert.ok(b, `no switch for ${id}`); b.onclick(); await settle(); },
    saves: () => calls.filter((c) => c.url.endsWith("/rest/v1/push_subscriptions")).map((c) => c.body),
    drops: () => calls.filter((c) => c.url.endsWith("/rest/v1/rpc/push_unsubscribe")).map((c) => c.body),
    asks: () => calls.filter((c) => c.url.endsWith("/rest/v1/rpc/push_my_teams")).map((c) => c.body),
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
  async "an address with no record here: the database says which teams, never a guess"() {
    // storage cleared: the phone still has its address and the database its rows. Not the build team by default.
    const ep = "https://web.push.apple.com/kept";
    const p = page({ follows: ["cortland", "williams"], sub: ep, permission: "granted", rpcTeams: ["williams"] });
    await p.draw();
    assert.deepStrictEqual(p.asks(), [{ p_endpoint: ep, p_auth: "phone-secret" }]);       // proven with its own secret
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["williams"] });
    assert.strictEqual(p.status(), "On for Williams games. You can turn them on for Cortland too.");
    assert.deepStrictEqual(p.saves(), []);
    await p.draw();
    assert.strictEqual(p.asks().length, 1);                                               // asked once, not every visit
    // a phone with an address the database has nothing for (a fan of another team): nothing is on
    const q = page({ follows: ["williams"], sub: ep, permission: "granted", rpcTeams: [] });
    await q.draw();
    assert.deepStrictEqual(q.record(), { endpoint: ep, teams: [] });
    assert.strictEqual(q.status(), "Available for every team you follow. Turn them on team by team.");
  },
  async "when the database can't say, nothing is guessed and it asks again next time"() {
    const ep = "https://web.push.apple.com/kept";
    const p = page({ follows: ["cortland"], sub: ep, permission: "granted", rpcTeams: null });
    await p.draw();
    assert.strictEqual(p.record(), undefined);
    assert.doesNotMatch(p.status(), /^On for/);                                          // never "On for Cortland"
    await p.draw();
    assert.strictEqual(p.asks().length, 2);
  },
  async "a record that was lost is repaired from the database"() {
    const ep = "https://fcm.googleapis.com/fcm/send/x";
    const p = page({ follows: ["cortland"], sub: ep, permission: "granted", saved: { endpoint: "", teams: [] }, rpcTeams: ["cortland"] });
    await p.draw();
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["cortland"] });
    assert.deepStrictEqual(p.el.buttons.map((b) => [b.id, b.text]), [["cortland", "Turn off"]]);
  },
  async "turning one on when the database couldn't say asks it again, so the other teams aren't forgotten"() {
    // storage cleared, the address kept, and push_my_teams down when the page opened: turning Williams on must not
    // leave a record of Williams alone that later visits trust (Cortland's row still sends alerts)
    const ep = "https://web.push.apple.com/kept";
    let n = 0;
    const p = page({ follows: ["cortland", "williams"], sub: ep, permission: "granted",
                     rpcTeams: () => (++n <= 2 ? null : ["cortland", "williams"]) });    // down for the page and the tap's first ask
    await p.draw();
    assert.strictEqual(p.record(), undefined);
    await p.click("williams");
    assert.deepStrictEqual(p.saves().map((r) => r.team), ["williams"]);
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["cortland", "williams"] });     // asked after the save
    assert.strictEqual(p.asks().length, 3);
    assert.strictEqual(p.status(), "On for Cortland and Williams games.");
  },
  async "if the database still can't say, the record is checked on the next visit"() {
    const ep = "https://web.push.apple.com/kept";
    const p = page({ follows: ["cortland", "williams"], sub: ep, permission: "granted", rpcTeams: null });
    await p.draw();
    await p.click("williams");
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["williams"], check: true });
    const asked = p.asks().length;
    await p.draw();                                         // still down: asked again, nothing lost
    assert.strictEqual(p.asks().length, asked + 1);
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["williams"], check: true });
    p.db.rpcTeams = ["cortland", "williams"];               // back: the database's list replaces the guess
    await p.draw();
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["cortland", "williams"] });
    assert.deepStrictEqual(p.el.buttons.map((b) => [b.id, b.text]), [["cortland", "Turn off"], ["williams", "Turn off"]]);
    await p.draw();
    assert.strictEqual(p.asks().length, asked + 2);         // confirmed: not asked on every visit after that
    // turning one off keeps the mark while the list is unconfirmed
    const q = page({ follows: ["cortland", "williams"], sub: ep, permission: "granted", rpcTeams: null,
                     saved: { endpoint: ep, teams: ["cortland", "williams"], check: true } });
    await q.draw();
    await q.click("cortland");
    assert.deepStrictEqual(q.record(), { endpoint: ep, teams: ["williams"], check: true });
  },
  async "turning another team on keeps the mark while the database still can't say"() {
    // the record is already marked (unconfirmed) and push_my_teams is still down: the new team is added, and the
    // mark stays so the next visit still asks (the record alone is never taken as the whole list)
    const ep = "https://web.push.apple.com/kept";
    const p = page({ follows: ["cortland", "williams"], sub: ep, permission: "granted", rpcTeams: null,
                     saved: { endpoint: ep, teams: ["cortland"], check: true } });
    await p.draw();
    await p.click("williams");
    assert.deepStrictEqual(p.saves().map((r) => r.team), ["williams"]);
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["cortland", "williams"], check: true });
    const asked = p.asks().length;
    p.db.rpcTeams = ["cortland", "utica", "williams"];       // back: it had Utica too, from before storage was cleared
    await p.draw();
    assert.strictEqual(p.asks().length, asked + 1);
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["cortland", "utica", "williams"] });
  },
  async "a renewed address keeps the mark on a record the database hasn't confirmed"() {
    const p = page({ follows: ["cortland", "williams"], sub: "https://fcm.googleapis.com/fcm/send/renewed", permission: "granted",
                     rpcTeams: null, saved: { endpoint: "https://fcm.googleapis.com/fcm/send/old", teams: ["williams"], check: true } });
    await p.draw();
    assert.deepStrictEqual(p.saves().map((r) => [r.endpoint, r.team]), [["https://fcm.googleapis.com/fcm/send/renewed", "williams"]]);
    assert.deepStrictEqual(p.record(), { endpoint: "https://fcm.googleapis.com/fcm/send/renewed", teams: ["williams"], check: true });
    p.db.rpcTeams = ["cortland", "williams"];                // the next visit asks, under the new address
    await p.draw();
    assert.deepStrictEqual(p.asks().slice(-1), [{ p_endpoint: "https://fcm.googleapis.com/fcm/send/renewed", p_auth: "phone-secret" }]);
    assert.deepStrictEqual(p.record(), { endpoint: "https://fcm.googleapis.com/fcm/send/renewed", teams: ["cortland", "williams"] });
  },
  async "a slow start of the app's helper changes nothing"() {
    // the phone didn't answer in 4 s: that isn't "no address", so the record stays and so does the Off switch
    const ep = "https://web.push.apple.com/abc";
    const p = page({ follows: ["williams"], sub: ep, permission: "granted", slowWorker: true, saved: { endpoint: ep, teams: ["williams"] } });
    await p.draw();
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["williams"] });
    assert.strictEqual(p.status(), "On for Williams games.");
    assert.deepStrictEqual(p.el.buttons.map((b) => [b.id, b.text]), [["williams", "Turn off"]]);
    assert.deepStrictEqual(p.calls, []);
    await p.click("williams");                           // still slow: says so, forgets nothing, deletes nothing
    assert.deepStrictEqual(p.record(), { endpoint: ep, teams: ["williams"] });
    assert.deepStrictEqual(p.drops(), []);
    assert.match(p.el.innerHTML, /the app(&#39;|')s offline helper isn(&#39;|')t running; close and reopen the app\)\./);
    assert.doesNotMatch(p.el.innerHTML, /Check your connection/);
  },
  async "a connection problem says to check the connection"() {
    const p = page({ follows: ["williams"], offline: true });
    await p.draw();
    await p.click("williams");
    assert.match(p.el.innerHTML, /Failed to fetch\)\. Check your connection and try again\./);
  },
  async "the database's own words when it says no"() {
    const p = page({ follows: ["williams"], answer: 400, message: "too many sign-ups from this network; try again in an hour" });
    await p.draw();
    await p.click("williams");
    assert.match(p.el.innerHTML, /Couldn&#39;t turn alerts on \(too many sign-ups from this network; try again in an hour\)|Couldn't turn alerts on \(too many sign-ups from this network; try again in an hour\)/);
    assert.doesNotMatch(p.el.innerHTML, /Check your connection/);         // its reason says what to do
    const q = page({ follows: ["williams"], answer: 400, message: "alerts are on for 12 teams on this phone already" });
    await q.draw();
    await q.click("williams");
    assert.match(q.el.innerHTML, /on for 12 teams on this phone already\)\.</);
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
