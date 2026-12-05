"use strict";
// The app: season data from data/season.json (built on the Mac), live game state
// straight from Sidearm's public live-stats feed (it allows cross-site requests).
// This file is the shared part (helpers, state, pages and tabs, staying current); each tab's
// screens are in their own file (today, game, scoremode, hub, teams, standings, more .js),
// loaded after this one. The app starts once they've all loaded.
const O = window.RinkOdds;
const SC = window.RinkScorer;     // scorer mode: entries you make at the game (scorer.js)
// what this phone remembers: tab, sections, player, tips, follows (store.js). If store.js didn't load (signal
// lost mid-update, before the service worker saved it) the app still starts, just without memory.
const ST = window.Store || { get: (k, d) => d, set: () => false, remove() {}, persistent: false, player: () => null,
  setPlayer: () => false, adoptLegacy: () => [], follows: () => [], isFollowing: () => false, follow: () => false,
  unfollow: () => false, setFollows: () => false, persp: () => null, legacyTeam: () => null };
// A phone that used the one-team app (any rdl-* key but rdl-look; store.js's migration marker remembers it):
// it follows that team, whose color the page starts in, so it never flashes neutral before boot
function oldAppPhone() {
  const m = ST.get("migrated", null);
  if (m && typeof m === "object") return !!m.legacy && !m.team;   // adopted already: persp() is right
  try {
    for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k && k.startsWith("rdl-") && k !== "rdl-look") return true; }
  } catch (e) { /* storage blocked */ }
  return false;
}
// no perspective team yet (none followed): no team color from the first paint (renderHeader keeps this up)
if (!(ST.persp && ST.persp()) && !oldAppPhone()) document.documentElement.setAttribute("data-neutral", "");
// a link with teams in it brought an appearance too (store.js, after look.js had drawn the page): show it now
if (ST.imported && ST.imported.theme && window.RinkLook) window.RinkLook.applyTheme(ST.imported.theme);
// the league's division, named in this one place: spelled out where a sentence names it (the Teams and Scores
// lines), and short in the header and headings (the short form is made from the long one, so they can't disagree)
const DIVISION_NAME = "Division III ";
// the header's league words before the season loads (renderHeader adds the team in front)
const DIVISION = DIVISION_NAME.replace(/^Division (I+) $/, (m, r) => `D${r.length} `);
{ const c = document.getElementById("ctx"); if (c && !c.textContent) c.textContent = DIVISION; }
// the app's name, from the page (the build fills it in from design/brand.json); read once, before titles change
const SITE = (document.querySelector('meta[name="application-name"]') || {}).content || document.title;
const $ = (s, el = document) => el.querySelector(s);
// On a local preview only: ?today=YYYY-MM-DD&feed=<url> pretends it's that game day and reads that feed
const QS = new URLSearchParams(location.search);
const LOCAL = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
// A game's live-stats feed on Sidearm, the one address every feed comes from (LiveFeed asks for it, below).
// light: the small version without the plays (the scoreboard's).
const FEED = (folder, o = {}) => `https://sidearmstats.com/${folder}/whockey/game.json${o.light ? "" : "?detail=full"}`;
// Whose side the app takes ("us" in the odds, the team color, the team tab): {id, name, short} plus
// team (the name the pipeline's files use for it) and feed_match (the old way to find it in a feed).
// Built from season.json's team in boot(); later from the registry and the follows in store.js.
let persp = null;
let TEAM = null;                // persp.feed_match, for scoremode.js until it reads persp (set in boot)
const POLL_IDLE = 60000;      // the followed team's game: how often to look again whether it's on (LiveFeed paces the feed)
// every live feed comes through LiveFeed (livefeed.js): one fetch per school's folder however many screens show
// its game. If it didn't load, the app still starts, without live updates.
const LF = window.LiveFeed || null;
// ?feed=<url> on a local preview stands in for the followed team's game's folder (see FEED)
if (LF) LF.configure({ url: (folder, full) => (LOCAL && QS.get("feed") && S && (focusGame() || {}).folder === folder ? QS.get("feed") : FEED(folder, { light: !full })) });
// ?demo=YYYY-MM-DD replays that finished game through the live tracker (DEMO_SPEED game seconds per second)
const DEMO = QS.get("demo"), DEMO_SPEED = Number(QS.get("speed")) || 30;
let demoGame = null;

let S = null;                 // season.json
let TEAMS = null;             // teams.json: every team in the league (index for search and links)
let teamsLoading = null;      // its fetch, while it's on the way
let focusLoading = null;      // the build team's own teams/<id>.json: its games' ids (see mapSeasonIds)
let live = null;              // {game, feed, walk, fetchedAt, clockAt, clockWall, error}
let player = null;           // the player you last picked this season (else the team's points leader); set in boot()

