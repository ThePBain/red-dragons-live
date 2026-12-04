// Screen test only (test_screens.py's "neutral" tests serve it on /neutraltest.html, never in the site). It runs
// before every other script on the page, so it can seed what the phone remembers and stand in for files, and
// once the app has drawn it reports what only a browser can tell: where things sit on the screen, the theme,
// where Back goes, whether the page reloaded itself.
//   ?f=<id>,<id>   the teams this phone follows (st:v1:follows); ?f= alone: none
//   ?board=<url>   today's scoreboard comes from <url> (a data: address is read here, not fetched)
//   ?newv=<v>      version.json says <v>: a new version is out (the app's update check sees it)
//   ?nofeeds=1     every live-stats feed answers "not found" (no request leaves the machine)
//   ?feedurl=<url> every live-stats feed is <url> (the test server's testfeed.json, say)
//   ?moved=<url>   the page names a new address (<meta name="moved-to">), as the old address's build will
//   ?act=layout    the first screen: tops of the Follow prompt, today's list and its first row, any live card
//   ?act=nav:<hash>,<hash>,...  open each address in turn as taps on links would (new history entries), then
//                  tap the page's back link: each step's tab lit and back link, and where Back landed
//   ?scroll=<y>    (with nav) scroll the first page down to y before going on; reports where Back left the page
//   ?act=theme:<pick>  open More > Settings and pick an appearance (system, light or dark)
//   ?act=picker    open the team picker from the page's first [data-picker] button: its line, groups, rows
//   ?act=moved     the move banner: its text and link
//   ?act=segs      the page's section links (nav.seg): their widths, and whether they all fit
//   ?act=none      only the page as drawn (and whether it reloaded: "search", "updbar")
//   ?wait=<ms>     wait this long after drawing before reporting
//   ?frame=<w>x<h> the page in a frame that size (a 375-px phone), the report copied out to this page
// It writes what it saw into <pre id="neutralresult"> (JSON), and, inside a frame (?frame), sends it to the page
// around it.
(() => {
  const q = new URLSearchParams(location.search);
  // ?frame=<w>x<h>: this page becomes only a frame of that size holding the same address without ?frame (headless
  // Chrome's window is never narrower than 500 px); the frame's report is copied out here
  const fr = /^(\d+)x(\d+)$/.exec(q.get("frame") || "");
  if (fr && window === window.top) {
    q.delete("frame");
    const f = document.createElement("iframe");
    f.width = fr[1]; f.height = fr[2]; f.style.border = "0";
    f.src = `${location.pathname}?${q}${location.hash}`;
    window.addEventListener("message", (e) => {
      const pre = document.createElement("pre");
      pre.id = "neutralresult"; pre.textContent = e.data;
      document.documentElement.appendChild(pre);
    });
    // (the outer page's own app still runs: it only sits behind the frame)
    window.addEventListener("load", () => { document.body.innerHTML = ""; document.body.appendChild(f); });
    return;
  }
  const act = q.get("act") || "none";
  const errors = [];
  window.addEventListener("error", (e) => errors.push("error: " + (e.message || String(e))));
  window.addEventListener("unhandledrejection", (e) => errors.push("unhandled: " + String(e.reason && (e.reason.stack || e.reason))));
  try { if (q.has("f")) localStorage.setItem("st:v1:follows", JSON.stringify(q.get("f") ? q.get("f").split(",") : [])); } catch (e) { errors.push("seeding: " + e); }
  if (q.get("moved")) { const m = document.createElement("meta"); m.name = "moved-to"; m.content = q.get("moved"); document.head.appendChild(m); }
  const real = window.fetch.bind(window);
  const json = (x) => new Response(typeof x === "string" ? x : JSON.stringify(x), { headers: { "Content-Type": "application/json" } });
  window.fetch = (url, o) => {
    const u = String(url);
    if (q.get("newv") && u.startsWith("version.json")) return Promise.resolve(json({ v: q.get("newv") }));
    if (q.get("feedurl") && u.startsWith("https://sidearmstats.com/")) return real(q.get("feedurl"), o);
    if (q.get("nofeeds") && u.startsWith("https://sidearmstats.com/")) return Promise.resolve(new Response("", { status: 404 }));
    if (q.get("board") && u.startsWith("data/scoreboard.json")) {
      const b = q.get("board"), m = /^data:application\/json;base64,(.*)$/.exec(b);
      return m ? Promise.resolve(json(atob(m[1]))) : real(b, o);
    }
    return real(url, o);
  };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const top = (sel) => { const el = document.querySelector(sel); return el ? Math.round(el.getBoundingClientRect().top) : null; };
  const lit = () => (document.querySelector("nav.tabs a.on") || { dataset: {} }).dataset.tab || null;
  const back = () => { const a = document.querySelector("#app a.back"); return a ? { text: a.textContent.trim(), href: a.getAttribute("href") } : null; };
  const drawn = () => document.querySelector("#app section") && !document.querySelector("#tp, #gamePanel > .empty");
  const settle = async () => { await wait(50); for (let i = 0; i < 60 && !drawn(); i++) await wait(100); await wait(600); };
  const theme = () => ({ attr: document.documentElement.dataset.theme || null,
    metas: [...document.querySelectorAll('meta[name="theme-color"]')].map((m) => m.content),
    bg: getComputedStyle(document.body).backgroundColor });
  window.addEventListener("load", async () => {
    await settle();
    if (q.get("wait")) await wait(Number(q.get("wait")));   // (the update check runs every 2 minutes)
    const out = { act };
    try {
      if (act === "layout") {
        for (let i = 0; i < 40 && !document.querySelector("#d3 .game, #d3 .empty:not(:first-child)"); i++) await wait(100);
        const row = document.querySelector("#d3 .game");
        Object.assign(out, { vh: innerHeight, vw: innerWidth, prompt: top("#followprompt"), list: top("#d3"), firstRow: top("#d3 .game"),
          rowBottom: row ? Math.round(row.getBoundingClientRect().bottom) : null, live: top("#live"),
          order: [...document.querySelectorAll("#app > section")].map((s) => s.id).filter(Boolean) });
      } else if (act.startsWith("nav:")) {
        out.steps = [];
        const start = history.length;
        for (const h of act.slice(4).split(",")) {
          location.hash = h;
          // drawn once the app has marked this new history entry as its own (app.js trackHistory)
          for (let i = 0; i < 60 && !(history.state && typeof history.state.rdlDepth === "number"); i++) await wait(50);
          await settle();
          if (!out.steps.length && q.get("scroll")) {
            for (let i = 0; i < 40 && document.documentElement.scrollHeight < Number(q.get("scroll")) + innerHeight; i++) await wait(100);
            window.scrollTo(0, Number(q.get("scroll"))); await wait(100); out.scrolledTo = Math.round(window.scrollY);
          }
          out.steps.push({ hash: location.hash, tab: lit(), back: back() });
        }
        const before = location.hash, a = document.querySelector("#app a.back");
        if (a) { a.click(); await settle(); if (q.get("scroll")) await wait(1500); }
        out.scrollBack = Math.round(window.scrollY);
        out.backFrom = before;
        out.landed = location.hash;
        out.tab = lit();
        out.grew = history.length - start;        // entries added (Back through history adds none)
      } else if (act.startsWith("theme:")) {
        out.before = theme();
        location.hash = "#more/settings";
        await settle();
        const b = document.querySelector(`[data-theme-pick="${act.slice(6)}"]`);
        out.found = !!b;
        if (b) { b.click(); await wait(200); }
        out.after = theme();
        out.checked = [...document.querySelectorAll("[data-theme-pick]")].filter((x) => x.getAttribute("aria-checked") === "true").map((x) => x.dataset.themePick);
        out.stored = localStorage.getItem("st:v1:theme");
        out.alertsLink = !!document.querySelector('#settings a[href="#alerts"]');
        out.teamLink = (document.querySelector("#teamlink") || { getAttribute: () => null }).getAttribute("href");
      } else if (act === "picker") {
        const b = document.querySelector("[data-picker]");
        if (b) { b.click(); await wait(300); }
        const d = document.querySelector("#picker");
        out.what = ((d && d.querySelector("#pkwhat")) || {}).textContent || "";
        out.groups = d ? [...d.querySelectorAll("#pres h3.grp")].map((h) => h.textContent.trim()) : [];
        out.names = d ? [...d.querySelectorAll("#pres .pkrow b")].map((x) => x.textContent.trim()) : [];
        out.confs = d ? [...d.querySelectorAll("#pres .pkrow small")].map((x) => x.textContent.trim()) : [];
      } else if (act === "segs") {             // a page's section links: each one's width, and whether they all fit
        const n = document.querySelector("#app nav.seg");
        out.segs = n ? { fits: n.scrollWidth <= n.clientWidth, scroll: n.scrollWidth, client: n.clientWidth,
          items: [...n.querySelectorAll("a")].map((a) => [a.textContent.trim(), Math.round(a.getBoundingClientRect().width)]) } : null;
      } else if (act === "moved") {
        const a = document.querySelector("#movedgo");
        out.moved = a ? { text: document.querySelector("#moved").textContent.replace(/\s+/g, " ").trim(), href: a.getAttribute("href") } : null;
      }
      out.hash = location.hash;
      out.search = location.search;
      out.updbar = !!document.querySelector("#updbar");
      out.follows = window.Store ? window.Store.follows() : null;
      out.note = ((document.querySelector("#importnote span") || {}).textContent || "").trim();
    } catch (e) { errors.push(String(e && (e.stack || e))); }
    out.errors = errors;
    const pre = document.createElement("pre");
    pre.id = "neutralresult";
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
    if (window.parent !== window) window.parent.postMessage(pre.textContent, "*");   // shown in a phone-sized frame
  });
})();
