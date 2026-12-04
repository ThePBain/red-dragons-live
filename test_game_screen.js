// Screen test only (test_screens.py serves it on /gametest.html, never in the site): a game's page as a phone
// sees it. Runs before every other script on the page, so it sees every error the app throws.
//   ?f=<id>,<id>   the teams this phone follows (st:v1:follows); ?f= alone: none
//   ?feedall=<url> every live feed comes from <url> (LiveFeed's address)
//   ?boardjson=<base64 JSON> data/scoreboard.json is that JSON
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
  window.fetch = (url, o) => (q.get("boardjson") && String(url).startsWith("data/scoreboard.json")
    ? Promise.resolve(new Response(atob(q.get("boardjson")), { headers: { "Content-Type": "application/json" } })) : real(url, o));
  if (q.get("feedall")) document.addEventListener("DOMContentLoaded", () => { if (window.LiveFeed) window.LiveFeed.configure({ url: () => q.get("feedall") }); });
  const said = [];
  document.addEventListener("DOMContentLoaded", () => {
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
    const panel = document.querySelector("#gamePanel") || document.querySelector("#live");
    // controls smaller than 44 px (text links inside sentences and team names with their own larger tap area excepted)
    const small = [];
    for (const e of document.querySelectorAll("#app a[href], #app button, #app select, #app summary, nav.tabs a, #followchip button")) {
      const b = e.getBoundingClientRect(), cs = getComputedStyle(e);
      if (!b.width || !b.height || cs.visibility === "hidden") continue;
      if (e.classList.contains("tl") || (cs.display === "inline" && e.closest("p, li, td, small, .ts, .meta, .note"))) continue;
      if (b.height < 43.5) small.push(`${e.tagName.toLowerCase()}.${[...e.classList].join(".")} "${txt(e).slice(0, 24)}" ${Math.round(b.width)}x${Math.round(b.height)}`);
    }
    const out = {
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
      vw: window.innerWidth, vh: window.innerHeight, docW: document.documentElement.scrollWidth,
      big: rect(".hero .probs .big span"), chipH: rect("#followchip") ? rect("#followchip").height : null, sb: rect(".hero .sb"), tabs: rect("nav.tabs"), chip: rect("#followchip"), panel: rect("#gamePanel") || rect("#live"),
      chipFixed: document.querySelector("#followchip") ? getComputedStyle(document.querySelector("#followchip")).position === "fixed" : null,
      selectBody: getComputedStyle(document.body).userSelect || getComputedStyle(document.body).webkitUserSelect,
      selectText: (() => { const p = document.querySelector(".hero .ts, .meta"); return p ? getComputedStyle(p).userSelect || getComputedStyle(p).webkitUserSelect : null; })(),
      selectChart: (() => { const c = document.querySelector("canvas.chart"); return c ? getComputedStyle(c).userSelect || getComputedStyle(c).webkitUserSelect : null; })(),
      small,
      errors,
    };
    const pre = document.createElement("pre");
    pre.id = "gameresult";
    pre.hidden = true;                       // (never widens the page it measures)
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  });
})();
