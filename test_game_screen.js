// Screen test only (test_screens.py serves it on /gametest.html, never in the site): a game's page as a phone
// sees it. Runs before every other script on the page, so it sees every error the app throws.
//   ?f=<id>,<id>   the teams this phone follows (st:v1:follows); ?f= alone: none
//   ?feedall=<url> every live feed comes from <url> (LiveFeed's address)
//   ?boardjson=<base64 JSON> data/scoreboard.json is that JSON
//   ?missing=<path>  data files whose address starts with <path> answer 404 (a team file that didn't load)
//   ?gamefolder=<date>:<folder>  season.json's game that day has that live-stats folder
//   ?pre=<game id>   the team files' record of that game carries win chances published before it (pre)
//   ?gamejs=<url>    game.js is loaded from <url> instead (a missing file: game.js can't be had)
//   ?teamshort=<id>:<code>,...  teams.json's rows carry those short codes ("short"; <id>: alone, none)
//   ?until=<regex> wait (up to 40 s of page time) until the screen-reader live region has said something matching
//   ?untilel=<css> wait (up to 40 s of page time) until an element matching it is on the page
// Once the game's page is drawn it writes what it saw into <pre id="gameresult"> (JSON): the board's headline,
// clock and rows, what the live region said, where the board's parts sit on screen, and what's too small to tap.
(() => {
  const errors = [];
  window.addEventListener("error", (e) => errors.push("error: " + (e.message || String(e))));
  window.addEventListener("unhandledrejection", (e) => errors.push("unhandled: " + String(e.reason && (e.reason.stack || e.reason))));
  const ce = console.error.bind(console);
  console.error = (...a) => { errors.push("console.error: " + a.map((x) => String(x && x.stack || x)).join(" ")); ce(...a); };
  const q = new URLSearchParams(location.search);
  try { if (q.has("f")) localStorage.setItem("st:v1:follows", JSON.stringify(q.get("f") ? q.get("f").split(",") : [])); } catch (e) { errors.push("seeding: " + e); }
  // ?boardjson=<base64 JSON>: data/scoreboard.json is that (a scoreboard made up by the test)
  const real = window.fetch.bind(window);
  const json = (v) => new Response(typeof v === "string" ? v : JSON.stringify(v), { headers: { "Content-Type": "application/json" } });
  window.fetch = (url, o) => {
    const u = String(url);
    if (q.get("boardjson") && u.startsWith("data/scoreboard.json")) return Promise.resolve(json(atob(q.get("boardjson"))));
    if (q.get("missing") && u.startsWith(q.get("missing"))) return Promise.resolve(new Response("", { status: 404 }));
    if (q.get("gamefolder") && u.startsWith("data/season.json")) {
      const [day, folder] = q.get("gamefolder").split(":");
      return real(url, o).then((r) => r.json()).then((S) => { for (const g of S.games) if (g.date === day) g.folder = folder; return json(S); });
    }
    if (q.has("teamshort") && u.startsWith("data/teams.json")) {
      const codes = new Map(q.get("teamshort").split(",").map((x) => x.split(":")));
      return real(url, o).then((r) => r.json()).then((T) => {
        for (const t of T.teams) if (codes.has(t.slug)) { if (codes.get(t.slug)) t.short = codes.get(t.slug); else delete t.short; }
        return json(T);
      });
    }
    if (q.get("pre") && u.startsWith("data/teams/")) {
      return real(url, o).then((r) => (r.ok ? r.json().then((T) => {
        for (const g of T.games || []) if (g.id === q.get("pre")) Object.assign(g, { pre: { home: 3.1, away: 2.2, homeShots: 31, awayShots: 24 }, pre_source: "published" });
        return json(T);
      }) : r));
    }
    return real(url, o);
  };
  if (q.get("gamejs")) document.addEventListener("DOMContentLoaded", () => {
    const t = document.getElementById("later"), el = t && t.content.querySelector("script");
    if (el) el.setAttribute("src", q.get("gamejs"));
  });
  if (q.get("feedall")) document.addEventListener("DOMContentLoaded", () => { if (window.LiveFeed) window.LiveFeed.configure({ url: () => q.get("feedall") }); });
  const said = [], announced = [];          // said: what the live region showed; announced: every announce() call
  document.addEventListener("DOMContentLoaded", () => {
    const a = window.announce;
    if (typeof a === "function") window.announce = (t) => { announced.push(String(t)); return a(t); };
    const sr = document.getElementById("sr");
    if (sr) new MutationObserver(() => { const t = sr.textContent.trim(); if (t) said.push(t); }).observe(sr, { childList: true, characterData: true, subtree: true });
  });
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const txt = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : null);
  const rect = (sel) => { const e = document.querySelector(sel); if (!e) return null; const b = e.getBoundingClientRect(); return { left: b.left, top: b.top, right: b.right, bottom: b.bottom, width: b.width, height: b.height }; };
  const board = () => document.querySelector("#gamePanel .hero, #live .hero");
  window.addEventListener("load", async () => {
    if (/^#g[/-]/.test(location.hash)) { for (let i = 0; i < 60 && !(board() && !document.querySelector("#gamePanel > .empty")); i++) await wait(100); }
    else await wait(2000);                   // another page: once it has drawn
    await wait(600);
    if (q.get("until")) { const re = new RegExp(q.get("until")); for (let i = 0; i < 400 && !said.some((s) => re.test(s)); i++) await wait(100); }
    if (q.get("untilel")) { for (let i = 0; i < 400 && !document.querySelector(q.get("untilel")); i++) await wait(100); }
    // each table row's team link: the points in that row that open a different row's team (its tap area spilling over)
    const spill = [];
    for (const tr of document.querySelectorAll("#app table tbody tr")) {
      const a = tr.querySelector("a.tl");
      if (!a) continue;
      tr.scrollIntoView({ block: "center" });
      const r = tr.getBoundingClientRect(), x = a.getBoundingClientRect().left + a.getBoundingClientRect().width / 2;
      for (let y = Math.ceil(r.top) + 0.5; y < r.bottom; y++) {
        const hit = document.elementFromPoint(x, y), b = hit && hit.closest("a.tl");
        if (b && b.closest("tr") !== tr) { spill.push(`${a.textContent.trim()} at ${Math.round(y - r.top)} of ${Math.round(r.height)} px opens ${b.textContent.trim()}`); break; }
      }
    }
    window.scrollTo(0, 0);
    const panel = document.querySelector("#gamePanel") || document.querySelector("#live") || document.querySelector("#gameWait");
    // controls smaller than 44 px (text links inside sentences and team names with their own larger tap area excepted)
    const small = [];
    for (const e of document.querySelectorAll("#app a[href], #app button, #app select, #app summary, nav.tabs a, #followchip button")) {
      const b = e.getBoundingClientRect(), cs = getComputedStyle(e);
      if (!b.width || !b.height || cs.visibility === "hidden") continue;
      if (e.classList.contains("tl") || (cs.display === "inline" && e.closest("p, li, td, small, .ts, .meta, .note"))) continue;
      if (b.height < 43.5) small.push(`${e.tagName.toLowerCase()}.${[...e.classList].join(".")} "${txt(e).slice(0, 24)}" ${Math.round(b.width)}x${Math.round(b.height)}`);
    }
    // words split across two lines ("Plattsburg" / "h"): a team name too long for its column at this width. A word
    // may still wrap after a hyphen, a slash or a dash; inside a word (or a score) it never should
    const broken = [];
    await document.fonts.ready;              // (measured in the app's own fonts, not the fallback's)
    const tw = document.createTreeWalker(document.getElementById("app") || document.body, NodeFilter.SHOW_TEXT);
    for (let n = tw.nextNode(); n; n = tw.nextNode()) {
      const el = n.parentElement;
      if (!el || el.closest("[hidden], .sr, script, style, template") || !el.getClientRects().length) continue;
      // (outside sentences, a score, a record or a pair of numbers, "4.3–1.2", "4-0-1", is one word too)
      const nums = el.closest("p, .meta, .note, .why") ? "" : "\\d[\\d.]*(?:[\\u2013-]\\d[\\d.]*)+|";
      for (const m of n.data.matchAll(new RegExp(nums + "[^\\s\\-\\u2010-\\u2015/]{2,}", "g"))) {
        const r = document.createRange();
        r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        const tops = new Set([...r.getClientRects()].filter((b) => b.width > 0).map((b) => Math.round(b.top)));
        if (tops.size > 1) broken.push(`${m[0]} (${el.tagName.toLowerCase()}${el.className ? "." + String(el.className).split(" ").join(".") : ""})`);
      }
    }
    const out = {
      broken,
      hash: location.hash,
      headline: txt(document.querySelector(".hero .probs .big")),
      bigText: txt(document.querySelector(".hero .probs .big span")),
      clock: txt(document.querySelector(".hero .sb .clk")),
      rows: [...document.querySelectorAll(".log li")].map((li) => ({ t: txt(li.querySelector(".t")), what: txt(li.children[1]), sub: txt(li.children[1] && li.children[1].querySelector("small")) })),
      panelText: txt(panel) ? txt(panel).slice(0, 1500) : null,
      nopbp: txt(document.querySelector(".nopbp")),
      meetings: [...document.querySelectorAll(".meet .game")].map((a) => ({ href: a.getAttribute("href"), current: a.getAttribute("aria-current"), text: txt(a) })),
      players: [...document.querySelectorAll("#gameLines tbody td:first-child")].map(txt),
      playerHeads: [...document.querySelectorAll("#gameLines h2")].map(txt),
      even: [...document.querySelectorAll(".hero .probs.even .big:not(.tie)")].map((b) => ({ text: txt(b), size: parseFloat(getComputedStyle(b.querySelector("span")).fontSize) })),
      caps: [...document.querySelectorAll("#gamePanel .cap, #live .cap")].map(txt),
      back: (() => { const b = document.querySelector("#app a.back"); return b ? { href: b.getAttribute("href"), text: txt(b), id: b.id } : null; })(),
      spill,
      said,
      announced,
      vw: window.innerWidth, vh: window.innerHeight, docW: document.documentElement.scrollWidth,
      big: rect(".hero .probs .big span"), chipH: rect("#followchip") ? rect("#followchip").height : null, sb: rect(".hero .sb"), tabs: rect("nav.tabs"), chip: rect("#followchip"), panel: rect("#gamePanel") || rect("#live"),
      chipFixed: document.querySelector("#followchip") ? getComputedStyle(document.querySelector("#followchip")).position === "fixed" : null,
      selectBody: getComputedStyle(document.body).userSelect || getComputedStyle(document.body).webkitUserSelect,
      selectText: (() => { const p = document.querySelector(".hero .ts, .meta"); return p ? getComputedStyle(p).userSelect || getComputedStyle(p).webkitUserSelect : null; })(),
      selectChart: (() => { const c = document.querySelector("canvas.chart"); return c ? getComputedStyle(c).userSelect || getComputedStyle(c).webkitUserSelect : null; })(),
      small,
      // game.js: fetched at all, and running (scoremode.js needGame loads it only when something needs it)
      gameJs: performance.getEntriesByType("resource").some((e) => /\/game\.js(\?|$)/.test(e.name)),
      gameReady: typeof window.liveCard === "function",
      gameScript: !!document.querySelector('script[src*="game.js"]'),     // (a <template>'s copy doesn't count)
      chart: !!document.querySelector("#gamePanel canvas.chart, #live canvas.chart"),
      panelId: panel && panel.id,
      cardFollows: typeof liveSub !== "undefined" && !!liveSub,      // the build team's card is following its game's feed
      errors,
    };
    const pre = document.createElement("pre");
    pre.id = "gameresult";
    pre.hidden = true;                       // (never widens the page it measures)
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  });
})();
