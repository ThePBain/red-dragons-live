"use strict";
// Red Dragons Live: season data from data/season.json (built on the Mac), live game state
// straight from Sidearm's public live-stats feed (it allows cross-site requests).
const O = window.RinkOdds;
const SC = window.RinkScorer;     // scorer mode: entries you make at the game (scorer.js)
const $ = (s, el = document) => el.querySelector(s);
// On a local preview only: ?today=YYYY-MM-DD&feed=<url> pretends it's that game day and reads that feed
const QS = new URLSearchParams(location.search);
const LOCAL = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
const FEED = (folder) => (LOCAL && QS.get("feed")) || `https://sidearmstats.com/${folder}/whockey/game.json?detail=full`;
let TEAM = "cortland";          // the focus team in live feeds (focus.json, via season.json)
const POLL_LIVE = 10000, POLL_IDLE = 60000;
// ?demo=YYYY-MM-DD replays that finished game through the live tracker (DEMO_SPEED game seconds per second)
const DEMO = QS.get("demo"), DEMO_SPEED = Number(QS.get("speed")) || 30;
let demoGame = null;

let S = null;                 // season.json
let TEAMS = null;             // teams.json: every D3 team (index for search and links)
let teamsLoading = null;      // its fetch, while it's on the way
let live = null;              // {game, feed, walk, fetchedAt, clockAt, clockWall, error}
let player = null;           // the player you last picked (else the team's points leader)
try { player = localStorage.getItem("rdl-player"); } catch (e) {}

// ---------- helpers ----------
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// game odds to a tenth of a percent (season projections stay whole: they come from simulations)
// odds in whole points: what the model doesn't know about the teams is worth several points, so tenths would
// be false precision. Never "0%" or "100%" for something that can still happen.
const pct = (p) => (p > 0 && p < 0.005 ? "<1%" : p < 1 && p > 0.995 ? ">99%" : Math.round(p * 100) + "%");
const mmss = (s) => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const PER = (p) => (p <= 3 ? ["", "1st", "2nd", "3rd"][p] : p === 4 ? "OT" : `${p - 3}OT`);
const todayET = () => (LOCAL && QS.get("today")) || new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
const dateTxt = (d, opts = { weekday: "short", month: "short", day: "numeric" }) => new Date(d + "T12:00:00").toLocaleDateString("en-US", opts);
// how long ago the live feed was last read successfully (failed reads don't count; they show their own message)
const agoTxt = (s) => (s < 60 ? `${s}s ago` : `${Math.floor(s / 60)} min ago`);
const timeTxt = (iso) => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
const feedDate = (f) => { const [m, d, y] = (f.Game.Date || "").split("/").map(Number); return y ? `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}` : ""; };
const vs = (g) => (g.venue === "away" ? "at" : g.venue === "neutral" ? "vs" : "vs");
const num = (v) => Number(String(v ?? 0).replace("+", "")) || 0;
const signed = (n) => (n > 0 ? "+" + n : String(n));
const startState = (g) => ({ period: 1, left: 1200, us: 0, them: 0, pp: null, en: { us: false, them: false }, shots: { us: 0, them: 0 }, elapsed: 0, final: false, playoff: !!g.playoff });
const pregame = (g) => O.prob(g.pre, startState(g));
// the game's scoring rates once we know who's in net (see odds.js goalieAdjust)
const livePre = (g, feed) => O.withPP(O.goalieAdjust(g.pre, feed, O.side(feed, TEAM), S.team || "Cortland", g.team, S.goalies),
  S.team || "Cortland", g.team, S.pp);
const pregameThen = (g) => O.prob(g.preThen || g.pre, startState(g));   // what the model said before the game
const resultTxt = (f) => `${f.us > f.them ? "W" : f.us < f.them ? "L" : "T"} ${f.us}–${f.them}${f.ot ? " OT" : ""}`;
const resCls = (f) => (f.us > f.them ? "res-w" : f.us < f.them ? "res-l" : "res-t");

// clock direction helpers live in odds.js (the alerts use the same ones)
const headerElapsed = (feed, dir, playoff) => O.headerElapsed(feed, dir, playoff);
const headerDir = (feed, margin, playoff) => O.headerDir(feed, margin, playoff);

// ---------- boot ----------
async function boot() {
  try {
    const V = (document.querySelector('meta[name="rdl-version"]') || {}).content;
    // teams.json (search and team links) loads alongside; the first screen doesn't wait for it
    teamsLoading = fetch(`data/teams.json?v=${V || Date.now()}`).then((r) => r.json()).catch(() => null);
    // the same URL as the <link rel="preload"> in the page head, so it's already on its way
    const r = await fetch(`data/season.json?v=${V || Date.now()}`, V ? {} : { cache: "no-cache" });
    S = await r.json();
  } catch (e) {
    $("#loading").textContent = "Couldn't load the season data. Check your connection, then pull down to refresh.";
    return;
  }
  if (S.focus && S.focus.feed_match) TEAM = S.focus.feed_match;
  if (!S.players[player]) player = topScorer();
  render();
  offlineNote();
  teamsLoading.then((t) => { TEAMS = t; teamsLoading = null; render(); });   // links and search appear
  window.addEventListener("hashchange", render);
  $("#findbtn").onclick = () => {
    try { sessionStorage.setItem("rdl-focus-search", "1"); } catch (e) {}
    if (location.hash === "#teams") { const q = $("#tq"); q && q.focus(); } else location.hash = "#teams";
  };
  if (DEMO) startDemo(DEMO); else tickLive();
  // save the next opponent's page on the phone while there's signal (rinks often have little)
  { const g = focusGame(), t = g && (g.team || g.opponent);
    if (t && knownTeam(t)) fetch(`data/teams/${slugOf(t)}.json?v=${(document.querySelector('meta[name="rdl-version"]') || {}).content || ""}`).catch(() => {}); }
  setInterval(() => { if (document.visibilityState === "visible" && live && live.walk && !location.hash.startsWith("#g-")) renderLive(); }, 1000);
  setInterval(() => { if (document.visibilityState === "visible" && location.hash === "#score") scorerClock(); }, 1000);
}

function record() {
  let w = 0, l = 0, t = 0;
  for (const g of S.games) if (g.final) g.final.us > g.final.them ? w++ : g.final.us < g.final.them ? l++ : t++;
  return `${w}-${l}-${t}`;
}

// The game the front page is about: today's, else the next one, else the last one.
function focusGame() {
  if (demoGame) return demoGame;
  const t = todayET();
  const ok = (g) => !g.tbd && g.status !== "postponed";
  // today's unfinished game first (a doubleheader's second game takes over after the first ends),
  // else today's last final, else the next game, else the last one
  return S.games.find((g) => g.date === t && ok(g) && !g.final) || [...S.games].reverse().find((g) => g.date === t && g.final)
    || S.games.find((g) => !g.final && ok(g) && g.date >= t) || [...S.games].reverse().find((g) => g.final);
}

// ---------- pages and tabs ----------
// #today #cortland #standings #teams #more are tabs; #t/<slug> is a team page; #g-<date> a Cortland game.
const TABS = [
  ["today", "Today", '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>'],
  ["cortland", "Cortland", '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/>'],
  ["standings", "Standings", '<path d="M5 20V10M12 20V4M19 20v-7"/>'],
  ["teams", "Teams", '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>'],
  ["more", "More", '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>'],
];
let lastTab = "today";
try { lastTab = localStorage.getItem("rdl-tab") || "today"; } catch (e) {}

function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (/^g-\d{4}-\d{2}-\d{2}$/.test(h)) return { page: "game", date: h.slice(2), tab: "cortland" };
  if (h.startsWith("live/")) return { page: "live", id: h.slice(5), tab: "today" };
  if (h === "score") return { page: "score", tab: "today" };
  if (h.startsWith("t/")) { const [slug, num] = h.slice(2).split("/"); return { page: "team", slug, num, tab: "teams" }; }
  const [top, sub] = h.split("/");
  if (TABS.some((t) => t[0] === top)) return { page: top, tab: top, sub: pickSub(top, sub) };
  return { page: lastTab, tab: lastTab, sub: pickSub(lastTab) };
}

// What each tab is for, and its sub-tabs (each tab's last sub-tab is remembered)
const PAGES = {
  today: ["Today", "The game, what it means for Cortland, and the rest of D3 tonight."],
  cortland: ["Cortland", "Every player's season, the team's numbers, and the full schedule."],
  standings: ["Standings", "Where Cortland stands in the SUNYAC and the NCAA race, and the games that will decide it."],
  teams: ["Teams", "Every Division III team and player. Search, or browse by conference."],
  more: ["More", "How accurate the odds have been, the team ratings, and how it all works."],
};
const SUBS = {
  cortland: [["players", "Players"], ["team", "Team"], ["schedule", "Schedule"]],
  standings: [["matters", "What matters"], ["sunyac", "SUNYAC"], ["ncaa", "NCAA"]],
  more: [["record", "Model record"], ["ratings", "Ratings"], ["how", "How it works"]],
};
function pickSub(tab, sub) {
  const list = SUBS[tab];
  if (!list) return null;
  if (sub && list.some((s) => s[0] === sub)) return sub;
  try { const s = localStorage.getItem("rdl-sub-" + tab); if (list.some((x) => x[0] === s)) return s; } catch (e) {}
  return list[0][0];
}
function pageHead(tab, sub) {
  const [title, what] = PAGES[tab];
  const list = SUBS[tab];
  return `<div class="pagehead pg"><h2>${title}</h2><p>${what}</p></div>` +
    (list ? `<nav class="seg pg" aria-label="${title} sections">${list.map(([id, label]) =>
      `<a href="#${tab}/${id}" class="${id === sub ? "on" : ""}"${id === sub ? ' aria-current="page"' : ""}>${label}</a>`).join("")}</nav>` : "");
}

// Long explanations fold into a "How this works" toggle at the end of their section
function foldNotes() {
  for (const sec of document.querySelectorAll("#app section.panel:not(.nofold)")) {      // explanation pages stay open
    const notes = [...sec.querySelectorAll(":scope > p.note")].filter((n) => n.textContent.length > 170);
    if (!notes.length) continue;
    const d = document.createElement("details");
    d.className = "how";
    d.innerHTML = "<summary>How this works</summary>";
    notes.forEach((n) => d.appendChild(n));
    sec.appendChild(d);
  }
}

