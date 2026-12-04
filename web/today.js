"use strict";
// My teams (each followed team: live, next, last; the build team's live card, where it stands and tonight
// around the league) and Scores (every game today, live first, with the build team's live card on top when it plays).
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

// ---------- My teams ----------
// No teams yet: an invitation to follow some. Its button opens the team picker (teams.js: search, every team by
// conference, a Follow toggle on each); on My teams it also points to today's scores.
function followPrompt(home) {
  return `<section class="panel" id="followprompt"><div class="between"><h2>Follow a team</h2>
      <button type="button" class="followbtn" data-picker aria-haspopup="dialog"><span aria-hidden="true">☆</span> Choose teams</button></div>
    <p class="meta">Your teams' games, live scores and win chances come first under My teams.</p>
    ${home ? `<a class="more" href="#scores">Just browsing? See today's scores</a>` : ""}</section>`;
}
// a phone that used the one-team app now follows that team (store.js): say so once, and where to find more.
// It's marked seen as it's first shown (Got it still hides it), so it stays for this visit and never comes back.
let legacyShown = false;
document.addEventListener("click", (e) => { if (e.target.closest('[data-tipx="legacy"]')) legacyShown = false; });
function legacyNote() {
  const id = ST.legacyTeam && ST.legacyTeam();
  if (!id || !ST.isFollowing(id) || (seenTip("legacy") && !legacyShown)) return "";
  if (!legacyShown) { legacyShown = true; ST.set("tip:legacy", true); }
  return `<p class="tip pg" data-tip="legacy" role="note"><span>${esc(nameOf(id))} is in your teams. Follow more from <a href="#teams">Teams</a>.</span>
    <button class="tipx" data-tipx="legacy" aria-label="Dismiss this note">Got it</button></p>`;
}
function renderHome(add) {
  const f = ST.follows();
  if (!f.length) { add(followPrompt(true)); return; }
  add(legacyNote());
  add(`<div class="row pg" id="myteamsbar"><button type="button" data-picker aria-haspopup="dialog">Edit teams</button>
    <span class="meta">${f.length === 1 ? "" : "The first team is your main team: the app takes its side."}</span></div>`);
  for (const id of f) {
    if (S && id === focusId()) {
      // the build team: its live card, where it stands, tonight's games that matter to it, what's next
      add(`<section class="panel" id="live"></section>
        <section class="panel" id="snapshot"></section>
        <section class="panel" id="around" hidden></section>
        <section class="panel" id="upnext"></section>`);
      renderLive(); renderSnapshot(); renderUpNext(); startAround();
      if (window.navigator.standalone || matchMedia("(display-mode: standalone)").matches)
        $("#snapshot") && $("#snapshot").insertAdjacentHTML("afterend", tip("refresh", "Tip: pull down from the top of any page to refresh.").replace('<p class="tip"', '<p class="tip pg"'));
    } else {
      add(`<section class="panel teamcard" data-team="${esc(id)}"><h2>${esc(nameOf(id))}</h2><p class="empty">Loading the latest games…</p></section>
        <section class="panel around" data-around="${esc(id)}" hidden></section>`);
      fillTeamCard(id, renderSeq);
      startAroundFor(id, renderSeq);
    }
  }
}
// another followed team: its game today (live from its feed), else its next game with the win chance, and its
// last result; from its team file
async function fillTeamCard(id, seq) {
  const T = await loadTeam(id);
  await teamsLoading;
  if (seq !== renderSeq) return;
  const el = document.querySelector(`#app .teamcard[data-team="${CSS.escape(id)}"]`);
  if (!el) return;
  if (!T) { el.innerHTML = `<h2>${esc(nameOf(id))}</h2><p class="empty">Couldn't load ${esc(nameOf(id))} right now. Pull down to try again.</p>`; return; }
  const t = todayET(), games = T.games || [];
  const todays = games.filter((g) => g.date === t);
  const now = todays.find((g) => !g.final) || null;          // today's game still to finish (a doubleheader: the first)
  const next = now || games.find((g) => !g.final && g.date > t), last = [...games].reverse().find((g) => g.final);
  const name = T.name || nameOf(id);
  const draw = () => {
    if (!el.isConnected) return;
    const x = now && cardState[now.id];
    const top = x && x.started ? scoreRow(recRow(now, x)) : next ? gameLine(T, next, id) : "";
    const rows = top + (last ? gameLine(T, last, id) : "");
    el.innerHTML = `<div class="between"><h2><a class="tl" href="#t/${esc(id)}">${esc(name)}</a></h2><span class="meta">${esc(T.conf)}${T.record ? " · " + esc(T.record) : ""}</span></div>
      ${rows ? `<div class="games">${rows}</div>` : `<p class="empty">No games on the schedule yet.</p>`}
      <a class="more" href="#t/${esc(id)}">Schedule, players and standings</a>`;
  };
  draw();
  // today's game: its score from the light feed while My teams is on screen (LiveFeed shares the fetch)
  if (!now || !LF) return;
  if (!board) board = await getBoard();
  if (seq !== renderSeq) return;
  const b = board && board.date === t ? board.games.find((x) => x.home_id && x.away_id && boardRecId(x) === now.id) : null;
  const folder = (b && b.folder) || now.folder;
  if (!folder) return;
  const off = LF.subscribe(folder, (s) => {
    const x = lightScore(s, now.home, now.away);
    if (x) cardState[now.id] = x;
    draw();
  }, { id: now.id + "|card", date: t, start: now.start_utc || (b && b.start) || undefined, doubleheader: todays.length > 1, full: false, every: 60000 });
  onLeave(off);
}
const cardState = {};          // today's games on My teams' cards: their score from the light feed, by game id

