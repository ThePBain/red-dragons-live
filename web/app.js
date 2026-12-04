"use strict";
// The app: season data from data/season.json (built on the Mac), live game state
// straight from Sidearm's public live-stats feed (it allows cross-site requests).
// This file is the shared part (helpers, state, pages and tabs, staying current); each tab's
// screens are in their own file (today, game, scoremode, cortland, teams, standings, more .js),
// loaded after this one. The app starts once they've all loaded.
const O = window.RinkOdds;
const SC = window.RinkScorer;     // scorer mode: entries you make at the game (scorer.js)
// what this phone remembers: tab, sections, player, tips, follows (store.js). If store.js didn't load (signal
// lost mid-update, before the service worker saved it) the app still starts, just without memory.
const ST = window.Store || { get: (k, d) => d, set: () => false, remove() {}, persistent: false, player: () => null,
  setPlayer: () => false, adoptLegacy: () => [] };
// the app's name, from the page (the build fills it in from design/brand.json); read once, before titles change
const SITE = (document.querySelector('meta[name="application-name"]') || {}).content || document.title;
const $ = (s, el = document) => el.querySelector(s);
// On a local preview only: ?today=YYYY-MM-DD&feed=<url> pretends it's that game day and reads that feed
const QS = new URLSearchParams(location.search);
const LOCAL = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
// A game's live-stats feed on Sidearm, the one address every screen reads. light: the small version without
// the plays (the scoreboard's). own: the followed team's game, which ?feed=<url> stands in for on a local preview.
const FEED = (folder, o = {}) => (o.own && LOCAL && QS.get("feed")) ||
  `https://sidearmstats.com/${folder}/whockey/game.json${o.light ? "" : "?detail=full"}`;
// Whose side the app takes ("us" in the odds, the team color, the team tab): {id, name, short} plus
// team (the name the pipeline's files use for it) and feed_match (the old way to find it in a feed).
// Built from season.json's team in boot(); later from the registry and the follows in store.js.
let persp = null;
let TEAM = null;                // persp.feed_match, for scoremode.js until it reads persp (set in boot)
const POLL_LIVE = 10000, POLL_IDLE = 60000;
// ?demo=YYYY-MM-DD replays that finished game through the live tracker (DEMO_SPEED game seconds per second)
const DEMO = QS.get("demo"), DEMO_SPEED = Number(QS.get("speed")) || 30;
let demoGame = null;

let S = null;                 // season.json
let TEAMS = null;             // teams.json: every D3 team (index for search and links)
let teamsLoading = null;      // its fetch, while it's on the way
let live = null;              // {game, feed, walk, fetchedAt, clockAt, clockWall, error}
let player = null;           // the player you last picked this season (else the team's points leader); set in boot()

// ---------- helpers ----------
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// game odds to a tenth of a percent (season projections stay whole: they come from simulations)
// odds in whole points: what the model doesn't know about the teams is worth several points, so tenths would
// be false precision. Never "0%" or "100%" for something that can still happen.
const pct = (p) => (p > 0 && p < 0.005 ? "<1%" : p < 1 && p > 0.995 ? ">99%" : Math.round(p * 100) + "%");
const mmss = (s) => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const PER = (p) => (p <= 3 ? ["", "1st", "2nd", "3rd"][p] : p === 4 ? "OT" : `${p - 3}OT`);
// the new look in preview (look.js sets it per phone; look.css styles it): parts that only it shows
const lookNew = () => document.documentElement.dataset.look === "tide";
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
const livePre = (g, feed) => O.withPP(O.goalieAdjust(g.pre, feed, perspSide(feed), persp.team, g.team, S.goalies),
  persp.team, g.team, S.pp);