// ---------- helpers ----------
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// a count from a data file, safe to put in a page: a whole number, or 0 when it isn't one
const whole = (x) => { const n = Math.round(Number(x)); return Number.isFinite(n) ? n : 0; };
// 1st, 2nd, 3rd, 4th … 11th, 12th, 13th … 21st
const ordinal = (n) => n + (["th", "st", "nd", "rd"][(n % 100 - 20) % 10] || ["th", "st", "nd", "rd"][n % 100] || "th");
// teams with no conference (teams.json files them as independents): no table, no automatic bid
const independent = (conf) => /^independents?$/i.test(String(conf || "").trim());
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
// Every script the app needs, by something each defines. One that didn't load (signal lost mid-update, before
// the service worker saved it) would leave the page on "Loading" with an error, so boot() checks first.
const appParts = () => [
  !!(O && O.prob), !!SC,                                                              // odds.js, scorer.js
  typeof renderHome === "function", typeof renderScores === "function",                // today.js
  typeof renderGame === "function", typeof renderLive === "function",                  // game.js
  typeof renderScorer === "function", typeof loadFailed === "function",                // scoremode.js
  typeof renderHub === "function", typeof topScorer === "function", typeof nameOf === "function", typeof renderPlayer === "function",   // hub.js
  typeof renderTeamList === "function", typeof openPicker === "function",              // teams.js
  typeof renderConference === "function", typeof renderMatters === "function", typeof renderNcaa === "function",   // standings.js
  typeof renderScorecard === "function", typeof modelNote === "function", typeof renderSettings === "function",   // more.js
  typeof pushReady === "function", typeof renderAlertsPage === "function",             // alerts.js
].every(Boolean);
// say so, and load the page again once this visit (rdl-tried-boot: a raw sessionStorage key, like rdl-tried-v).
// A second miss, or a phone that can't remember having tried, stays on the message: never a reload loop.
function partsMissing() {
  const el = $("#loading");
  if (el) el.textContent = "Part of the app didn't finish loading. Pull down to refresh.";
  let tried = null;
  try { tried = sessionStorage.getItem("rdl-tried-boot"); sessionStorage.setItem("rdl-tried-boot", "1"); } catch (e) { return; }
  if (tried) return;
  const q = new URLSearchParams(location.search); q.set("r", Date.now());
  location.replace(`${location.pathname}?${q}${location.hash}`);
}
async function boot() {
  if (!appParts()) { partsMissing(); return; }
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
  ST.adoptLegacy(focusId());   // a phone that used the one-team app follows that team (once; store.js)
  player = ST.player(focusId(), S.season);
  if (!S.players[player]) player = topScorer();
  // a link with teams in it (#import=…): only teams in the league stay followed (a typo, or a link cut off in a
  // message, never becomes a team), checked before the first screen is drawn (teams.json is already on its way)
  const teamsP = teamsLoading;
  if (ST.imported && (ST.imported.added || []).length) { TEAMS = await teamsP; dropUnknownImports(); }
  // the build team's games get their league-wide ids (links to #g/<id>); until then they link by date
  focusLoading = loadTeam(focusId()).then((T) => { mapSeasonIds(T); return T; });
  render();
  checkVersion();      // opened from the phone's saved copy: a newer version loads now, not at the 2-minute check
  try { sessionStorage.removeItem("rdl-tried-boot"); } catch (e) {}     // it started: a later miss may try again
  offlineNote();
  movedNote();
  teamsP.then((t) => { TEAMS = t; teamsLoading = null; render(); importedNote(); });   // links and search appear
  focusLoading.then(() => { if (route().page !== "teams") render(); });      // (not while someone is typing a search)
  window.addEventListener("hashchange", render);
  $("#findbtn").onclick = () => {
    try { sessionStorage.setItem("rdl-focus-search", "1"); } catch (e) {}
    if (location.hash === "#teams") { const q = $("#tq"); q && q.focus(); } else location.hash = "#teams";
  };
  if (DEMO) startDemo(DEMO); else tickLive();
  // a phone that follows the build team: save its next opponent's page while there's signal (rinks often have little)
  { const g = ST.isFollowing(focusId()) ? focusGame() : null, t = g && (g.team || g.opponent);
    if (t) teamsP.then(() => { if (knownTeam(t)) loadTeam(slugOf(t)); }); }
  // the clock and win chances run on between feed updates: redraw live boards every second
  setInterval(() => { if (document.visibilityState === "visible") { if (live && live.walk) renderLive(); redrawGame();
    if (typeof syncFocusSub === "function") syncFocusSub(); } }, 1000);   // a live card drawn late still gets its feed
  setInterval(() => { if (document.visibilityState === "visible" && location.hash === "#score") scorerClock(); }, 1000);
}

function record() {
  let w = 0, l = 0, t = 0;
  for (const g of S.games) if (g.final) g.final.us > g.final.them ? w++ : g.final.us < g.final.them ? l++ : t++;
  return `${w}-${l}-${t}`;
}

// The game the front page is about: today's, else the next one, else the last one.
// feedDone: today's games whose live feed has ended before the build marks them final
const feedDone = new WeakSet();
function focusGame() {
  if (demoGame) return demoGame;
  const t = todayET();
  const ok = (g) => !g.tbd && g.status !== "postponed";
  // today's unfinished game first (a doubleheader's second game takes over once the first's feed ends),
  // else today's last final, else the next game, else the last one
  const todays = S.games.filter((g) => g.date === t && ok(g) && !g.final);
  return todays.find((g) => !feedDone.has(g)) || todays[todays.length - 1] || [...S.games].reverse().find((g) => g.date === t && g.final)
    || S.games.find((g) => !g.final && ok(g) && g.date >= t) || [...S.games].reverse().find((g) => g.final);
}

