"use strict";
// Goal alerts from the app itself (#alerts): Web Push. The phone's push address is saved in the
// database (supabase/003); the alert job on GitHub sends each goal, period end and final to every
// address. Shown only once the site has a push key (S.push, from supabase.json via export_site.py).
// Alerts go out for the build team's games only, for now (persp: season.json's team, never a name written
// here). The page says so to everyone, and anyone following another team reads that its alerts aren't
// available yet; the build team's own section (and how a phone turns it on) is the same for every viewer.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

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

function renderAlertsPage() {
  $("#app").insertAdjacentHTML("beforeend", `${backHome()}<section class="panel" id="alertsp"></section>`);
  drawAlerts();
}

async function drawAlerts(note = "") {
  const el = $("#alertsp");
  if (!el) return;
  const team = persp.name, v = viewId(), other = v && v !== focusId() ? nameOf(v) : null;
  const head = `<div class="between"><h2>Goal alerts</h2></div>
    <p class="meta">${other ? `Alerts for ${esc(other)} games aren't available yet. ` : ""}For now, goal alerts are sent only for ${esc(team)} games.</p>
    <p class="meta">A notification on this phone for every ${esc(team)} goal, each period's end and the final, with the live win chance.</p>`;
  const say = (body) => { el.innerHTML = head + body + (note ? `<p class="warn" role="status">${esc(note)}</p>` : ""); };
  if (!pushReady()) return say(`<p class="empty">Alerts from the app aren't switched on yet.</p>`);
  if (!pushSupported()) {
    return say(iPhone() && !installed()
      ? `<p>On iPhone, alerts work in the app on your home screen:</p>
         <ol class="steps"><li>Tap the Share button <span aria-hidden="true">(the square with an arrow)</span>.</li>
         <li>Tap <b>Add to Home Screen</b>.</li><li>Open the app from your home screen and come back here.</li></ol>`
      : `<p class="empty">This browser can't receive alerts. Try Chrome, Safari or Firefox, or the app on your home screen.</p>`);
  }
  if (Notification.permission === "denied") {
    return say(`<p>Notifications are blocked for this app. Turn them on in your phone's settings
      (iPhone: Settings → Notifications → this app), then come back here.</p>`);
  }
  const sub = await currentSub();
  if (!el.isConnected) return;                 // moved on while asking: this page is gone
  if (sub && Notification.permission === "granted") {
    say(`<p><b>On.</b> Alerts for ${esc(team)} games come to this phone.</p>
      <button type="button" id="pushoff">Turn off</button>`);
    const off = el.querySelector("#pushoff");
    if (off) off.onclick = async () => {
      try { await sub.unsubscribe(); } catch (e) {}        // the alert job forgets the address when it next sends
      if (el.isConnected) drawAlerts("Turned off.");
    };
    return;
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