// a game of the perspective team's, walked through its feed from that team's side
const walkPersp = (feed, g, more = {}) => O.walk(feed, persp.feed_match, livePre(g, feed), { side: perspSide(feed) || undefined, playoff: g.playoff, ...more });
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
  persp = perspFrom(S);
  TEAM = persp.feed_match || persp.id;
  TABS.find((t) => t[0] === "cortland")[1] = persp.name;     // the team tab is named for the team
  ST.adoptLegacy(focusId());   // a phone that used the one-team app follows that team (once; store.js)
  player = ST.player(focusId(), S.season);
  if (!S.players[player]) player = topScorer();
  render();
  offlineNote();
  teamsLoading.then((t) => { TEAMS = t; teamsLoading = null; render(); });   // links and search appear
  window.addEventListener("hashchange", render);
  if (pushReady()) $("#bellbtn").hidden = false;          // goal alerts from the app (alerts.js)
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
// #today #cortland #standings #teams #more are tabs; #t/<slug> is a team page; #g-<date> one of the team's games.
const TABS = [
  ["today", "Today", '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>'],
  ["cortland", "Team", '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/>'],
  ["standings", "Standings", '<path d="M5 20V10M12 20V4M19 20v-7"/>'],
  ["teams", "Teams", '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>'],
  ["more", "More", '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>'],
];
let lastTab = ST.get("tab", "today");
if (!TABS.some((t) => t[0] === lastTab)) lastTab = "today";   // a saved tab that's since been renamed or removed

function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (/^g-\d{4}-\d{2}-\d{2}$/.test(h)) return { page: "game", date: h.slice(2), tab: "cortland" };
  if (h.startsWith("live/")) return { page: "live", id: h.slice(5), tab: "today" };
  if (h === "score") return { page: "score", tab: "today" };
  if (h === "alerts") return { page: "alerts", tab: "today" };
  if (h.startsWith("t/")) { const [slug, num] = h.slice(2).split("/"); return { page: "team", slug, num, tab: "teams" }; }
  const [top, sub] = h.split("/");
  if (TABS.some((t) => t[0] === top)) return { page: top, tab: top, sub: pickSub(top, sub) };
  return { page: lastTab, tab: lastTab, sub: pickSub(lastTab) };
}