// ---------- pages and tabs ----------
// #home #scores #standings #teams #more are tabs; #t/<id>[/schedule|players|stats|race] is a team's page;
// #g/<id> a game (ids from the game records: <date>-<home>-<away>). Old links still land (see route()).
const TABS = [
  ["home", "My teams", '<path d="M12 3.6l2.5 5.2 5.7.8-4.1 4 1 5.6L12 16.5l-5.1 2.7 1-5.6-4.1-4 5.7-.8z"/>'],
  ["scores", "Scores", '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>'],
  ["standings", "Standings", '<path d="M5 20V10M12 20V4M19 20v-7"/>'],
  // (a pennant, not a magnifier: searching is the header's button)
  ["teams", "Teams", '<path d="M6 21V3.5"/><path d="M6 4.5l13 4.5-13 4.5"/>'],
  ["more", "More", '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>'],
];
// first open: My teams for anyone who follows a team, else today's scores
const defaultTab = () => (ST.follows && ST.follows().length ? "home" : "scores");
// the tab this phone was last on. store.js copies the old app's value as it was (critic 11/18), so "today"
// (the old front page) and the old team tab (named for the team) land on their new homes.
function savedTab() {
  const t = ST.get("tab", null);
  if (TABS.some((x) => x[0] === t)) return t;
  if (typeof t === "string" && t && S && t === focusId()) return "home";
  return defaultTab();
}
// #today (the old front page, and where a goal-alert tap opens) was the build team's game: My teams when this
// phone follows that team or today's opponent, else Scores, which then shows that game's card today (fromToday)
function todayTab() {
  const fg = S ? focusGame() : null;
  if (!fg || fg.date !== todayET()) return defaultTab();       // no build-team game today: nothing to bring up
  const opp = slugOf(fg.team || fg.opponent);
  if (ST.isFollowing(focusId()) || (opp && ST.isFollowing(opp))) return "home";
  try { sessionStorage.setItem("rdl-from-today", todayET()); } catch (e) {}
  return "scores";
}
const fromToday = () => { try { return sessionStorage.getItem("rdl-from-today") === todayET(); } catch (e) { return false; } };
let lastTab = null;          // the tab shown last this visit (null: none yet, use the saved one)
const OLD_SUB = { team: "stats" };          // the old team tab's sections, by their new names

function route() {
  // (a link cut off inside a %-escape can't be decoded: read it as it is, so it still lands on a page)
  let h = location.hash.slice(1);
  try { h = decodeURIComponent(h); } catch (e) { /* kept as written */ }
  // an old address: swap it for today's in place (no new history entry) and read that instead
  const canon = (to) => {
    try { history.replaceState(history.state, "", `${location.pathname}${location.search}#${to}`); } catch (e) { return { page: defaultTab(), tab: defaultTab() }; }
    return route();
  };
  const here = lastTab || savedTab();
  if (/^g-\d{4}-\d{2}-\d{2}$/.test(h)) return { page: "game", date: h.slice(2), tab: here };   // the team's game that day (its id comes later)
  if (h.startsWith("g/") && h.length > 2) return { page: "game", id: h.slice(2), tab: here };
  if (h.startsWith("live/")) return { page: "live", id: h.slice(5), tab: "scores" };
  if (h === "score") return { page: "score", tab: here };
  if (h === "alerts") return { page: "alerts", tab: here };
  if (h === "today") return canon(todayTab());                 // the old front page (and goal-alert taps: sw.js)
  if (h.startsWith("import=")) return canon(defaultTab());      // a link with teams in it (store.js brought them in)
  const parts = h.split("/");
  if (parts[0] === "t" && parts[1]) {
    const [, slug, sub, num] = parts;
    if (sub && /^\d+$/.test(sub)) return canon(`t/${slug}/players/${sub}`);   // an old player link: #t/<id>/<jersey>
    if (sub && OLD_SUB[sub]) return canon(`t/${slug}/${OLD_SUB[sub]}`);
    // the tab it was opened from stays lit; reached by a link, My teams for a team you follow, else Teams
    return { page: "team", slug, sub: pickHubSub(slug, sub), num: num || null, tab: lastTab || (ST.isFollowing(slug) ? "home" : "teams") };
  }
  if (S && parts[0] && parts[0] === focusId()) return canon(["t", ...parts].join("/"));   // the one-team app's team tab
  const [top, sub] = parts;
  if (TABS.some((t) => t[0] === top)) return { page: top, tab: top, sub: pickSub(top, sub) };
  return { page: here, tab: here, sub: pickSub(here) };
}
// a team page's section: the one in the address, else the last one picked on this team's page, else its schedule
function pickHubSub(slug, sub) {
  const ok = (x) => typeof x === "string" && HUB_SUBS.some((s) => s[0] === x);
  if (ok(sub)) return sub;
  const saved = ST.get("sub:" + slug, null);
  const s = OLD_SUB[saved] || saved;
  return ok(s) ? s : "schedule";
}

// What each tab is for, and its sub-tabs (each tab's last sub-tab is remembered)
const pages = () => ({
  home: ["My teams", "Your teams' games, live first, and where they stand."],
  scores: ["Scores", "Every game today, live games first."],
  standings: ["Standings", viewId() ? `Where ${nameOf(viewId())} stands in its conference and the NCAA race.` : "Each conference's table and the NCAA tournament picture."],
  teams: ["Teams", `Every ${DIVISION_NAME}team and player. Search, browse by conference, and follow your teams.`],
  more: ["More", "How accurate the win chances have been, the team ratings, how it all works, and your settings."],
});
const SUBS = {
  more: [["record", "Accuracy"], ["ratings", "Ratings"], ["how", "About"], ["settings", "Settings"]],
};
// Standings: What matters (the perspective team's: season.json's for the build team, data/matters/<id>.json for any
// other; following nobody, an address that asks for it gets a team picker, never one team's page), a conference
// ("conf": the perspective team's, else a list to choose from; or one by its id, like the old
// #standings/<conference>), and the NCAA picture
const hasMatters = () => !!viewId();
const confName = (slug) => (TEAMS && TEAMS.conferences.find((c) => slugOf(c) === slug)) ||
  (S && S.focus && S.focus.conference && slugOf(S.focus.conference) === slug ? S.focus.conference : null);