// ---------- Scores ----------
function renderScores(add) {
  const f = ST.follows();
  if (!f.length) add(followPrompt(false));
  // just followed the first teams from that prompt (teams.js): one line where it was, pointing to them
  else if (promptDone) add(`<p class="pg" id="followdone"><a class="more" href="#home">Your teams are on My teams</a></p>`);
  // the build team's game today (or a replay): its full live card first. A goal alert opens the bare address,
  // often in a browser that has never stored anything, and must land on the game. Someone who follows other
  // teams only gets it when it's one of theirs (it's also a row in the list below), or when they came by the
  // old front page's address (#today: a goal-alert tap; app.js todayTab).
  const fg = focusGame();
  const theirs = fg && (!f.length || f.includes(focusId()) || f.includes(slugOf(fg.team || fg.opponent)) || fromToday());
  if (DEMO || (fg && fg.date === todayET() && theirs)) { add(`<section class="panel" id="live"></section>`); renderLive(); }
  add(`<section class="panel" id="d3"><p class="empty">Loading today's games…</p></section>`);
  loadScoreboard();
}

// ---------- Today: a quick look at where the team stands ----------
function renderSnapshot() {
  const el = $("#snapshot");
  const R = S.standings, N = S.ncaa;
  const row = R && R.table.find((r) => isPersp(r.team));
  const place = R ? R.table.findIndex((r) => isPersp(r.team)) + 1 : 0;
  const nc = N && N.table.find((r) => isPersp(r.team));
  const p = S.players[player] || {}, pname = (S.roster[player] || "#" + player).replace(/^\w\.\s*/, "");
  const ord = (n) => n + (["th", "st", "nd", "rd"][(n % 100 - 20) % 10] || ["th", "st", "nd", "rd"][n % 100] || "th");
  el.innerHTML = `<div class="tiles">
      ${row ? `<a class="tile" href="#standings/${focusConf() ? esc(slugOf(focusConf())) : "conf"}"><b>${ord(place)}</b><small>${esc(focusConf() || "Conference")} now · ${row.points} pts · ${Math.round(row.top2 * 100)}% top 2</small></a>` : ""}
      ${nc ? `<a class="tile" href="#standings/ncaa"><b>${Math.round(nc.field * 100)}%</b><small>to make the NCAA field</small></a>` : ""}
      <a class="tile" href="#t/${esc(focusId())}/players"><b>${(p.g ?? 0) + (p.a ?? 0)} pts</b><small>${esc(nameCase(pname))}: ${p.g ?? 0} goals, ${p.a ?? 0} assists</small></a>
    </div>`;
}

