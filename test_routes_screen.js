// Screen test only (test_screens.py serves it on /routes.html, never in the site). Runs before every other
// script on the page, so it sees every error the app throws and can seed what the phone remembers.
//   ?f=<id>,<id>   the teams this phone follows (st:v1:follows); ?f= alone: none
//   ?oldtab=<tab>  the one-team app's saved tab (rdl-tab), as a phone that used it has
//   ?seed=<key>=<value>;...  other things the phone remembers (st:v1:<key>, a string), like sub:standings=matters
//   ?click=follow  once the page is drawn, tap the team page's Follow button (its name before and after: nameBefore/nameAfter)
//   ?click=chip    focus and tap the sticky follow chip's first button: where focus went after ("focusAfter")
//   ?feedall=<url> every live feed comes from <url> (LiveFeed's address, set after app.js sets its own)
//   ?board=<url>   today's scoreboard (data/scoreboard.json) comes from <url>
//   ?click=pick:<id>  tap the "Follow a team" prompt's button, follow <id> in the picker, tap Done, then open
//                  My teams: what each step showed goes in "picker"
//   ?block=<prefix>,<prefix>  data files whose address starts with a prefix answer 404 (a file that can't be had)
//   ?swap=<prefix>=<url>;...  data files whose address starts with a prefix come from <url> instead
//   ?waitfor=<selector>  once drawn, wait (up to 4 s) until the selector matches before reporting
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
    for (const kv of (q.get("seed") || "").split(";").filter(Boolean)) { const i = kv.indexOf("="); localStorage.setItem("st:v1:" + kv.slice(0, i), JSON.stringify(kv.slice(i + 1))); }
  } catch (e) { errors.push("seeding: " + e); }
  if (q.get("board")) {
    const real = window.fetch.bind(window);
    window.fetch = (url, o) => real(String(url).startsWith("data/scoreboard.json") ? q.get("board") : url, o);
  }
  const blocked = (q.get("block") || "").split(",").filter(Boolean);
  const swaps = (q.get("swap") || "").split(";").filter(Boolean).map((kv) => [kv.slice(0, kv.indexOf("=")), kv.slice(kv.indexOf("=") + 1)]);
  if (blocked.length || swaps.length) {
    const real = window.fetch.bind(window);
    window.fetch = (url, o) => {
      const u = String(url);
      if (blocked.some((b) => u.startsWith(b))) return Promise.resolve(new Response("", { status: 404 }));
      const sw = swaps.find(([from]) => u.startsWith(from));
      return real(sw ? sw[1] : url, o);
    };
  }
  // (this listener was added before app.js's, so it runs before the app starts: after app.js has configured LiveFeed)
  if (q.get("feedall")) document.addEventListener("DOMContentLoaded", () => { if (window.LiveFeed) window.LiveFeed.configure({ url: () => q.get("feedall") }); });
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  // a button's name as a screen reader gets it (its text without the aria-hidden parts)
  const accName = (b) => { const c = b.cloneNode(true); c.querySelectorAll('[aria-hidden="true"]').forEach((x) => x.remove()); return c.textContent.replace(/\s+/g, " ").trim(); };
  const drawn = () => document.querySelector("#app section") && !document.querySelector("#app .empty[id], #tp, #gamePanel > .empty");
  window.addEventListener("load", async () => {
    for (let i = 0; i < 60 && !drawn(); i++) await wait(100);
    await wait(400);
    if (q.get("waitfor")) { for (let i = 0; i < 40 && !document.querySelector(q.get("waitfor")); i++) await wait(100); await wait(200); }
    const out = { clicked: null };
    if (q.get("click") === "follow") {
      const b = document.querySelector("#hubhead [data-follow]");
      out.clicked = b ? { before: b.getAttribute("aria-pressed") } : null;
      if (b) { out.clicked.nameBefore = accName(b); b.click(); await wait(200); out.clicked.after = b.getAttribute("aria-pressed"); out.clicked.nameAfter = accName(b); }
    }
    if (q.get("click") === "chip") {
      const b = document.querySelector("#followchip [data-follow]");
      out.clicked = b ? { id: b.dataset.follow } : null;
      if (b) { b.focus(); b.click(); await wait(200); const a = document.activeElement; out.clicked.focusAfter = a ? (a.closest("#hubhead") ? "hubhead:" : "") + (a.dataset.follow || a.tagName) : null; }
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
        P.doneLink = document.querySelector("#followdone a") ? [document.querySelector("#followdone a").textContent.trim(), document.querySelector("#followdone a").getAttribute("href")] : null;
        P.eyebrow = ((document.querySelector(".eyebrow") || {}).textContent || "").trim();
        location.hash = "#home";
        for (let i = 0; i < 40 && !document.querySelector("#app .teamcard .games, #app .teamcard .empty:not(:first-child)"); i++) await wait(100);
        await wait(300);
      }
    }
    gameChecks(errors);                // (the games' screens: checked on every page, failures go in errors)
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
      legacySeen: St ? St.get("tip:legacy", false) : null,
      savedPlayers: Object.keys(localStorage).filter((k) => k.startsWith("st:v1:player:")),
      picked: ((document.querySelector("#player .chips .on") || {}).dataset || {}).num || null,
      // a conference's rules as shown: each rule's status in words, its (first) link and its own text, and the labels
      rules: [...document.querySelectorAll("#app .rules li")].map((li) => ({ rule: li.dataset.rule, status: li.dataset.status,
        shown: (li.querySelector(".rst") || {}).textContent || "", link: (li.querySelector("a[href^='http']") || { getAttribute: () => null }).getAttribute("href"),
        text: (li.querySelector(":scope > span:last-child") || li).textContent.replace(/\s+/g, " ").trim().slice(0, 300) })),
      labels: [...document.querySelectorAll("#app .labels .pill")].map((x) => x.textContent.trim()),
      // tonight around the league for other followed teams: its panel's state and what it shows
      around: [...document.querySelectorAll("#app .around")].map((x) => ({ team: x.dataset.around, hidden: x.hidden,
        text: x.textContent.replace(/\s+/g, " ").trim().slice(0, 400), games: x.querySelectorAll(".kg").length })),
      buildAround: document.querySelector("#around") ? { hidden: document.querySelector("#around").hidden } : null,
      ncaaMeta: ((document.querySelector("#ncaa .between .meta") || {}).textContent || "").trim(),
      hubNext: document.querySelector("#hubnext") ? [document.querySelector("#hubnext").textContent.replace(/\s+/g, " ").trim(), (document.querySelector("#hubnext a.more") || { getAttribute: () => null }).getAttribute("href")] : null,
      errors,
    });
    const pre = document.createElement("pre");
    pre.id = "routeresult";
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  });

  // ---- the games' screens (game.js), checked on every page this test opens; a failure is an error ----
  function gameChecks(errors) {
    const bad = (m) => errors.push("gameChecks: " + m);
    try {
      const neutral = document.documentElement.hasAttribute("data-neutral");
      // no team red for a phone without the build team as its perspective: every chart takes neutral roles,
      // and the new look's own water for "us" is the neutral one
      if (neutral) for (const cv of document.querySelectorAll("#app canvas.chart")) {
        if (!/^subject,/.test(cv.dataset.roles || "")) bad(`#${cv.id} has the team's color roles on a neutral phone`);
        const cs = getComputedStyle(cv);
        if (document.documentElement.dataset.look === "tide" && cs.getPropertyValue("--tide-us").trim() !== cs.getPropertyValue("--muted").trim())
          bad(`#${cv.id}: the chart water isn't neutral (${cs.getPropertyValue("--tide-us").trim()})`);
      }
      // the build team's player picked on this phone is bolded only on its own phone
      if (neutral && document.querySelector("#gameLines tr.is-selected")) bad("a picked player row is bolded on a neutral phone");
      // a phone with no team: no team color on a game's board
      if (window.Store && !window.Store.persp() && document.querySelector("#gamePanel .c-team, #live .c-team")) bad("team color on a phone with no team");
      // the pregame card isn't rebuilt when nothing changed (an open Scouting section stays open). It is drawn
      // once first: something that arrived since the last draw (a team file the Scouting note counts from) is
      // a real change, which the app's own redraw would show. The two draws then run back to back, with
      // nothing able to change in between, so the check can't race the page's loading
      const redraw = (sel) => { if (sel === "#live") renderLive(); else if (typeof openGame !== "undefined" && openGame) drawGamePage(openGame); };
      for (const sel of ["#live", "#gamePanel"]) {
        const el = document.querySelector(sel);
        if (!el || el.dataset.sig !== "pregame") continue;
        redraw(sel);
        if (el.dataset.sig !== "pregame") continue;
        const first = el.firstElementChild, d = el.querySelector("details");
        if (d) d.open = true;
        redraw(sel);
        if (el.firstElementChild !== first || (d && !(d.isConnected && d.open))) bad(`${sel}: the pregame card was rebuilt with nothing changed`);
      }
      // the build team's game is followed live only while something uses it
      if (typeof liveSub !== "undefined" && typeof focusSubNeeded === "function" && typeof S !== "undefined" && S && !DEMO) {
        if (focusSubNeeded(focusGame()) !== !!liveSub) bad(`the build team's live feed is ${liveSub ? "on with nothing using it" : "off with its live card on screen"}`);
        const f = window.Store ? window.Store.follows() : [];
        if (liveSub && !f.length && !document.querySelector("#live, #player, #around") && location.hash !== "#score") bad("the build team's live feed is on for a page that doesn't show it");
      }
    } catch (e) { bad(String(e && (e.stack || e))); }
  }
})();