const confOfTeam = (id) => { const t = TEAMS && id && TEAMS.teams.find((x) => x.slug === id); return t ? t.conf : S && id === focusId() && S.focus ? S.focus.conference || null : null; };
function standingsSubs(cur) {
  const v = viewId(), list = [];
  if (v || cur === "matters") list.push(["matters", "What matters"]);
  const named = cur && !["conf", "matters", "ncaa"].includes(cur) ? confName(cur) || cur.toUpperCase() : null;
  list.push(named ? [cur, named] : ["conf", (v && confOfTeam(v)) || "Conferences"]);
  list.push(["ncaa", "NCAA"]);
  return list;
}
const subsOf = (tab, cur) => (tab === "standings" ? standingsSubs(cur) : SUBS[tab] || null);
function pickSub(tab, sub) {
  if (tab === "standings") {
    const ok = (x) => typeof x === "string" && (x === "matters" ? hasMatters() : x === "ncaa" || x === "conf" ||
      (/^[a-z][a-z0-9-]*$/.test(x) && (!TEAMS || !!confName(x))));        // a conference (checked once the list is here)
    if (ok(sub) || sub === "matters") return sub;           // (What matters by address, following nobody: a picker)
    const s = ST.get("sub:" + tab, null), v = viewId();
    if (ok(s)) return s;                                    // a saved What matters: the perspective team's
    // first visit: What matters for the build team (as it always was), the conference table for any other team
    return v && v === focusId() && S && S.ncaa && S.ncaa.what_matters ? "matters" : v ? "conf" : "ncaa";
  }
  const list = SUBS[tab];
  if (!list) return null;
  if (sub && list.some((s) => s[0] === sub)) return sub;
  const s = ST.get("sub:" + tab, null);
  if (list.some((x) => x[0] === s)) return s;
  return list[0][0];
}
function pageHead(tab, sub) {
  const [title, what] = pages()[tab];
  const list = subsOf(tab, sub);
  return `<div class="pagehead pg"><h2>${esc(title)}</h2><p>${esc(what)}</p></div>` +
    (list ? `<nav class="seg pg" aria-label="${esc(title)} sections">${list.map(([id, label]) =>
      `<a href="#${esc(tab)}/${esc(id)}" class="${id === sub ? "on" : ""}"${id === sub ? ' aria-current="page"' : ""}>${esc(label)}</a>`).join("")}</nav>` : "");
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
  if (r.page === "team") return `${nameOf(r.slug)} · ${SITE}`;
  if (r.page === "game") {
    const g = r.id ? seasonGame(r.id) : S.games.find((x) => x.date === r.date);
    if (g) return `${persp.name} ${vs(g)} ${g.opponent}, ${dateTxt(g.date, { month: "short", day: "numeric" })} · ${SITE}`;
    const p = r.id && splitGameId(r.id);
    return `${p ? `${nameOf(p.away)} at ${nameOf(p.home)}, ${dateTxt(p.date, { month: "short", day: "numeric" })}` : "Game"} · ${SITE}`;
  }
  if (r.page === "live") return `Live game · ${SITE}`;
  if (r.page === "score") return `Score a game · ${SITE}`;
  if (r.page === "alerts") return `Goal alerts · ${SITE}`;
  const sub = subsOf(r.page, r.sub) && (subsOf(r.page, r.sub).find((s) => s[0] === r.sub) || [])[1];
  const P = pages();
  return `${P[r.page] ? P[r.page][0] : "Scores"}${sub ? " · " + sub : ""} · ${SITE}`;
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
  syncBackLinks();                           // (at once: a back link a page renames never shows the wrong place)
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
// The place to scroll back to on the page just drawn. Pages that load their content later (team pages, standings)
// aren't tall enough for it at first: it's tried again as they grow (restoreScroll, which they also call once
// drawn), for up to about 3 seconds, and dropped as soon as you scroll or touch the page yourself.
let pendingScroll = null, scrollTries = 0;
function restoreScroll() {
  if (pendingScroll == null) return;
  const max = document.documentElement.scrollHeight - window.innerHeight;
  window.scrollTo(0, Math.min(pendingScroll, Math.max(0, max)));
  if (max >= pendingScroll - 1 || ++scrollTries > 30) pendingScroll = null;          // there, or given up
  else setTimeout(restoreScroll, 100);
}
function wantScroll(y) { pendingScroll = y; scrollTries = 0; requestAnimationFrame(restoreScroll); }
for (const ev of ["wheel", "touchstart", "keydown"]) window.addEventListener(ev, () => { pendingScroll = null; }, { passive: true });
// every render() counts up; a page that loads something checks it's still the page on screen when it arrives
let renderSeq = 0;
// did this visit start on a team or game page (a shared link, an old bookmark, a goal alert)? Then those
// pages offer a Follow chip for their teams (it never covers or replaces the page)
let linkVisit = null;
// set when the first teams were followed from Scores' "Follow a team" prompt (teams.js): Scores then shows a
// line pointing to My teams where the prompt was, until you leave Scores
let promptDone = false;
// what the page on screen started (the live feeds it follows): stopped when the next page is drawn
const leaving = [];
const onLeave = (fn) => leaving.push(fn);
function leavePage() { while (leaving.length) { try { leaving.pop()(); } catch (e) { console.error(e); } } }
function render() {
  renderSeq++;
  leavePage();
  renderHeader();
  const app = $("#app");
  const r = route();
  trackHistory(r);
  if (linkVisit == null) linkVisit = r.page === "team" || r.page === "game";
  navBar(r.tab);
  // where you were on the page you're leaving, read before its sections go (the page is short after that)
  const leftAt = window.scrollY;
  app.querySelectorAll("section, .back, #loading, .pg").forEach((el) => el.remove());
  if (r.page !== "team" && r.page !== "game") setFollowChip([]);
  const key = location.hash || "#";
  document.title = pageTitle(r);
  if (key !== lastPage) {                              // remember where you were on the page you left
    if (lastPage != null) { scrolls[lastPage] = leftAt; requestAnimationFrame(() => focusPage()); }
    wantScroll(scrolls[key] || 0);
  }
  lastPage = key;
  if (TABS.some((t) => t[0] === r.page)) { lastTab = r.page; ST.set("tab", r.page); }
  if (r.page !== "scores") promptDone = false;         // the "on My teams" line is for the Scores page it replaced
  const add = (html) => app.insertAdjacentHTML("beforeend", html);
  if (r.page === "game") return renderGame(r);
  if (r.page === "team") return renderHub(r.slug, r.sub, r.num);
  if (r.page === "live") return renderGame({ live: r.id });
  if (r.page === "score") return renderScorer();
  if (r.page === "alerts") return renderAlertsPage();
  if (r.sub) ST.set("sub:" + r.page, r.sub);
  add(pageHead(r.page, r.sub));
  if (r.page === "home") renderHome(add);
  else if (r.page === "scores") renderFirstScores(add);
  else if (r.page === "standings") {
    if (r.sub === "matters" && !viewId()) add(mattersPrompt());
    else if (r.sub === "matters") { add(`<section class="panel" id="matters"></section>`); renderMatters(); }
    else if (r.sub === "ncaa") { add(`<section class="panel" id="ncaa"></section>`); renderNcaa(); }
    else { add(`<section class="panel" id="confs"></section>`); renderConference(r.sub); }
  } else if (r.page === "teams") {
    add(`<section class="panel" id="teamlist"></section>`);
    renderTeamList();
  } else {
    if (r.sub === "record") { add(`<section class="panel" id="scorecard"></section><section class="panel" id="tested"></section>`); renderScorecard(); renderTested(); }
    else if (r.sub === "ratings") { add(`<section class="panel" id="ratings"></section>`); renderRatings(); }
    else if (r.sub === "settings") { add(`<section class="panel nofold" id="settings"></section>`); renderSettings(); }
    else add(`<section class="panel nofold"><h2>How the win chances work</h2>${modelNote()}</section>`);
    add(`<p class="meta pg" id="updated" style="text-align:center">Stats updated ${esc(etStamp(S.updated))}</p>`);
  }
  foldNotes();
}

// Scores. Following nobody (a first open): the invitation to follow a team, then today's games straight away,
// every game an ordinary row (the build team's too: no big card for one team). The build team's live card on
// top stays for a phone that follows it or today's opponent, and for the old front page's address (#today:
// a goal-alert tap; todayTab), which today.js's renderScores draws.
function renderFirstScores(add) {
  if (ST.follows().length || fromToday() || DEMO) { renderScores(add); return; }
  // following nobody: everything Scores draws but that card (its game stays a row in today's list)
  renderScores((html) => add(String(html).replace(/<section[^>]*\bid="live"[^>]*>\s*<\/section>/g, "")));
}
// What matters by address, following nobody: which team's? A picker, never one team's page by default
function mattersPrompt() {
  return `<section class="panel" id="mattersprompt"><div class="between"><h2>What matters</h2>
      <button type="button" class="followbtn" data-picker aria-haspopup="dialog"><span aria-hidden="true">☆</span> Choose teams</button></div>
    <p class="meta">Pick a team to see which games move its chances of making the NCAA tournament and of a good conference finish.</p>
    <a class="more" href="#standings/ncaa">Or see the whole NCAA picture</a></section>`;
}

// ---------- going back ----------
// Every page this visit is one entry in the browser's history; its state remembers how many in-app pages
// came before it (depth), the name of the page before (from) and how many entries back that page is (hops).
// A page's own sections (a team's Schedule, Players, Stats; a tab's section links) are entries of the same
// page: they keep its "from" and add a hop, so Back leaves the page in one tap, named for where it goes. A back
// link ("a.back") goes back through that history when there is an app page behind it, so Back lands where you
// were, scrolled as you left it; on a page opened cold (a shared link, a bookmark, a goal alert) it follows
// its own address.
let navDepth = 0, navFrom = null, navHops = 1, navLabel = null, navKey = null, navStarted = false;
// which page an address is, whatever section of it is showing
const pageKey = (r) => (r.page === "team" ? "t/" + r.slug : r.page === "game" ? "g/" + (r.id || r.date) : r.page === "live" ? "live/" + r.id : r.page);
function trackHistory(r) {
  const st = history.state && typeof history.state === "object" ? history.state : null;
  const key = pageKey(r);
  if (st && typeof st.rdlDepth === "number") {
    navDepth = st.rdlDepth; navFrom = typeof st.rdlFrom === "string" ? st.rdlFrom : null;
    navHops = Number.isInteger(st.rdlHops) && st.rdlHops > 0 ? st.rdlHops : 1;
  } else {
    if (navStarted && key === navKey) navHops = navFrom ? navHops + 1 : 1;       // another section of the same page
    else { navFrom = navStarted ? navLabel : null; navHops = 1; }
    navDepth = navStarted ? navDepth + 1 : 0;
    try { history.replaceState(Object.assign({}, st || {}, { rdlDepth: navDepth, rdlFrom: navFrom, rdlHops: navHops }), ""); } catch (e) {}
  }
  navStarted = true;
  navKey = key;
  navLabel = pageLabel(r);
}
// a page's short name, for the back link on the page after it
function pageLabel(r) {
  if (r.page === "team") return nameOf(r.slug);
  if (r.page === "game" || r.page === "live") return "Game";
  if (r.page === "score") return "Score a game";
  if (r.page === "alerts") return "Goal alerts";
  const P = pages();
  return P[r.page] ? P[r.page][0] : "Back";
}
// a back link: to the page before when it was in the app, else to href (named label)
const backLink = (href, label) => `<a class="back" href="${esc(href)}">← ${esc(navDepth > 0 && navFrom ? navFrom : label)}</a>`;
document.addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest("a.back");
  if (!a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  if (navDepth > 0 && navFrom) { e.preventDefault(); history.go(-Math.min(navHops, navDepth)); }
});
// back links drawn by any page, now or once it loads (a game page names its own): say where Back really goes
function syncBackLinks() {
  if (!(navDepth > 0 && navFrom)) return;
  for (const a of document.querySelectorAll("#app a.back")) { const t = `← ${navFrom}`; if (a.textContent !== t) a.textContent = t; }
}