function renderUpNext() {
  const el = $("#upnext");
  const t = todayET();
  const fg = focusGame();
  const next = S.games.filter((g) => !g.final && g !== fg && g.date >= t).slice(0, 3);
  const last = S.games.filter((g) => g.final && g !== fg).slice(-2).reverse();
  el.innerHTML = `<div class="between"><h2>Coming up</h2><a class="more" href="#t/${esc(focusId())}/schedule">Full schedule</a></div>
    <div class="games">${next.map(scheduleRow).join("") || `<p class="empty">No more games on the schedule this season.</p>`}</div>
    ${last.length ? `<h2>Recent</h2><div class="games">${last.map(scheduleRow).join("")}</div>` : ""}`;
}

// ---------- tonight around the league: games that move the team's chances, followed live ----------
// From the season simulations we know the team's NCAA (and conference top-2) chance after each result
// of each game. Tonight each game's live win chances weight those results, and the effects add up into
// the team's chances as the night stands: base + sum over games of (live-weighted - average).
let around = null;
const AROUND_MIN = 0.005;                // a floor under the pipeline's own: "clear" games already move the chance by 3 points or more

async function startAround() {
  const seq = renderSeq;
  around = null;
  const M = S.ncaa && S.ncaa.what_matters;
  if (!M || !M.soon) return;
  const today = todayET();
  // its own games, and other games the pipeline marks as clearly moving its chances (clear: not just noise),
  // the same rule as any other followed team's panel (startAroundFor)
  const games = M.soon.filter((x) => x.date === today && (x.own || (x.clear && x.swing >= AROUND_MIN)));
  if (!games.length) return;
  if (!board) board = await getBoard();
  if (seq !== renderSeq || !$("#around")) return;
  around = { games, feeds: {} };
  // each game's feed through LiveFeed (shared with the scoreboard's rows), while this page is on screen
  const offs = [];
  for (const x of games) {
    const b = !x.own && boardGame(x);
    if (!b || !b.folder || !LF) continue;
    offs.push(LF.subscribe(b.folder, (s) => { if (around) { around.feeds[b.folder] = s.feed; soon(renderAround); } },
      { id: boardKey(b) + "|around", date: board.date, start: b.start || undefined, doubleheader: boardDH(b), every: 30000 }));
  }
  onLeave(() => { offs.forEach((off) => off()); around = null; });
  try { renderAround(); } catch (e) { console.error(e); }
}
// draw once at the end of this moment, however many feeds answered in it
const soonQ = new Set();
function soon(fn) {
  if (!soonQ.size) setTimeout(() => { const fs = [...soonQ]; soonQ.clear(); for (const f of fs) { try { f(); } catch (e) { console.error(e); } } }, 0);
  soonQ.add(fn);
}

function boardGame(x) {
  return board && board.date === todayET() && board.games.find((b) => new Set([b.home_team, b.away_team]).size === 2 &&
    [b.home_team, b.away_team].includes(x.home) && [b.home_team, b.away_team].includes(x.away));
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
    // p is the team's view; put it in home/away order
    const ourHome = isPersp(x.home);
    return { p: ourHome ? p : [p[2], p[1], p[0]], label, score: "" };
  }
  const b = boardGame(x), f = b && b.folder && around.feeds[b.folder];
  const homeIsBoardHome = b && b.home_team === x.home;
  const L = boardLive(b, f);
  if (L) {
    // L.p is the board's home team's view
    const out = homeIsBoardHome ? L.p : [L.p[2], L.p[1], L.p[0]];
    const sh = homeIsBoardHome ? L.hs : L.as_, sa = homeIsBoardHome ? L.as_ : L.hs;
    return { p: out, label: L.label, score: L.on ? `${disp(x.away)} ${sa}, ${disp(x.home)} ${sh}` : "" };
  }
  // no odds for this game (no feed / a team we don't rate): the simulations' own chances
  const c = (r) => (x.if.find((o) => o.result === r) || {}).chance || 0;
  return { p: [c(x.home), c("tie"), c(x.away)], label: "", score: "" };
}

