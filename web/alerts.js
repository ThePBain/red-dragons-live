"use strict";
// Goal alerts from the app itself (#alerts): Web Push. The phone's push address is saved in the
// database (supabase/003); the alert job on GitHub sends each goal, period end and final to every
// address. Offered only once the site has a push key (S.push, from supabase.json via export_site.py).
// Alerts go out for one team's games so far, the build team's (persp: season.json's team, never a name written
// here). So the page names that team only to a phone that follows it; anyone else reads plainly that alerts
// aren't available for their teams yet, without one team put in front of them. A phone already signed up
// can always turn alerts off. Every phone gets the steps for adding the app to its home screen (iPhone alerts
// need that, and it's where the app opens fastest). The page is reachable from More > Settings at any time.
const pushReady = () => !!(S && S.push && S.push.vapid_public_key && S.push.url && S.push.key);
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const iPhone = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const installed = () => window.navigator.standalone || matchMedia("(display-mode: standalone)").matches;

// the push key as the bytes the browser wants (it's published as base64url)
function keyBytes(b64) {
  const s = (b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

// the app's service worker (sw.js); if it never starts (it failed to install), say so instead of waiting forever
function worker(ms = 4000) {
  return Promise.race([navigator.serviceWorker.ready,
    new Promise((_, no) => setTimeout(() => no(new Error("the app's offline helper isn't running; close and reopen the app")), ms))]);
}

async function currentSub() {
  try { const reg = await worker(); return await reg.pushManager.getSubscription(); } catch (e) { return null; }
}

// Save the address. A second save of the same address is refused as a duplicate: that's fine.
async function saveSub(sub) {
  const j = sub.toJSON();
  const r = await fetch(`${S.push.url}/rest/v1/push_subscriptions`, {
    method: "POST",
    headers: { apikey: S.push.key, Authorization: `Bearer ${S.push.key}`, "Content-Type": "application/json", Prefer: "return=minimal" },
    body: JSON.stringify({ endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth, team: persp.team }),
  });
  if (!r.ok && r.status !== 409) throw new Error(`the database said ${r.status}`);
}

// what alerts this phone can have, in one line: the same words on this page and in More > Settings. Until the
// site has a push key nobody can turn them on, so it says only that; after that, which followed teams have them.
const alertsFor = () => (ST.isFollowing(focusId()) ? persp.name : null);
const listTxt = (xs) => (xs.length < 3 ? xs.join(" and ") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
function alertsStatus() {
  const team = alertsFor(), f = ST.follows();
  const others = f.filter((id) => id !== focusId()).map(nameOf);
  if (!pushReady()) return "Goal alerts from the app aren't available yet. This page will offer them once they are.";
  if (team) return `Available for ${team} games.${others.length ? ` Not yet for ${listTxt(others)} games.` : ""}`;
  return others.length ? `Not available yet for ${listTxt(others)} games. They're being tried on one team's games first; this page will offer them for your teams once they're covered.`
    : "Not available for most teams yet. Follow your teams, and this page will offer alerts for them once they're covered.";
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

async function drawAlerts(note = "") {
  const el = $("#alertsp");
  if (!el) return;
  const team = alertsFor(), f = ST.follows();
  // what they are, then what this phone can have (alertsStatus: one line, the same as in Settings)
  const head = `<div class="between"><h2>Goal alerts</h2></div>
    <p class="meta">A notification on your phone for each goal, each period's end and the final, with the live win chance.</p>
    <p class="meta" id="alertstatus">${esc(alertsStatus())}</p>
    ${!f.length && pushReady() ? `<div class="row"><button type="button" class="followbtn" data-picker aria-haspopup="dialog"><span aria-hidden="true">☆</span> Choose teams</button></div>` : ""}`;
  const say = (body) => { el.innerHTML = head + body + (note ? `<p class="warn" role="status">${esc(note)}</p>` : ""); };
  if (!pushReady()) return say("");
  const sub = pushSupported() ? await currentSub() : null;
  if (!el.isConnected) return;                 // moved on while asking: this page is gone
  if (sub && Notification.permission === "granted") {     // signed up already (whatever it follows now): it can stop
    say(`<p><b>On.</b> Alerts${team ? ` for ${esc(team)} games` : ""} come to this phone.</p>
      <button type="button" id="pushoff">Turn off</button>`);
    const off = el.querySelector("#pushoff");
    if (off) off.onclick = async () => {
      try { await sub.unsubscribe(); } catch (e) {}        // the alert job forgets the address when it next sends
      if (el.isConnected) drawAlerts("Turned off.");
    };
    return;
  }
  if (!team) return say("");                   // nothing this phone follows has alerts yet: nothing to turn on
  if (!pushSupported()) {
    return say(iPhone() && !installed()
      ? `<p>On iPhone, alerts work in the app on your home screen. Add it there (the steps are below), open it from your home screen and come back here.</p>`
      : `<p class="empty">This browser can't receive alerts. Try Chrome, Safari or Firefox, or the app on your home screen.</p>`);
  }
  if (Notification.permission === "denied") {
    return say(`<p>Notifications are blocked for this app. Turn them on in your phone's settings
      (iPhone: Settings → Notifications → this app), then come back here.</p>`);
  }
  say(`<button type="button" class="showall" id="pushon">Turn on goal alerts</button>`);
  const on = el.querySelector("#pushon");
  if (!on) return;
  on.onclick = async () => {
    on.disabled = true;
    try {
      const p = await Notification.requestPermission();       // straight from the tap (iPhone needs that)
      if (!el.isConnected) return;
      if (p !== "granted") return drawAlerts(p === "denied" ? "" : "Alerts stay off until you allow notifications.");
      const reg = await worker();
      if (!el.isConnected) return;
      const s = (await reg.pushManager.getSubscription()) ||
        await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(S.push.vapid_public_key) });
      // once the phone has an address, save it even if the page has gone: an address the database doesn't have
      // would read as "On" next time with no alerts ever coming
      await saveSub(s);
      if (el.isConnected) drawAlerts("Done: alerts are on for this phone.");
    } catch (e) {
      if (el.isConnected) drawAlerts(`Couldn't turn alerts on (${e.message || e}). Check your connection and try again.`);
    }
  };
}