// ---------- the header: whose app this is right now ----------
// "<perspective team> · <division> <the page's own words for the league>", and that team's record;
// no perspective team: just the league, no record, no team color. The team color is only ever the build
// team's (the one team whose color the app knows): any other perspective team, or none, is neutral.
function renderHeader() {
  const id = viewId(), c = $("#ctx"), rec = $("#rec");
  if (c) c.textContent = id ? `${nameOf(id)} · ${DIVISION}` : DIVISION;
  const t = id && TEAMS && TEAMS.teams.find((x) => x.slug === id);
  if (rec) rec.innerHTML = !id ? "" : id === focusId() ? `${record()}<small>${esc(S.season)}</small>` : t ? `${esc(t.record)}<small>${esc(S.season)}</small>` : "";
  document.documentElement.toggleAttribute("data-neutral", id !== focusId());
  // the bell: goal alerts from the app (alerts.js), for a phone that follows a team that has them (More >
  // Settings always leads to the alerts page)
  const bell = $("#bellbtn");
  if (bell) bell.hidden = !(typeof pushReady === "function" && pushReady() && typeof alertsFor === "function" && !!alertsFor());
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
// The user's perspective team (store.js: the one they picked, else the first team they follow; null when
// they follow none, and the app is neutral). isPersp above is the build team's, for the odds math only.
const viewId = () => (ST.persp ? ST.persp() : null);
const isView = (team) => !!team && slugOf(team) === viewId();
// teams marked as yours in tables and brackets: the perspective team and any you follow (store.js). Never
// by color alone: followMark() adds a star (and words for screen readers) beside the name.
const isFollowed = (team) => isView(team) || (!!team && !!ST.isFollowing && ST.isFollowing(slugOf(team)));
const STAR = '<span class="star" aria-hidden="true">★</span><span class="sr"> (followed team)</span>';
const followMark = (team) => (isFollowed(team) ? STAR : "");
// the same by team id (the scoreboard's and the game records' ids)
const followMarkOf = (id) => (id && (id === viewId() || ST.isFollowing(id)) ? STAR : "");
// a row's or bracket slot's class: the perspective team (is-perspective, the only one that uses --team);
// any other followed team gets a neutral emphasis (is-followed: weight and the star, no color)
const followClass = (team) => (isView(team) ? "is-perspective" : isFollowed(team) ? "is-followed" : "");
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
// the build team's conference as season.json names it ("" if it doesn't): its race, bracket and What matters
const focusConf = () => (S && S.focus && S.focus.conference) || "";
const savePlayer = (num) => ST.setPlayer(focusId(), S.season, num);
const knownTeam = (name) => TEAMS && TEAMS.teams.some((t) => t.team === name);
// a team name that opens its page (plain text if we have no page for it)
const disp = (name) => (TEAMS && TEAMS.display && TEAMS.display[name]) || name;
const tlink = (name, label = disp(name)) => (knownTeam(name) ? `<a class="tl" href="#t/${slugOf(name)}">${esc(label)}</a>` : esc(label));
const nameCase = (s) => (s && s === s.toUpperCase() ? s.toLowerCase().replace(/(^|[\s'.-])([a-z])/g, (m, a, b) => a + b.toUpperCase()) : s || "");

// ---------- team files and game ids ----------
// data/teams/<id>.json, fetched once per visit (a failed fetch is forgotten, so a retry can work)
const teamCache = {};
const teamNow = {};          // the team files already here (hub.js scoutingBlock reads how much of a season they cover)
function loadTeam(id) {
  if (!id || !/^[a-z0-9][a-z0-9-]*$/.test(id)) return Promise.resolve(null);
  if (!teamCache[id]) {
    const V = (document.querySelector('meta[name="rdl-version"]') || {}).content || "";
    teamCache[id] = fetch(`data/teams/${id}.json?v=${V}`).then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((T) => { if (!T) delete teamCache[id]; else teamNow[id] = T; return T; });
  }
  return teamCache[id];
}
// the league's other files, fetched only when a page needs them (data/conferences/<id>.json, data/matters/<id>.json,
// data/league.json): once per visit, a failed or missing one forgotten (so a retry can work) and given as null,
// which every page that reads them turns into a plainer view, never a blank or an error
const dataCache = {};
const dataNow = {};          // the files already here, for drawing them with a page instead of after it
function loadData(path) {
  if (!dataCache[path]) {
    const V = (document.querySelector('meta[name="rdl-version"]') || {}).content || "";
    dataCache[path] = fetch(`data/${path}?v=${V}`).then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((x) => { if (!x || typeof x !== "object") { delete dataCache[path]; return null; } dataNow[path] = x; return x; });
  }
  return dataCache[path];
}
const confNow = (conf) => (conf && okId(slugOf(conf)) ? dataNow[`conferences/${slugOf(conf)}.json`] || null : null);
const okId = (id) => typeof id === "string" && /^[a-z0-9][a-z0-9-]*$/.test(id);
// a conference's page by its name or code (its slug is the file name); a team's What matters by its id
const loadConf = (conf) => (conf && okId(slugOf(conf)) ? loadData(`conferences/${slugOf(conf)}.json`) : Promise.resolve(null));
const loadMatters = (id) => (okId(id) ? loadData(`matters/${id}.json`) : Promise.resolve(null));
const loadLeague = () => loadData("league.json");
// season.json's games are the build team's own view; give each the id of the same game in its team file
// (matched by date and opponent, in order for a doubleheader), so links and old addresses find it
function mapSeasonIds(T) {
  if (!T || !S || !T.games) return;
  const me = focusId(), used = new Set();
  for (const g of S.games) {
    const opp = slugOf(g.team);
    const m = T.games.find((x) => !used.has(x.id) && x.date === g.date && (x.home === me ? x.away : x.home) === opp);
    if (m) {
      g.nid = m.id; used.add(m.id);
      if (!g.folder && m.folder && !g.final) g.folder = m.folder;    // the league's live-stats folder when season.json has none
    }
  }
  const fg = focusGame();
  if (!DEMO && fg && fg.date === todayET() && fg.folder && !(live && live.game === fg)) tickLive();   // today's game can be followed now
}
const seasonGame = (id) => (S && id ? S.games.find((g) => g.nid === id) : null) || null;
// a season.json game's address: its id once known, else the old by-date address (which still lands)
const gameHref = (g) => (g.nid ? `#g/${encodeURIComponent(g.nid)}` : `#g-${g.date}`);
// a game id is <date>-<home id>-<away id>[-2]; team ids have hyphens too, so split where both halves are teams
function splitGameId(id) {
  const m = /^(\d{4}-\d{2}-\d{2})-(.+)$/.exec(id || "");
  if (!m || !TEAMS) return null;
  const known = new Set(TEAMS.teams.map((t) => t.slug)), parts = m[2].split("-");
  for (let i = 1; i < parts.length; i++) {
    const home = parts.slice(0, i).join("-"), rest = parts.slice(i).join("-"), away = known.has(rest) ? rest : rest.replace(/-\d+$/, "");
    if (known.has(home) && known.has(away)) return { date: m[1], home, away };
  }
  return null;
}

// ---------- following teams ----------
// a Follow toggle for a team (aria-pressed; a filled or open star as well as the words, never color alone).
// Its name is the word it shows plus the team ("Follow <team>", "Following <team>" once on), so the name always
// holds the visible label (for voice control); aria-pressed agrees with the word, never contradicts it.
function followBtn(id, name, cls = "") {
  const on = ST.isFollowing(id);
  return `<button type="button" class="followbtn${cls}" data-follow="${esc(id)}" data-name="${esc(name)}" aria-pressed="${on}"><span class="fs" aria-hidden="true">${on ? "★" : "☆"}</span> <span class="fl">${on ? "Following" : "Follow"}</span><span class="${cls.includes("chip") ? "" : "sr"}"> ${esc(name)}</span></button>`;
}
function paintFollow(b) {
  const on = ST.isFollowing(b.dataset.follow);
  b.setAttribute("aria-pressed", String(on));
  const s = b.querySelector(".fs"), l = b.querySelector(".fl");
  if (s) s.textContent = on ? "★" : "☆";
  if (l) l.textContent = on ? "Following" : "Follow";
}
// the sticky "Follow <team>" chip on a team or game page reached by a link, for its teams you don't follow
let chipTeams = [], chipClosed = false;
function setFollowChip(teams) {
  chipTeams = teams || [];
  const want = linkVisit && !chipClosed ? chipTeams.filter((t) => t.id && !ST.isFollowing(t.id)) : [];
  let el = $("#followchip");
  // a button in the chip that has the keyboard (just tapped): keep focus on the page, not dropped to <body>
  const had = el && el.contains(document.activeElement) ? document.activeElement : null;
  const hadId = had && had.dataset ? had.dataset.follow || null : null;
  if (!want.length) {
    if (el) { if (had) focusAfterChip(hadId); el.remove(); }
    document.body.classList.remove("has-chip");
    return;
  }
  if (!el) {
    document.body.insertAdjacentHTML("beforeend", `<div id="followchip" class="followchip" role="region" aria-label="Follow teams"></div>`);
    el = $("#followchip");
  }
  el.innerHTML = want.map((t) => followBtn(t.id, t.name, " chip")).join("") +
    `<button type="button" class="chipx" aria-label="Hide the follow suggestion">×</button>`;
  if (had) {                                  // the same team's button if it's still there, else the chip's first
    const same = hadId && el.querySelector(`[data-follow="${CSS.escape(hadId)}"]`);
    (same || el.querySelector("button")).focus();
  }
  document.body.classList.add("has-chip");
}
// where focus goes when the chip goes: the team page's own Follow button for that team, else the page's heading
function focusAfterChip(id) {
  const b = id && document.querySelector(`#hubhead [data-follow="${CSS.escape(id)}"]`);
  if (b) { b.focus({ preventScroll: true }); return; }
  const h = document.querySelector("#app .pagehead h2, #app section h2, #app h2");
  if (h) { h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: true }); }
}
document.addEventListener("click", (e) => {
  if (e.target.closest(".chipx")) { chipClosed = true; setFollowChip(chipTeams); return; }
  const b = e.target.closest("[data-follow]");
  if (!b) return;
  e.preventDefault();
  const id = b.dataset.follow, name = b.dataset.name || nameOf(id);
  const on = !ST.isFollowing(id);
  if (on) ST.follow(id); else ST.unfollow(id);
  document.querySelectorAll("[data-follow]").forEach((x) => { if (x.dataset.follow === id) paintFollow(x); });
  renderHeader();
  setFollowChip(chipTeams);
  if (typeof pickerChanged === "function") pickerChanged(b);        // the team picker's own list (teams.js)
  if ($("#tres")) {                             // the Teams list's stars; keep the keyboard on the same button
    drawTeamResults();
    const nb = document.querySelector(`#tres [data-follow="${CSS.escape(id)}"]`);
    if (nb && b.closest("#tres")) nb.focus();
  }
  announce(on ? `Following ${name}. It's on My teams.` : `Stopped following ${name}.`);
});
// the way back to the front page, where a game or the scorer was opened from
const homeHref = () => (ST.follows().length ? "#home" : "#scores");
const backHome = () => backLink(homeHref(), ST.follows().length ? "My teams" : "Scores");

// ---------- stay current: reload when a new version is published (checked at start, every 2 minutes, on return) ----------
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
      // during a game or while you're scoring, a reload would lose your place: offer it instead. A game is on
      // when the build team's live card is following one, a game page shows one, or any team this phone follows
      // is playing now
      const busy = location.hash === "#score" || (live && live.walk && live.feed && live.feed.Game.HasStarted && !live.walk.state.final) ||
        (typeof gameIsLive === "function" && gameIsLive()) || await followedGameOn();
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
// Is a game of a team this phone follows on right now? From today's scoreboard (every league game today; after
// midnight the file can still be the day before's, holding today's list as its "next"), or, without it, the
// followed teams' own files: a game counts as on from 10 minutes before its start until it's final or its feed
// says it's over (where a page has read the feed), or 4 hours after the start. It errs toward "on": a held
// reload only means a tap on "New version ready".
const ON_BEFORE = 10 * 60e3, ON_FOR = 4 * 3600e3;
function onNow(start, seen, now = Date.now()) {
  if (seen && seen.started) return !seen.done;
  const t = Date.parse(start || "");
  return Number.isFinite(t) && now >= t - ON_BEFORE && now < t + ON_FOR;
}
async function followedGameOn() {
  const f = ST.follows ? ST.follows() : [];
  if (!f.length) return false;
  const t = todayET(), mine = (a, b) => f.includes(a) || f.includes(b);
  const b = typeof getBoard === "function" ? await getBoard().catch(() => null) : null;
  const seenOf = (id) => (typeof cardState === "object" && cardState && cardState[id]) || null;
  const part = b ? [b, b.prev, b.next].find((p) => p && p.date === t && Array.isArray(p.games)) : null;
  if (part) {
    return part.games.some((g) => mine(g.home_id, g.away_id) && !g.final && onNow(g.start, g.live || seenOf(g.rec || `${part.date}-${g.home_id}-${g.away_id}`)));
  }
  for (const id of f) {                     // no scoreboard today: each followed team's file (fetched once a visit)
    const T = await loadTeam(id);
    if (((T && T.games) || []).some((g) => g.date === t && !g.final && onNow(g.start_utc, seenOf(g.id)))) return true;
  }
  return false;
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  checkVersion();             // (live feeds catch up by themselves: LiveFeed fetches what's overdue)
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

// ---------- the address move (decision 0004) ----------
// The build for the old address names the new one in <meta name="moved-to" content="https://…/">. Its pages
// then say so, with a link that carries this phone's teams, player picks and appearance (store.js
// exportCode), so the new address opens with them already followed (store.js brings them in, once).
function movedTo() {
  const m = document.querySelector('meta[name="moved-to"]'), u = m && String(m.content || "").trim();
  if (!u || !/^https:\/\/[^\s"'<>#]+$/.test(u)) return null;
  try { const x = new URL(u); return x.origin === location.origin && x.pathname === location.pathname ? null : x.href; } catch (e) { return null; }
}
const handoffHref = (base) => `${base}#import=${encodeURIComponent(ST.exportCode ? ST.exportCode() : "1")}`;
function movedNote() {
  const to = movedTo();
  if (!to || $("#moved")) return;
  $("header.top").insertAdjacentHTML("afterend", `<p class="tip" id="moved" role="note"><span>This app has a new address.
    <a id="movedgo" href="${esc(handoffHref(to))}">Open it there</a>: your teams come with you. Then add it to your home screen again.</span></p>`);
  // the code is made at the tap, so a team followed after the page drew still comes along
  $("#movedgo").addEventListener("click", (e) => { e.currentTarget.href = handoffHref(to); });
}
// the teams a link brought in that aren't teams in the league (a mistyped or cut-off id): unfollowed again, and
// counted for the note. Without teams.json there's no telling, so they stay.
function dropUnknownImports() {
  const got = ST.imported;
  if (!got || !Array.isArray(got.added) || !TEAMS || !Array.isArray(TEAMS.teams)) return;
  const known = new Set(TEAMS.teams.map((t) => t.slug));
  if (S) known.add(focusId());
  const keep = [], drop = [];
  got.added.forEach((id) => (known.has(id) ? keep : drop).push(id));
  drop.forEach((id) => ST.unfollow(id));
  got.added = keep;
  got.unknown = (got.unknown || 0) + drop.length;
}
// a link with teams in it (#import=…) was opened: say what came, once (store.js already brought them in). A link
// with no teams (a phone that followed none) says nothing.
function importedNote() {
  const got = ST.imported;
  if (!got || $("#importnote")) return;
  dropUnknownImports();
  ST.imported = null;
  if (got.theme && window.RinkLook) window.RinkLook.applyTheme(got.theme);
  const names = (got.added || []).map(nameOf), lost = got.unknown || 0;
  if (!got.asked && !lost) return;
  const missing = lost ? ` ${lost === 1 ? "One team in the link wasn't" : `${lost} teams in the link weren't`} found; the link may have been cut short.` : "";
  const text = (names.length ? `Added from your link: ${names.join(", ")}.` : lost ? "Nothing was added from your link." : "Your link's teams were already here.") + missing;
  $("header.top").insertAdjacentHTML("afterend", `<p class="tip" id="importnote" role="status"><span>${esc(text)}</span>
    <button class="tipx" aria-label="Dismiss this note">Got it</button></p>`);
  $("#importnote .tipx").onclick = () => { const n = $("#importnote"); if (n) n.remove(); };
  announce(text);
}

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