// One of today's scoreboard games, from its home team's side: [P(home wins), P(tie), P(away wins)] before it starts,
// live from its feed (f) once it's on, with a label and the score {p, label, hs, as_, on}; null when the board has
// no pregame chances for it (a team we don't rate)
function boardLive(b, f) {
  if (!b || !b.pre) return null;
  const start = { period: 1, left: 1200, us: 0, them: 0, pp: null, en: { us: false, them: false }, shots: { us: 0, them: 0 }, elapsed: 0, final: false, playoff: !!b.playoff };
  let p = O.prob(b.pre, start), label = b.time ? `starts ${b.time}` : "not started", hs = 0, as_ = 0;
  const way = f ? feedSides(f, b.home_id, b.away_id) : "other";          // this game, not another at the same rink
  // on: this game's own feed (not another game at the same rink, nor an earlier day's), and it has started
  const on = !!(f && f.Game.HasStarted && way !== "other" && (LF && LF.feedDate ? LF.feedDate(f) : feedDate(f)) === board.date);
  if (on) {
    const side = way === "straight" ? "HomeTeam" : "VisitingTeam";
    const w = O.walk(f, null, b.pre, { side, playoff: !!b.playoff });
    let st = w.state;
    if (f.Game.IsComplete) st.final = true;
    st = O.headerClock(f, st, !!b.playoff);     // the header's clock, only when it can be trusted
    p = O.prob(b.pre, st); hs = st.us; as_ = st.them;
    label = st.final ? `Final` : `${PER(st.period)} ${mmss(st.left)}`;
  }
  return { p, label, hs, as_, on };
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
  el.innerHTML = `<div class="between"><h2>Tonight around ${esc(DIVISION.trim())}</h2><span class="meta">${rows.length} game${rows.length === 1 ? " that matters" : "s that matter"}</span></div>
    <div class="tiles">
      <div class="tile"><b>${p(field)}</b><small>${esc(persp.name)}'s NCAA chance as tonight stands · was ${p(M.base.field)}</small></div>
      <div class="tile"><b>${p(top2)}</b><small>${esc(focusConf() || "Conference")} top-2 chance · was ${p(M.base.top2)}</small></div>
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
    <p class="note">Each game's result changes ${esc(persp.name)}'s chances through the ${esc(focusConf() || "conference")} table and the NCAA Power Index (strength of schedule, rivals for at-large bids). The live win chances of every game weight those results, so the totals move as tonight's scores do, with each game's live stats. Games that would change the chances by less than about 3 points, or by too little to be sure of, are left out.</p>`;
}