function navBar(active) {
  let nav = $("nav.tabs");
  if (!nav) {
    document.body.insertAdjacentHTML("beforeend", `<nav class="tabs" aria-label="Sections"><div class="in">${TABS.map(([id, label, icon]) =>
      `<a href="#${id}" data-tab="${id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icon}</svg>${label}</a>`).join("")}</div></nav>`);
    nav = $("nav.tabs");
  }
  nav.querySelectorAll("a").forEach((a) => {
    const on = a.dataset.tab === active;
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
}

// the browser tab / app switcher title, and what a screen reader announces, for each page
function pageTitle(r) {
  const SITE = "Red Dragons Live";
  if (r.page === "team") {
    const t = TEAMS && TEAMS.teams.find((x) => x.slug === r.slug);
    return `${t ? disp(t.team) : r.slug.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())} · ${SITE}`;
  }
  if (r.page === "game") {
    const g = S.games.find((x) => x.date === r.date);
    return `${g ? `Cortland ${vs(g)} ${g.opponent}, ${dateTxt(g.date, { month: "short", day: "numeric" })}` : "Game"} · ${SITE}`;
  }
  if (r.page === "live") return `Live game · ${SITE}`;
  if (r.page === "score") return `Score a game · ${SITE}`;
  const sub = SUBS[r.page] && (SUBS[r.page].find((s) => s[0] === r.sub) || [])[1];
  return `${PAGES[r.page] ? PAGES[r.page][0] : "Today"}${sub ? " · " + sub : ""} · ${SITE}`;
}

// sideways-scrolling rows (tables, the bracket, player chips) fade at the right edge while there's more there
function scrollHints() {
  for (const el of document.querySelectorAll("#app .tbl, #app .bk-scroll, #app .chips, #app .bk-nav")) {
    const upd = () => el.classList.toggle("more-r", el.scrollLeft + el.clientWidth < el.scrollWidth - 4);
    if (!el.dataset.hint) { el.dataset.hint = "1"; el.addEventListener("scroll", upd, { passive: true }); }
    upd();
  }
}
let hintQueued = false;
new MutationObserver(() => {                 // sections render at different times (live, team pages): check after each
  if (hintQueued) return;
  hintQueued = true;
  requestAnimationFrame(() => { hintQueued = false; scrollHints(); });
}).observe(document.getElementById("app") || document.body, { childList: true, subtree: true });
window.addEventListener("resize", () => scrollHints());

// after moving to another page, put keyboard and screen-reader focus on its heading (not left on the old link)
function focusPage(tries = 0) {
  const h = document.querySelector("#app .pagehead h2, #app section h2, #app h2");
  if (!h) { if (tries < 5) setTimeout(() => focusPage(tries + 1), 150); return; }        // pages that load first
  h.setAttribute("tabindex", "-1");
  h.focus({ preventScroll: true });
}

let lastPage = null;
// each page keeps its scroll position: back from a team or game page lands where you were
const scrolls = {};
let pendingScroll = 0;
function restoreScroll() { if (pendingScroll != null) window.scrollTo(0, pendingScroll); }
function render() {
  $("#rec").innerHTML = `${record()}<small>${esc(S.season)}</small>`;
  const app = $("#app");
  const r = route();
  navBar(r.tab);
  app.querySelectorAll("section, .back, #loading, .pg").forEach((el) => el.remove());
  const key = location.hash || "#";
  document.title = pageTitle(r);
  if (key !== lastPage) {                              // remember where you were on the page you left
    if (lastPage != null) { scrolls[lastPage] = window.scrollY; requestAnimationFrame(() => focusPage()); }
    pendingScroll = scrolls[key] || 0;
    requestAnimationFrame(restoreScroll);
  }
  lastPage = key;
  if (TABS.some((t) => t[0] === r.page)) { lastTab = r.page; try { localStorage.setItem("rdl-tab", r.page); } catch (e) {} }
  const add = (html) => app.insertAdjacentHTML("beforeend", html);
  if (r.page === "game") return renderGamePage(r.date);
  if (r.page === "team") return renderTeamPage(r.slug, r.num);
  if (r.page === "live") return renderOtherGame(r.id);
  if (r.page === "score") return renderScorer();
  if (r.sub) { try { localStorage.setItem("rdl-sub-" + r.page, r.sub); } catch (e) {} }
  add(pageHead(r.page, r.sub));
  if (r.page === "today") {
    add(`<section class="panel" id="live"></section>
      <section class="panel" id="snapshot"></section>
      <section class="panel" id="around" hidden></section>
      <section class="panel" id="d3" hidden></section>
      <section class="panel" id="upnext"></section>`);
    renderLive(); renderSnapshot(); loadScoreboard(); renderUpNext(); startAround();
    if (window.navigator.standalone || matchMedia("(display-mode: standalone)").matches)
      $("#snapshot") && $("#snapshot").insertAdjacentHTML("afterend", tip("refresh", "Tip: pull down from the top of any page to refresh.").replace('<p class="tip"', '<p class="tip pg"'));
  } else if (r.page === "cortland") {
    if (r.sub === "players") { add(`<section class="panel" id="player"></section>`); renderPlayer(); }
    else if (r.sub === "team") { add(`<section class="panel" id="team"></section>`); renderTeam(); }
    else { add(`<section class="panel" id="sched"></section>`); renderSchedule(); }
  } else if (r.page === "standings") {
    if (r.sub === "matters") { add(`<section class="panel" id="matters"></section>`); renderMatters(); }
    else if (r.sub === "sunyac") { add(`<section class="panel" id="race"></section>`); renderRace(); }
    else { add(`<section class="panel" id="ncaa"></section>`); renderNcaa(); }
  } else if (r.page === "teams") {
    add(`<section class="panel" id="teamlist"></section>`);
    renderTeamList();
  } else {
    if (r.sub === "record") { add(`<section class="panel" id="scorecard"></section><section class="panel" id="tested"></section>`); renderScorecard(); renderTested(); }
    else if (r.sub === "ratings") { add(`<section class="panel" id="ratings"></section>`); renderRatings(); }
    else add(`<section class="panel nofold"><h2>How the odds work</h2>${modelNote()}</section>`);
    add(`<p class="meta pg" id="updated" style="text-align:center">Stats updated ${esc(etStamp(S.updated))}</p>`);
  }
  foldNotes();
}

// ---------- screen readers ----------
function announce(text) { const el = $("#sr"); if (el) el.textContent = text; }

// ---------- one-time tips ----------
const seenTip = (k) => { try { return localStorage.getItem("rdl-tip-" + k) === "1"; } catch (e) { return true; } };
function markTip(k) {
  try { localStorage.setItem("rdl-tip-" + k, "1"); } catch (e) {}
  document.querySelectorAll(`[data-tip="${k}"]`).forEach((el) => el.remove());
}
const tip = (k, text) => (seenTip(k) ? "" : `<p class="tip" data-tip="${k}" role="note">${esc(text)} <button class="tipx" data-tipx="${k}" aria-label="Dismiss tip">Got it</button></p>`);
document.addEventListener("click", (e) => { const b = e.target.closest("[data-tipx]"); if (b) markTip(b.dataset.tipx); });

// ---------- links to team pages ----------
const slugOf = (name) => String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const knownTeam = (name) => TEAMS && TEAMS.teams.some((t) => t.team === name);
// a team name that opens its page (plain text if we have no page for it)
const disp = (name) => (TEAMS && TEAMS.display && TEAMS.display[name]) || name;
const tlink = (name, label = disp(name)) => (knownTeam(name) ? `<a class="tl" href="#t/${slugOf(name)}">${esc(label)}</a>` : esc(label));
const nameCase = (s) => (s && s === s.toUpperCase() ? s.toLowerCase().replace(/(^|[\s'.-])([a-z])/g, (m, a, b) => a + b.toUpperCase()) : s || "");

// ---------- Today: a quick look at where Cortland stands ----------
function renderSnapshot() {
  const el = $("#snapshot");
  const R = S.standings, N = S.ncaa;
  const row = R && R.table.find((r) => r.team === "Cortland");
  const place = R ? R.table.findIndex((r) => r.team === "Cortland") + 1 : 0;
  const nc = N && N.table.find((r) => r.team === "Cortland");
  const p = S.players[player] || {}, pname = (S.roster[player] || "#" + player).replace(/^\w\.\s*/, "");
  const ord = (n) => n + (["th", "st", "nd", "rd"][(n % 100 - 20) % 10] || ["th", "st", "nd", "rd"][n % 100] || "th");
  el.innerHTML = `<div class="tiles">
      ${row ? `<a class="tile" href="#standings/sunyac"><b>${ord(place)}</b><small>SUNYAC now · ${row.points} pts · ${Math.round(row.top2 * 100)}% top 2</small></a>` : ""}
      ${nc ? `<a class="tile" href="#standings/ncaa"><b>${Math.round(nc.field * 100)}%</b><small>to make the NCAA field</small></a>` : ""}
      <a class="tile" href="#cortland/players"><b>${(p.g ?? 0) + (p.a ?? 0)} pts</b><small>${esc(nameCase(pname))}: ${p.g ?? 0} goals, ${p.a ?? 0} assists</small></a>
    </div>`;
}

function renderUpNext() {
  const el = $("#upnext");
  const t = todayET();
  const fg = focusGame();
  const next = S.games.filter((g) => !g.final && g !== fg && g.date >= t).slice(0, 3);
  const last = S.games.filter((g) => g.final && g !== fg).slice(-2).reverse();
  el.innerHTML = `<div class="between"><h2>Coming up</h2><a class="more" href="#cortland/schedule">Full schedule</a></div>
    <div class="games">${next.map(scheduleRow).join("") || `<p class="empty">No more games on the schedule this season.</p>`}</div>
    ${last.length ? `<h2>Recent</h2><div class="games">${last.map(scheduleRow).join("")}</div>` : ""}`;
}

// ---------- tonight around D3: games that move Cortland's chances, followed live ----------
// From the season simulations we know Cortland's NCAA (and SUNYAC top-2) chance after each result
// of each game. Tonight each game's live odds weight those results, and the effects add up into
// Cortland's chances as the night stands: base + sum over games of (live-weighted - average).
let around = null, aroundTimer = null;
const AROUND_MIN = 0.005;                // games that move Cortland's NCAA chance by at least half a point

async function startAround() {
  clearTimeout(aroundTimer);
  const M = S.ncaa && S.ncaa.what_matters;
  if (!M || !M.soon) return;
  const today = todayET();
  const games = M.soon.filter((x) => x.date === today && (x.own || x.swing >= AROUND_MIN));
  if (!games.length) return;
  if (!board) board = await getBoard();
  around = { games, feeds: {} };
  pollAround();
}

function boardGame(x) {
  return board && board.date === todayET() && board.games.find((b) => new Set([b.home_team, b.away_team]).size === 2 &&
    [b.home_team, b.away_team].includes(x.home) && [b.home_team, b.away_team].includes(x.away));
}

async function pollAround() {
  clearTimeout(aroundTimer);
  if (!around || !$("#around")) return;
  if (document.visibilityState !== "visible") { aroundTimer = setTimeout(pollAround, 60000); return; }
  around.last = around.last || {};
  await Promise.all(around.games.filter((x) => !x.own).map(async (x) => {
    const b = boardGame(x);
    if (!b || !b.folder) return;
    const f = around.feeds[b.folder], now = Date.now();
    if (f && f.Game && f.Game.IsComplete && board && feedDate(f) === board.date) return;   // today's game is over: nothing more to fetch
    const startsIn = b.start ? Date.parse(b.start) - now : 0;
    if (startsIn > 20 * 60000 && now - (around.last[b.folder] || 0) < 5 * 60000) return;   // hours away: every 5 min
    around.last[b.folder] = now;
    try { around.feeds[b.folder] = await (await fetch(`https://sidearmstats.com/${b.folder}/whockey/game.json?detail=full`, { cache: "no-store" })).json(); }
    catch (e) { /* keep the last copy */ }
  }));
  try { renderAround(); } catch (e) { console.error(e); }
  aroundTimer = setTimeout(pollAround, 30000);
}

// [P(home wins), P(tie), P(away wins)] for one of tonight's games, live if it's on, and a label
function aroundOdds(x) {
  if (x.own) {
    const g = focusGame();
    if (!g || g.date !== todayET()) return null;
    let p, label = "not started";
    if (g.final) {
      p = g.final.us > g.final.them ? [1, 0, 0] : g.final.us < g.final.them ? [0, 0, 1] : [0, 1, 0];
      label = `Final ${g.final.us}–${g.final.them}`;
    } else if (live && live.walk && live.game === g && live.feed.Game.HasStarted) {
      const { st } = liveNow();
      p = O.prob(livePre(g, live.feed), st);
      label = st.final ? `Final ${st.us}–${st.them}` : `${st.us}–${st.them} · ${PER(st.period)} ${mmss(st.left)}`;
    } else p = pregame(g);
    // p is Cortland's view; put it in home/away order
    const cortHome = x.home === "Cortland";
    return { p: cortHome ? p : [p[2], p[1], p[0]], label, score: "" };
  }
  const b = boardGame(x), f = b && b.folder && around.feeds[b.folder];
  const start = { period: 1, left: 1200, us: 0, them: 0, pp: null, en: { us: false, them: false }, shots: { us: 0, them: 0 }, elapsed: 0, final: false, playoff: !!(b && b.playoff) };
  const homeIsBoardHome = b && b.home_team === x.home;
  if (b && b.pre) {
    let p = O.prob(b.pre, start), label = b.time ? `starts ${b.time}` : "not started", hs = 0, as_ = 0;
    if (f && feedDate(f) === board.date && f.Game.HasStarted && feedHas(f, b.home) && feedHas(f, b.away)) {   // this game, not another at the same rink
      const side = sameTeam(f.Game.HomeTeam.Name, b.home) ? "HomeTeam" : "VisitingTeam";
      const w = O.walk(f, null, b.pre, { side, playoff: !!b.playoff });
      let st = w.state;
      if (f.Game.IsComplete) st.final = true;
      st = O.headerClock(f, st, !!b.playoff);     // the header's clock, only when it can be trusted
      p = O.prob(b.pre, st); hs = st.us; as_ = st.them;
      label = st.final ? `Final` : `${PER(st.period)} ${mmss(st.left)}`;
    }
    // b.pre is the board's home team's view
    const out = homeIsBoardHome ? p : [p[2], p[1], p[0]];
    const sh = homeIsBoardHome ? hs : as_, sa = homeIsBoardHome ? as_ : hs;
    return { p: out, label, score: f && f.Game.HasStarted ? `${disp(x.away)} ${sa}, ${disp(x.home)} ${sh}` : "" };
  }
  // no odds for this game (no feed / a team we don't rate): the simulations' own chances
  const c = (r) => (x.if.find((o) => o.result === r) || {}).chance || 0;
  return { p: [c(x.home), c("tie"), c(x.away)], label: "", score: "" };
}

function renderAround() {
  const el = $("#around");
  if (!el || !around) return;
  const M = S.ncaa.what_matters;
  // simulated chances: whole points (6,000 simulated seasons are good to about ±1 point, so a tenth would be noise)
  const p = (x) => (x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  let field = M.base.field, top2 = M.base.top2;
  const rows = [];
  for (const x of around.games) {
    const o = aroundOdds(x);
    if (!o) continue;
    const pr = { [x.home]: o.p[0], tie: o.p[1], [x.away]: o.p[2] };
    const sum = (k, wts) => x.if.reduce((s, r) => s + (wts[r.result] ?? 0) * r[k], 0);
    const avg = (k) => x.if.reduce((s, r) => s + r.chance * r[k], 0) / Math.max(1e-9, x.if.reduce((s, r) => s + r.chance, 0));
    const nowF = sum("field", pr) / Math.max(1e-9, x.if.reduce((s, r) => s + (pr[r.result] ?? 0), 0));
    const nowT = sum("top2", pr) / Math.max(1e-9, x.if.reduce((s, r) => s + (pr[r.result] ?? 0), 0));
    field += nowF - avg("field"); top2 += nowT - avg("top2");
    rows.push({ x, o, dF: nowF - avg("field") });
  }
  if (!rows.length) { el.hidden = true; return; }          // nothing tonight we can put odds on: no empty panel
  rows.sort((a, b) => (b.x.own - a.x.own) || Math.abs(b.dF) - Math.abs(a.dF));
  const d = (v) => { const n = Math.round(v * 100); return n ? `<small class="${n > 0 ? "up" : "down"}">${n > 0 ? "+" : ""}${n}</small>` : ""; };   // no change: say nothing
  el.hidden = false;
  el.innerHTML = `<div class="between"><h2>Tonight around D3</h2><span class="meta">${rows.length} game${rows.length === 1 ? " that matters" : "s that matter"}</span></div>
    <div class="tiles">
      <div class="tile"><b>${p(field)}</b><small>Cortland's NCAA chance as tonight stands · was ${p(M.base.field)}</small></div>
      <div class="tile"><b>${p(top2)}</b><small>SUNYAC top-2 chance · was ${p(M.base.top2)}</small></div>
    </div>
    <div class="games">${rows.map(({ x, o, dF }) => {
      const odds = (r) => (r.result === x.home ? o.p[0] : r.result === "tie" ? o.p[1] : o.p[2]);
      const done = Math.max(...o.p) === 1;          // finished: only what happened
      const res = x.if.filter((r) => (done ? odds(r) === 1 : r.chance >= 0.02));
      return `<div class="kg">
        <div class="between"><span><b>${tlink(x.away)} at ${tlink(x.home)}</b><small class="meta"> · ${esc(o.label)}</small></span>
          <span>${d(dF)}<small class="meta"> NCAA now</small></span></div>
        ${o.score ? `<p class="meta" style="margin:0">${esc(o.score)}</p>` : ""}
        <div class="ifs">${res.map((r) => {
          return `<div class="if"><span>${r.result === "tie" ? "Tie" : esc(disp(r.result)) + (done ? " won" : " wins")} <small class="meta">${done ? "final" : pct(odds(r)) + " likely"}</small></span>
            <span><b>${p(r.field)}</b><small>NCAA</small></span><span><b>${p(r.top2)}</b><small>top 2</small></span></div>`;
        }).join("")}</div></div>`;
    }).join("")}</div>
    <p class="note">Each game's result changes Cortland's chances through the SUNYAC table and the NCAA Power Index (strength of schedule, rivals for at-large bids). The live odds of every game weight those results, so the totals move as tonight's scores do. Updates every 30 seconds; small effects (under half a point) are left out.</p>`;
}

// ---------- Teams tab: search every D3 team and player ----------
let teamQuery = "";
function renderTeamList() {
  const el = $("#teamlist");
  if (!TEAMS) { el.innerHTML = `<p class="empty">${teamsLoading ? "Loading every team…" : "Team pages aren't available right now."}</p>`; return; }
  el.innerHTML = `<input id="tq" class="search" type="search" placeholder="Search a team, conference or player" autocomplete="off" value="${esc(teamQuery)}" aria-label="Search teams and players">
    <div id="tres"></div>`;
  const input = $("#tq");
  input.oninput = () => { teamQuery = input.value; loadPlayers(); drawTeamResults(); };
  if (teamQuery) loadPlayers();
  try { if (sessionStorage.getItem("rdl-focus-search")) { sessionStorage.removeItem("rdl-focus-search"); input.focus(); } } catch (e) {}
  drawTeamResults();
}

// the player list (for search) loads the first time someone searches
let PLAYERS = null, playersLoading = false;
async function loadPlayers() {
  if (PLAYERS || playersLoading) return;
  playersLoading = true;
  try { PLAYERS = await (await fetch(`data/players.json?v=${(document.querySelector('meta[name="rdl-version"]') || {}).content || ""}`)).json(); }
  catch (e) { PLAYERS = []; }
  drawTeamResults();
}

function drawTeamResults() {
  const box = $("#tres");
  if (!box) return;
  const q = teamQuery.trim().toLowerCase();
  const teamRow = (t) => `<a class="trow" href="#t/${t.slug}"><span><b>${esc(disp(t.team))}</b><small>${esc(t.conf)} · ${esc(t.record)}</small></span>
    <span class="r">${t.npi_rank ? `#${t.npi_rank}<small>NPI</small>` : ""}</span></a>`;
  if (!q) {
    const by = {};
    for (const t of TEAMS.teams) (by[t.conf] = by[t.conf] || []).push(t);
    const order = TEAMS.conferences.filter((c) => by[c]);
    box.innerHTML = `<p class="note">Ranked within each conference by the NCAA Power Index.</p>
      ${order.map((c) => `<h4 class="grp">${esc(c)}</h4><div class="tlist">${by[c].map(teamRow).join("")}</div>`).join("")}`;
    return;
  }
  const words = q.split(/\s+/);
  const hit = (s) => words.every((w) => s.toLowerCase().includes(w));
  const teams = TEAMS.teams.filter((t) => hit(`${t.team} ${disp(t.team)} ${t.conf}`));
  const bySlug = Object.fromEntries(TEAMS.teams.map((t) => [t.slug, t]));
  const people = (PLAYERS || []).filter(([n, num, s]) => hit(`${n} ${(bySlug[s] || {}).team || ""}`) || q === "#" + num && false).slice(0, 25);
  box.innerHTML = `${teams.length ? `<h4 class="grp">Teams</h4><div class="tlist">${teams.map(teamRow).join("")}</div>` : ""}
    ${people.length ? `<h4 class="grp">Players</h4><div class="tlist">${people.map(([n, num, s]) => {
      const href = s === "cortland" && S.players[num] ? `#cortland` : `#t/${s}/${encodeURIComponent(num)}`;
      return `<a class="trow" href="${href}" data-num="${esc(num)}" data-team="${esc(s)}"><span><b>${esc(nameCase(n))}</b><small>#${esc(num)} · ${esc(disp((bySlug[s] || {}).team || s))}</small></span><span class="r">→</span></a>`;
    }).join("")}</div>` : ""}
    ${!teams.length && !people.length ? `<p class="empty">Nothing matches “${esc(teamQuery)}”.</p>` : ""}`;
  box.querySelectorAll('a[data-team="cortland"]').forEach((a) => (a.onclick = () => {
    if (S.players[a.dataset.num]) { player = a.dataset.num; try { localStorage.setItem("rdl-player", player); } catch (e) {} }
  }));
}

// ---------- live tracker for any D3 game ----------
let otherTimer = null;
async function renderOtherGame(id) {
  clearTimeout(otherTimer);
  const app = $("#app");
  app.insertAdjacentHTML("beforeend", `<a class="back" href="#today">← Today</a><section class="panel" id="og"><p class="empty">Loading the game…</p></section>`);
  if (!board) board = await getBoard();
  const g = board && board.games.find((x) => String(x.id) === id);
  const el = $("#og");
  if (!g || !g.folder) { el.innerHTML = `<p class="empty">That game isn't on today's list any more.</p>`; return; }
  const names = { us: disp(g.home_team) || short(g.home), them: disp(g.away_team) || short(g.away) };
  const tick = async () => {
    if (route().page !== "live" || route().id !== id || !$("#og")) return;
    let feed = null;
    try { feed = await (await fetch(`https://sidearmstats.com/${g.folder}/whockey/game.json?detail=full`, { cache: "no-store" })).json(); } catch (e) {}
    if (route().page !== "live" || route().id !== id || !$("#og")) return;     // left this game while loading
    const ok = feed && feedDate(feed) === board.date && feedHas(feed, g.home) && feedHas(feed, g.away);
    drawOther(g, ok ? feed : null, names);
    otherTimer = setTimeout(tick, ok && feed.Game.HasStarted && !feed.Game.IsComplete ? POLL_LIVE : POLL_IDLE);
  };
  tick();
}

function drawOther(g, feed, names) {
  const el = $("#og");
  if (!el) return;
  const pre = g.pre;
  const startSt = { period: 1, left: 1200, us: 0, them: 0, pp: null, en: { us: false, them: false }, shots: { us: 0, them: 0 }, elapsed: 0, final: false, playoff: !!g.playoff };
  const homeSide = feed && sameTeam(feed.Game.HomeTeam.Name, g.home) ? "HomeTeam" : "VisitingTeam";
  const preG = O.withPP(feed ? O.goalieAdjust(pre, feed, homeSide, g.home_team, g.away_team, S.goalies) : pre, g.home_team, g.away_team, S.pp);
  const w = feed && feed.Game.HasStarted ? O.walk(feed, null, preG, { side: homeSide, playoff: !!g.playoff }) : null;
  let st = w ? w.state : startSt;
  if (w && feed.Game.IsComplete) st.final = true;
  if (w) st = O.headerClock(feed, st, !!g.playoff);    // the header's clock, only when it can be trusted
  const [pw, pt, pl] = pre ? O.prob(preG, st) : [null, null, null];
  const clock = !w ? (g.time || "Today") : st.final ? "Final" + (st.period >= 4 ? " · OT" : "") : `${PER(st.period)} · ${mmss(st.left)}`;
  const side = (key, label, rec) => `<div class="side ${key === "them" ? "r" : ""}"><span class="tn ${key === "us" ? "c-cor" : "c-opp"}">${tlink(key === "us" ? g.home_team : g.away_team, label)}</span><span class="ts">${key === "us" ? (g.site ? "Neutral" : "Home") : (g.site ? "Neutral" : "Away")}</span></div>`;
  const keep_ogChart = el.querySelector("#ogChart");
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${w ? (st.final ? "Final" : "Live") : "Today"}${g.site ? " · at " + esc(short(g.site)) : ""}</h2>
      ${w && !st.final ? `<span class="pill live">Live</span>` : w ? `<span class="pill">Final</span>` : ""}</div>
    <div class="sb">${side("us", names.us)}
      <div class="mid"><div class="score">${st.us}<span class="dash">–</span>${st.them}</div><div class="clk">${esc(clock)}</div></div>
      ${side("them", names.them)}</div>
    ${pre ? `<div class="probs">
        <div class="big"><span>${pct(pw)}</span><small>${esc(names.us)} wins</small></div>
        <div class="smalls">${st.final && st.us !== st.them ? "" : `<div><b>${pct(pt)}</b><small>Tie</small></div>`}
          <div><b class="c-opp">${pct(pl)}</b><small>${esc(names.them)} wins</small></div></div>
      </div>
      <div class="bar" aria-hidden="true"><div style="width:${pw * 100}%;background:var(--cor)"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:var(--opp)"></div></div>`
      : `<p class="note">No odds for this game: one of the teams isn't in the ratings (not a Division III women's program we track).</p>`}
    ${w && pre ? `<canvas class="chart" id="ogChart" data-us="${esc(names.us)}" data-them="${esc(names.them)}" role="img" aria-label="${esc(names.us)} win probability through the game"></canvas>` : ""}
    </div>
    ${w ? `<div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${w.state.attempts.us}–${w.state.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays</small></div>
    </div>
    <ul class="log">${eventLog(w, g, true, names)}</ul>` : pre ? `<div class="stats3">
      <div class="stat"><b>${pre.us.toFixed(1)}–${pre.them.toFixed(1)}</b><small>expected goals</small></div>
      <div class="stat"><b>${Math.round(pre.usShots)}–${Math.round(pre.themShots)}</b><small>expected shots</small></div>
      <div class="stat"><b>${esc(g.time || "–")}</b><small>start</small></div></div>
      <p class="meta">This page follows the game by itself once the official live stats start.</p>` : ""}
    <p class="meta">${w ? "From the official live stats · refreshes every 20 seconds. " : ""}Odds are for ${esc(names.us)} (left) using the same model as Cortland's games.</p>`;
  { const n = el.querySelector("#ogChart"); if (keep_ogChart && n) n.replaceWith(keep_ogChart); }
  if (w && pre) drawChart($("#ogChart"), w.series.concat(st.final ? [] : [[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, g.playoff ? 1200 : 300);
}

// ---------- one team ----------
const teamCache = {};
async function renderTeamPage(slug, num) {
  const app = $("#app");
  app.insertAdjacentHTML("beforeend", `<a class="back" href="#teams">← All teams</a><section class="panel" id="tp"><p class="empty">Loading the team…</p></section>`);
  let T = teamCache[slug];
  if (!T) {
    try { T = teamCache[slug] = await (await fetch(`data/teams/${slug}.json?v=${(document.querySelector('meta[name="rdl-version"]') || {}).content || ""}`)).json(); }
    catch (e) { $("#tp").innerHTML = loadFailed("this team"); return; }
  }
  if (route().slug !== slug) return;          // moved on while loading
  const p = (x) => (x == null ? "–" : x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  const d = (s) => esc(dateTxt(s, { month: "short", day: "numeric" }));
  const where = (v) => (v === "away" ? "at" : "vs");
  const place = T.conference.findIndex((r) => r.team === T.team) + 1;
  const us = T.team === "Cortland";
  const res = (g) => `${g.gf > g.ga ? "W" : g.gf < g.ga ? "L" : "T"} ${g.gf}–${g.ga}${g.so ? " SO" : g.ot ? " OT" : ""}`;
  const resC = (g) => (g.gf > g.ga ? "res-w" : g.gf < g.ga ? "res-l" : "res-t");
  const clip = (rows, n, cls = "") => rows.map((r, i) => (i >= n ? r.replace("<tr", '<tr class="x"').replace('<div class="game', '<div class="x game') : r)).join("") ;
  const moreBtn = (count, n, label) => (count > n ? `<button class="showall" data-n="${count}">Show all ${count} ${label}</button>` : "");
  const st = T.stats;
  const upRows = T.upcoming.map((g) => `<div class="game"><span class="d">${d(g.date)}</span>
      <span class="o">${where(g.venue)} ${tlink(g.opp)}<small>${g.conf ? esc(T.conf) + " game" : "non-conference"}${g.venue === "neutral" ? " · neutral site" : ""}</small>
        <div class="bar thin" aria-hidden="true" style="margin-top:5px"><div style="width:${g.win * 100}%;background:var(--cor)"></div><div style="width:${g.tie * 100}%;background:var(--tie)"></div><div style="width:${g.loss * 100}%;background:var(--opp)"></div></div></span>
      <span class="r">${pct(g.win)}<small>to win</small></span></div>`);
  const doneRows = [...T.results].reverse().map((g) => `<div class="game"><span class="d">${d(g.date)}</span>
      <span class="o">${where(g.venue)} ${tlink(g.opp)}<small>${g.post ? "playoffs" : g.conf ? esc(T.conf) + " game" : "non-conference"}</small></span>
      <span class="r ${resC(g)}">${res(g)}</span></div>`);
  const skaters = (st && st.skaters) || [];
  const skRows = skaters.map((s) => `<tr class="${num && s.num === num ? "us" : ""}"><td>#${esc(s.num)} ${esc(nameCase(s.name))}</td><td>${s.gp}</td><td>${s.g}</td><td>${s.a}</td><td>${s.g + s.a}</td><td>${s.sog}</td></tr>`);
  const hl = num ? skaters.findIndex((s) => s.num === num) : -1;
  const showN = Math.max(8, hl + 1);
  $("#tp").outerHTML = `
    <section class="panel">
      <div class="between"><h2>${esc(T.conf)}</h2>${us ? `<a class="more" href="#cortland">Open the Cortland tab</a>` : ""}</div>
      <h3>${esc(T.name || T.team)}</h3>
      <div class="stats3">
        <div class="stat"><b>${esc(T.record)}</b><small>record vs D3 · ${esc(T.conf_record)} in ${esc(T.conf)}</small></div>
        <div class="stat"><b>${T.npi_rank ? "#" + T.npi_rank : "–"}</b><small>NPI rank of ${T.teams}${T.npi ? ` (${T.npi.toFixed(1)})` : ""}</small></div>
        <div class="stat"><b>${place ? "#" + place : "–"}</b><small>in the ${esc(T.conf)} table</small></div>
        <div class="stat"><b>${T.rating ? "#" + T.rating.rank : "–"}</b><small>team rating${T.rating ? ` · ${T.rating.gf60.toFixed(1)}–${T.rating.ga60.toFixed(1)} goals` : ""}</small></div>
        <div class="stat"><b>${T.ncaa ? p(T.ncaa.field) : "–"}</b><small>makes the NCAA field</small></div>
        <div class="stat"><b>${T.ncaa ? p(T.ncaa.champion) : "–"}</b><small>wins the national title</small></div>
      </div>
      ${T.vs_cortland.length ? `<p class="meta">vs Cortland this season: ${T.vs_cortland.map((g) => `<b>${g.gf < g.ga ? "Cortland won" : g.gf > g.ga ? "lost to" : "tied"}</b> ${g.ga}–${g.gf} (${d(g.date)})`).join(", ")}</p>` : ""}
    </section>
    ${upRows.length ? `<section class="panel"><h2>Coming up</h2><div class="games clip">${clip(upRows, 4)}</div>${moreBtn(upRows.length, 4, "games")}
      <p class="note">Win odds from the team ratings (home ice included; regular-season games can end in a tie).</p></section>` : ""}
    ${doneRows.length ? `<section class="panel"><h2>Results</h2><div class="games clip">${clip(doneRows, 6)}</div>${moreBtn(doneRows.length, 6, "results")}</section>` : ""}
    ${st ? `<section class="panel"><div class="between"><h2>Team stats</h2><span class="meta">${st.gp} box scores</span></div>${teamStatsHTML(st, T.team)}</section>` : ""}
    ${skaters.length ? `<section class="panel"><h2>Players</h2>
      <div class="tbl clip"><table><thead><tr><th scope="col">Player</th><th scope="col">GP</th><th scope="col">G</th><th scope="col">A</th><th scope="col">Pts</th><th scope="col">SOG</th></tr></thead><tbody>${clip(skRows, showN)}</tbody></table></div>
      ${moreBtn(skRows.length, showN, "players")}
      ${st.goalies.length ? `<div class="tbl"><table><thead><tr><th scope="col">Goalie</th><th scope="col">GP</th><th scope="col">Saves</th><th scope="col">GA</th><th scope="col">Sv%</th></tr></thead><tbody>
        ${st.goalies.map((k) => `<tr class="${num && k.num === num ? "us" : ""}"><td>#${esc(k.num)} ${esc(nameCase(k.name))}</td><td>${k.gp}</td><td>${k.saves}</td><td>${k.ga}</td><td>${k.sv != null ? k.sv.toFixed(3) : "–"}</td></tr>`).join("")}</tbody></table></div>` : ""}
      <p class="note">From the box scores we have for this team (${st.gp} game${st.gp === 1 ? "" : "s"}).</p></section>` : ""}
    ${T.conference.length ? `<section class="panel"><h2>${esc(T.conf)} table</h2>
      <div class="tbl"><table><thead><tr><th scope="col">Team</th><th scope="col">Record</th><th scope="col">Pts</th></tr></thead><tbody>
        ${T.conference.map((r) => `<tr class="${r.team === T.team ? "us" : ""}"><td>${r.team === T.team ? esc(disp(r.team)) : tlink(r.team)}</td><td>${esc(r.rec)}</td><td>${r.pts}</td></tr>`).join("")}</tbody></table></div>
      <p class="note">Conference games played so far.${["SUNYAC"].includes(T.conf) ? "" : " Points use the conference's own system where we know it."}</p></section>` : ""}
    ${T.ncaa ? `<section class="panel"><div class="between"><h2>NCAA outlook</h2><a class="more" href="#standings/ncaa">Full bracket</a></div>
      <div class="stats3">
        <div class="stat"><b>${p(T.ncaa.aq)}</b><small>wins the ${esc(T.conf)}${["LEC", "MASCAC", "WIAC", "Independent"].includes(T.conf) ? " (no automatic bid)" : " (automatic bid)"}</small></div>
        <div class="stat"><b>${p(T.ncaa.at_large)}</b><small>gets an at-large bid</small></div>
        <div class="stat"><b>${p(T.ncaa.semis)}</b><small>reaches the Frozen Four</small></div>
      </div></section>` : ""}`;
  requestAnimationFrame(restoreScroll);
  document.querySelectorAll(".showall").forEach((b) => (b.onclick = () => {
    const box = b.previousElementSibling.classList.contains("clip") ? b.previousElementSibling : b.parentNode.querySelector(".clip");
    box.classList.add("open"); b.remove();
  }));
  if (hl >= 0) { const tr = document.querySelector("tr.us"); tr && tr.scrollIntoView({ block: "center" }); }
}

// ---------- replay a finished game as if live ----------
async function startDemo(date) {
  const g = S.games.find((x) => x.date === date && x.final);
  if (!g) return;
  const sheet = await (await fetch(g.final.sheet)).json();
  const absX = (p) => (p.Period <= 3 ? (p.Period - 1) * 1200 + p.ClockSeconds : 3600 + (p.Period - 4) * 1200 + p.ClockSeconds);
  const endX = Math.max(3600, ...sheet.Plays.map(absX));
  demoGame = { ...g, final: undefined, demo: true };
  const us = O.side(sheet, TEAM), them = us === "HomeTeam" ? "VisitingTeam" : "HomeTeam";
  const t0 = Date.now();
  const step = () => {
    const x = Math.min(endX, ((Date.now() - t0) / 1000) * DEMO_SPEED);
    const plays = sheet.Plays.filter((p) => absX(p) <= x);
    const score = { HomeTeam: 0, VisitingTeam: 0 };
    for (const p of plays) if (p.Type === "Goal") score[(p.Player || {}).Team === them ? them : (p.Player || {}).Team === us ? us : us]++;
    const period = x >= 3600 ? 4 : Math.min(3, Math.floor(x / 1200) + 1);
    const done = x >= endX;
    const feed = { ...sheet, Plays: plays, Game: { ...sheet.Game, HasStarted: true, IsComplete: done, Period: period,
      ClockSeconds: period <= 3 ? x - (period - 1) * 1200 : x - 3600,
      HomeTeam: { ...sheet.Game.HomeTeam, Score: score.HomeTeam }, VisitingTeam: { ...sheet.Game.VisitingTeam, Score: score.VisitingTeam } } };
    const w = O.walk(feed, TEAM, livePre(g, feed), { playoff: g.playoff });
    if (done) w.state.final = true;
    live = { game: demoGame, feed, walk: w, fetchedAt: Date.now(), clockWall: Date.now() };
    if (!location.hash.startsWith("#g-")) { renderLive(); if (Math.floor(x) % 60 < DEMO_SPEED / 2) renderPlayer(); }
    if (!done) setTimeout(step, 500);
  };
  step();
}

// ---------- scorer mode: you enter the game (scorer.js turns your entries into a feed) ----------
// Your entries are kept on this phone. While you're scoring a game, the live card runs from them
// instead of the official live stats (unless you switch back on the scoring page).
const usSide = (g) => (g.venue === "away" ? "away" : "home");
const scoreGame = (g) => {
  const us = S.team || "Cortland", them = g.team || g.opponent;
  const n = S.games.filter((x) => x.date === g.date && (x.team || x.opponent) === them).indexOf(g) + 1;   // a doubleheader's 2nd game: n = 2
  return { date: g.date, n, playoff: !!g.playoff, home: g.venue === "away" ? them : us, away: g.venue === "away" ? us : them };
};
const FRESH = 6 * 3600 * 1000;        // older entries (a practice run, an earlier game) aren't shown as live
const srcKey = (g) => "rdl-score-src-" + SC.keyOf(scoreGame(g));
const scorePref = (g) => { try { return localStorage.getItem(srcKey(g)); } catch (e) { return null; } };
const newestEntry = (all) => Math.max(0, ...all.map((e) => e.created_at || 0));
function scoringOn(g) {
  if (!SC || !g || g.final || g.demo || scorePref(g) === "official") return false;
  const all = SC.load(scoreGame(g)).filter((e) => !e.removed);
  return all.length > 0 && Date.now() - newestEntry(all) < FRESH;
}
function scorerLive(g) {
  const sg = scoreGame(g), feed = SC.toFeed(SC.load(sg), sg);
  const w = O.walk(feed, TEAM, livePre(g, feed), { playoff: g.playoff });
  if (feed.Game.IsComplete) w.state.final = true;
  const ck = feed.Scorer.clock, before = live && live.game === g && live.walk ? live.walk.state : null;
  live = { game: g, feed, walk: w, fetchedAt: Date.now(), changedAt: Date.now(), nPlays: feed.Plays.length, mine: true,
    // the clock runs on from your last entry for at most 5 game minutes (about 9 real ones), then waits for you
    clk: { p: ck.p, e: ck.e, t: ck.t || Date.now(), rate: SC.RATE, cap: 300, running: ck.running && !w.state.final, whistle: false, dir: "up" } };
  announceGoals(before, w.state, g);
}
// read goals and the final aloud for screen readers (the live region is announced politely)
function announceGoals(before, s, g) {
  if (!before) return;
  const line = `Cortland ${s.us}, ${g.opponent} ${s.them}.`;
  if (s.us > before.us) announce(`Cortland goal. ${line}`);
  else if (s.them > before.them) announce(`${g.opponent} goal. ${line}`);
  if (s.final && !before.final) announce(`Final. ${line}`);
}

let scEdit = null;                    // the entry open in the editor
let scClearAt = 0;                    // "tap again to delete": armed until this time
function renderScorer() {
  $("#app").insertAdjacentHTML("beforeend", `<a class="back" href="#today">← Today</a><section class="panel" id="scorer"></section>`);
  drawScorer();
}
function scorerClock() {
  const c = $("#scorer .clk"), g = S && focusGame();
  if (!c || !g || !SC) return;
  const sg = scoreGame(g), all = SC.load(sg);
  if (!SC.ordered(all, g.playoff).length || SC.toFeed(all, sg).Game.IsComplete) return;
  const now = SC.estimate(all, sg);
  c.textContent = `${PER(now.period)} · ~${mmss(SC.perLen(now.period, g.playoff) - now.clock_seconds)}`;
}
function drawScorer() {
  const el = $("#scorer");
  if (!el) return;
  const g = focusGame();
  if (!g || g.demo || !SC) { el.innerHTML = `<p class="empty">There's no game to score right now.</p>`; return; }
  const sg = scoreGame(g), all = SC.load(sg), entries = SC.ordered(all, g.playoff);
  const us = usSide(g), them = us === "home" ? "away" : "home";
  const name = { [us]: "Cortland", [them]: g.opponent };
  const feed = SC.toFeed(all, sg), score = { home: feed.Game.HomeTeam.Score, away: feed.Game.VisitingTeam.Score };
  const now = SC.estimate(all, sg), over = feed.Game.IsComplete;
  const newest = newestEntry(entries), old = entries.length > 0 && Date.now() - newest >= FRESH;
  const out = SC.goalieOut(all, g.playoff), armed = scClearAt > Date.now();
  const clockTxt = over ? "Final" : entries.length ? `${PER(now.period)} · ~${mmss(SC.perLen(now.period, g.playoff) - now.clock_seconds)}` : "Not started";
  const btn = (kind, t, label) => `<button type="button" class="scb${kind === "goal" ? " goal" : ""}" data-add="${kind}" data-team="${t}"${over ? " disabled" : ""}>${label}</button>`;
  const col = (t) => `<div class="sccol"><h3 class="${t === us ? "c-cor" : "c-opp"}">${esc(name[t])}</h3>
    ${btn("goal", t, "Goal")}${btn("shot", t, "Shot on goal")}${btn("penalty", t, "Penalty")}
    ${btn(out[t] ? "goalie_back" : "goalie_pulled", t, out[t] ? "Goalie back in" : "Pull goalie")}</div>`;
  const who = (e) => (e.player ? ` (${e.player})` : "");
  const label = (e) => e.kind === "goal" ? `${name[e.team]} goal${who(e)}` : e.kind === "shot" ? `${name[e.team]} shot on goal`
    : e.kind === "penalty" ? `${name[e.team]} penalty, ${(e.penalty_seconds || 120) / 60} min${who(e)}`
    : e.kind === "goalie_pulled" ? `${name[e.team]} pulls the goalie` : e.kind === "goalie_back" ? `${name[e.team]} goalie back in` : `End of ${PER(e.period)}`;
  const when = (e) => `${PER(e.period)} ${mmss(SC.perLen(e.period, g.playoff) - e.clock_seconds)}`;
  const off = scorePref(g) === "official";
  el.innerHTML = `
    <div class="between"><h2>Scoring, ${esc(dateTxt(g.date))}</h2><span class="pill">${over ? "Final" : "On this phone"}</span></div>
    ${old ? `<div class="scold"><p class="warn">These ${entries.length} entries are from ${esc(new Date(newest).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }))}, so they aren't shown as live. Clear them to score this game fresh.</p>
      <button type="button" data-clear>${armed ? "Tap again to delete them" : "Clear old entries"}</button></div>` : ""}
    ${scoreboard(g, score[us], score[them], clockTxt)}
    <div class="scgrid">${col(us)}${col(them)}</div>
    <div id="scEdit"></div>
    ${over ? `<p class="meta"><b>Final.</b> To reopen the game, undo or edit the last entry.${feed.Scorer.after ? ` ${feed.Scorer.after} ${feed.Scorer.after === 1 ? "entry" : "entries"} after the final ${feed.Scorer.after === 1 ? "isn't" : "aren't"} counted.` : ""}</p>` : ""}
    <div class="row"><button type="button" data-add="period_end"${over ? " disabled" : ""}>End of ${PER(now.period)}</button>
      <button type="button" data-undo${entries.length ? "" : " disabled"}>Undo last</button></div>
    ${g.folder && entries.length ? `<p class="meta">The Today page shows ${off ? "the official live stats" : "your scoring"}.
      <button type="button" class="showall" data-src="${off ? "mine" : "official"}">${off ? "Show my scoring" : "Show the official live stats"}</button></p>` : ""}
    <h3>Your entries</h3>
    <ul class="log scl">${entries.length ? entries.slice().reverse().map((e) => `<li><span class="t">${when(e)}</span><span class="${e.team === us ? "c-cor" : e.team === them ? "c-opp" : ""}">${esc(label(e))}</span><button type="button" class="sce" data-edit="${esc(e.id)}" aria-label="Edit ${esc(label(e))}">Edit</button></li>`).join("")
      : `<li class="none"><span class="empty">Tap what happens: goals, shots on goal, penalties, pulled goalies. The Today page runs the odds from your entries.</span></li>`}</ul>
    <p class="note">Each tap is saved on this phone at once, at the time on the clock above, which runs on from your last entry at a typical pace. A goal or a penalty opens an editor, so you can set the scoreboard's exact time and the player. For now your entries stay on this phone.</p>
    ${entries.length && !old ? `<button type="button" class="showall" data-clear>${armed ? `Tap again to delete all ${entries.length} entries` : "Clear all entries"}</button>` : ""}`;
  const e = scEdit && all.find((x) => x.id === scEdit && !x.removed);
  if (e) drawEditor(g, e, name, us, them); else scEdit = null;
  bindScorer(el, g, sg);
}
function drawEditor(g, e, name, us, them) {
  const plen = SC.perLen(e.period, g.playoff), periods = [];
  for (let p = 1; p <= (g.playoff ? 7 : 4); p++) periods.push(`<option value="${p}"${p === e.period ? " selected" : ""}>${PER(p)}</option>`);
  const title = { goal: "Goal", shot: "Shot on goal", penalty: "Penalty", goalie_pulled: "Goalie pulled", goalie_back: "Goalie back in", period_end: "End of period" }[e.kind];
  const PENS = { 120: "2 min", 240: "4 min (double minor)", 300: "5 min (major)", 600: "10 min (misconduct: no power play)" };
  $("#scEdit").innerHTML = `<form class="scedit" id="scForm" novalidate>
    <h3>${title}</h3>
    ${e.team ? `<label>Team <select name="team">${[us, them].map((t) => `<option value="${t}"${t === e.team ? " selected" : ""}>${esc(name[t])}</option>`).join("")}</select></label>` : ""}
    <label>Period <select name="period">${periods.join("")}</select></label>
    <label>Time left on the scoreboard <input name="left" inputmode="numeric" autocomplete="off" value="${mmss(plen - e.clock_seconds)}"></label>
    ${e.kind === "goal" || e.kind === "penalty" ? `<label>Player (optional) <input name="player" maxlength="40" autocomplete="off" placeholder="Number or name" value="${esc(e.player || "")}"></label>` : ""}
    ${e.kind === "penalty" ? `<label>Length <select name="pen">${SC.PEN.map((s) => `<option value="${s}"${s === (e.penalty_seconds || 120) ? " selected" : ""}>${PENS[s]}</option>`).join("")}</select></label>` : ""}
    <p class="warn" id="scErr" hidden></p>
    <div class="row"><button type="submit">Save</button><button type="button" data-remove="${esc(e.id)}">Remove entry</button><button type="button" data-close>Close</button></div>
  </form>`;
}
function bindScorer(el, g, sg) {
  const changed = () => { drawScorer(); tickLive(); };
  el.onsubmit = (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target), period = +f.get("period"), plen = SC.perLen(period, g.playoff);
    const cs = SC.parseLeft(f.get("left"), plen);
    if (cs == null) { const x = $("#scErr"); x.textContent = `Type the time left like 14:22 (at most ${mmss(plen)}).`; x.hidden = false; return; }
    const ch = { period, clock_seconds: cs };
    if (f.has("team")) ch.team = f.get("team");
    if (f.has("player")) ch.player = String(f.get("player") || "").trim().slice(0, 40) || null;
    if (f.has("pen")) ch.penalty_seconds = +f.get("pen");
    SC.update(sg, scEdit, ch);
    scEdit = null;
    changed();
  };
  el.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b || b.type === "submit") return;
    const d = b.dataset;
    if (d.add) {
      const at = SC.estimate(SC.load(sg), sg);
      if (d.add === "period_end") at.clock_seconds = SC.perLen(at.period, g.playoff);
      const e = SC.add(sg, { kind: d.add, team: d.team || null, period: at.period, clock_seconds: at.clock_seconds, penalty_seconds: d.add === "penalty" ? 120 : null });
      if (d.add === "goal" || d.add === "penalty") scEdit = e.id;
      announce(`Added: ${b.textContent}${d.team ? ", " + (d.team === usSide(g) ? "Cortland" : g.opponent) : ""}.`);
      changed();
      const ed = $("#scForm h3"), same = $(`#scorer button[data-add="${d.add}"]${d.team ? `[data-team="${d.team}"]` : ""}`);
      if (ed) { ed.tabIndex = -1; ed.focus({ preventScroll: true }); $("#scEdit").scrollIntoView({ block: "nearest" }); }
      else if (same) same.focus({ preventScroll: true });
      return;
    }
    if ("undo" in d) {
      const last = SC.load(sg).filter((e) => !e.removed).sort((a, c) => (c.created_at || 0) - (a.created_at || 0))[0];
      if (last) SC.update(sg, last.id, { removed: true });
      scEdit = null;
      return changed();
    }
    if (d.edit) { scEdit = d.edit; drawScorer(); const f = $("#scEdit"); f && f.scrollIntoView({ block: "nearest" }); return; }
    if (d.remove) { SC.update(sg, d.remove, { removed: true }); scEdit = null; return changed(); }
    if ("close" in d) { scEdit = null; return drawScorer(); }
    if (d.src) {
      try { if (d.src === "official") localStorage.setItem(srcKey(g), "official"); else localStorage.removeItem(srcKey(g)); } catch (e) {}
      return changed();
    }
    if ("clear" in d) {
      if (scClearAt > Date.now()) { SC.clear(sg); scClearAt = 0; scEdit = null; return changed(); }
      scClearAt = Date.now() + 4000;
      drawScorer();
      setTimeout(() => { if (location.hash === "#score") drawScorer(); }, 4100);
    }
  };
}

// A page that couldn't load: why (no connection, or the site), and a way to try again
function loadFailed(what) {
  const off = navigator.onLine === false;
  setTimeout(() => { const b = $("#retry"); if (b) b.onclick = render; }, 0);
  return `<p class="empty">${off ? `No connection, and ${what} isn't saved on this phone yet.` : `Couldn't load ${what}.`}</p>
    <button type="button" id="retry" class="showall">Try again</button>`;
}

// ---------- live ----------
let liveTimer = null;
async function tickLive() {
  clearTimeout(liveTimer);
  if (document.visibilityState !== "visible" && !DEMO) { liveTimer = setTimeout(tickLive, 60000); return; }   // screen off: rest
  const g = S && focusGame();
  let wait = POLL_IDLE;
  if (g && scoringOn(g)) {                   // you're scoring this game: the live card runs from your entries
    scorerLive(g);
    try { if (!location.hash.startsWith("#g-")) { renderLive(); renderPlayer(); } } catch (e) { console.error(e); }
    liveTimer = setTimeout(tickLive, 5000);
    return;
  }
  if (live && live.mine) live = null;        // stopped scoring (cleared, or switched to the official stats)
  if (g && g.date === todayET() && g.folder && !g.final) {
    try {
      const r = await fetch(FEED(g.folder), { cache: "no-store" });
      const feed = await r.json();
      if (scoringOn(g)) return tickLive();    // you started scoring while this was on its way: yours wins
      const ok = feedDate(feed) === g.date && O.side(feed, TEAM);
      // an older cached copy (fewer plays than we've already seen) would roll the score and odds
      // back: ignore it, unless it persists 90 s (then it's a real correction by the scorer)
      const older = ok && live && live.feed && live.game === g && (feed.Plays || []).length < (live.feed.Plays || []).length;
      if (older && Date.now() - (live.olderSince || (live.olderSince = Date.now())) < 90000) {
        wait = POLL_LIVE;
      } else if (ok) {
        const w = O.walk(feed, TEAM, livePre(g, feed), { playoff: g.playoff });
        if (feed.Game.IsComplete) w.state.final = true;
        const nPlays = (feed.Plays || []).length;
        const changedAt = live && live.game === g && live.nPlays === nPlays ? live.changedAt : Date.now();
        const before = live && live.game === g && live.walk ? live.walk.state : null;
        live = { game: g, feed, walk: w, fetchedAt: Date.now(), clk: clockTrack(live && live.clk, feed, !!g.playoff), nPlays, changedAt };
        // read goals and the final aloud for screen readers (the live region is announced politely)
        announceGoals(before, w.state, g);
        const plays = feed.Plays || [], lastPlay = plays[plays.length - 1] || {};
        const intermission = /period end|end of (?:the )?(?:\w+ )*period/i.test(lastPlay.Narrative || "");
        wait = !feed.Game.HasStarted || feed.Game.IsComplete ? POLL_IDLE : intermission ? 30000 : POLL_LIVE;
      } else {
        live = { game: g, waiting: true, fetchedAt: Date.now() };
      }
    } catch (e) {
      const last = live && live.fetchedAt && live.game === g ? new Date(live.fetchedAt).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }) : null;
      live = { ...(live && live.game === g ? live : {}), game: g, error: `Can't reach ${g.folder}'s live stats right now${last ? ` (last update ${last})` : ""}. Trying again every few seconds.` };
    }
    try { if (!location.hash.startsWith("#g-")) { renderLive(); renderPlayer(); if (around && $("#around")) renderAround(); } }
    catch (e) { console.error(e); }          // a display problem must never stop the live updates
  }
  liveTimer = setTimeout(tickLive, wait);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && S && !DEMO) tickLive(); });

// Is the game clock running? The feed has no flag for it and only updates in jumps, so:
//  - stopped when the newest play is a whistle (goal, penalty, end of period, timeout) at the
//    current clock, or when the clock hasn't moved for 25 seconds;
//  - running (at the rate it actually moved between updates) when it just moved;
//  - stale cached copies that jump backwards are ignored.
const STOPS = /^(Goal|Penalty)$/;
const WHISTLE = /end of period|period end|timeout|time out|stoppage|icing|offside/i;
function clockTrack(prev, feed, playoff = false) {
  // which way the header counts: decided once a play shows it clearly, then kept
  const dir = (prev && prev.dir) || (feed.Game.HasStarted ? headerDir(feed, 60, playoff) : null);
  const now = Date.now(), P = feed.Game.Period || 1;
  const plays0 = (feed.Plays || []).filter((p) => p.Period === P && (p.ClockSeconds ?? -1) >= 0);
  if (!dir)                                  // direction unknown yet: trust only the plays
    return { p: P, e: plays0.length ? plays0[plays0.length - 1].ClockSeconds : 0, t: now, rate: 1, running: false, whistle: false, dir: null };
  const e = headerElapsed(feed, dir, playoff);
  const plays = (feed.Plays || []).filter((p) => p.Period === P && (p.ClockSeconds ?? -1) >= 0);
  const last = plays[plays.length - 1];
  // a header far ahead of the last play is stuck or misread (Williams, Dec 1, 2026: 20:00 into the 3rd,
  // counting down): trust only the plays, and don't let that reading decide which way the header counts
  if (e - (last ? last.ClockSeconds : 0) > 300)
    return { p: P, e: last ? last.ClockSeconds : 0, t: now, rate: 1, running: false, whistle: false, dir: (prev && prev.dir) || null };
  // ("... penalty complete." is a Penalty play in some feeds but no whistle)
  const whistle = !!last && last.ClockSeconds >= e - 2 &&
    ((STOPS.test(last.Type) && !/penalty complete/i.test(last.Narrative || "")) || WHISTLE.test(last.Narrative || ""));
  if (!prev || prev.p !== P || !prev.dir) return { p: P, e, t: now, rate: 1, running: !whistle && e > 0, whistle, dir };
  if (e < prev.e - 0.5) {                                                            // stale copy: ignore it...
    const n = (prev.back || 0) + 1;                // ...unless it keeps going backwards: then the direction was
    return n >= 4 ? clockTrack(null, feed, playoff) : { ...prev, back: n, whistle: prev.whistle };   // guessed wrong; decide again
  }
  if (e > prev.e + 0.5) {                                                            // moved: running
    const rate = Math.min(1, Math.max(0.3, (e - prev.e) / Math.max(1, (now - prev.t) / 1000)));
    return { p: P, e, t: now, rate, running: !whistle, whistle, dir };
  }
  return { ...prev, dir, running: prev.running && !whistle && now - prev.t < 25000, whistle };   // unchanged
}

// Live state now: the feed's clock, plus (only while the clock is judged to be running) the time
// since it last moved, at the rate it was moving, capped at 25 seconds.
function liveNow() {
  const w = live.walk, f = live.feed, st = { ...w.state, en: { ...w.state.en }, shots: { ...w.state.shots } };
  if (st.final || !f.Game.HasStarted) return { st, est: 0 };
  const period = Math.max(st.period, f.Game.Period || 1);
  const plen = period <= 3 ? 1200 : (live.game.playoff ? 1200 : 300);
  const ck = live.clk;
  // the header's clock counts only in its own period (one still on the last period says nothing about this one)
  let clock = Math.max(ck && ck.p === period ? ck.e : 0, period === st.period ? plen - st.left : 0);
  const est = ck && ck.running && ck.p === period ? Math.min(ck.cap || 25, Math.max(0, ck.rate * (Date.now() - ck.t) / 1000)) : 0;
  clock = Math.min(plen, clock + est);
  const base = period <= 3 ? (period - 1) * 1200 : 3600 + (period - 4) * plen;
  const dt = base + clock - st.elapsed;
  st.period = period; st.left = plen - clock; st.elapsed = base + clock;
  const ticked = O.tick(st, dt);                  // each penalty runs down on its own
  st.pp = ticked.pp; st.ppStack = ticked.ppStack;
  return { st, est };
}

function renderLive() {
  const el = $("#live");
  if (!el) return;
  const g = focusGame();
  if (!g) { el.innerHTML = `<p class="empty">No games scheduled yet. Cortland's games show up here as soon as the schedule is posted.</p>`; return; }
  const isToday = g.date === todayET();
  const haveLive = live && live.game === g && live.walk;
  if (g.final && !haveLive) return renderFinalCard(el, g);
  if (!haveLive || !live.feed.Game.HasStarted) return renderPregame(el, g, isToday);

  const { st, est } = liveNow();
  const w = live.walk, opp = g.opponent;
  const pre = livePre(g, live.feed);
  const [pw, pt, pl] = O.prob(pre, st);
  const final = st.final;
  const lastSeen = Math.round((Date.now() - live.fetchedAt) / 1000);
  const clockTxt = final ? "Final" + (st.period >= 4 ? " · OT" : "") : st.left <= 0 ? `End ${PER(st.period)}` : `${PER(st.period)} · ${est > 3 ? "~" : ""}${mmss(st.left)}`;
  const next = (team) => {
    const s2 = { ...st, [team]: st[team] + 1, final: st.period >= 4 };
    if (st.pp && st.pp.team === team) s2.pp = null;
    return O.prob(pre, s2)[0];
  };
  // the odds and the power-play clock change every second while the clock runs: they're redrawn in place,
  // and the card is rebuilt only when the game itself changes (so taps and screen readers keep their place)
  const oddsHtml = `${probsBlock(pw, pt, pl, opp, g.playoff)}
    ${!final ? `<div class="swing"><span>If Cortland scores next: <b>${pct(next("us"))}</b></span><span>If ${esc(opp)} scores next: <b>${pct(next("them"))}</b></span></div>` : ""}
    ${!final ? whyMoved(w, st, pw, opp) : ""}`;
  const ppHtml = st.pp && !final ? `<div class="ppline ${st.pp.team === "us" ? "c-cor" : "c-opp"}">${st.pp.team === "us" ? "Cortland" : esc(opp)} ${st.pp.two ? "5-on-3" : "power play"} · ~${mmss(st.pp.left)} left</div>` : "";
  const sig = [g.date, st.us, st.them, st.period, final, st.pp && st.pp.team, st.pp && st.pp.two, st.en.us, st.en.them,
    w.events.length, staleFor(), live.clk && live.clk.running, est > 3, live.error || "", !!live.mine, !!(live.mine && est >= live.clk.cap - 0.5)].join("|");
  if (el.dataset.sig === sig && el.querySelector("#liveChart")) {          // same game state: clock, odds, power play
    const c = el.querySelector(".clk"); if (c) c.textContent = clockTxt;
    const m = el.querySelector("#liveMeta"); if (m) m.firstChild.textContent = live.mine ? "From your scoring on this phone" : `Official live stats, checked ${agoTxt(lastSeen)}`;
    for (const [id, html] of [["#liveOdds", oddsHtml], ["#livePP", ppHtml]]) {
      const n = el.querySelector(id);
      if (n && n._html !== html) { n.innerHTML = html; n._html = html; }
    }
    if (!final) drawChart(el.querySelector("#liveChart"), w.series.concat([[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, g.playoff ? 1200 : 300);
    return;
  }
  el.dataset.sig = sig;
  const keep_liveChart = el.querySelector("#liveChart");
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${final ? "Final" : "Live"}, ${esc(dateTxt(g.date))}</h2>
      <span class="pill ${final ? "" : "live"}">${final ? "Final" : g.demo ? "Replay" : live.mine ? "Your scoring" : "Live"}</span></div>
    ${scoreboard(g, st.us, st.them, clockTxt)}
    <div id="livePP" style="display:contents">${ppHtml}</div>
    ${st.en.us || st.en.them ? `<div class="ppline">${st.en.us ? "Cortland" : esc(opp)} goalie pulled</div>` : ""}
    <div id="liveOdds" style="display:contents">${oddsHtml}</div>
    ${!final && live.error ? `<p class="warn">${esc(live.error)}</p>` : ""}
    ${!final && live.mine && est >= live.clk.cap - 0.5 ? `<p class="warn">No entries for a while, so the clock has stopped at its estimate. <a href="#score">Add what's happened</a> to move it on.</p>` : ""}
    ${!final && staleFor() ? `<p class="warn">No new plays from the official live stats for ${staleFor()} min. The scorer may be behind; the odds are as of the last play.</p>` : ""}
    <canvas class="chart" id="liveChart" data-us="Cortland" data-them="${esc(opp)}" role="img" aria-label="Cortland win probability through the game"></canvas>
    </div>
    ${tip("chart", "Tip: press and drag across the chart to see the score and odds at any moment.")}
    <div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${w.state.attempts.us}–${w.state.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays (COR–${esc(w.abbr.them || "OPP")})</small></div>
    </div>
    <ul class="log">${eventLog(w, g, true)}</ul>
    ${g.demo ? `<p class="meta"><b>Replay</b> of the ${esc(dateTxt(g.date))} game at ${DEMO_SPEED}× speed, through the same live tracker you'll see on game day. <a href="./">Back to the season</a></p>`
      : live.mine ? `<p class="meta" id="liveMeta">From your scoring on this phone<span>${final ? "" : est > 3 ? ". Clock estimated between your entries." : ""}</span></p>
        <a class="more" href="#score">${final ? "Your entries" : "Keep scoring"}</a>`
      : `<p class="meta" id="liveMeta">Official live stats, checked ${agoTxt(lastSeen)}<span>${final ? "" : live.clk && !live.clk.running ? ". Clock stopped." : est > 3 ? ". Clock running, estimated between updates." : ""}</span></p>
        ${final ? "" : `<a class="more" href="#score">Live stats stopped? Score it yourself</a>`}`}`;
  { const n = el.querySelector("#liveChart"); if (keep_liveChart && n) n.replaceWith(keep_liveChart); }
  drawChart($("#liveChart"), w.series.concat(final ? [] : [[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, g.playoff ? 1200 : 300);
}

// Minutes since the feed last added a play, when that's long enough to worry about (but not
// during an intermission, when no plays are expected).
function staleFor() {
  if (!live || !live.changedAt || !live.feed || !live.feed.Game.HasStarted) return 0;
  const plays = live.feed.Plays || [], last = plays[plays.length - 1] || {};
  if (/period end|end of (?:the )?(?:\w+ )*period|game end/i.test(last.Narrative || "")) return 0;
  const m = Math.floor((Date.now() - live.changedAt) / 60000);
  return m >= 4 ? m : 0;
}

// One line on why the odds moved lately: the change over the last 5 minutes of game time and
// what happened in it (goals, power plays, pulled goalies), else the shots in that stretch.
function whyMoved(w, st, pw, opp) {
  const from = st.elapsed - 300;
  if (from < 60 || !w.series.length) return "";
  let then = w.series[0][1];
  for (const [x, q] of w.series) if (x <= from) then = q;
  const delta = Math.round((pw - then) * 100);
  if (Math.abs(delta) < 3) return "";
  const name = (t) => (t === "us" ? "Cortland" : opp);
  // exact kinds ("penalty" must not count as a pulled goalie); goals first, they move odds most
  const KINDS = { goal: 0, pp: 1, en: 2 };
  const evs = w.events.filter((e) => e.x > from && e.x <= st.elapsed && e.kind in KINDS)
    .sort((a, b) => KINDS[a.kind] - KINDS[b.kind] || a.x - b.x).slice(0, 2).sort((a, b) => a.x - b.x);
  let why;
  if (evs.length) {
    why = evs.map((e) => e.kind === "goal" ? `${name(e.team)} goal` : e.kind === "pp" ? `${e.team ? name(e.team) + " power play" : "power play"}` : `${name(e.team)} pulled the goalie`).join(", then ");
  } else {
    const sh = { us: 0, them: 0 };
    for (const [x, t] of w.shotLog || []) if (x > from && x <= st.elapsed) sh[t]++;
    why = `shots ${sh.us}–${sh.them} in that stretch` + (sh.us === sh.them ? " and the clock running down" : "");
  }
  return `<p class="why">${delta > 0 ? "Up" : "Down"} ${Math.abs(delta)} points in the last 5 minutes of play: ${esc(why)}.</p>`;
}

function renderPregame(el, g, isToday) {
  const [pw, pt, pl] = pregame(g);
  const opp = g.opponent, rr = g.oppRating;
  const waiting = isToday && live && live.waiting;
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${isToday ? "Today" : "Next game"}, ${esc(dateTxt(g.date))}</h2>
      ${isToday ? `<span class="pill">${waiting ? "Waiting for live stats" : "Game day"}</span>` : ""}</div>
    ${scoreboard(g, null, null, g.tba ? null : timeTxt(g.start))}
    ${probsBlock(pw, pt, pl, opp, g.playoff)}
    </div>
    <div class="stats3">
      <div class="stat"><b>${g.pre.us.toFixed(1)}–${g.pre.them.toFixed(1)}</b><small>expected goals</small></div>
      <div class="stat"><b>${Math.round(g.pre.usShots)}–${Math.round(g.pre.themShots)}</b><small>expected shots</small></div>
      <div class="stat"><b>${rr ? esc(rr.record) : "–"}</b><small>${esc(opp)} record</small></div>
    </div>
    ${g.range && g.range[1] - g.range[0] >= 0.08 ? `<p class="meta">The ratings are still settling, so this is an estimate: Cortland's chance is likely between ${Math.round(g.range[0] * 100)}% and ${Math.round(g.range[1] * 100)}%.</p>` : ""}
    <p class="meta">${isToday ? (g.folder ? "This page follows the game by itself once the official live stats start." : "No live stats feed is known for this game's host, but you can score it yourself.") : "Opening odds from this season's results. On game day this page follows the game by itself."}</p>
    <a class="more" href="#score">Score this game yourself</a>
    ${scoutingBlock(g)}`;
}

// After the last game (no game left on the schedule, playoff slots included): a short season
// wrap-up above the last final, until next season's schedule is posted.
function seasonWrap() {
  const t = todayET();
  if (demoGame || S.games.some((g) => !g.final && g.status !== "postponed" && g.status !== "canceled" && g.date >= t)) return "";
  const done = S.games.filter((g) => g.final);
  if (!done.length || done[done.length - 1].date >= t) return "";
  const gf = done.reduce((a, g) => a + g.final.us, 0), ga = done.reduce((a, g) => a + g.final.them, 0);
  const top = topScorer(), tp = top && S.players[top];
  const name = top ? esc(nameCase((S.roster[top] || "#" + top).replace(/^\w\.\s*/, ""))) : "";
  const tr = S.track_record && S.track_record.games ? S.track_record : null;
  return `<div class="wrapup">
    <div class="between"><h2>Season over</h2><span class="meta">${esc(S.season || "")}</span></div>
    <div class="stats3">
      <div class="stat"><b>${record()}</b><small>record</small></div>
      <div class="stat"><b>${gf}-${ga}</b><small>goals for and against</small></div>
      ${tp ? `<div class="stat"><b>${(tp.g || 0) + (tp.a || 0)}</b><small>points, ${name} (#${esc(top)})</small></div>` : ""}
    </div>
    ${tr ? `<p class="meta" style="margin:8px 0 0">The odds' track record this season: ${tr.games} D3 games logged before they were played, favorite won ${Math.round(tr.favorite_won * 100)}%.</p>` : ""}
    <p class="meta" style="margin:8px 0 0">Next season's games show up here as soon as the schedule is posted. <a href="#cortland/schedule">Every result</a> · <a href="#cortland/players">Player stats</a></p>
  </div>`;
}

function renderFinalCard(el, g) {
  el.innerHTML = seasonWrap() + `<div class="hero">
    <div class="between"><h2>Last game, ${esc(dateTxt(g.date))}</h2><span class="pill">Final</span></div>
    ${scoreboard(g, g.final.us, g.final.them, "Final" + (g.final.ot ? " · OT" : ""))}
    </div>
    <div class="row"><a class="more" href="#g-${g.date}">See the odds chart and everyone's stats</a>
    <a class="more" href="?demo=${g.date}">Replay it in the live tracker</a></div>`;
}

// us == null: before the game, the middle shows when the puck drops (clock = "4:00 PM", or null if not set)
function scoreboard(g, us, them, clock) {
  const rr = g.oppRating;
  const [hm, ap] = String(clock || "").split(" ");
  const mid = us == null
    ? `<div class="score pre">${clock ? `${esc(hm)}<small>${esc(ap || "")}</small>` : "TBA"}</div><div class="clk">${clock ? "Puck drop" : "Time not set"}</div>`
    : `<div class="score">${us}<span class="dash">–</span>${them}</div><div class="clk">${esc(clock)}</div>`;
  return `<div class="sb">
    <div class="side"><span class="tn c-cor">Cortland</span><span class="ts">${g.venue === "home" ? "Home" : g.venue === "away" ? "Away" : "Neutral"} · ${record()}</span></div>
    <div class="mid">${mid}</div>
    <div class="side r"><span class="tn c-opp">${g.rank ? "#" + g.rank + " " : ""}${tlink(g.team || g.opponent, g.opponent)}</span><span class="ts">${rr ? esc(rr.record) : ""}</span></div>
  </div>`;
}

function probsBlock(pw, pt, pl, opp, playoff) {
  return `<div class="probs">
      <div class="big"><span>${pct(pw)}</span><small>Cortland wins</small></div>
      <div class="smalls">${playoff && pt < 0.0005 ? "" : `<div><b>${pct(pt)}</b><small>Tie</small></div>`}
        <div><b class="c-opp">${pct(pl)}</b><small>${esc(opp)} wins</small></div></div>
    </div>
    <div class="bar" aria-hidden="true"><div style="width:${pw * 100}%;background:var(--cor)"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:var(--opp)"></div></div>`;
}

function ppSummary(events) {
  const n = { us: 0, them: 0 };
  for (const e of events) if (e.kind === "pp" && e.team) n[e.team]++;
  return `${n.us}–${n.them}`;
}

function eventLog(w, g, newestFirst, names) {
  const at = (x) => { let v = w.series.length ? w.series[0][1] : 0.5; for (const [t, p] of w.series) if (t <= x + 0.01) v = p; return v; };
  const name = (t) => (names ? names[t] : t === "us" ? "Cortland" : g.opponent);
  const rows = w.events.filter((e) => e.kind !== "penalty").map((e) => {
    const otLen = g.playoff ? 1200 : 300;
    const per = e.p || (e.x >= 3600 ? 4 + Math.floor((e.x - 3600) / otLen) : Math.floor(e.x / 1200) + 1);
    const plen = per <= 3 ? 1200 : otLen;
    const within = per <= 3 ? e.x - (per - 1) * 1200 : e.x - 3600 - (per - 4) * otLen;
    let txt = e.kind === "goal" ? `${name(e.team)} goal${e.name ? " (" + e.name + (e.num ? " #" + e.num : "") + ")" : ""}`
      : e.kind === "pp" ? `${e.team ? name(e.team) + " power play" : "Power play"}` : e.kind === "en" ? `${name(e.team)} pulls the goalie` : e.text;
    return `<li><span class="t">${PER(per)} ${mmss(plen - within)}</span><span class="${e.team === "us" ? "c-cor" : e.team === "them" ? "c-opp" : ""}">${esc(txt)}</span><span class="p" title="Cortland win odds after this">${pct(at(e.x))}</span></li>`;
  });
  if (!rows.length) return `<li><span></span><span class="empty">Goals and power plays show up here with the odds at that moment.</span><span></span></li>`;
  return (newestFirst ? rows.reverse() : rows).join("");
}

// ---------- chart ----------
function drawChart(cv, series, events, endX, otLen = 300) {
  if (!cv) return;
  if (series && series.length) {             // what the chart shows, for screen readers
    const ps = series.map((s) => s[1]), who = cv.dataset.us || "Cortland";
    cv.setAttribute("aria-label", `${who} win chance through the game: ${pct(ps[0])} at the start, ${pct(ps[ps.length - 1])} now ` +
      `(high ${pct(Math.max(...ps))}, low ${pct(Math.min(...ps))})`);
  }
  const r = Math.min(window.devicePixelRatio || 1, 2), W = cv.clientWidth, H = cv.clientHeight;
  if (!W) return;
  cv.width = Math.round(W * r); cv.height = Math.round(H * r);
  const g = cv.getContext("2d"); g.setTransform(r, 0, 0, r, 0, 0);
  const cs = getComputedStyle(cv), col = (n) => cs.getPropertyValue(n).trim();
  const padL = 38, padT = 16, padB = 14, T = Math.max(3600, endX || 3600);
  const X = (x) => padL + (x / T) * (W - padL - 6), Y = (p) => padT + (1 - p) * (H - padT - padB);
  g.font = "500 11px Barlow,system-ui,sans-serif"; g.textBaseline = "middle";
  [0, 0.25, 0.5, 0.75, 1].forEach((v) => {
    g.strokeStyle = col("--line"); g.lineWidth = 1; g.setLineDash(v === 0.5 ? [4, 4] : []);
    g.beginPath(); g.moveTo(padL, Y(v)); g.lineTo(W - 6, Y(v)); g.stroke();
    g.fillStyle = col("--muted"); g.textAlign = "right"; g.fillText(v * 100 + "%", padL - 6, Y(v));
  });
  g.setLineDash([]); g.textAlign = "left"; g.textBaseline = "alphabetic";
  const labels = T > 3600 ? ["1st", "2nd", "3rd", "OT"] : ["1st", "2nd", "3rd"];
  labels.forEach((s, i) => {
    if (i) { g.strokeStyle = col("--line"); g.beginPath(); g.moveTo(X(i * 1200), padT); g.lineTo(X(i * 1200), H - padB); g.stroke(); }
    g.fillStyle = col("--muted"); g.fillText(s, X(i * 1200) + 5, 11);
  });
  if (!series.length) return;
  // power plays (2:00 or until a goal ends them) and pulled goalies, as bands along the top
  const lastX = series[series.length - 1][0];
  for (const e of events) {
    if (e.kind !== "pp" && e.kind !== "en") continue;
    let end = e.kind === "pp" ? e.x + 120 : lastX;
    const ends = events.find((f) => f.x > e.x && (f.kind === "goal" || (e.kind === "en" && f.kind === "en")));
    if (ends && ends.x < end) end = ends.x;
    g.globalAlpha = 0.28; g.fillStyle = col(e.team === "us" ? "--cor" : e.team === "them" ? "--opp" : "--tie");
    g.fillRect(X(e.x), padT - 6, Math.max(2, X(Math.min(end, lastX)) - X(e.x)), 4);
    g.globalAlpha = 1;
  }
  g.beginPath(); series.forEach(([x, p], i) => (i ? g.lineTo(X(x), Y(p)) : g.moveTo(X(x), Y(p))));
  g.strokeStyle = col("--cor"); g.lineWidth = 2.25; g.lineJoin = "round"; g.stroke();
  const last = series[series.length - 1];
  g.lineTo(X(last[0]), Y(0)); g.lineTo(X(series[0][0]), Y(0)); g.closePath(); g.fillStyle = col("--cor-soft"); g.fill();
  for (const e of events) {
    if (e.kind !== "goal") continue;
    g.fillStyle = col(e.team === "us" ? "--cor" : "--opp"); g.strokeStyle = col("--panel"); g.lineWidth = 2;
    g.beginPath(); g.arc(X(e.x), H - padB + 5, 4.5, 0, 7); g.fill(); g.stroke();
  }
  g.fillStyle = col("--cor"); g.beginPath(); g.arc(X(last[0]), Y(last[1]), 4, 0, 7); g.fill();
  // remember this drawing so a finger or mouse can scrub back through the game
  cv._chart = { args: [series, events, endX], lastX: last[0], toX: (px) => ((px - padL) / (W - padL - 6)) * T };
  bindChart(cv);
  const hx = chartHover[cv.id];
  if (hx == null) return;
  // the odds, score and clock at that moment
  let ph = series[0][1];
  for (const [x, q] of series) { if (x <= hx + 0.01) ph = q; else break; }
  const goals = { us: 0, them: 0 };
  for (const e of events) if (e.kind === "goal" && e.x <= hx) goals[e.team]++;
  // overtime periods are 5 minutes (regular season) or 20 (playoffs, as many as it takes)
  const per = hx < 3600 ? Math.floor(hx / 1200) + 1 : 4 + Math.min(Math.max(0, Math.ceil((hx - 3600) / otLen) - 1), 9);
  const left = hx < 3600 ? 1200 - (hx - (per - 1) * 1200) : Math.max(0, otLen - (hx - 3600 - (per - 4) * otLen));
  const us = cv.dataset.us || "", them = cv.dataset.them || "";
  const cx = X(hx), cy = Y(ph), bottom = H - padB;
  // crosshair: a quiet line top to bottom and a ringed dot on the odds line
  g.strokeStyle = col("--muted"); g.globalAlpha = 0.55; g.lineWidth = 1;
  g.beginPath(); g.moveTo(cx, padT - 8); g.lineTo(cx, bottom); g.stroke(); g.globalAlpha = 1;
  g.fillStyle = col("--cor"); g.strokeStyle = col("--panel"); g.lineWidth = 2.5;
  g.beginPath(); g.arc(cx, cy, 5.5, 0, 7); g.fill(); g.stroke();
  const pill = (x, y, w, h, r) => { g.beginPath(); g.roundRect ? g.roundRect(x, y, w, h, r) : g.rect(x, y, w, h); };
  // the value, big, with the score then underneath, in a chip beside the dot (flips left near the edge)
  const val = pct(ph);
  const score = `${us === "Cortland" ? "COR" : us} ${goals.us}–${goals.them}${them ? " " + them : ""}`;
  g.textBaseline = "middle"; g.textAlign = "left";
  g.font = "700 18px 'Barlow Condensed',Barlow,system-ui,sans-serif"; const w1 = g.measureText(val).width;
  g.font = "600 10.5px Barlow,system-ui,sans-serif"; const w2 = g.measureText(score).width;
  const vw = Math.max(w1, w2) + 16, vh = 38;
  let vx = cx + 11; if (vx + vw > W - 4) vx = cx - 11 - vw;
  const vy = Math.max(padT - 6, Math.min(bottom - vh - 14, cy - vh / 2));
  g.fillStyle = col("--cor"); pill(vx, vy, vw, vh, 8); g.fill();
  g.fillStyle = "#fff";
  g.font = "700 18px 'Barlow Condensed',Barlow,system-ui,sans-serif"; g.fillText(val, vx + 8, vy + 13);
  g.globalAlpha = 0.9; g.font = "600 10.5px Barlow,system-ui,sans-serif"; g.fillText(score, vx + 8, vy + 28); g.globalAlpha = 1;
  // the moment, as a pill on the time axis
  const when = `${PER(per)} ${mmss(left)}`;
  g.font = "600 11px Barlow,system-ui,sans-serif";
  const tw = g.measureText(when).width + 12, th = 18;
  const tx = Math.max(2, Math.min(W - tw - 2, cx - tw / 2)), ty = bottom - th / 2 + 2;
  g.fillStyle = col("--fg"); pill(tx, ty, tw, th, 9); g.fill();
  g.fillStyle = col("--panel"); g.textAlign = "center"; g.fillText(when, tx + tw / 2, ty + th / 2 + 0.5);
  g.textAlign = "left";
}

// Scrubbing: press (or hover with a mouse) and slide along the chart to see earlier odds. Up-and-
// down drags still scroll the page. The chart is redrawn every second while a game is live, so
// the position is kept per chart (by id) rather than on the canvas element.
const chartHover = {};
function bindChart(cv) {
  if (cv._bound) return;
  cv._bound = true;
  cv.style.touchAction = "pan-y";
  const redraw = () => { const c = cv._chart; if (c && cv.isConnected) drawChart(cv, ...c.args); else { const n = document.getElementById(cv.id); if (n && n._chart) drawChart(n, ...n._chart.args); } };
  const at = (ev) => {
    const c = cv._chart; if (!c) return null;
    const x = c.toX(ev.clientX - cv.getBoundingClientRect().left);
    return Math.max(0, Math.min(c.lastX, x));
  };
  const move = (ev) => { const x = at(ev); if (x == null) return; chartHover[cv.id] = x; redraw(); if (!seenTip("chart")) markTip("chart"); };
  cv.addEventListener("pointerdown", move);
  cv.addEventListener("pointermove", (ev) => { if (ev.pointerType === "mouse" || ev.buttons) move(ev); });
  const clear = () => { chartHover[cv.id] = null; redraw(); };
  cv.addEventListener("pointerleave", (ev) => { if (ev.pointerType === "mouse") clear(); });
  cv.addEventListener("pointerup", (ev) => { if (ev.pointerType !== "mouse") setTimeout(clear, 2500); });
  cv.addEventListener("pointercancel", clear);
  // iPhone Safari: also follow the finger through touch events directly
  const tmove = (ev) => { const t = ev.touches[0]; if (t) move({ clientX: t.clientX }); };
  cv.addEventListener("touchstart", tmove, { passive: true });
  cv.addEventListener("touchmove", tmove, { passive: true });
  cv.addEventListener("touchend", () => setTimeout(clear, 2500), { passive: true });
}

// ---------- player ----------
// the team's points leader (goals + assists, then goals): the default player until you pick one
function topScorer() {
  const nums = Object.keys(S.players || {});
  return nums.sort((a, b) => ((S.players[b].g || 0) + (S.players[b].a || 0)) - ((S.players[a].g || 0) + (S.players[a].a || 0))
    || (S.players[b].g || 0) - (S.players[a].g || 0))[0] || null;
}
function renderPlayer() {
  const el = $("#player");
  if (!el) return;
  const nums = Object.keys(S.players).sort((a, b) => +a - +b);
  if (!S.players[player]) player = topScorer() || nums[0];
  const p = S.players[player] || {}, name = S.roster[player] || "#" + player;
  // tagged games
  const tagged = S.games.filter((g) => g.video && g.video.tags && g.video.tags[player] && g.video.tags[player].summary);
  const tsum = (k) => tagged.reduce((n, g) => n + (g.video.tags[player].summary[k] || 0), 0);
  const toi = tagged.length ? tsum("toi") / tagged.length : null;
  const est = S.est_toi && S.est_toi[player] && S.est_toi[player].goals ? S.est_toi[player] : null;
  const poss = tagged.length ? tagged.reduce((n, g) => n + ((g.video.tags[player].summary.possession || {}).time || 0), 0) / tagged.length : null;
  // live line
  let liveLine = "";
  if (live && live.walk && live.feed.Game.HasStarted) {
    const side = O.side(live.feed, TEAM);
    const sk = ((((live.feed.Stats || {})[side] || {}).PlayerGroups || {}).Skaters || {}).Values || [];   // (your scoring has no box score)
    const row = sk.find((r) => r.Uni === player);
    const done = live.walk.state.final;
    if (row) liveLine = `<p class="meta">${done ? `<span class="pill">Final</span> tonight` : `<span class="pill live">Live</span> today`}: <b>${num(row.Goals)}G ${num(row.Assists)}A</b>, ${num(row.Shots)} SOG (${num(row.ShotAttempts)} att), +/- ${esc(row.PlusMinus || 0)}, ${num(row.BlockShot)} blk${num(row.FaceoffWon) + num(row.FaceoffLost) ? `, FO ${num(row.FaceoffWon)}-${num(row.FaceoffLost)}` : ""}</p>`;
  }
  const byGame = S.games.filter((g) => g.final).map((g) => ({ g, line: (S.lines && S.lines[player] || {})[g.date] }));
  el.innerHTML = `
    <div class="between"><h2>Player</h2></div>
    <div class="chips" role="tablist" aria-label="Pick a player">${nums.map((n) => `<button role="tab" aria-selected="${n === player}" data-num="${esc(n)}" class="${n === player ? "on" : ""}">#${esc(n)} ${esc((S.roster[n] || "").replace(/^\w\.\s*/, ""))}</button>`).join("")}</div>
    <h3>#${esc(player)} ${esc(name)}</h3>
    ${liveLine}
    <div class="stats3">
      <div class="stat"><b>${p.g ?? 0}–${p.a ?? 0}</b><small>goals – assists (${p.gp ?? 0} gp)</small></div>
      <div class="stat"><b>${p.sog ?? 0}</b><small>shots on goal · ${p.att ?? 0} att</small></div>
      <div class="stat"><b>${signed(p.pm ?? 0)}</b><small>+/- · ${p.pim ?? 0} PIM · ${p.blk ?? 0} blk</small></div>
      ${toi != null ? `<div class="stat"><b>${mmss(toi)}</b><small>ice time / game (${tagged.length} tagged)</small></div>`
        : est ? `<div class="stat"><b>~${est.toi.toFixed(0)} min</b><small>est. ice time / game (±${est.se.toFixed(0)})</small></div>` : ""}
      ${poss == null ? "" : `<div class="stat"><b>${poss.toFixed(1)}s</b><small>with the puck / game</small></div>`}
      ${p.fow + p.fol ? `<div class="stat"><b>${Math.round((100 * p.fow) / (p.fow + p.fol))}%</b><small>faceoffs ${p.fow}-${p.fol}</small></div>` : ""}
    </div>
    ${est && toi == null ? `<p class="note">Estimated from the box scores: on the ice for ${est.on} of the ${est.goals} goals in Cortland's games, and the share of goals a player is on the ice for tracks the share of the game she plays. Rough with this few goals; tag a game on the Mac for exact ice time.</p>` : ""}
    ${(() => {
      // ice time and puck columns only once a game of hers is tagged (otherwise every row is "–")
      const tagOf = (g) => g.video && g.video.tags && g.video.tags[player] && g.video.tags[player].summary;
      const tags = byGame.some(({ g }) => tagOf(g));
      return `<div class="tbl"><table>
      <thead><tr><th scope="col">Game</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th><th scope="col">+/-</th>${tags ? `<th scope="col">TOI</th><th scope="col">Puck</th>` : ""}</tr></thead>
      <tbody>${byGame.map(({ g, line }) => {
        const t = tagOf(g);
        return `<tr><td><a href="#g-${g.date}">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))} ${vs(g)} ${esc(g.opponent)}</a></td>
          <td>${line ? line.g : "–"}</td><td>${line ? line.a : "–"}</td><td>${line ? line.sog : "–"}</td><td>${line ? signed(line.pm) : "–"}</td>
          ${tags ? `<td>${t ? mmss(t.toi) : "–"}</td><td>${t && t.possession ? t.possession.time.toFixed(1) + "s" : "–"}</td>` : ""}</tr>`;
      }).join("")}</tbody></table></div>`;
    })()}`;
  const sel = el.querySelector(".chips .on");
  if (sel) {                                 // the picked player's chip, centred in its row (not cut off at the edge)
    const row = sel.parentNode, a = sel.getBoundingClientRect(), b = row.getBoundingClientRect();
    row.scrollLeft += a.left - b.left - (b.width - a.width) / 2;
  }
  el.querySelectorAll("[data-num]").forEach((b) => (b.onclick = () => {
    player = b.dataset.num; try { localStorage.setItem("rdl-player", player); } catch (e) {}
    renderPlayer(); const on = el.querySelector(".chips .on"); on && on.scrollIntoView({ inline: "center", block: "nearest" });
  }));
}

// ---------- schedule ----------
function scheduleRow(g) {
  const t = todayET();
  if (g.final) {
    const pw = pregameThen(g)[0];
    return `<a class="game" href="#g-${g.date}"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
      <span class="o">${vs(g)} ${g.rank ? "#" + g.rank + " " : ""}${esc(g.opponent)}<small>opening odds ${pct(pw)}, ${esc(g.final.source)}</small></span>
      <span class="r ${resCls(g.final)}">${resultTxt(g.final)}<small>replay</small></span></a>`;
  }
  if (g.status === "postponed") return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
    <span class="o">${vs(g)} ${esc(g.opponent)}<small>new date to be announced</small></span><span class="r">Postponed</span></div>`;
  if (g.tbd) return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
    <span class="o">${esc(g.opponent)}<small>opponent not set yet</small></span><span class="r">–</span></div>`;
  const [pw, pt, pl] = pregame(g);
  return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}<br>${g.tba ? "TBA" : esc(timeTxt(g.start))}</span>
    <span class="o">${vs(g)} ${g.rank ? "#" + g.rank + " " : ""}${tlink(g.team || g.opponent, g.opponent)}<small>${g.oppRating ? esc(g.oppRating.record) : ""}${g.date === t ? " · today" : ""}</small>
      <div class="bar thin" aria-hidden="true" style="margin-top:5px"><div style="width:${pw * 100}%;background:var(--cor)"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:var(--opp)"></div></div></span>
    <span class="r">${pct(pw)}<small>to win</small></span></div>`;
}

function renderSchedule() {
  const el = $("#sched");
  const up = S.games.filter((g) => !g.final), done = S.games.filter((g) => g.final).reverse();
  el.innerHTML = `<h2>Schedule</h2>
    <div class="games">${up.map(scheduleRow).join("") || `<p class="empty">No games left on the schedule.</p>`}</div>
    ${done.length ? `<h2>Results</h2><div class="games">${done.map(scheduleRow).join("")}</div>` : ""}
    <p class="note">Tap an opponent for its team page, or a result for the game's replay.</p>`;
}

// ---------- D3 scoreboard: today's games, live from each game's feed ----------
let board = null, boardTimer = null;
const words = (s) => (s || "").toLowerCase().replace(/\(.*?\)|university|college|state|suny|the|of|\./g, " ").split(/\s+/).filter((w) => w.length > 2);
const sameTeam = (a, b) => { const A = words(a), B = words(b); return A.some((w) => B.includes(w)); };
const feedHas = (f, name) => sameTeam(f.Game.HomeTeam.Name, name) || sameTeam(f.Game.VisitingTeam.Name, name);

// one fetch of scoreboard.json however many panels ask for it at once
let boardLoading = null;
function getBoard() {
  return boardLoading || (boardLoading = fetch(`data/scoreboard.json?v=${(document.querySelector('meta[name="rdl-version"]') || {}).content || ""}`)
    .then((r) => r.json()).catch(() => { boardLoading = null; return null; }));
}
async function loadScoreboard() {
  board = await getBoard();
  if (!board) return;
  if (!board || board.date !== todayET() || !board.games.length) return;
  pollBoard();
}

async function pollBoard() {
  clearTimeout(boardTimer);
  if (document.visibilityState !== "visible" || !$("#d3")) { boardTimer = setTimeout(pollBoard, 60000); return; }   // (coming back to the page reloads it)
  const feeds = {};
  await Promise.all([...new Set(board.games.map((g) => g.folder).filter(Boolean))].map(async (f) => {
    try { feeds[f] = await (await fetch(`https://sidearmstats.com/${f}/whockey/game.json`, { cache: "no-store" })).json(); } catch (e) {}
  }));
  for (const g of board.games) {
    const f = g.folder && feeds[g.folder], G = f && f.Game;
    if (!G) continue;                        // fetch failed: keep the last score we had
    if (feedDate(f) === board.date) {
      const h = G.HomeTeam || {}, v = G.VisitingTeam || {};
      const straight = sameTeam(h.Name, g.home) && sameTeam(v.Name, g.away), flipped = sameTeam(h.Name, g.away) && sameTeam(v.Name, g.home);
      if (straight || flipped) {
        const hs = +h.Score || 0, vs_ = +v.Score || 0;
        g.live = { home: straight ? hs : vs_, away: straight ? vs_ : hs, period: G.Period, clock: G.ClockSeconds,
                   started: G.HasStarted, done: !!G.IsComplete };
      }
    }
  }
  if (board.date === todayET() && board.games.some((g) => g.folder && !(g.live && g.live.done))) boardTimer = setTimeout(pollBoard, 60000);
  try { renderBoard(); } catch (e) { console.error(e); }
}

const short = (n) => (n || "").replace(/^University of /, "").replace(/ (University|College)$/, "").replace(/ University /, " ");

function renderBoard() {
  const el = $("#d3");
  if (!el || !board) return;
  el.hidden = !(board.games && board.games.length && board.date === todayET());   // no games today: no empty panel
  if (el.hidden) return;
  const status = (g) => {
    const L = g.live;
    if (!L || !L.started) return "";
    if (L.done) return `<small>Final</small>`;
    return `<small class="c-cor">${PER(L.period)}</small>`;      // the light feed can't tell which way its clock counts
  };
  const isUs = (g) => g.home_team === "Cortland" || g.away_team === "Cortland";
  el.innerHTML = `<div class="between"><h2>D3 women's hockey today</h2><span class="meta">${board.games.length} games, live</span></div>
    <div class="games">${board.games.map((g) => `<div class="game"><span class="d">${esc(g.time || "")}</span>
      <span class="o">${tlink(g.away_team, short(g.away))}<br>${tlink(g.home_team, short(g.home))}${g.site ? `<small>at ${esc(short(g.site))}</small>` : ""}</span>
      <span class="r">${g.live && g.live.started ? `${g.live.away}<br>${g.live.home}` : "–"}${status(g)}
        ${g.folder ? `<a class="watch" href="${isUs(g) ? "#today" : "#live/" + encodeURIComponent(g.id)}">${g.live && g.live.started && !g.live.done ? "Watch" : g.live && g.live.done ? "Recap" : "Odds"}</a>` : ""}</span></div>`).join("")}</div>
    <p class="note">Every Division III women's game with live stats today, scores straight from each game's official feed. Tap Watch for live win odds, shots and goals.</p>`;
}

// ---------- conference race ----------
function renderRace() {
  const el = $("#race"), R = S.standings;
  if (!R) { el.remove(); return; }
  const rec = (r) => r.map((x) => (Number.isInteger(x) ? x : x.toFixed(0))).join("-");
  const p = (x) => (x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  el.innerHTML = `<div class="between"><h2>SUNYAC race</h2><span class="meta">${R.games_left} conference games left</span></div>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Team</th><th scope="col">Record</th><th scope="col">Pts</th><th scope="col">Proj.</th><th scope="col">1st</th><th scope="col">Top 2</th></tr></thead><tbody>
    ${R.table.map((r) => `<tr class="${r.team === "Cortland" ? "us" : ""}"><td>${tlink(r.team)}</td><td>${rec(r.now)}${r.ol ? `<small> (${r.ol} OTL)</small>` : ""}</td><td>${r.points}</td>
      <td>${Math.round(r.proj_points)}</td><td>${p(r.first)}</td><td>${p(r.top2)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note">Conference games only; "Proj." is projected points after the rest of the season is played out ${R.sims.toLocaleString()} times with the team ratings. ${R.rules ? `Points: ${esc(R.rules.points)}.` : ""}</p>
    ${bracketBlock(R)}`;
}

// ---------- brackets: one drawing for the SUNYAC playoffs and the NCAA tournament ----------
// cols: [{title, sub, cards: [{slots: [slot, slot], from: [k | null, k | null]}]}]: from[j] is the card in the
// column before whose winner fills slot j (null: a bye, or the first round). The second column's slots each
// get a lane; a first-round game sits on the lane of the slot it feeds; every later card sits midway
// between the cards that feed it. champ: {team, num, sub} for the last box. slot: {team, seed, num, sub, win, lose}
const BK = { w: 176, gap: 30, slot: 44, head: 44, lane: 100, bye: 50 };
function bracketHTML(id, cols, champ, focusTeam = "Cortland") {
  const { w, gap, slot: SH, head, lane, bye } = BK;
  const CH = 2 * SH + 1;
  const X = (c) => c * (w + gap);
  const mid = cols.map(() => []);
  // a lane with a first-round game is a full card tall; a bye's lane only needs half a second-round card
  let y = head;
  cols[1].cards.forEach((card, i) => {
    const c = card.from.map((k) => { const h = k != null ? lane : bye, m = y + h / 2; y += h; if (k != null) mid[0][k] = m; return m; });
    mid[1][i] = (c[0] + c[1]) / 2;
  });
  for (let c = 2; c < cols.length; c++) cols[c].cards.forEach((card, i) => {
    const ys = card.from.filter((k) => k != null).map((k) => mid[c - 1][k]);
    mid[c][i] = ys.reduce((a, b) => a + b, 0) / ys.length;
  });
  const nc = cols.length + (champ ? 1 : 0);
  const W = X(nc - 1) + w, H = y + 4;
  const slotY = (c, i, j) => mid[c][i] - CH / 2 + SH / 2 + j * (SH + 1);
  const winner = (card) => (card.slots.find((s) => s.win) || {}).team;
  const paths = [];
  const line = (x1, y1, x2, y2, hot) => paths.push(`<path d="M${x1} ${y1}H${x1 + gap / 2}V${y2}H${x2}" fill="none" stroke="${hot ? "var(--cor)" : "var(--line)"}" stroke-width="${hot ? 2 : 1.5}"/>`);
  for (let c = 1; c < cols.length; c++) cols[c].cards.forEach((card, i) => card.from.forEach((k, j) => {
    if (k == null || mid[c - 1][k] == null) return;
    const t = card.slots[j].team;
    line(X(c - 1) + w, mid[c - 1][k], X(c), slotY(c, i, j), t === focusTeam && winner(cols[c - 1].cards[k]) === t);
  }));
  const last = cols.length - 1;
  if (champ) line(X(last) + w, mid[last][0], X(last + 1), mid[last][0], champ.team === focusTeam && winner(cols[last].cards[0]) === focusTeam);
  const slotHTML = (s) => `<div class="bk-slot${s.win ? " win" : ""}${s.lose ? " lose" : ""}${s.team === focusTeam ? " us" : ""}">
      <span class="bk-seed">${s.seed || ""}</span>
      <span class="bk-team"><b>${s.team ? tlink(s.team) : "–"}</b>${s.sub ? `<small>${s.sub}</small>` : ""}</span>
      <span class="bk-p">${s.num || ""}</span></div>`;
  const cards = cols.flatMap((col, c) => col.cards.map((card, i) => `<div class="bk-card" style="left:${X(c)}px;top:${(mid[c][i] - CH / 2).toFixed(1)}px;width:${w}px">${card.slots.map(slotHTML).join("")}</div>`));
  if (champ) cards.push(`<div class="bk-card champ" style="left:${X(last + 1)}px;top:${(mid[last][0] - 40).toFixed(1)}px;width:${w}px">
      <div class="bk-cap">Projected champion</div>${slotHTML({ ...champ, win: true })}</div>`);
  const heads = [...cols, ...(champ ? [{ title: "Champion", sub: champ.headSub || "" }] : [])];
  return `<div class="bk-nav" role="group" aria-label="Jump to a round">${heads.map((c, i) => `<button type="button" data-bk="${id}" data-x="${X(i)}" aria-pressed="${i === 0}">${esc(c.title)}</button>`).join("")}</div>
    <div class="bk-scroll" id="${id}"><div class="bk" style="width:${W}px;height:${H}px">
      <svg width="${W}" height="${H}" aria-hidden="true">${paths.join("")}</svg>
      ${heads.map((c, i) => `<div class="bk-head" style="left:${X(i)}px;width:${w}px">${esc(c.title)}${c.sub ? `<small>${esc(c.sub)}</small>` : ""}</div>`).join("")}
      ${cards.join("")}
    </div></div>`;
}
// round buttons: jump the bracket sideways; the button for the round in view stays lit
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-bk]");
  if (!b) return;
  const sc = document.getElementById(b.dataset.bk);
  if (sc) sc.scrollTo({ left: Math.max(0, +b.dataset.x - 4), behavior: "smooth" });
});
document.addEventListener("scroll", (e) => {
  const sc = e.target;
  if (!(sc instanceof Element) || !sc.classList.contains("bk-scroll")) return;
  const btns = [...document.querySelectorAll(`[data-bk="${sc.id}"]`)];
  let on = 0;
  btns.forEach((b, i) => { if (+b.dataset.x - 4 <= sc.scrollLeft + 8) on = i; });
  if (sc.scrollLeft + sc.clientWidth >= sc.scrollWidth - 4) on = btns.length - 1;
  btns.forEach((b, i) => b.setAttribute("aria-pressed", String(i === on)));
}, { capture: true, passive: true });
const pctTxt = (x) => (x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
// the likeliest team for a spot, its chance to be there, and the next likeliest ("or X 30%")
function likeliest(teams, chance) {
  const ts = [...new Set(teams)].filter(Boolean).sort((a, b) => (chance(b) || 0) - (chance(a) || 0));
  const [t, alt] = ts;
  return { team: t, num: pctTxt(chance(t) || 0), sub: alt && (chance(alt) || 0) >= 0.05 ? `or ${esc(disp(alt))} ${pctTxt(chance(alt))}` : "" };
}
// mark the projected winner of each card (bold) and the other team (muted)
function settle(card, next) {
  const [a, b] = card.slots;
  if (!a.team || !b.team) return card;
  const aw = (next(a.team) || 0) >= (next(b.team) || 0);
  a.win = aw; b.win = !aw; a.lose = !aw; b.lose = aw;
  return card;
}

// ---------- SUNYAC playoff bracket ----------
function bracketBlock(R) {
  const B = R.bracket;
  if (!B) return "";
  const seedOf = (t) => B.seeds.indexOf(t) + 1;
  const p = pctTxt;
  const reach = (k) => (t) => (B[k] || {})[t];
  // first round: 3 v 6 and 4 v 5 at the higher seed; each number is that game's win chance
  const r1 = B.first_round.map((m) => settle({ from: [null, null], slots: [
    { team: m.home, seed: m.home_seed || seedOf(m.home), num: p(m.home_win), sub: "hosts" },
    { team: m.away, seed: m.away_seed || seedOf(m.away), num: p(1 - m.home_win) }] }, (t) => (t === m.home ? m.home_win : 1 - m.home_win)));
  // semifinals (reseeded: the 1 seed gets the lowest seed left): the bye team hosts its likeliest opponent
  const gameOf = (t) => B.first_round.findIndex((m) => m.home === t || m.away === t);
  const used = new Set();
  const semis = (B.semi_games || []).map((m, k) => {
    const opp = likeliest(Object.keys(B.semis[k].opponents), (t) => B.semis[k].opponents[t]);
    let g = gameOf(opp.team);
    if (g < 0 || used.has(g)) g = [0, 1].find((x) => !used.has(x)) ?? k;
    used.add(g);
    return settle({ from: [null, g], slots: [{ team: m.home, seed: seedOf(m.home), sub: "bye · hosts", num: "" },
      { ...opp, seed: seedOf(opp.team) }] }, reach("final"));
  });
  // final at the higher seed left
  const F = B.final_game;
  const semiOf = (t) => semis.findIndex((c) => c.slots.some((x) => x.team === t));
  let fa = F ? semiOf(F.home) : 0, fb = F ? semiOf(F.away) : 1;
  if (fa < 0 || fb < 0 || fa === fb) { fa = 0; fb = 1; }
  const fin = F ? settle({ from: [fa, fb], slots: [
    { team: F.home, seed: seedOf(F.home), num: p(F.chance[F.home]), sub: "hosts" },
    { team: F.away, seed: seedOf(F.away), num: p(F.chance[F.away]) }] }, reach("champion")) : null;
  const ch = likeliest(Object.keys(B.champion || {}), reach("champion"));
  const drawn = fin ? bracketHTML("bk-sunyac", [
    { title: "First round", sub: "chance to win the game", cards: r1 },
    { title: "Semifinals", sub: "reseeded · chance to be here", cards: semis },
    { title: "Final", sub: "at the higher seed", cards: [fin] },
  ], { ...ch, seed: seedOf(ch.team), headSub: "wins the SUNYAC and its NCAA bid" }) : "";
  const us = R.table.find((r) => r.team === "Cortland");
  return `<h2 style="margin-top:6px">Playoff bracket</h2>
    <p class="bk-legend">The most likely way the playoffs go, from the seeds the season most likely ends with. <b>Bold</b>: projected to advance.</p>
    ${drawn}
    ${us ? `<div class="stats3">
      <div class="stat"><b>${p(us.playoffs.semis)}</b><small>Cortland reaches the semis</small></div>
      <div class="stat"><b>${p(us.playoffs.final)}</b><small>reaches the final</small></div>
      <div class="stat"><b>${p(us.playoffs.champion)}</b><small>wins the SUNYAC (and the automatic NCAA bid)</small></div>
    </div>` : ""}
    <p class="note">First round: each team's chance to win that game. Semifinals onward: the likeliest team in each spot and its chance to get there ("or" names the next likeliest). The semifinals are reseeded, so the top seed meets the lowest seed left. Every number comes from ${R.sims.toLocaleString()} simulated seasons and playoffs, seeding uncertainty included (playoff overtime runs until a goal).</p>
    ${R.rules ? `<details><summary>Rules used, and where they come from</summary><div class="note" style="margin-top:8px">
      <p style="margin:0 0 6px"><b>Format:</b> ${esc(R.rules.format)}.</p>
      <p style="margin:0 0 6px"><b>Points:</b> ${esc(R.rules.points)}. Checked: every team's points in the official 2025-26 and current tables add up this way.</p>
      <p style="margin:0 0 6px"><b>Tiebreakers (assumed):</b> ${esc(R.rules.tiebreak_assumed)}. ${esc(R.rules.tiebreak_note || "SUNYAC's tiebreaker policy isn't published anywhere I could reach.")}</p>
      <p style="margin:0">Sources: ${R.rules.sources.map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join(" · ")}</p>
    </div></details>` : ""}`;
}

// ---------- what matters for Cortland ----------
function renderMatters() {
  const el = $("#matters"), M = S.ncaa && S.ncaa.what_matters;
  if (!el) return;
  if (!M) { el.remove(); return; }
  const p = (x) => (x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  const d = (s) => esc(dateTxt(s, { weekday: "short", month: "short", day: "numeric" }));
  const ord = (n) => n + (["th", "st", "nd", "rd"][n] || "th");
  const label = (g, r) => (r === "tie" ? "Tie" : r === "Cortland" ? "Cortland wins" : g.own ? `${disp(r)} wins` : `${disp(r)} wins`);
  const delta = (x, base) => { const v = Math.round((x - base) * 100); return v ? `<small class="${v > 0 ? "up" : "down"}">${v > 0 ? "+" : ""}${v}</small>` : ""; };
  const games = M.games.map((g) => `<div class="kg">
      <div class="between"><span><b>${tlink(g.away)} at ${tlink(g.home)}</b><small class="meta"> · ${d(g.date)}${g.conf ? " · SUNYAC" : ""}</small></span>
        ${g.own ? `<span class="pill">Cortland game</span>` : ""}</div>
      <div class="ifs">${g.if.map((o) => `<div class="if"><span>${esc(label(g, o.result))}</span>
        <span><b>${p(o.field)}</b>${delta(o.field, M.base.field)}<small>NCAA</small></span>
        <span><b>${p(o.top2)}</b>${delta(o.top2, M.base.top2)}<small>SUNYAC top 2</small></span></div>`).join("")}</div>
    </div>`).join("");
  const maxF = Math.max(...M.by_finish.map((r) => r.field), 0.01);
  el.innerHTML = `<div class="between"><h2>What matters for Cortland</h2><span class="meta">Now ${p(M.base.field)} to make the NCAA, ${p(M.base.top2)} top 2</span></div>
    ${games ? `<p class="note">The games in the next ${M.days} days that move Cortland's chances most: Cortland's NCAA chance and its chance of a top-2 SUNYAC seed (a bye and a home semifinal) after each result, with the change from today. Other teams' games matter through the NCAA Power Index: when a team loses, every team that played it gets a weaker strength of schedule, and conference rivals of Cortland's at-large competitors move too.</p>${games}` : `<p class="empty">No games in the next ${M.days} days move Cortland's chances much.</p>`}
    <h2 style="margin-top:4px">If Cortland finishes…</h2>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">SUNYAC finish</th><th scope="col">How likely</th><th scope="col">NCAA chance</th><th scope="col"></th></tr></thead><tbody>
      ${M.by_finish.map((r) => `<tr><td>${ord(r.seed)}${r.seed > 6 ? " (out of the playoffs)" : r.seed <= 2 ? " (bye)" : ""}</td><td>${p(r.chance)}</td><td>${p(r.field)}</td>
        <td style="width:35%"><div class="bar thin"><div style="width:${(r.field / maxF) * 100}%;background:var(--cor)"></div></div></td></tr>`).join("")}
    </tbody></table></div>
    <h2 style="margin-top:4px">If Cortland wins…</h2>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Of ${M.games_left} regular-season games left</th><th scope="col">How likely</th><th scope="col">NCAA chance</th></tr></thead><tbody>
      ${M.by_wins.map((r) => `<tr><td>${r.wins} win${r.wins === 1 ? "" : "s"}</td><td>${p(r.chance)}</td><td>${p(r.field)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note">All from the same ${S.ncaa.sims.toLocaleString()} simulated seasons as the brackets below: each simulated season is sorted by what happened in it. NCAA chance includes winning the SUNYAC's automatic bid.</p>`;
}

// ---------- NCAA tournament projection ----------
function renderNcaa() {
  const el = $("#ncaa"), N = S.ncaa;
  if (!el) return;
  if (!N || !N.bracket) { el.remove(); return; }
  const B = N.bracket, row = Object.fromEntries(N.table.map((r) => [r.team, r]));
  const p = (x) => (x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  const seedOf = Object.fromEntries(B.seeds.map((s) => [s.team, s.seed]));
  const bid = (t) => (Object.values(B.aq).includes(t) ? "auto bid" : "at-large");
  const P = (k) => (t) => (B.path[t] || {})[k];
  const G = B.first_round;
  // first round: the higher-ranked team hosts; each number is that game's win chance
  const r1 = G.map((m) => settle({ from: [null, null], slots: [
    { team: m.home, seed: seedOf[m.home], num: p(m.home_win), sub: `hosts · ${bid(m.home)}` },
    { team: m.away, seed: seedOf[m.away], num: p(1 - m.home_win), sub: bid(m.away) }] }, (t) => (t === m.home ? m.home_win : 1 - m.home_win)));
  // quarterfinals in bracket order: seed 1's, the unseeded one (they meet in a semifinal), then seeds 2 and 3
  const qOrder = [0, 3, 1, 2].map((k) => B.quarters[k]);
  const gameTeams = (g) => [G[g].home, G[g].away];
  const fromGame = (g) => ({ ...likeliest(gameTeams(g), P("quarters")) });
  const qf = qOrder.map((q) => settle({ from: [q.host ? null : q.game_a, q.game_b], slots: [
    q.host ? { team: q.host, seed: seedOf[q.host], sub: "bye · hosts", num: "" } : fromGame(q.game_a), fromGame(q.game_b)] }, P("semis")));
  qf.forEach((c) => c.slots.forEach((x) => { x.seed = seedOf[x.team]; }));
  const qTeams = (q) => [q.host, ...(q.game_a != null ? gameTeams(q.game_a) : []), ...gameTeams(q.game_b)].filter(Boolean);
  const sideTeams = (a, b) => [...qTeams(qOrder[a]), ...qTeams(qOrder[b])];
  const spot = (teams, k) => { const x = likeliest(teams, P(k)); return { ...x, seed: seedOf[x.team] }; };
  const ff = [[0, 1], [2, 3]].map(([a, b]) => settle({ from: [a, b], slots: [spot(qTeams(qOrder[a]), "semis"), spot(qTeams(qOrder[b]), "semis")] }, P("final")));
  const fin = settle({ from: [0, 1], slots: [spot(sideTeams(0, 1), "final"), spot(sideTeams(2, 3), "final")] }, P("champion"));
  const ch = spot(Object.keys(B.path), "champion");
  const site = (B.finals_site || "").split(" (")[0];
  const drawn = bracketHTML("bk-ncaa", [
    { title: "First round", sub: "chance to win the game", cards: r1 },
    { title: "Quarterfinals", sub: "at the higher seed · chance to be here", cards: qf },
    { title: "Frozen Four", sub: site ? `at ${site}` : "", cards: ff },
    { title: "Championship", sub: site ? `at ${site}` : "", cards: [fin] },
  ], { ...ch, headSub: "in this bracket" });
  const us = row.Cortland;
  const list = N.table.filter((r) => r.field >= 0.01).slice(0, 18);
  el.innerHTML = `<div class="between"><h2>NCAA tournament</h2><span class="meta">13 teams, March 2027</span></div>
    ${us ? `<div class="stats3">
      <div class="stat"><b>${p(us.field)}</b><small>Cortland makes the NCAA field</small></div>
      <div class="stat"><b>${p(us.aq)} + ${p(us.at_large)}</b><small>SUNYAC title (automatic bid) + at-large bid</small></div>
      <div class="stat"><b>${p(us.semis)}</b><small>reaches the Frozen Four (at Plattsburgh)</small></div>
    </div>` : ""}
    <h2 style="margin-top:6px">Projected bracket</h2>
    <p class="bk-legend">The most likely 13-team field, seeded by projected NPI; the top 3 get byes. <b>Bold</b>: projected to advance. First teams out: ${B.first_out.map((t) => esc(disp(t))).join(", ")}.</p>
    ${drawn}
    <p class="note">First round: each team's chance to win that game. Quarterfinals onward: the likeliest team in each spot and its chance to get there in this bracket ("or" names the next likeliest). The title chances in the table below come from all ${N.sims.toLocaleString()} simulated seasons, so they also count fields that differ from this one.</p>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Team</th><th scope="col"><abbr title="NCAA Power Index">NPI</abbr></th><th scope="col">Makes it</th><th scope="col">Auto bid</th><th scope="col">At-large</th><th scope="col">Bye</th><th scope="col">Title</th></tr></thead><tbody>
      ${list.map((r) => `<tr class="${r.team === "Cortland" ? "us" : ""}"><td>${tlink(r.team)}<small class="meta"> ${esc(r.conf)}</small></td><td>${r.npi_now.toFixed(1)}</td>
        <td>${p(r.field)}</td><td>${p(r.aq)}</td><td>${p(r.at_large)}</td><td>${p(r.bye)}</td><td>${p(r.champion)}</td></tr>`).join("")}
      ${us && !list.includes(us) ? `<tr class="us"><td>Cortland<small class="meta"> SUNYAC</small></td><td>${us.npi_now.toFixed(1)}</td><td>${p(us.field)}</td><td>${p(us.aq)}</td><td>${p(us.at_large)}</td><td>${p(us.bye)}</td><td>${p(us.champion)}</td></tr>` : ""}
    </tbody></table></div>
    <p class="note">NPI is the NCAA Power Index today, computed with the committee's published formula from every D3 game so far. Makes it: chance to make the 13-team field; Auto bid: as a conference champion (the automatic qualifier); At-large: as one of the 6 at-large picks; Bye: a top-3 seed.</p>
    <details><summary>Rules used, checks, and what's approximated</summary><div class="note" style="margin-top:8px">
      <p style="margin:0 0 6px"><b>Field:</b> ${esc(N.rules.field)}</p>
      <p style="margin:0 0 6px"><b>NPI:</b> ${esc(N.rules.npi)}</p>
      <p style="margin:0 0 6px"><b>Bracket:</b> ${esc(N.rules.bracket)}</p>
      <p style="margin:0 0 6px"><b>Checked:</b> ${N.rules.checks.map(esc).join(" ")}</p>
      <p style="margin:0 0 6px"><b>Conference tournaments (verified):</b> ${Object.entries(N.conference_rules).map(([c, v]) => `${esc(c)}: ${esc(v)}`).join("; ")}.</p>
      <p style="margin:0 0 6px"><b>Approximations:</b></p><ul style="margin:0 0 6px;padding-left:18px">${N.rules.approximations.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
      <p style="margin:0">Sources: ${N.rules.sources.map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join(" · ")}</p>
    </div></details>`;
}

// ---------- scouting and team stats ----------
const pctOr = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
const formChips = (last) => last.map((x) => `<span class="pill" title="${esc(dateTxt(x.date, { month: "short", day: "numeric" }))} ${x.home ? "vs" : "at"} ${esc(disp(x.opp))}" style="${x.gf > x.ga ? "background:var(--good);color:var(--panel)" : x.gf < x.ga ? "background:var(--cor-soft);color:var(--cor)" : ""}">${x.gf > x.ga ? "W" : x.gf < x.ga ? "L" : "T"} ${x.gf}-${x.ga}</span>`).join(" ");

function scoutingBlock(g) {
  const t = S.scouting && S.scouting[g.team];
  if (!t) return "";
  return `<details><summary>Scouting ${esc(g.opponent)}</summary>
    <div style="display:flex;flex-direction:column;gap:10px;margin-top:10px">
      <div class="row">${formChips(t.last5)}</div>
      <div class="stats3">
        <div class="stat"><b>${t.gf.toFixed(1)}–${t.ga.toFixed(1)}</b><small>goals for–against / game</small></div>
        <div class="stat"><b>${Math.round(t.sf)}–${Math.round(t.sa)}</b><small>shots for–against / game</small></div>
        <div class="stat"><b>${pctOr(t.pp.pct)} · ${pctOr(t.pk.pct)}</b><small>power play · penalty kill</small></div>
      </div>
      <div class="tbl"><table><thead><tr><th scope="col">Top scorers</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th></tr></thead><tbody>
        ${t.top.slice(0, 4).map((p) => `<tr><td>#${esc(p.num)} ${esc(p.name)}</td><td>${p.g}</td><td>${p.a}</td><td>${p.sog}</td></tr>`).join("")}
      </tbody></table></div>
      ${t.goalies.length ? `<p class="meta">Goalies: ${t.goalies.map((k) => `<b>#${esc(k.num)} ${esc(k.name)}</b> ${k.sv != null ? k.sv.toFixed(3) : "–"} in ${k.gp} gp`).join(" · ")}</p>` : ""}
      <p class="note">From ${t.gp} box score${t.gp > 1 ? "s" : ""} of their season. ${knownTeam(g.team) ? `<a href="#t/${slugOf(g.team)}">Full ${esc(g.opponent)} page</a>` : ""}</p>
    </div></details>`;
}

function teamStatsHTML(t, name) {
  const sp = t.shots_by_period || {};
  return `<div class="row">${formChips(t.last5)}</div>
    <div class="stats3">
      <div class="stat"><b>${t.gf.toFixed(1)}–${t.ga.toFixed(1)}</b><small>goals for–against / game</small></div>
      <div class="stat"><b>${Math.round(t.sf)}–${Math.round(t.sa)}</b><small>shots for–against / game</small></div>
      <div class="stat"><b>${pctOr(t.faceoffs.pct)}</b><small>faceoffs won</small></div>
      <div class="stat"><b>${pctOr(t.pp.pct)}</b><small>power play (${t.pp.goals} of ${t.pp.opp})</small></div>
      <div class="stat"><b>${pctOr(t.pk.pct)}</b><small>penalty kill (${t.pk.opp - t.pk.against} of ${t.pk.opp})</small></div>
      <div class="stat"><b>${["1", "2", "3"].map((k) => sp[k] ?? "–").join(" · ")}</b><small>shots on goal a game in the 1st · 2nd · 3rd</small></div>
    </div>
    <div class="tbl"><table><thead><tr><th scope="col">When…</th><th scope="col">Record</th></tr></thead><tbody>
      <tr><td>${esc(name)} scores first</td><td>${t.scoring_first.for}</td></tr>
      <tr><td>Opponent scores first</td><td>${t.scoring_first.against}</td></tr>
      <tr><td>Leading after two</td><td>${t.after_two.lead}</td></tr>
      <tr><td>Tied after two</td><td>${t.after_two.tied}</td></tr>
      <tr><td>Trailing after two</td><td>${t.after_two.trail}</td></tr>
    </tbody></table></div>`;
}

function renderTeam() {
  const el = $("#team");
  const t = S.teamStats;
  if (!el || !t) { if (el) el.remove(); return; }
  el.innerHTML = `<div class="between"><h2>Cortland team stats</h2><span class="meta">${t.gp} games</span></div>${teamStatsHTML(t, "Cortland")}
    <a class="more" href="#t/cortland">Every Cortland player and the conference table</a>`;
}

// ---------- scorecard: how the opening odds have held up ----------
function renderScorecard() {
  const el = $("#scorecard");
  const done = S.games.filter((g) => g.final && g.preThen);
  if (!done.length) { el.innerHTML = `<h2>How the odds have done</h2><p class="empty">Graded after each game.</p>`; return; }
  // the bar to beat: league-average odds (last season's home win / tie / away win shares), from Cortland's side
  const bp = (S.track_record && S.track_record.base_p) || null;
  const baseFor = (g) => !bp ? null : g.venue === "home" ? bp : g.venue === "away" ? [bp[2], bp[1], bp[0]]
    : [(bp[0] + bp[2]) / 2, bp[1], (bp[0] + bp[2]) / 2];
  let ll = 0, base = 0, favWins = 0, favGames = 0;
  const rows = done.map((g) => {
    const p = pregameThen(g), f = g.final;
    const res = f.us > f.them ? 0 : f.us < f.them ? 2 : 1;
    ll -= Math.log(Math.max(1e-6, p[res]));
    if (bp) base -= Math.log(baseFor(g)[res]);
    const fav = p[0] >= p[2] ? 0 : 2;
    if (Math.max(p[0], p[2]) >= 0.55) { favGames++; if (res === fav) favWins++; }
    const called = res === fav;
    return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
      <span class="o">${vs(g)} ${esc(g.opponent)}<small>said Cortland ${pct(p[0])}, ${esc(g.preThenSource || "")}</small></span>
      <span class="r ${resCls(f)}">${resultTxt(f)}<small>${called ? "called it" : "upset"}</small></span></div>`;
  });
  const n = done.length;
  el.innerHTML = `<div class="between"><h2>How the odds have done</h2><span class="meta">${n} game${n > 1 ? "s" : ""}</span></div>
    <div class="stats3">
      <div class="stat"><b>${favWins}/${favGames}</b><small>favourites (55%+) that won</small></div>
      <div class="stat"><b>${Math.round(Math.exp(-ll / n) * 100)}%</b><small>chance the odds gave what actually happened, on average${bp ? ` (league-average odds: ${Math.round(Math.exp(-base / n) * 100)}%)` : ""}</small></div>
      ${S.track_record && S.track_record.games ? `<div class="stat"><b>${Math.round(Math.exp(-S.track_record.log_loss) * 100)}%</b><small>same, for all ${S.track_record.games} D3 games logged before they were played${S.track_record.baseline != null ? ` (league-average odds: ${Math.round(Math.exp(-S.track_record.baseline) * 100)}%)` : ""}</small></div>` : ""}
    </div>
    <div class="games">${rows.reverse().join("")}</div>
    <p class="note">Each game is graded on the opening odds the model had before it was played: the odds actually published, or, for games before the site existed, rebuilt from only the games played before that date.</p>`;
}

// ---------- the honest tests on past seasons: every D3 game predicted only from games before it ----------
function renderTested() {
  const el = $("#tested"), T = S.tested;
  if (!el) return;
  if (!T || !T.calibration) { el.remove(); return; }
  const chance = (ll) => Math.round(Math.exp(-ll) * 100);
  const W = 330, H = 300, L = 58, B = 40, R = 14, Tp = 10;
  const sx = (v) => L + v * (W - L - R), sy = (v) => H - B - v * (H - B - Tp);
  const maxN = Math.max(...T.calibration.map((c) => c.n));
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const grid = ticks.map((t) => `<line x1="${sx(0)}" x2="${sx(1)}" y1="${sy(t)}" y2="${sy(t)}" stroke="var(--line)" stroke-width="1"/>
    <text x="${L - 6}" y="${sy(t) + 4}" text-anchor="end" fill="var(--muted)" font-size="11">${t * 100}%</text>
    <text x="${sx(t)}" y="${H - B + 16}" text-anchor="middle" fill="var(--muted)" font-size="11">${t * 100}%</text>`).join("");
  const dots = T.calibration.map((c) => `<circle cx="${sx(c.predicted).toFixed(1)}" cy="${sy(c.actual).toFixed(1)}" r="${(4 + 6 * Math.sqrt(c.n / maxN)).toFixed(1)}"
    fill="var(--cor)" stroke="var(--panel)" stroke-width="2"><title>Odds of ${Math.round(c.predicted * 100)}% on average: it happened ${Math.round(c.actual * 100)}% of the time (${c.n} chances)</title></circle>`).join("");
  const nc = T.ncaa && T.ncaa[0], first = nc && nc.dates[0];
  const seasons = T.seasons.length;
  el.innerHTML = `<div class="between"><h2>Tested on past seasons</h2><span class="meta">${T.games.toLocaleString()} games · ${seasons} season${seasons > 1 ? "s" : ""}</span></div>
    <div class="stats3">
      <div class="stat"><b>${chance(T.log_loss)}%</b><small>average chance the opening odds gave what happened after 60 minutes (no ratings: ${chance(T.no_ratings)}%)</small></div>
      ${T.puck_drop ? `<div class="stat"><b>${chance(T.puck_drop.log_loss)}%</b><small>same for the published odds, overtime included, ${T.puck_drop.games.toLocaleString()} games (league-average odds: ${chance(T.puck_drop.league_average)}%)</small></div>` : ""}
      ${first ? `<div class="stat"><b>${first.in_field} of 13</b><small>of the real NCAA field were among the 13 likeliest on ${esc(dateTxt(first.cut, { month: "short", day: "numeric" }))}, ${esc(nc.season)}</small></div>` : ""}
    </div>
    <svg class="relchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Odds against how often it happened, ${T.games} past games: ${T.calibration.map((c) => `${Math.round(c.predicted * 100)}% happened ${Math.round(c.actual * 100)}%`).join(", ")}">
      ${grid}
      <line x1="${sx(0)}" y1="${sy(0)}" x2="${sx(1)}" y2="${sy(1)}" stroke="var(--tie)" stroke-width="1.5" stroke-dasharray="4 4"/>
      ${dots}
      <text x="${(L + W - R) / 2}" y="${H - 6}" text-anchor="middle" fill="var(--muted)" font-size="12">Odds the model gave</text>
      <text transform="translate(12 ${(Tp + H - B) / 2}) rotate(-90)" text-anchor="middle" fill="var(--muted)" font-size="12">How often it happened</text>
    </svg>
    <p class="note">Each dot is a band of odds (each team's chance to win in 60 minutes); bigger dots, more games. On the dashed line the odds meant what they said. Underdogs given 10–20% won ${Math.round(T.calibration[1].actual * 100)}% of the time, a little less than the odds said; correcting that was tested and made one season worse, so it's left alone.</p>
    <details class="how"><summary>As a table</summary><div class="tbl"><table><thead><tr><th scope="col">Odds</th><th scope="col">Chances</th><th scope="col">Average odds</th><th scope="col">Happened</th></tr></thead><tbody>
      ${T.calibration.map((c) => `<tr><td>${esc(c.range)}</td><td>${c.n}</td><td>${Math.round(c.predicted * 100)}%</td><td>${Math.round(c.actual * 100)}%</td></tr>`).join("")}</tbody></table></div></details>`;
}

// ---------- ratings ----------
function renderRatings() {
  const el = $("#ratings");
  const R = S.ratings, opps = new Set(S.games.map((g) => g.team));
  const rows = Object.entries(R.teams).filter(([t, r]) => r.gp >= 3 || opps.has(t) || t === "Cortland")
    .sort((a, b) => (b[1].gf60 - b[1].ga60) - (a[1].gf60 - a[1].ga60));
  // this season's score for the one setting the published odds use (fixed in advance), never the best of several after the fact
  const bt = R.backtest, mine = bt.by_weight[R.blend_goal_weight] ?? bt.by_weight[String(R.blend_goal_weight)];
  el.innerHTML = `<div class="between"><h2>Team ratings</h2><span class="meta">${R.games} games · updated ${esc(dateTxt(R.updated, { month: "short", day: "numeric" }))}</span></div>
    <div class="tbl"><table><thead><tr><th scope="col">Team</th><th scope="col">Record</th><th scope="col">Goals for /60</th><th scope="col">against /60</th><th scope="col">Net</th></tr></thead><tbody>
    ${rows.map(([t, r]) => `<tr class="${t === "Cortland" ? "us" : ""}"><td>${tlink(t)}</td><td>${esc(r.record)}</td><td>${r.gf60.toFixed(2)}</td><td>${r.ga60.toFixed(2)}</td><td>${signed(+(r.gf60 - r.ga60).toFixed(2))}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note">How many goals each team would score and allow in a game against an average team on neutral ice, from this season's box scores and last season's results.</p>
    ${bt.validation ? `<p class="note">Tested honestly on all ${bt.validation.games} games of last season, each predicted using only the games before it: the odds gave the real result ${Math.round(Math.exp(-bt.validation.log_loss) * 100)}% on average, against ${Math.round(Math.exp(-bt.validation.no_ratings) * 100)}% with no ratings, and the favored team won in regulation ${Math.round(bt.validation.favorite_wins * 100)}% of the time (ties count as misses). ${mine != null ? `This season so far, with the same fixed settings: ${Math.round(Math.exp(-mine) * 100)}% on ${bt.games} games (no ratings: ${Math.round(Math.exp(-bt.no_ratings) * 100)}%).` : ""} (In model-speak: log loss ${bt.validation.log_loss.toFixed(3)}.)</p>` : ""}`;
}

function modelNote() {
  const R = S.ratings;
  const carry = R.prior_scale && (R.prior_scale[0] || R.prior_scale[1]);
  return `<p class="note" style="margin-top:6px">Before a game, each team gets a scoring rate: how many goals it would be expected to score against this opponent. It comes from ${carry ? "last season's results, updated by" : ""} every game of this season (goals and shots, from the box scores), plus a little for home ice. From the two rates, the model works out how likely each final score is, and so the chance of a win, a tie or a loss.</p>
    <p class="note">During a game, the same calculation runs on the time that's left, starting from the current score. The rates move with what's happening: a team out-shooting what was expected is pressing and scores more often; a power play, a 5-on-3 or a pulled goalie changes both teams' rates while it lasts. Regular-season games tied after 60 minutes play 5 minutes of 3-on-3 and can end in a tie; playoff overtime goes until someone scores.</p>
    <p class="note">The numbers behind it, for the curious: ${Math.round((1 - R.blend_goal_weight) * 100)}% of each rating from shots (at the ${(R.shooting_pct * 100).toFixed(1)}% average shooting rate) and ${Math.round(R.blend_goal_weight * 100)}% from goals; home ice ×${R.home_goal_factor.toFixed(2)} goals; power play ×2.2 for and ×0.3 against (×3.6 on a 5-on-3); pulled goalie ×2.5 for the attacking team and ×2 against; the team leading in the 3rd ×1.1. Every setting was chosen by how well it predicted real games it hadn't seen: the pregame odds on all 942 games of last season, and the live odds every 2 minutes through 941 of last season's games, where they beat odds that use only the score and the clock.</p>
    <p class="note">How exact: every chance is shown in whole points. The bigger uncertainty isn't arithmetic but the teams themselves: ratings built from a dozen or so games could be off by enough to move a game's odds several points either way. Season, SUNYAC and NCAA chances come from ${(S.ncaa && S.ncaa.sims || 6000).toLocaleString()} simulated seasons, which adds about a point of noise on top.</p>
    <p class="note">These are a model's estimates for following the season, not predictions to bet on: hockey is random, and a 70% favorite loses 3 times in 10. Data: each school's official live stats and box scores (Sidearm Stats), schedules from the schools' athletics sites, and NCAA.com's scoreboard for games those don't have. Not affiliated with SUNY Cortland, the SUNYAC or the NCAA.</p>`;
}

// ---------- one game ----------
async function renderGamePage(date) {
  const g = S.games.find((x) => x.date === date && x.final);
  const app = $("#app");
  app.insertAdjacentHTML("beforeend", `<a class="back" href="#cortland/schedule">← Schedule</a><section class="panel" id="gamePanel"><p class="empty">Loading the game…</p></section><section class="panel" id="gameLines"></section>`);
  if (!g) { $("#gamePanel").innerHTML = `<p class="empty">No finished game on ${esc(date)}.</p>`; return; }
  let feed;
  try { feed = await (await fetch(g.final.sheet)).json(); } catch (e) { if ($("#gamePanel")) $("#gamePanel").innerHTML = loadFailed("this game's stats"); return; }
  if (!$("#gamePanel") || location.hash !== `#g-${date}`) return;     // moved on while it loaded
  const w = O.walk(feed, TEAM, livePre(g, feed), { playoff: g.playoff });
  const st = w.state, [pw] = pregame(g);
  const end = Math.max(3600, st.elapsed);
  $("#gamePanel").innerHTML = `<div class="hero">
    <div class="between"><h2>${esc(dateTxt(g.date))} · ${g.venue === "home" ? "Home" : "Away"}</h2><span class="pill">${esc(g.final.source)}</span></div>
    ${scoreboard(g, g.final.us, g.final.them, "Final" + (g.final.ot ? " · OT" : ""))}
    <p class="meta">Opening odds: <b>Cortland ${pct(pw)}</b> · the line below is the model replayed through the real play-by-play. <a href="?demo=${g.date}">Watch it play out in the live tracker</a></p>
    <canvas class="chart" id="gameChart" data-us="Cortland" data-them="${esc(g.opponent)}" role="img" aria-label="Cortland win probability through the game"></canvas>
    </div>
    ${tip("chart", "Tip: press and drag across the chart to see the score and odds at any moment.")}
    <div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${st.attempts.us}–${st.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays</small></div>
    </div>
    <ul class="log">${eventLog(w, g, false)}</ul>`;
  drawChart($("#gameChart"), w.series, w.events, end, g.playoff ? 1200 : 300);
  const side = O.side(feed, TEAM);
  const rows = feed.Stats[side].PlayerGroups.Skaters.Values.slice().sort((a, b) => num(b.Points) - num(a.Points) || num(b.Shots) - num(a.Shots));
  const tags = (g.video && g.video.tags) || {};
  $("#gameLines").innerHTML = `<h2>Cortland players</h2><div class="tbl"><table>
    <thead><tr><th scope="col">Player</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th><th scope="col">Att</th><th scope="col">+/-</th><th scope="col">Blk</th><th scope="col">FO</th><th scope="col">TOI</th></tr></thead>
    <tbody>${rows.map((r) => `<tr class="${r.Uni === player ? "us" : ""}"><td>#${esc(r.Uni)} ${esc(r.Name)}</td><td>${num(r.Goals)}</td><td>${num(r.Assists)}</td><td>${num(r.Shots)}</td><td>${num(r.ShotAttempts)}</td><td>${esc(r.PlusMinus || 0)}</td><td>${num(r.BlockShot)}</td><td>${num(r.FaceoffWon) + num(r.FaceoffLost) ? num(r.FaceoffWon) + "-" + num(r.FaceoffLost) : ""}</td><td>${tags[r.Uni] && tags[r.Uni].summary ? mmss(tags[r.Uni].summary.toi) : ""}</td></tr>`).join("")}</tbody></table></div>
    ${Object.keys(tags).length ? `<p class="note">TOI comes from shifts tagged on the replay.</p>` : ""}`;
  window.onresize = () => drawChart($("#gameChart"), w.series, w.events, end, g.playoff ? 1200 : 300);
}

window.addEventListener("resize", () => { if (live && live.walk && !location.hash.startsWith("#g-")) renderLive(); });

// ---------- stay current: reload when a new version is published ----------
// The Mac publishes changes within a minute or two; GitHub serves them within a few more.
const VERSION = (document.querySelector('meta[name="rdl-version"]') || {}).content;
async function checkVersion() {
  if (!VERSION) return;
  try {
    const r = await fetch(`version.json?t=${Date.now()}`, { cache: "no-store" });
    const { v } = await r.json();
    if (v && v !== VERSION) {
      // phones may keep the page itself for up to 10 minutes (GitHub's cache), so a plain reload can
      // bring back the old copy: load it at an address that includes the new version instead
      let tried = null;
      try { tried = sessionStorage.getItem("rdl-tried-v"); sessionStorage.setItem("rdl-tried-v", v); } catch (e) {}
      if (tried === v) return;                       // already tried this version once this visit
      const q = new URLSearchParams(location.search); q.set("v", v);
      const go = () => location.replace(`${location.pathname}?${q}${location.hash}`);
      // during a game or while you're scoring, a reload would lose your place: offer it instead
      const busy = location.hash === "#score" || (live && live.walk && live.feed && live.feed.Game.HasStarted && !live.walk.state.final);
      if (busy) {
        try { sessionStorage.removeItem("rdl-tried-v"); } catch (e) {}
        if (!$("#updbar")) {
          document.body.insertAdjacentHTML("beforeend", `<button type="button" id="updbar">New version ready. Tap to update</button>`);
          $("#updbar").onclick = go;
        }
      } else if (document.visibilityState === "visible") go();
      else document.addEventListener("visibilitychange", go, { once: true });
    }
  } catch (e) { /* offline: try again later */ }
}
setInterval(checkVersion, 120000);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  checkVersion();
  if (around && $("#around")) pollAround();      // back in the app: tonight's scores now, not in a minute
});
// pull down from the top of a page to refresh (a home-screen app has no reload button)
(function pullToRefresh() {
  let y0 = null, pulled = 0, pill = null;
  const show = (txt) => {
    if (!pill) { pill = document.createElement("div"); pill.className = "ptr"; document.body.appendChild(pill); }
    pill.textContent = txt; pill.style.opacity = "1";
  };
  const hide = () => { if (pill) pill.style.opacity = "0"; };
  document.addEventListener("touchstart", (e) => { y0 = window.scrollY <= 0 && e.touches.length === 1 && !e.target.closest("canvas") ? e.touches[0].clientY : null; pulled = 0; }, { passive: true });
  document.addEventListener("touchmove", (e) => {
    if (y0 == null) return;
    pulled = e.touches[0].clientY - y0;
    if (pulled > 30) show(pulled > 90 ? "Release to refresh" : "Pull to refresh");
    else hide();
  }, { passive: true });
  document.addEventListener("touchend", () => {
    if (y0 != null && pulled > 90) { try { localStorage.setItem("rdl-tip-refresh", "1"); } catch (e) {} show("Refreshing…"); const q = new URLSearchParams(location.search); q.set("r", Date.now()); location.replace(`${location.pathname}?${q}${location.hash}`); }
    else hide();
    y0 = null;
  }, { passive: true });
})();

// keep a copy on the phone for instant opening and weak signal at the rink (see sw.js)
if ("serviceWorker" in navigator && !LOCAL) navigator.serviceWorker.register("sw.js").catch(() => {});
// say so when the data on screen is a saved copy because there's no connection
// "2026-12-01T22:59" (Eastern time, written without a zone) as "Dec 1, 10:59 PM ET" on a phone in any time zone
function etStamp(s) {
  const zoned = /(?:Z|[+-]\d\d:?\d\d)$/.test(s || "");
  const t = new Date(zoned ? s : s + "Z");
  if (isNaN(t)) return "";
  return t.toLocaleString("en-US", { timeZone: zoned ? "America/New_York" : "UTC", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) + " ET";
}
function offlineNote() {
  const off = !navigator.onLine;
  let el = $("#offline");
  if (off && !el && S) {
    $("header.top").insertAdjacentHTML("afterend", `<p class="warn" id="offline">No connection: showing the data saved ${esc(etStamp(S.updated))}.</p>`);
  } else if (!off && el) el.remove();
}
window.addEventListener("online", offlineNote);
window.addEventListener("offline", offlineNote);
boot();
