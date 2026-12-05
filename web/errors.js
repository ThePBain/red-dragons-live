// Script errors on phones, reported to the app's database (the client_errors table,
// supabase/005_client_errors.sql) so the health check can tell the owner (cloud/health.py).
// Off until the build turns it on (flags.json "error_reports", which puts S.errors = {url, key} in
// season.json); until then nothing leaves the phone. Load it first, so it sees errors in every other script.
//
// What a report holds, and nothing else: the error's message (with web addresses, email addresses and long
// numbers taken out), which of the app's own files and line it came from, the app's version, and the
// screen's name (#game, #standings). Nothing about the phone, its owner or the teams they follow.
// Limits: the same error once per page, at most 5 a page and 20 a day per phone; the database has its own.
(function () {
  "use strict";
  const PAGE_MAX = 5, DAY_MAX = 20, DAY_KEY = "rdl-error-reports";
  let config = null, sent = 0;
  const queue = [], seen = new Set();

  const clean = (s, n) => String(s == null ? "" : s)
    .replace(/[a-z][a-z0-9+.-]*:\/\/[^\s'")]+/gi, (u) => { const f = ownFile(u); return f || "[address]"; })
    .replace(/\bwww\.[^\s'")]+/gi, "[address]")
    .replace(/[^\s@'"]+@[^\s@'"]+\.[a-z]{2,}/gi, "[email]")
    .replace(/\d{7,}/g, "[number]")
    .replace(/\s+/g, " ").trim().slice(0, n);

  // "game.js" for one of this site's own files; null for anything else (another site, an extension)
  function ownFile(url) {
    try {
      const u = new URL(url, location.href);
      if (u.origin !== location.origin) return null;
      const f = u.pathname.split("/").pop();
      return /^[a-z0-9_-]+\.(js|html)$/i.test(f) ? f : (f === "" ? "index.html" : null);
    } catch (e) { return null; }
  }

  // the build's version: a hash (hex digits) and nothing else, read as is (clean() would turn a run of
  // digits into "[number]", which the database refuses); anything else is left out
  function version() {
    const m = document.querySelector('meta[name="rdl-version"]');
    const v = m ? String(m.content || "").trim().toLowerCase() : "";
    return /^[0-9a-f]{1,20}$/.test(v) ? v : "";
  }

  function screen() {
    const m = /^#\/?([a-z-]+)/i.exec(location.hash || "");
    return m ? m[1].toLowerCase().slice(0, 20) : "home";
  }

  // the build's settings: given by configure(), else read from the season data once app.js has it
  function settings() {
    if (config) return config;
    try {
      // eslint-disable-next-line no-undef
      const s = typeof S !== "undefined" && S ? S.errors : null;   // app.js's season data, when loaded
      if (s && s.url && s.key) config = s;
    } catch (e) { /* app.js hasn't got that far */ }
    return config;
  }

  function underDayLimit() {
    try {
      const today = new Date().toISOString().slice(0, 10);
      const d = JSON.parse(localStorage.getItem(DAY_KEY) || "{}");
      const n = d.day === today ? d.n || 0 : 0;
      if (n >= DAY_MAX) return false;
      localStorage.setItem(DAY_KEY, JSON.stringify({ day: today, n: n + 1 }));
    } catch (e) { /* no storage (private browsing): the page limit still holds */ }
    return true;
  }

  function post(c, row) {
    const url = String(c.url).replace(/\/+$/, "") + "/rest/v1/client_errors";
    try {
      if (typeof fetch === "function") {
        // keepalive: it still goes out if the page is closing, like a beacon, and can carry the key
        fetch(url, { method: "POST", keepalive: true, body: JSON.stringify(row), headers: {
          apikey: c.key, Authorization: `Bearer ${c.key}`, "Content-Type": "application/json", Prefer: "return=minimal" } })
          .catch(() => {});
        return;
      }
      if (navigator.sendBeacon) {
        const body = new URLSearchParams(Object.entries(row).map(([k, v]) => [k, String(v)]));
        navigator.sendBeacon(`${url}?apikey=${encodeURIComponent(c.key)}`, body);
      }
    } catch (e) { /* reporting must never cause an error of its own */ }
  }

  function flush() {
    const c = settings();
    if (!c) return;
    while (queue.length) {
      const row = queue.shift();
      if (!underDayLimit()) { queue.length = 0; return; }
      post(c, row);
    }
  }

  function report(message, file, line, column) {
    try {
      const msg = clean(message, 200);
      const source = file ? ownFile(file) : null;
      if (!msg || (file && !source)) return false;             // another site's script or an extension: not ours
      if (/^script error\.?$/i.test(msg)) return false;        // the browser hid the details: nothing to act on
      const id = `${msg}|${source}|${line}`;
      if (seen.has(id) || sent >= PAGE_MAX) return false;
      seen.add(id);
      sent++;
      queue.push({ message: msg, source: source || "", line: Number(line) || 0, col: Number(column) || 0,
        version: version(), screen: screen() });
      flush();
      return true;
    } catch (e) { return false; }
  }

  window.addEventListener("error", (e) => {
    if (!e || e.target !== window && e.target && e.target.tagName) return;   // a failed image or script load
    report(e.message || (e.error && e.error.message), e.filename, e.lineno, e.colno);
  });
  window.addEventListener("unhandledrejection", (e) => {
    const r = e && e.reason;
    if (r && r.name === "AbortError") return;                  // a fetch the app cancelled on purpose
    const where = r && r.stack ? /((?:https?:)?\/\/[^\s)]+?):(\d+):(\d+)/.exec(r.stack) : null;
    report(`Unhandled: ${r && r.message ? r.message : r}`, where ? where[1] : "", where ? where[2] : 0, where ? where[3] : 0);
  });
  // errors from before the settings arrived go out once they do, or as the page is put away
  addEventListener("pagehide", flush);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flush(); });

  window.RDLErrors = {
    configure(c) { if (c && c.url && c.key) { config = c; flush(); } },
    report,
  };
})();
