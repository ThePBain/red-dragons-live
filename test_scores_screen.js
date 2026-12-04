// Screen test only (test_screens.py serves it on /scorestest.html, never in the site): the Scores list and the
// Tonight panels. Runs before every other script on the page.
//   ?f=<id>,<id>     the teams this phone follows; ?seed=<key>=<value>;...  other things it remembers (st:v1:<key>)
//   ?board=<url>     data/scoreboard.json comes from <url>; ?boardjson=<base64 JSON>: it is that JSON (made up by the
//                    test; the page's rules allow no data: addresses); ?fail=1: every ask answers 404 until ?act= acts
//   ?feedall=<url>   every live feed comes from <url>
//   ?act=retry       once drawn, tap Try again on Scores;  ?act=yesterday: tap Yesterday
// Once the page has drawn, it writes what it saw into <pre id="scoresresult"> (JSON).
(() => {
  const errors = [];
  window.addEventListener("error", (e) => errors.push("error: " + (e.message || String(e))));
  window.addEventListener("unhandledrejection", (e) => errors.push("unhandled: " + String(e.reason && (e.reason.stack || e.reason))));
  const ce = console.error.bind(console);
  console.error = (...a) => { errors.push("console.error: " + a.map((x) => String(x && x.stack || x)).join(" ")); ce(...a); };
  const q = new URLSearchParams(location.search);
  try {
    if (q.has("f")) localStorage.setItem("st:v1:follows", JSON.stringify(q.get("f") ? q.get("f").split(",") : []));
    for (const kv of (q.get("seed") || "").split(";").filter(Boolean)) { const i = kv.indexOf("="); localStorage.setItem("st:v1:" + kv.slice(0, i), JSON.stringify(kv.slice(i + 1))); }
  } catch (e) { errors.push("seeding: " + e); }
  let boardAsks = 0, failing = q.get("fail") === "1";
  const real = window.fetch.bind(window);
  window.fetch = (url, o) => {
    if (String(url).startsWith("data/scoreboard.json")) {
      boardAsks++;
      if (failing) return Promise.resolve(new Response("", { status: 404 }));
      if (q.get("boardjson")) return Promise.resolve(new Response(atob(q.get("boardjson")), { headers: { "Content-Type": "application/json" } }));
      if (q.get("board")) return real(q.get("board"), o);
    }
    return real(url, o);
  };
  if (q.get("feedall")) document.addEventListener("DOMContentLoaded", () => { if (window.LiveFeed) window.LiveFeed.configure({ url: () => q.get("feedall") }); });
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  // what it reads as (a line break between the words, not run together); hidden: its text all the same
  const text = (el) => (el ? (el.offsetParent || el.getClientRects().length ? el.innerText : el.textContent).replace(/\s+/g, " ").trim() : null);
  const drawn = () => document.querySelector("#app section") && !/Loading/.test(text(document.querySelector("#d3")) || "");
  const seen = () => {
    const d3 = document.querySelector("#d3");
    return {
      d3: text(d3),
      h2: text(d3 && d3.querySelector("h2")),
      retry: !!(d3 && d3.querySelector("[data-board-retry]")),
      days: d3 ? [...d3.querySelectorAll("[data-scores-day]")].map((a) => [a.dataset.scoresDay, a.getAttribute("aria-pressed"), a.getAttribute("role")]) : [],
      rows: d3 ? [...d3.querySelectorAll(".game")].map((r) => ({ key: r.dataset.game, when: text(r.querySelector(".d")), teams: text(r.querySelector(".o")),
        score: text(r.querySelector(".r")), button: text(r.querySelector("a.watch")), href: r.querySelector("a.watch").getAttribute("href"),
        nofeed: text(r.querySelector(".nofeed")), school: (r.querySelector(".nofeed a") || { getAttribute: () => null }).getAttribute("href") })) : [],
      note: text(d3 && d3.querySelector("p.note:last-of-type")),
    };
  };
  window.addEventListener("load", async () => {
    for (let i = 0; i < 60 && !drawn(); i++) await wait(100);
    await wait(500);
    const out = { first: seen() };
    const act = q.get("act");
    const btn = act === "retry" ? document.querySelector("#d3 [data-board-retry]") : act === "yesterday" ? document.querySelector('#d3 [data-scores-day="prev"]') : null;
    out.acted = !!btn;
    if (btn) {
      failing = false;
      btn.click();
      for (let i = 0; i < 30; i++) { await wait(100); if (drawn()) break; }
      await wait(400);
      out.after = seen();
      out.focus = document.activeElement ? document.activeElement.dataset.scoresDay || document.activeElement.tagName : null;
    }
    const snap = document.querySelector("#snapshot"), ar = document.querySelector("#around");
    Object.assign(out, {
      boardAsks,
      snapshot: text(snap),
      around: ar ? { hidden: ar.hidden, text: text(ar), games: ar.querySelectorAll(".kg").length, small: ar.querySelectorAll(".kg.small").length } : null,
      others: [...document.querySelectorAll("#app .around")].map((x) => ({ team: x.dataset.around, hidden: x.hidden, text: text(x),
        games: x.querySelectorAll(".kg").length, small: x.querySelectorAll(".kg.small").length })),
      errors,
    });
    const pre = document.createElement("pre");
    pre.id = "scoresresult";
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  });
})();