// ---------- tonight around the league for any other team you follow ----------
// The same idea as the build team's panel above, from the team's data/matters/<id>.json (`soon[]`: team ids, the
// conference's own bye count instead of top 2): tonight's games that move its NCAA chance, each weighted by its
// live win chances (LiveFeed, every 30 s, while My teams is on screen). One panel under each followed team's card;
// hidden when nothing tonight matters to it, or its file can't be had.
const aroundFor = {};          // team id -> {M, games, feeds, draw}, while its panel is on screen
const aroundEl = (id) => document.querySelector(`#app .around[data-around="${CSS.escape(id)}"]`);
// today's scoreboard game between a matters game's two teams (ids)
function boardGameOf(x) {
  return (board && board.date === todayET() && board.games.find((b) => b.home_id && b.away_id && b.home_id !== b.away_id &&
    [b.home_id, b.away_id].includes(x.home) && [b.home_id, b.away_id].includes(x.away))) || null;
}
async function startAroundFor(id, seq) {
  const M = await loadMatters(id);
  if (seq !== renderSeq || !M || !Array.isArray(M.soon) || !M.base) return;
  const today = todayET();
  // its own games, and other games the pipeline marks as clearly moving its chances (clear: not just noise)
  const games = M.soon.filter((x) => x && x.date === today && Array.isArray(x.if) && x.if.length && (x.own || (x.clear && x.swing >= AROUND_MIN)));
  if (!games.length) return;
  if (!board) board = await getBoard();
  await teamsLoading;
  if (seq !== renderSeq || !aroundEl(id)) return;
  const st = { M, games, feeds: {}, draw: () => renderAroundFor(id) };
  aroundFor[id] = st;
  const offs = [];
  for (const x of games) {
    const b = boardGameOf(x);
    if (!b || !b.folder || !LF) continue;
    offs.push(LF.subscribe(b.folder, (s) => { if (aroundFor[id] === st) { st.feeds[b.folder] = s.feed; soon(st.draw); } },
      { id: boardKey(b) + "|around", date: board.date, start: b.start || undefined, doubleheader: boardDH(b), every: 30000 }));
  }
  onLeave(() => { offs.forEach((off) => off()); if (aroundFor[id] === st) delete aroundFor[id]; });
  try { renderAroundFor(id); } catch (e) { console.error(e); }
}
function renderAroundFor(id) {
  const el = aroundEl(id), st = aroundFor[id];
  if (!el || !st) return;
  const M = st.M, name = nameOf(id), conf = M.conference || "conference";
  const p = (x) => (x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  const hasBye = M.byes > 0 && M.base.bye != null;
  const clamp = (v) => Math.min(1, Math.max(0, v));
  let field = M.base.field, bye = hasBye ? M.base.bye : 0;
  const rows = [];
  for (const x of st.games) {
    const b = boardGameOf(x), L = boardLive(b, b && b.folder && st.feeds[b.folder]);
    let o;
    if (L) {
      const straight = b.home_id === x.home;
      o = { p: straight ? L.p : [L.p[2], L.p[1], L.p[0]], label: L.label,
        score: L.on ? `${nameOf(x.away)} ${straight ? L.as_ : L.hs}, ${nameOf(x.home)} ${straight ? L.hs : L.as_}` : "" };
    } else {          // no chances on the board for it: the simulations' own
      const c = (r) => (x.if.find((q) => q.result === r) || {}).chance || 0;
      o = { p: [c(x.home), c("tie"), c(x.away)], label: "", score: "" };
    }
    const pr = { [x.home]: o.p[0], tie: o.p[1], [x.away]: o.p[2] };
    const tot = x.if.reduce((s, r) => s + (pr[r.result] ?? 0), 0), totC = x.if.reduce((s, r) => s + (r.chance || 0), 0);
    const now = (k) => x.if.reduce((s, r) => s + (pr[r.result] ?? 0) * (r[k] ?? 0), 0) / Math.max(1e-9, tot);
    const avg = (k) => x.if.reduce((s, r) => s + (r.chance || 0) * (r[k] ?? 0), 0) / Math.max(1e-9, totC);
    const dF = now("field") - avg("field");
    field += dF;
    if (hasBye) bye += now("bye") - avg("bye");
    rows.push({ x, o, dF });
  }
  if (!rows.length) { el.hidden = true; return; }
  rows.sort((a, b) => (b.x.own - a.x.own) || Math.abs(b.dF) - Math.abs(a.dF));
  const d = (v) => { const n = Math.round(v * 100); return n ? `<small class="${n > 0 ? "up" : "down"}">${n > 0 ? "+" : ""}${n}</small>` : ""; };
  el.hidden = false;
  el.innerHTML = `<div class="between"><h2>Tonight around ${esc(DIVISION.trim())} for ${esc(name)}</h2><span class="meta">${rows.length} game${rows.length === 1 ? " that matters" : "s that matter"}</span></div>
    <div class="tiles">
      <div class="tile"><b>${p(clamp(field))}</b><small>${esc(name)}'s NCAA chance as tonight stands · was ${p(M.base.field)}</small></div>
      ${hasBye ? `<div class="tile"><b>${p(clamp(bye))}</b><small>${esc(conf)} bye (top ${whole(M.byes)}) chance · was ${p(M.base.bye)}</small></div>` : ""}
    </div>
    <div class="games">${rows.map(({ x, o, dF }) => {
      const chanceOf = (r) => (r.result === x.home ? o.p[0] : r.result === "tie" ? o.p[1] : o.p[2]);
      const done = Math.max(...o.p) === 1;          // finished: only what happened
      const res = x.if.filter((r) => (done ? chanceOf(r) === 1 : r.chance >= 0.02));
      return `<div class="kg">
        <div class="between"><span><b>${teamLink(x.away, nameOf(x.away))} at ${teamLink(x.home, nameOf(x.home))}</b>${o.label ? `<small class="meta"> · ${esc(o.label)}</small>` : ""}</span>
          <span>${d(dF)}<small class="meta"> NCAA now</small></span></div>
        ${o.score ? `<p class="meta" style="margin:0">${esc(o.score)}</p>` : ""}
        <div class="ifs">${res.map((r) => `<div class="if${hasBye ? "" : " two"}"><span>${r.result === "tie" ? "Tie" : esc(nameOf(r.result)) + (done ? " won" : " wins")} <small class="meta">${done ? "final" : pct(chanceOf(r)) + " likely"}</small></span>
            <span><b>${p(r.field)}</b><small>NCAA</small></span>${hasBye ? `<span><b>${r.bye == null ? "–" : p(r.bye)}</b><small>bye</small></span>` : ""}</div>`).join("")}</div></div>`;
    }).join("")}</div>
    <p class="note">Each game's result changes ${esc(name)}'s chances through the NCAA Power Index (strength of schedule, rivals for at-large bids)${hasBye ? ` and the ${esc(conf)} table` : ""}. The live win chances of every game weight those results, so the totals move as tonight's scores do. Games that would change the chances by less than about 3 points, or by too little to be sure of, are left out.</p>`;
}

// ---------- the league's scoreboard: today's games, live from each game's feed ----------
let board = null;
// Which league team a feed's team is: its name, id or abbreviation spelled as one of ours (teams.json's names
// and the names the app shows, the scoreboard's listed names), once both are tidied the same way (a ranking in
// front, "University", "College", "St." for State); null when we can't say for sure, including a tidied name
// two of our teams share. Never a guess from one shared word ("St." or "Maine" once matched the wrong game).
const tidyName = (s) => ` ${String(s || "").toLowerCase()} `.replace(/^\s*(#\s*[\d/ ]*|no\.\s*\d+\s)/, " ").replace(/\(.*?\)/g, " ")
  .replace(/\bstate\b|\bst\.(?=\s)/g, "st").replace(/\b(university|univ\.|college|col\.|the|of|suny)(?=\s)/g, " ")
  .replace(/[^a-z0-9]+/g, " ").trim();
let feedIndex = null, feedIndexOf = null;
function feedTeamId(t) {
  if (!t) return null;
  const key = `${!!TEAMS}|${board ? board.date : ""}`;
  if (feedIndexOf !== key || !feedIndex) {
    feedIndex = new Map(); feedIndexOf = key;
    const put = (name, id) => {
      const k = tidyName(name);
      if (!k || !id) return;
      feedIndex.set(k, feedIndex.has(k) && feedIndex.get(k) !== id ? null : id);   // two teams: neither
    };
    for (const x of (TEAMS && TEAMS.teams) || []) { put(x.team, x.slug); put(disp(x.team), x.slug); put(x.slug, x.slug); }
    for (const b of (board && board.games) || []) { put(b.home, b.home_id); put(b.away, b.away_id); put(b.home_team, b.home_id); put(b.away_team, b.away_id); }
  }
  for (const v of [t.Name, t.Id, t.Abbreviation]) { const id = feedIndex.get(tidyName(v)); if (id) return id; }
  return null;
}
// Is a feed the game between home and away (ids), and which way round? "straight": the feed's home team is the
// game's home team; "flipped": the other way; "other": the feed names a league team that isn't in this game.
// A feed whose teams we can't name (a school that spells itself its own way) is the game: LiveFeed has checked
// its date, and the folder is the host school's, which lists itself as home.
function feedSides(f, home, away) {
  const G = f && f.Game;
  if (!G) return "other";
  const h = feedTeamId(G.HomeTeam), v = feedTeamId(G.VisitingTeam);
  const ours = (x) => x === home || x === away;
  if ((h && !ours(h)) || (v && !ours(v))) return "other";
  if (h === away || v === home) return h === home || v === away ? "straight" : "flipped";
  return "straight";
}
// a game's score from its feed (the light one is enough): {home, away, period, started, done}, from the game's
// own side; null when the feed is another game (or there's none yet). A failed fetch keeps the last feed.
function lightScore(s, home, away) {
  const G = s.feed && s.feed.Game;
  if (!G) return null;
  const way = feedSides(s.feed, home, away);
  if (way === "other") return null;
  const hs = +(G.HomeTeam || {}).Score || 0, vs_ = +(G.VisitingTeam || {}).Score || 0;
  return { home: way === "straight" ? hs : vs_, away: way === "straight" ? vs_ : hs, period: G.Period,
           started: !!G.HasStarted, done: !!G.IsComplete || s.phase === "final" };
}

// one fetch of scoreboard.json however many panels ask for it at once
let boardLoading = null;
function getBoard() {
  return boardLoading || (boardLoading = fetch(`data/scoreboard.json?v=${(document.querySelector('meta[name="rdl-version"]') || {}).content || ""}`)
    .then((r) => r.json()).catch(() => { boardLoading = null; return null; }));
}
async function loadScoreboard() {
  const seq = renderSeq;
  board = await getBoard();
  await teamsLoading;                          // (team names for the rows and for reading the feeds)
  if (seq !== renderSeq) return;
  if (board && board.date === todayET() && board.games.length) watchBoard();
  renderBoard();
}

// Every game's score from its live feed (the small version without plays), through LiveFeed while the
// Scores page is on screen: one fetch per folder, paced by where each game is (live, soon, later, over).
function watchBoard() {
  if (!LF) return;
  const offs = [];
  for (const g of board.games) {
    if (!g.folder) continue;
    offs.push(LF.subscribe(g.folder, (s) => { const x = lightScore(s, g.home_id, g.away_id); if (x) g.live = x; soon(renderBoard); },
      { id: boardKey(g) + "|row", date: board.date, start: g.start || undefined, doubleheader: boardDH(g), full: false, every: 60000 }));
  }
  onLeave(() => offs.forEach((off) => off()));
}
// two of today's games in one folder: a doubleheader, told apart by start time
const boardDH = (g) => !!g.folder && board.games.filter((x) => x.folder === g.folder).length > 1;

// a scoreboard game's id: its game record's when both teams are in the league (a second game between the same
// two teams today gets -2, as the game records do), else one from the scoreboard's own id
function boardRecId(g) {
  const same = board.games.filter((x) => x.home_id === g.home_id && x.away_id === g.away_id);
  const n = same.indexOf(g);
  return `${board.date}-${g.home_id}-${g.away_id}${n > 0 ? "-" + (n + 1) : ""}`;
}
const boardKey = (g) => (g.home_id && g.away_id ? boardRecId(g) : "sb-" + g.id);
// its page: the game's address, else the old live view by the scoreboard's id (which still lands)
const boardHref = (g) => (g.home_id && g.away_id ? `#g/${encodeURIComponent(boardRecId(g))}` : "#live/" + encodeURIComponent(g.id));
const short = (n) => (n || "").replace(/^University of /, "").replace(/ (University|College)$/, "").replace(/ University /, " ");

// Today's games as rows: the scoreboard's (every league game with a listing today), plus the build team's own
// game from season.json when the scoreboard doesn't have it. Each: {key, href, home, away, names, start, time,
// site, live: {home, away, period, started, done} | null}
function todaysGames() {
  const t = todayET(), rows = [];
  for (const b of board && board.date === t ? board.games : []) {
    rows.push({ key: boardKey(b), href: boardHref(b), home: b.home_id || null, away: b.away_id || null, start: b.start || null,
      time: b.time || (b.start ? timeTxt(b.start) : ""), site: b.site ? short(b.site) : "", live: b.live || null,
      names: { home: b.home_team ? disp(b.home_team) : short(b.home), away: b.away_team ? disp(b.away_team) : short(b.away) } });
  }
  for (const g of S ? S.games.filter((x) => x.date === t && !x.tbd && x.status !== "postponed" && x.status !== "canceled") : []) {
    const rec = seasonRec(g);
    let row = rows.find((x) => x.key === rec.id);
    if (!row) {
      row = { key: rec.id, href: gameHref(g), home: rec.home, away: rec.away, start: rec.start_utc, time: rec.start_utc ? timeTxt(rec.start_utc) : "",
        site: "", live: null, names: { home: nameOf(rec.home), away: nameOf(rec.away) } };
      rows.push(row);
    }
    row.href = gameHref(g);
    // what the app already knows of it: the final, or its live card's feed (the full one), from the home side
    const homeUs = rec.home === focusId();
    if (g.final) row.live = { home: rec.final.home, away: rec.final.away, started: true, done: true };
    else if (live && live.game === g && live.walk && live.feed && live.feed.Game.HasStarted) {
      const st = live.walk.state;
      row.live = { home: homeUs ? st.us : st.them, away: homeUs ? st.them : st.us, period: st.period, started: true, done: !!(st.final || live.final) };
    }
  }
  return rows;
}
// one game as a row: its state or start time (Eastern), both teams (each a link to its page; the teams you
// follow starred, the perspective team in its color as well), the score, and a link to the game's page
const isOn = (x) => !!(x && x.started && !x.done);
function scoreRow(x) {
  const L = x.live, v = viewId();
  const team = (k) => {
    const id = x[k], name = x.names[k] || nameOf(id);
    const label = id && teamRow(id) ? teamLink(id, name) : esc(name);
    return `${id && id === v ? `<span class="c-team">${label}</span>` : label}${followMarkOf(id)}`;
  };
  const when = isOn(L) ? `<span class="c-live">Live</span>${L.period ? "<br>" + PER(L.period) : ""}` : L && L.done ? "Final" : x.time ? `${esc(x.time)} ET` : "Time TBA";
  const mine = (x.home && (x.home === v || ST.isFollowing(x.home))) || (x.away && (x.away === v || ST.isFollowing(x.away)));
  return `<div class="game${mine ? " is-followed" : ""}" data-game="${esc(x.key)}"><span class="d">${when}</span>
    <span class="o">${team("away")}<br>${team("home")}${x.site ? `<small>at ${esc(x.site)}</small>` : ""}</span>
    <span class="r">${L && L.started ? `${L.away}<br>${L.home}` : "–"}
      <a class="watch" href="${x.href}">${isOn(L) ? "Watch" : L && L.done ? "Recap" : "Win chances"}<span class="sr"> · ${esc(x.names.away || "")} at ${esc(x.names.home || "")}</span></a></span></div>`;
}
// a followed team's game (a team-file record) with its light-feed score, as a row
const recRow = (g, x) => ({ key: g.id, href: `#g/${encodeURIComponent(g.id)}`, home: g.home, away: g.away, start: g.start_utc,
  time: g.start_utc ? timeTxt(g.start_utc) : "", site: "", live: x, names: { home: nameOf(g.home), away: nameOf(g.away) } });

function renderBoard() {
  const el = $("#d3");
  if (!el) return;
  el.hidden = false;
  const rows = todaysGames();
  if (!rows.length) {
    el.innerHTML = `<h2>Today</h2><p class="empty">${board || S ? "No games today." : "Today's games aren't available right now."} Every team's schedule is under <a href="#teams">Teams</a>.</p>`;
    return;
  }
  // live games first, then those still to start (by start time), then the finished ones
  const rank = (x) => (isOn(x.live) ? 0 : x.live && x.live.done ? 2 : 1);
  const games = rows.map((x, i) => ({ x, i })).sort((a, b) => rank(a.x) - rank(b.x) ||
    (a.x.start || "9").localeCompare(b.x.start || "9") || a.i - b.i).map((r) => r.x);
  const nLive = games.filter((x) => isOn(x.live)).length;
  el.innerHTML = `<div class="between"><h2>${esc(DIVISION)}women's hockey today</h2><span class="meta">${games.length} game${games.length === 1 ? "" : "s"}${nLive ? ` · ${nLive} live` : ""}</span></div>
    <div class="games">${games.map(scoreRow).join("")}</div>
    <p class="note">Every ${esc(DIVISION_NAME)}women's game today, scores straight from each game's official feed. Times are Eastern (ET). Tap Watch for live win chances, shots and goals.</p>`;
}
