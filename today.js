"use strict";
// The Today tab: where Cortland stands, what's next, tonight around D3, and the D3 scoreboard.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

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