// What each tab is for, and its sub-tabs (each tab's last sub-tab is remembered)
const pages = () => ({
  today: ["Today", `The game, what it means for ${persp.name}, and the rest of D3 tonight.`],
  cortland: [persp.name, "Every player's season, the team's numbers, and the full schedule."],
  standings: ["Standings", `Where ${persp.name} stands in the SUNYAC and the NCAA race, and the games that will decide it.`],
  teams: ["Teams", "Every Division III team and player. Search, or browse by conference."],
  more: ["More", "How accurate the odds have been, the team ratings, and how it all works."],
});
const SUBS = {
  cortland: [["players", "Players"], ["team", "Team"], ["schedule", "Schedule"]],
  standings: [["matters", "What matters"], ["sunyac", "SUNYAC"], ["ncaa", "NCAA"]],
  more: [["record", "Model record"], ["ratings", "Ratings"], ["how", "How it works"]],
};
function pickSub(tab, sub) {
  const list = SUBS[tab];
  if (!list) return null;
  if (sub && list.some((s) => s[0] === sub)) return sub;
  const s = ST.get("sub:" + tab, null);
  if (list.some((x) => x[0] === s)) return s;
  return list[0][0];
}
function pageHead(tab, sub) {
  const [title, what] = pages()[tab];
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
  if (r.page === "team") {
    const t = TEAMS && TEAMS.teams.find((x) => x.slug === r.slug);
    return `${t ? disp(t.team) : r.slug.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())} · ${SITE}`;
  }
  if (r.page === "game") {
    const g = S.games.find((x) => x.date === r.date);
    return `${g ? `${persp.name} ${vs(g)} ${g.opponent}, ${dateTxt(g.date, { month: "short", day: "numeric" })}` : "Game"} · ${SITE}`;
  }
  if (r.page === "live") return `Live game · ${SITE}`;
  if (r.page === "score") return `Score a game · ${SITE}`;
  if (r.page === "alerts") return `Goal alerts · ${SITE}`;
  const sub = SUBS[r.page] && (SUBS[r.page].find((s) => s[0] === r.sub) || [])[1];
  const P = pages();
  return `${P[r.page] ? P[r.page][0] : "Today"}${sub ? " · " + sub : ""} · ${SITE}`;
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
  if (TABS.some((t) => t[0] === r.page)) { lastTab = r.page; ST.set("tab", r.page); }
  const add = (html) => app.insertAdjacentHTML("beforeend", html);
  if (r.page === "game") return renderGamePage(r.date);
  if (r.page === "team") return renderTeamPage(r.slug, r.num);
  if (r.page === "live") return renderOtherGame(r.id);
  if (r.page === "score") return renderScorer();
  if (r.page === "alerts") return renderAlertsPage();
  if (r.sub) ST.set("sub:" + r.page, r.sub);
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
// a phone that can't keep anything (some private modes) never sees tips: they'd be back on every visit
const seenTip = (k) => !ST.persistent || ST.get("tip:" + k, false) === true;
function markTip(k) {
  ST.set("tip:" + k, true);
  document.querySelectorAll(`[data-tip="${k}"]`).forEach((el) => el.remove());
}
const tip = (k, text) => (seenTip(k) ? "" : `<p class="tip" data-tip="${k}" role="note">${esc(text)} <button class="tipx" data-tipx="${k}" aria-label="Dismiss tip">Got it</button></p>`);
document.addEventListener("click", (e) => { const b = e.target.closest("[data-tipx]"); if (b) markTip(b.dataset.tipx); });

// ---------- links to team pages ----------
const slugOf = (name) => String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
// the perspective object from season.json (see persp above); the team's id is its slug, as the registry's ids are
function perspFrom(season) {
  const f = season.focus || {}, team = season.team || f.team || "";
  return { id: slugOf(team), name: team, short: f.short || null, team, feed_match: f.feed_match || null };
}
const isPersp = (team) => !!persp && team === persp.team;
// which side of a feed is the perspective team's: an exact match (O.sideOf), else the old feed_match test
// for a feed that spells it some other way without its abbreviation
const perspSide = (feed) => O.sideOf(feed, persp) || (persp.feed_match ? O.side(feed, persp.feed_match) : null);
// teams marked as yours in tables and brackets: the perspective team and any you follow (store.js). Never
// by color alone: followMark() adds a star (and words for screen readers) beside the name.
const isFollowed = (team) => isPersp(team) || (!!team && !!ST.isFollowing && ST.isFollowing(slugOf(team)));
const followMark = (team) => (isFollowed(team) ? '<span class="star" aria-hidden="true">★</span><span class="sr"> (followed team)</span>' : "");
// a row's or bracket slot's class: the perspective team in its own color (is-perspective, the only one that
// uses --team); any other followed team gets a neutral emphasis (is-followed: weight and the star, no color)
const followClass = (team) => (isPersp(team) ? "is-perspective" : isFollowed(team) ? "is-followed" : "");
// Set a team's colors on an element and everything inside it (inline custom properties are allowed by the
// page's CSP). text: its text color (--team), mark: bars, lines and dots (--team-mark), soft: tinted rows
// (--team-soft), on: text on a fill of it (--on-team). Colors are #rrggbb; only soft (a tint) may also be
// #rrggbbaa, since a see-through text, mark or on color would lose its contrast. Anything else, or null,
// puts the theme's own value back. The game board (.hero) sets its own lifted --team, so give it its
// own call. Returns the properties it set.
function setTeamColor(el, c = {}) {
  const ok = (v, key) => typeof v === "string" && (key === "soft" ? /^#[0-9a-f]{6}([0-9a-f]{2})?$/i : /^#[0-9a-f]{6}$/i).test(v);
  const out = {};
  if (!el || !el.style) return out;
  for (const [key, prop] of [["text", "--team"], ["mark", "--team-mark"], ["soft", "--team-soft"], ["on", "--on-team"]]) {
    if (!(key in c)) continue;
    if (ok(c[key], key)) { el.style.setProperty(prop, c[key]); out[prop] = c[key]; } else el.style.removeProperty(prop);
  }
  return out;
}
// the focus team's id (its slug), and saving the player picked on its pages, per season (store.js)
const focusId = () => slugOf(S && S.team);
const savePlayer = (num) => ST.setPlayer(focusId(), S.season, num);
const knownTeam = (name) => TEAMS && TEAMS.teams.some((t) => t.team === name);
// a team name that opens its page (plain text if we have no page for it)
const disp = (name) => (TEAMS && TEAMS.display && TEAMS.display[name]) || name;
const tlink = (name, label = disp(name)) => (knownTeam(name) ? `<a class="tl" href="#t/${slugOf(name)}">${esc(label)}</a>` : esc(label));
const nameCase = (s) => (s && s === s.toUpperCase() ? s.toLowerCase().replace(/(^|[\s'.-])([a-z])/g, (m, a, b) => a + b.toUpperCase()) : s || "");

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
    if (y0 != null && pulled > 90) { ST.set("tip:refresh", true); show("Refreshing…"); const q = new URLSearchParams(location.search); q.set("r", Date.now()); location.replace(`${location.pathname}?${q}${location.hash}`); }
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
// start once every script has loaded (the tab files come after this one)
document.addEventListener("DOMContentLoaded", boot);
