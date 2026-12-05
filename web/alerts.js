"use strict";
// Goal alerts from the app itself (#alerts): Web Push, team by team. The phone's push address is saved in the
// database once per team it wants alerts for (supabase/004: one row per phone and team); the alert job on
// GitHub (alerts/tracker.py) follows every game of a team that has phones and sends each goal, period end and
// final to them. Offered only once the site has a push key (S.push, from supabase.json via export_site.py).
// Every followed team gets its own On/Off switch; turning one off removes only that team's row, proven with the
// phone's own secret (push_unsubscribe), and turning off the last one ends the phone's push address. The phone
// keeps which teams it turned on (ST "alerts": { endpoint, teams }) so the page and More > Settings can say so
// without asking the database (which the app can't read). Every phone gets the steps for adding the app to its
// home screen (iPhone alerts need that, and it's where the app opens fastest). Reachable from More > Settings.
const pushReady = () => !!(S && S.push && S.push.vapid_public_key && S.push.url && S.push.key);
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const iPhone = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const installed = () => window.navigator.standalone || matchMedia("(display-mode: standalone)").matches;
const ALERT_ID = /^[a-z0-9][a-z0-9-]{1,59}$/;    // a team id the database takes (supabase/004)

// the push key as the bytes the browser wants (it's published as base64url)
function keyBytes(b64) {
  const s = (b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

// an error whose words say it all (the database's own reason, or what to do): shown without "check your connection"
function plainError(msg) { const e = new Error(msg); e.own = true; return e; }

// the app's service worker (sw.js); if it never starts (it failed to install), say so instead of waiting forever
function worker(ms = 4000) {
  return Promise.race([navigator.serviceWorker.ready,
    new Promise((_, no) => setTimeout(() => no(plainError("the app's offline helper isn't running; close and reopen the app")), ms))]);
}

// the phone's push address: its subscription, null when it has none, or undefined when the phone didn't say (a
// slow start of the app's helper at the rink): then nothing is changed on its account
async function currentSub() {
  try { const reg = await worker(); return await reg.pushManager.getSubscription(); } catch (e) { return undefined; }
}

// ---- what this phone turned on: { endpoint, teams: [ids], check?: true }, kept on the phone ----
// check: the database couldn't say which teams this phone had when one was turned on, so the database may hold
// more; the page asks it again on each visit until it answers.
function alertRecord() {
  const r = ST.get("alerts", null);
  if (!r || typeof r !== "object") return null;
  const teams = Array.isArray(r.teams) ? r.teams.filter((t, i, a) => typeof t === "string" && ALERT_ID.test(t) && a.indexOf(t) === i) : [];
  return { endpoint: typeof r.endpoint === "string" ? r.endpoint : "", teams, check: r.check === true };
}
const alertTeams = () => (alertRecord() || { teams: [] }).teams;
function keepRecord(endpoint, teams, check = false) {
  const r = { endpoint: endpoint || "", teams: teams.slice() };
  if (check && r.endpoint) r.check = true;
  ST.set("alerts", r);
}

// what the database said, in its own words when it gave some (the sign-up limits explain themselves)
async function dbError(r) {
  let msg = "";
  try { const j = await r.json(); msg = j && typeof j.message === "string" ? j.message : ""; } catch (e) {}
  return msg && msg.length < 120 ? plainError(msg) : new Error(`the database said ${r.status}`);
}
function dbHeaders() {
  return { apikey: S.push.key, Authorization: `Bearer ${S.push.key}`, "Content-Type": "application/json", Prefer: "return=minimal" };
}

// Save the address for one team. A second save of the same address and team is refused as a duplicate: fine.
async function saveSub(sub, team) {
  const j = sub.toJSON();
  const r = await fetch(`${S.push.url}/rest/v1/push_subscriptions`, {
    method: "POST", headers: dbHeaders(),
    body: JSON.stringify({ endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth, team }),
  });
  if (!r.ok && r.status !== 409) throw await dbError(r);
}

// Remove the address for one team (or, team null, for all of them). Only this phone can: it proves it with its
// own secret (auth), which the database checks.
async function dropSub(sub, team) {
  const j = sub.toJSON();
  const r = await fetch(`${S.push.url}/rest/v1/rpc/push_unsubscribe`, {
    method: "POST", headers: dbHeaders(),
    body: JSON.stringify({ p_endpoint: j.endpoint, p_auth: j.keys.auth, p_team: team }),
  });
  if (!r.ok) throw await dbError(r);
}

// The teams the database has for this phone (supabase/004's push_my_teams; only this phone can ask, with its own
// secret), or null if it can't say. For a phone whose record here is missing (storage cleared) or lost.
async function savedTeams(sub) {
  try {
    const j = sub.toJSON(), h = dbHeaders();
    delete h.Prefer;
    const r = await fetch(`${S.push.url}/rest/v1/rpc/push_my_teams`, {
      method: "POST", headers: h, body: JSON.stringify({ p_endpoint: j.endpoint, p_auth: j.keys.auth }),
    });
    if (!r.ok) return null;
    const v = await r.json();
    if (!Array.isArray(v)) return null;
    return v.map((x) => (typeof x === "string" ? x : x && x.team))
      .filter((t, i, a) => typeof t === "string" && ALERT_ID.test(t) && a.indexOf(t) === i);
  } catch (e) { return null; }
}

// the teams this phone can switch alerts for: the ones it follows, then any still on that it stopped following
function alertIds() {
  const out = ST.follows().filter((id) => ALERT_ID.test(id));
  for (const t of alertTeams()) if (out.indexOf(t) < 0) out.push(t);
  return out;
}
// their names, or null when there are none (the bell in the header shows only when there are)
function alertsFor() {
  const ids = alertIds();
  return ids.length ? listTxt(ids.map(nameOf)) : null;
}
const listTxt = (xs) => (xs.length < 3 ? xs.join(" and ") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
// what alerts this phone has, in one line: the same words on this page and in More > Settings. Until the site has
// a push key nobody can turn them on, so it says only that; after that, which teams have them on.
function alertsStatus() {
  if (!pushReady()) return "Goal alerts from the app aren't available yet. This page will offer them once they are.";
  const on = alertTeams(), rest = ST.follows().filter((id) => ALERT_ID.test(id) && on.indexOf(id) < 0);
  if (on.length) return `On for ${listTxt(on.map(nameOf))} games.${rest.length ? ` You can turn them on for ${listTxt(rest.map(nameOf))} too.` : ""}`;
  if (rest.length) return "Available for every team you follow. Turn them on team by team.";
  return "Follow a team to get alerts for its games.";
}

function renderAlertsPage() {
  $("#app").insertAdjacentHTML("beforeend", `${backHome()}<section class="panel" id="alertsp"></section><section class="panel" id="homescreen"></section>`);
  drawHomeScreen();
  drawAlerts();
}

// adding the app to the home screen: how, on this phone (or that it's done)
function drawHomeScreen() {
  const el = $("#homescreen");
  if (!el) return;
  if (installed()) { el.innerHTML = `<h2>On your home screen</h2><p class="meta">You're using the app from your home screen.</p>`; return; }
  el.innerHTML = `<h2>Add it to your home screen</h2>
    <p class="meta">It opens like an app, fast, and keeps the last scores for when the rink has no signal.</p>
    ${iPhone() ? `<ol class="steps"><li>In Safari, tap the Share button <span aria-hidden="true">(the square with an arrow)</span>.</li>
      <li>Tap <b>Add to Home Screen</b>, then <b>Add</b>.</li></ol>`
      : `<ol class="steps"><li>Open the browser's menu <span aria-hidden="true">(⋮ in Chrome)</span>.</li>
      <li>Tap <b>Add to Home screen</b> or <b>Install app</b>.</li></ol>`}`;
}

// Bring the phone's record in line with its push address: the phone didn't say (undefined) -> nothing changes; no
// address -> nothing is on; a new address (the browser renewed it) -> each team saved again under it (the alert job
// drops the old one when it's refused); an address with no teams on record here, or a record the database
// couldn't confirm (check) -> the database says which.
async function syncRecord(sub) {
  if (sub === undefined) return;
  const rec = alertRecord();
  if (!sub) { if (rec && rec.teams.length) keepRecord("", []); return; }
  if (rec && rec.endpoint === sub.endpoint && !rec.check) return;
  if (rec && rec.endpoint !== sub.endpoint && rec.teams.length) {
    for (const t of rec.teams) await saveSub(sub, t);
    keepRecord(sub.endpoint, rec.teams, rec.check);
    return;
  }
  const teams = await savedTeams(sub);
  if (teams) keepRecord(sub.endpoint, teams);          // can't say: asked again on the next visit
}
// the phone's subscription for a tap, or an error that says why it can't be had
async function phoneSub() { const reg = await worker(); return reg.pushManager.getSubscription(); }
const alertFailed = (what, e) => `Couldn't turn alerts ${what} (${(e && e.message) || e}).${e && e.own ? "" : " Check your connection and try again."}`;

async function drawAlerts(note = "") {
  const el = $("#alertsp");
  if (!el) return;
  const f = ST.follows();
  // what they are, then what this phone has (alertsStatus: one line, the same as in Settings)
  const head = () => `<div class="between"><h2>Goal alerts</h2></div>
    <p class="meta">A notification on your phone for each goal, each period's end and the final, with the live win chance.</p>
    <p class="meta" id="alertstatus">${esc(alertsStatus())}</p>
    ${!f.length && pushReady() ? `<div class="row"><button type="button" class="followbtn" data-picker aria-haspopup="dialog"><span aria-hidden="true">☆</span> Choose teams</button></div>` : ""}`;
  const say = (body) => { el.innerHTML = head() + body + (note ? `<p class="warn" role="status">${esc(note)}</p>` : ""); };
  if (!pushReady()) return say("");
  const sub = pushSupported() && Notification.permission === "granted" ? await currentSub() : null;
  if (!el.isConnected) return;                 // moved on while asking: this page is gone
  if (pushSupported()) { try { await syncRecord(sub); } catch (e) { /* tried again on the next visit */ } }
  if (!el.isConnected) return;
  const ids = alertIds(), on = alertTeams();
  if (!ids.length) return say("");             // follows no team: the line above says how to start
  if (!on.length && !pushSupported()) {
    return say(iPhone() && !installed()
      ? `<p>On iPhone, alerts work in the app on your home screen. Add it there (the steps are below), open it from your home screen and come back here.</p>`
      : `<p class="empty">This browser can't receive alerts. Try Chrome, Safari or Firefox, or the app on your home screen.</p>`);
  }
  if (!on.length && Notification.permission === "denied") {
    return say(`<p>Notifications are blocked for this app. Turn them on in your phone's settings
      (iPhone: Settings → Notifications → this app), then come back here.</p>`);
  }
  // one row per team: its name, whether it's on, and the switch
  say(ids.map((id) => {
    const isOn = on.indexOf(id) >= 0, name = nameOf(id);
    return `<div class="between alertrow"><span>${esc(name)}${isOn ? " <b>On</b>" : ""}</span>
      <button type="button" class="sm${isOn ? "" : " showall"}" data-alert="${esc(id)}" data-on="${isOn ? 1 : 0}"
        aria-label="${esc(`${isOn ? "Turn off" : "Turn on"} goal alerts for ${name}`)}">${isOn ? "Turn off" : "Turn on"}</button></div>`;
  }).join(""));
  const lock = () => el.querySelectorAll("[data-alert]").forEach((x) => { x.disabled = true; });
  el.querySelectorAll("[data-alert]").forEach((b) => {
    b.onclick = () => (b.dataset.on === "1" ? turnOff(b.dataset.alert) : turnOn(b.dataset.alert));
  });

  async function turnOn(id) {
    lock();
    try {
      const p = await Notification.requestPermission();       // straight from the tap (iPhone needs that)
      if (!el.isConnected) return;
      if (p !== "granted") return drawAlerts(p === "denied" ? "" : "Alerts stay off until you allow notifications.");
      const reg = await worker();
      if (!el.isConnected) return;
      const had = await reg.pushManager.getSubscription();
      const s = had || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(S.push.vapid_public_key) });
      // any record of this phone brought in line with its address first (a renewed address saved again; with no
      // record here, the database says which teams it has), so turning one team on never forgets the others. A
      // brand-new address has nothing in the database yet.
      const before = alertRecord();
      if (!had && !(before && before.teams.length)) keepRecord(s.endpoint, []);
      else await syncRecord(s);
      const rec = alertRecord(), mine = rec && rec.endpoint === s.endpoint;
      await saveSub(s, id);
      // the database couldn't say which teams this phone has: it's answering now, so ask again; if it still
      // can't, the record is marked to be checked on the next visit (never taken as the whole list)
      let teams = mine && !rec.check ? rec.teams.slice() : await savedTeams(s);
      const check = !teams;
      if (!teams) teams = mine ? rec.teams.slice() : [];
      if (teams.indexOf(id) < 0) teams.push(id);
      keepRecord(s.endpoint, teams, check);
      if (el.isConnected) drawAlerts(`Done: alerts for ${nameOf(id)} games are on for this phone.`);
    } catch (e) {
      if (el.isConnected) drawAlerts(alertFailed("on", e));
    }
  }

  async function turnOff(id) {
    lock();
    const rec = alertRecord(), left = alertTeams().filter((t) => t !== id);
    try {
      const s = sub === undefined ? await phoneSub() : sub;   // the page's look timed out: ask again, now
      if (s) await dropSub(s, left.length ? id : null);       // the last team: every row of this phone goes
      if (s && !left.length) { try { await s.unsubscribe(); } catch (e) {} }
      keepRecord(left.length && s ? s.endpoint : "", left, !!(rec && rec.check));
      if (el.isConnected) drawAlerts(`Turned off for ${nameOf(id)} games.`);
    } catch (e) {
      if (el.isConnected) drawAlerts(alertFailed("off", e));
    }
  }
}
