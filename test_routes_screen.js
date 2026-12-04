// Screen test only (test_screens.py serves it on /routes.html, never in the site). Runs before every other
// script on the page, so it sees every error the app throws and can seed what the phone remembers.
//   ?f=<id>,<id>   the teams this phone follows (st:v1:follows); ?f= alone: none
//   ?oldtab=<tab>  the one-team app's saved tab (rdl-tab), as a phone that used it has
//   ?click=follow  once the page is drawn, tap the team page's Follow button
//   ?feedall=<url> every live feed comes from <url> (LiveFeed's address, set after app.js sets its own)
//   ?board=<url>   today's scoreboard (data/scoreboard.json) comes from <url>
//   ?click=pick:<id>  tap the "Follow a team" prompt's button, follow <id> in the picker, tap Done, then open
//                  My teams: what each step showed goes in "picker"
// Once the app has drawn (and the page's own loading is done), it writes what it saw into
// <pre id="routeresult"> (JSON): the address it ended on, the page's headings, errors, follows.
(() => {
  const errors = [];
  window.addEventListener("error", (e) => errors.push("error: " + (e.message || String(e))));
  window.addEventListener("unhandledrejection", (e) => errors.push("unhandled: " + String(e.reason && (e.reason.stack || e.reason))));
  const ce = console.error.bind(console);
  console.error = (...a) => { errors.push("console.error: " + a.map((x) => String(x && x.stack || x)).join(" ")); ce(...a); };
  const q = new URLSearchParams(location.search);
  try {
    if (q.has("f")) localStorage.setItem("st:v1:follows", JSON.stringify(q.get("f") ? q.get("f").split(",") : []));
    if (q.get("oldtab")) localStorage.setItem("rdl-tab", q.get("oldtab"));
  } catch (e) { errors.push("seeding: " + e); }
  if (q.get("board")) {
    const real = window.fetch.bind(window);
    window.fetch = (url, o) => real(String(url).startsWith("data/scoreboard.json") ? q.get("board") : url, o);
  }
  // (this listener was added before app.js's, so it runs before the app starts: after app.js has configured LiveFeed)
  if (q.get("feedall")) document.addEventListener("DOMContentLoaded", () => { if (window.LiveFeed) window.LiveFeed.configure({ url: () => q.get("feedall") }); });
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const drawn = () => document.querySelector("#app section") && !document.querySelector("#app .empty[id], #tp, #gamePanel > .empty");
  window.addEventListener("load", async () => {
    for (let i = 0; i < 60 && !drawn(); i++) await wait(100);
    await wait(400);
    const out = { clicked: null };
    if (q.get("click") === "follow") {
      const b = document.querySelector("#hubhead [data-follow]");
      out.clicked = b ? { before: b.getAttribute("aria-pressed") } : null;
      if (b) { b.click(); await wait(200); out.clicked.after = b.getAttribute("aria-pressed"); }
    }
    const pick = /^pick:(.+)$/.exec(q.get("click") || "");
    if (pick) {
      const P = (out.picker = {});
      const btn = document.querySelector("#followprompt [data-picker]");
      P.prompt = !!btn;
      if (btn) {
        btn.focus(); btn.click(); await wait(200);
        const d = document.querySelector("#picker");
        P.open = !!(d && d.open);
        P.modal = !!(d && d.matches(":modal"));
        P.search = !!(d && d.querySelector("input.search"));
        P.groups = d ? d.querySelectorAll("#pres h3.grp").length : 0;
        P.focusInside = !!(d && d.contains(document.activeElement));
        const row = d && d.querySelector(`#pres [data-follow="${pick[1]}"]`);
        P.before = row ? row.getAttribute("aria-pressed") : null;
        if (row) { row.click(); await wait(200); P.after = row.getAttribute("aria-pressed"); }
        P.mine = d ? [...d.querySelectorAll("#pkmine li b")].map((b) => b.textContent) : [];
        if (d) { d.querySelector(".pk-done").click(); await wait(300); }
        P.closed = !(d && d.open);
        P.focusAfter = document.activeElement ? (document.activeElement.id || document.activeElement.tagName + "." + document.activeElement.className) : null;
        P.promptAfter = !!document.querySelector("#followprompt");
        P.eyebrow = ((document.querySelector(".eyebrow") || {}).textContent || "").trim();
        location.hash = "#home";
        for (let i = 0; i < 40 && !document.querySelector("#app .teamcard .games, #app .teamcard .empty:not(:first-child)"); i++) await wait(100);
        await wait(300);
      }
    }
    const St = window.Store;
    Object.assign(out, {
      hash: location.hash,
      h2: [...document.querySelectorAll("#app h2")].map((h) => h.textContent.trim()).slice(0, 12),
      tab: (document.querySelector("nav.tabs a.on") || { dataset: {} }).dataset.tab || null,
      ctx: (document.querySelector("#ctx") || {}).textContent || "",
      rec: (document.querySelector("#rec") || {}).textContent || "",
      neutral: document.documentElement.hasAttribute("data-neutral"),
      chip: !!document.querySelector("#followchip"),
      eyebrow: ((document.querySelector(".eyebrow") || {}).textContent || "").trim(),
      first: ((document.querySelector("#app section") || {}).id) || null,
      prompt: !!document.querySelector("#followprompt"),
      note: ((document.querySelector('#app [data-tip="legacy"] span') || {}).textContent || "").replace(/\s+/g, " ").trim(),
      cards: [...document.querySelectorAll("#app .teamcard")].map((c) => ({ team: c.dataset.team, text: c.textContent.replace(/\s+/g, " ").trim().slice(0, 200), links: [...c.querySelectorAll("a")].map((a) => a.getAttribute("href")) })),
      rows: [...document.querySelectorAll("#d3 .game")].map((r) => ({ key: r.dataset.game, when: r.querySelector(".d").textContent.trim(),
        star: !!r.querySelector(".star"), persp: !!r.querySelector(".c-team"), href: (r.querySelector("a.watch") || {}).getAttribute ? r.querySelector("a.watch").getAttribute("href") : null })),
      sections: [...document.querySelectorAll("#app section")].filter((x) => x.textContent.trim()).length,
      liveTop: document.querySelector("#live") ? Math.round(document.querySelector("#live").getBoundingClientRect().top) : null,
      liveText: document.querySelector("#live") ? document.querySelector("#live").textContent.replace(/\s+/g, " ").trim().slice(0, 300) : null,
      gameText: document.querySelector("#gamePanel") ? document.querySelector("#gamePanel").textContent.replace(/\s+/g, " ").trim().slice(0, 600) : null,
      follows: St ? St.follows() : null,
      persp: St ? St.persp() : null,
      errors,
    });
    const pre = document.createElement("pre");
    pre.id = "routeresult";
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  });
})();
