"use strict";
// My teams (each followed team: live, next, last; the main team's live card, where it stands, tonight around the
// league) and Scores (every game today, live first). Loaded after app.js, whose helpers and state it shares.

// ---------- My teams ----------
// No teams yet: an invitation to follow some (the team picker, teams.js); on My teams, a pointer to today's scores.
function followPrompt(home) {
  return `<section class="panel" id="followprompt"><div class="between"><h2>Follow a team</h2>
      <button type="button" class="followbtn" data-picker aria-haspopup="dialog"><span aria-hidden="true">☆</span> Choose teams</button></div>
    <p class="meta">Your teams' games, live scores and win chances come first under My teams.</p>
    ${home ? `<a class="more" href="#scores">Just browsing? See today's scores</a>` : ""}</section>`;
}
// a phone that used the one-team app now follows that team (store.js): say so once (seen when first shown, so it
// stays this visit only; Got it hides it).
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
    if (S && id === focusId() && id === viewId()) {
      // the build team as the main team: its live card, where it stands, tonight, what's next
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
  const P = boardPart(t), b = P ? P.games.find((x) => x.home_id && x.away_id && boardRecId(x) === now.id) : null;
  const folder = (b && b.folder) || now.folder;
  if (!folder) return;
  const off = LF.subscribe(folder, (s) => {
    const x = lightScore(s, now.home, now.away);
    if (x) cardState[now.id] = x;
    draw();
  }, { id: now.id + "|card", date: t, start: now.start_utc || (b && b.start) || undefined, doubleheader: todays.length > 1, full: false, every: 15000 });
  onLeave(off);
}
const cardState = {};          // today's games on My teams' cards: their score from the light feed, by game id

// ---------- Scores ----------
function renderScores(add) {
  const f = ST.follows();
  if (!f.length) add(followPrompt(false));
  // just followed the first teams from that prompt (teams.js): one line where it was, pointing to them
  else if (promptDone) add(`<p class="pg" id="followdone"><a class="more" href="#home">Your teams are on My teams</a></p>`);
  // the build team's game today (or a replay): its full live card first, when it's one of the phone's teams (it's
  // also a row in the list below), or when they came by the old front page's address (#today, a goal-alert tap:
  // app.js todayTab, which also lands a phone following nobody here; renderFirstScores leaves it out otherwise)
  const fg = focusGame();
  const theirs = fg && (f.includes(focusId()) || f.includes(slugOf(fg.team || fg.opponent)) || fromToday());
  if (DEMO || (fg && fg.date === todayET() && theirs)) { add(`<section class="panel" id="live"></section>`); renderLive(); }
  add(`<section class="panel" id="d3"><p class="empty">Loading today's games…</p></section>`);
  loadScoreboard();
}

// ---------- Today: a quick look at where the team stands ----------
// "1 goal", "2 goals", "0 assists"
const plural = (n, one, many = one + "s") => `${whole(n)} ${whole(n) === 1 ? one : many}`;
function renderSnapshot() {
  const el = $("#snapshot");
  const R = S.standings, N = S.ncaa;
  const row = R && R.table.find((r) => isPersp(r.team));
  const place = R ? R.table.findIndex((r) => isPersp(r.team)) + 1 : 0;
  const nc = N && N.table.find((r) => isPersp(r.team));
  const p = S.players[player] || {}, pname = (S.roster[player] || "#" + player).replace(/^\w\.\s*/, "");
  const ord = (n) => n + (["th", "st", "nd", "rd"][(n % 100 - 20) % 10] || ["th", "st", "nd", "rd"][n % 100] || "th");
  el.innerHTML = `<div class="tiles">
      ${row ? `<a class="tile" href="#standings/${focusConf() ? esc(slugOf(focusConf())) : "conf"}"><b>${ord(place)}</b><small>${esc(focusConf() || "Conference")} now · ${plural(row.points, "pt")} · ${chanceTxt(row.top2)} top 2</small></a>` : ""}
      ${nc ? `<a class="tile" href="#standings/ncaa"><b>${chanceTxt(nc.field)}</b><small>to make the NCAA field</small></a>` : ""}
      <a class="tile" href="#t/${esc(focusId())}/players"><b>${plural((p.g ?? 0) + (p.a ?? 0), "pt")}</b><small>${esc(nameCase(pname))}: ${plural(p.g ?? 0, "goal")}, ${plural(p.a ?? 0, "assist")}</small></a>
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

// ---------- tonight around the league: games that move a team's chances, followed live ----------
// The simulations give a team's NCAA (and top-2 or bye) chance after each result of each game; tonight's live win
// chances weight them: base + sum over games of (live-weighted - average). The main team's panel (#around) reads
// season.json's what_matters (names); another team's (.around) data/matters/<id>.json (ids, bye for top 2).
let around = null;             // the main team's panel while it's on screen (game.js redraws it with the live card)
const AROUND_MIN = 0.005;      // a floor under the pipeline's own: "clear" games already move the chance by 3 points or more
const AROUND_SMALL = 0.02;     // a smaller effect worth showing beside the team's own game: 2 points or more
// simulated chances as the panels show them: whole points (6,000 simulated seasons are good to about ±1 point)
const chanceTxt = (x) => (x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");

// A panel's games from soon[]: the team's own and the clear ones, none whose every result shows the same chances
// (keys: those shown). Beside its own game alone, the one or two biggest others, marked small (not added in), if
// real: 2 points or more, not unsure (sure: false), and one way, the tie between the wins (33/30/33 is noise).
function aroundGames(soon, today, keys) {
  const flat = (x) => keys.every((k) => new Set(x.if.map((r) => (r[k] == null ? "–" : chanceTxt(r[k])))).size <= 1);
  const ok = (x) => x && x.date === today && Array.isArray(x.if) && x.if.length && !flat(x);
  const main = soon.filter((x) => ok(x) && (x.own || (x.clear && x.swing >= AROUND_MIN)));
  if (!main.length || main.some((x) => !x.own)) return main;
  const oneWay = (x) => keys.some((k) => {
    const v = (r) => (x.if.find((o) => o.result === r) || {})[k], h = v(x.home), a = v(x.away), t = v("tie");
    return h != null && a != null && chanceTxt(h) !== chanceTxt(a) && (t == null || (t - h) * (t - a) <= 0);
  });
  const extra = soon.filter((x) => ok(x) && !x.own && !main.includes(x) && x.swing >= AROUND_SMALL && x.sure !== false && oneWay(x))
    .sort((a, b) => b.swing - a.swing).slice(0, 2).map((x) => ({ ...x, small: true }));
  return main.concat(extra);
}
// the panel's header count: "1 game that matters · 2 smaller"
function aroundCount(rows) {
  const n = rows.filter((r) => !r.x.small).length, m = rows.length - n;
  return `${n} game${n === 1 ? " that matters" : "s that matter"}${m ? ` · ${m} smaller` : ""}`;
}

// the main team's panel. Its "was" numbers are the ones its snapshot tiles above show (the NCAA table's and the
// conference race's); the simulations' own base when those aren't there
async function startAround() {
  const seq = renderSeq;
  around = null;
  const M = S.ncaa && S.ncaa.what_matters;
  if (!M || !M.soon) return;
  const games = aroundGames(M.soon, todayET(), ["field", "top2"]);
  if (!games.length) return;
  if (!board) board = await getBoard();
  if (seq !== renderSeq || !$("#around")) return;
  const nc = (S.ncaa.table || []).find((r) => isPersp(r.team)), sr = S.standings && (S.standings.table || []).find((r) => isPersp(r.team));
  const name = persp.name;
  around = { games, name, title: "", el: () => $("#around"), match: boardGame, nm: disp, link: (t) => tlink(t),
    keys: [["field", nc && nc.field != null ? nc.field : M.base.field, `${name}'s NCAA chance as tonight stands`, "NCAA"],
           ["top2", sr && sr.top2 != null ? sr.top2 : M.base.top2, `${focusConf() || "Conference"} top-2 chance`, "top 2"]] };
  const st = around;
  followAround(st, () => { if (around === st) around = null; });
}
const renderAround = () => around && drawAround(around);
// any other followed team's panel, under its card
const aroundEl = (id) => document.querySelector(`#app .around[data-around="${CSS.escape(id)}"]`);
async function startAroundFor(id, seq) {
  const M = await loadMatters(id);
  if (seq !== renderSeq || !M || !Array.isArray(M.soon) || !M.base) return;
  const bye = M.byes > 0 && M.base.bye != null;
  const games = aroundGames(M.soon.filter(Boolean), todayET(), bye ? ["field", "bye"] : ["field"]);
  if (!games.length) return;
  if (!board) board = await getBoard();
  await teamsLoading;
  if (seq !== renderSeq || !aroundEl(id)) return;
  const name = nameOf(id);
  followAround({ games, name, title: " for " + name, el: () => aroundEl(id), match: boardGameOf, nm: nameOf, link: (t) => teamLink(t, nameOf(t)),
    keys: [["field", M.base.field, `${name}'s NCAA chance as tonight stands`, "NCAA"]]
      .concat(bye ? [["bye", M.base.bye, `${M.conference || "Conference"} bye (top ${whole(M.byes)}) chance`, "bye"]] : []) }, () => {});
}
// a panel's games, each from its feed (LiveFeed, while on screen): the small feed every 15 s, the plays on a goal
// or a new period and once a minute. The main team's own game comes from its live card.
function followAround(st, stop) {
  st.feeds = {}; st.on = true;
  const offs = [];
  for (const x of st.games) {
    const b = !(x.own && st === around) && st.match(x);
    if (!b || !b.folder || !LF) continue;
    offs.push(LF.subscribe(b.folder, (s) => { if (st.on) { st.feeds[b.folder] = s.feed; soon(() => drawAround(st)); } },
      { id: boardKey(b) + "|around", date: partOf(b).date, start: b.start || undefined, doubleheader: boardDH(b), full: "changes", every: 15000 }));
  }
  onLeave(() => { st.on = false; offs.forEach((off) => off()); stop(); });
  try { drawAround(st); } catch (e) { console.error(e); }
}
// draw once at the end of this moment, however many feeds answered in it
const soonQ = new Set();
function soon(fn) {
  if (!soonQ.size) setTimeout(() => { const fs = [...soonQ]; soonQ.clear(); for (const f of fs) { try { f(); } catch (e) { console.error(e); } } }, 0);
  soonQ.add(fn);
}

// today's scoreboard game between a matters game's two teams: by names (the main team's), by ids (the others')
function boardGame(x) {
  const P = boardPart(todayET());
  return (P && P.games.find((b) => new Set([b.home_team, b.away_team]).size === 2 &&
    [b.home_team, b.away_team].includes(x.home) && [b.home_team, b.away_team].includes(x.away))) || null;
}
function boardGameOf(x) {
  const P = boardPart(todayET());
  return (P && P.games.find((b) => b.home_id && b.away_id && b.home_id !== b.away_id &&
    [b.home_id, b.away_id].includes(x.home) && [b.home_id, b.away_id].includes(x.away))) || null;
}

// [P(home wins), P(tie), P(away wins)] for one of a panel's games, live if it's on, with a label and the score
function aroundOdds(st, x) {
  if (x.own && st === around) {          // the main team's own game: as its live card says
    const g = focusGame();
    if (!g || g.date !== todayET()) return null;
    let p, label = "not started";
    if (g.final) {
      p = g.final.us > g.final.them ? [1, 0, 0] : g.final.us < g.final.them ? [0, 0, 1] : [0, 1, 0];
      label = `Final ${g.final.us}–${g.final.them}`;
    } else if (live && live.walk && live.game === g && live.feed.Game.HasStarted) {
      const { st: w } = liveNow();
      p = O.prob(livePre(g, live.feed), w);
      label = w.final ? `Final ${w.us}–${w.them}` : `${w.us}–${w.them} · ${liveClock(live.feed, w)}`;
    } else p = pregame(g);
    return { p: isPersp(x.home) ? p : [p[2], p[1], p[0]], label, score: "" };      // p is the team's view: home/away order
  }
  const b = st.match(x), L = boardLive(b, b && b.folder && st.feeds[b.folder]);
  if (L) {               // L.p is the board's home team's view
    const s = b.home_team === x.home || b.home_id === x.home;
    return { p: s ? L.p : [L.p[2], L.p[1], L.p[0]], label: L.label,
      score: L.on ? `${st.nm(x.away)} ${s ? L.as_ : L.hs}, ${st.nm(x.home)} ${s ? L.hs : L.as_}` : "" };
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
  const on = !!(f && f.Game.HasStarted && way !== "other" && (LF && LF.feedDate ? LF.feedDate(f) : feedDate(f)) === partOf(b).date);
  if (on) {
    const w = O.walk(f, null, b.pre, { side: way === "straight" ? "HomeTeam" : "VisitingTeam", playoff: !!b.playoff });
    let st = w.state;
    if (f.Game.IsComplete) st.final = true;
    st = O.headerClock(f, st, !!b.playoff);     // the header's clock, only when it can be trusted
    p = O.prob(b.pre, st); hs = st.us; as_ = st.them;
    label = st.final ? "Final" : clockWords(st.period, st.left);
  }
  return { p, label, hs, as_, on };
}

// one panel: st {el(), name, title, games, feeds, keys: [[key, was, tile words, column], ...], nm, link}
function drawAround(st) {
  const el = st.el();
  if (!el || !st.on) return;
  const p = chanceTxt, tot = st.keys.map((k) => k[1]), rows = [];
  for (const x of st.games) {
    const o = aroundOdds(st, x);
    if (!o) continue;
    const pr = { [x.home]: o.p[0], tie: o.p[1], [x.away]: o.p[2] };
    const sum = (f) => x.if.reduce((s, r) => s + f(r), 0);
    const now = (k) => sum((r) => (pr[r.result] ?? 0) * (r[k] ?? 0)) / Math.max(1e-9, sum((r) => pr[r.result] ?? 0));
    const avg = (k) => sum((r) => (r.chance || 0) * (r[k] ?? 0)) / Math.max(1e-9, sum((r) => r.chance || 0));
    if (!x.small) st.keys.forEach(([k], i) => { tot[i] += now(k) - avg(k); });       // smaller effects: shown, not added
    rows.push({ x, o, dF: now("field") - avg("field") });
  }
  el.hidden = !rows.length;              // nothing tonight we can put odds on: no empty panel
  if (rows.length) {
    rows.sort((a, b) => (b.x.own - a.x.own) || (!!a.x.small - !!b.x.small) || Math.abs(b.dF) - Math.abs(a.dF));
    const d = (v) => { const n = Math.round(v * 100); return n ? `<small class="${n > 0 ? "up" : "down"}">${n > 0 ? "+" : ""}${n}</small>` : ""; };   // no change: say nothing
    el.dataset.name = st.name;
    el.innerHTML = `<div class="between"><h2>Tonight around ${esc(DIVISION.trim() + st.title)}</h2><span class="meta">${aroundCount(rows)}</span></div>
    <div class="tiles">${st.keys.map(([, was, words], i) => `<div class="tile"><b>${p(Math.min(1, Math.max(0, tot[i])))}</b><small>${esc(words)} · was ${p(was)}</small></div>`).join("")}</div>
    <div class="games">${rows.map(({ x, o, dF }) => {
      const odds = (r) => (r.result === x.home ? o.p[0] : r.result === "tie" ? o.p[1] : o.p[2]);
      const done = Math.max(...o.p) === 1;          // finished: only what happened
      return `<div class="kg${x.small ? " small" : ""}">
        <div class="between"><span><b>${st.link(x.away)} at ${st.link(x.home)}</b>${o.label ? `<small class="meta"> · ${esc(o.label)}</small>` : ""}</span>
          ${x.small ? `<span class="pill">Smaller effect</span>` : `<span>${d(dF)}<small class="meta"> NCAA now</small></span>`}</div>
        ${o.score ? `<p class="meta" style="margin:0">${esc(o.score)}</p>` : ""}
        <div class="ifs">${x.if.filter((r) => (done ? odds(r) === 1 : r.chance >= 0.02)).map((r) => `<div class="if${st.keys.length > 1 ? "" : " two"}"><span>${r.result === "tie" ? "Tie" : esc(st.nm(r.result)) + (done ? " won" : " wins")} <small class="meta">${done ? "final" : pct(odds(r)) + " likely"}</small></span>
          ${st.keys.map(([k, , , col]) => `<span><b>${r[k] == null ? "–" : p(r[k])}</b><small>${col}</small></span>`).join("")}</div>`).join("")}</div></div>`;
    }).join("")}</div>`;
  }
  // one explainer for all the panels, under the first on screen
  document.querySelectorAll("#app .aroundnote").forEach((n) => n.remove());
  const ps = [...document.querySelectorAll("#app #around, #app .around")].filter((x) => !x.hidden);
  if (ps.length) ps[0].insertAdjacentHTML("beforeend", `<p class="note aroundnote">Each result moves ${esc(ps[0].dataset.name)}'s chances, and the totals follow tonight's live scores; games that move them by less than about 3 points are left out${ps.some((x) => x.querySelector(".kg.small")) ? ", except those marked Smaller effect, which aren't added in" : ""}.</p>`);
}

// ---------- the league's scoreboard: today's games, live from each game's feed ----------
let board = null;
// Which league team a feed's team is: its name, id or abbreviation spelled as one of ours (teams.json's, the
// app's, the scoreboard's), both tidied alike (no ranking, "University", "College"; "St." for State); null when
// unsure, or two teams share the tidied name. Never a guess from one shared word ("St.", "Maine").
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
    for (const P of board ? [board, board.prev, board.next] : []) for (const b of (P && P.games) || []) { put(b.home, b.home_id); put(b.away, b.away_id); put(b.home_team, b.home_id); put(b.away_team, b.away_id); }
  }
  for (const v of [t.Name, t.Id, t.Abbreviation]) { const id = feedIndex.get(tidyName(v)); if (id) return id; }
  return null;
}
// Is a feed the game between home and away (ids), and which way round: "straight", "flipped", or "other" (it names
// a league team not in this game). Teams we can't name don't count against it (LiveFeed checked its date; the
// folder is the host's). The board names one team only (the other null): the named one in the feed is enough.
function feedSides(f, home, away) {
  const G = f && f.Game;
  if (!G) return "other";
  const h = feedTeamId(G.HomeTeam), v = feedTeamId(G.VisitingTeam), one = !(home && away) && (home || away);
  const ours = (x) => x === home || x === away || (!!one && (h === one || v === one));
  if ((h && !ours(h)) || (v && !ours(v))) return "other";
  if ((h && h === away) || (v && v === home)) return (h && h === home) || (v && v === away) ? "straight" : "flipped";
  return "straight";
}
// a game's score from its feed (light is enough), its own way round: {home, away, period, clock, started, done};
// null when the feed is another game's or there's none yet
function lightScore(s, home, away) {
  const G = s.feed && s.feed.Game;
  if (!G) return null;
  const way = feedSides(s.feed, home, away);
  if (way === "other") return null;
  const hs = +(G.HomeTeam || {}).Score || 0, vs_ = +(G.VisitingTeam || {}).Score || 0;
  const c = LF && LF.clockOf ? LF.clockOf(s.feed) : null;
  return { home: way === "straight" ? hs : vs_, away: way === "straight" ? vs_ : hs, period: G.Period,
           clock: c ? clockWords(c.period, c.left, c.ended) : "", started: !!G.HasStarted, done: !!G.IsComplete || s.phase === "final" };
}

// one fetch of scoreboard.json however many ask at once; null when it can't be had (the next ask tries again).
// fresh: past every cache (Try again).
let boardLoading = null, boardFailed = false;
function getBoard(fresh) {
  if (fresh) boardLoading = null;
  const v = (document.querySelector('meta[name="rdl-version"]') || {}).content || "";
  return boardLoading || (boardLoading = fetch(`data/scoreboard.json?v=${v}${fresh ? "&r=" + Date.now() : ""}`, fresh ? { cache: "reload" } : undefined)
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
    .then((b) => { if (!b || typeof b.date !== "string" || !Array.isArray(b.games)) throw new Error("not a scoreboard"); boardFailed = false; return b; })
    .catch(() => { boardLoading = null; boardFailed = true; return null; }));
}
// a date some days on ("YYYY-MM-DD", n may be negative)
const dayShift = (d, n) => { const t = new Date(d + "T12:00:00Z"); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
// the scoreboard's list for one date {date, games, listing}, or null: it holds its day, the day before (finals for
// the morning after) and the day after (today's, after midnight until the next build)
function boardPart(date) {
  if (!board) return null;
  for (const p of [board, board.prev, board.next]) if (p && p.date === date && Array.isArray(p.games)) return p;
  return null;
}
// the list a scoreboard game is in
const partOf = (g) => [board, board && board.prev, board && board.next].find((p) => p && Array.isArray(p.games) && p.games.includes(g)) || board;

let scoresDay = "today";       // the day Scores shows: "today", or "prev" (yesterday's finals) while that's picked
let boardOffs = [];            // the rows' feed listeners for the day on screen
let teamsToday = [];           // no scoreboard for today: the followed teams' files, for their games
// fresh: Try again (past every cache, the day picked kept); else a new visit to Scores, on today
async function loadScoreboard(fresh) {
  const seq = renderSeq;
  if (!fresh) scoresDay = "today";
  board = await getBoard(fresh);
  await teamsLoading;                          // (team names for the rows and for reading the feeds)
  teamsToday = boardPart(todayET()) ? [] : (await Promise.all(ST.follows().map(loadTeam))).filter(Boolean);
  if (seq !== renderSeq) return;
  watchBoard();
  renderBoard();
  if (fresh && $("#d3 h2")) $("#d3 h2").focus();          // Try again: keyboard and screen readers keep their place
}
// Try again (the scoreboard didn't load or is from another day), and the Yesterday / Today switch
document.addEventListener("click", (e) => {
  const t = e.target.closest && e.target.closest("#d3 [data-board-retry], #d3 [data-scores-day]");
  if (!t) return;
  e.preventDefault();
  if (t.hasAttribute("data-board-retry")) {
    const el = $("#d3");
    if (el) el.innerHTML = `<p class="empty" role="status">Loading today's games…</p>`;
    loadScoreboard(true);
    return;
  }
  if (t.dataset.scoresDay === scoresDay) return;
  scoresDay = t.dataset.scoresDay;
  watchBoard();
  renderBoard();
  const b = $(`#d3 [data-scores-day="${scoresDay}"]`);
  if (b) b.focus();
});
document.addEventListener("keydown", (e) => {          // the switch's links act as buttons: Space presses them too
  if (e.key === " " && e.target.closest && e.target.closest("#d3 [data-scores-day]")) { e.preventDefault(); e.target.click(); }
});

// Every game's score from its small feed, through LiveFeed while Scores is on screen: every 15 s while it's on,
// 30 s between periods, slower before, none once over. Only the day on screen; none for a game with its final.
function watchBoard() {
  boardOffs.forEach((off) => off());
  boardOffs = [];
  if (!LF || !board || !$("#d3")) return;
  const t = todayET(), part = boardPart(scoresDay === "prev" ? dayShift(t, -1) : t);
  if (!part) return;
  const offs = (boardOffs = []);
  for (const g of part.games) {
    if (!g.folder || g.final) continue;
    offs.push(LF.subscribe(g.folder, (s) => { const x = lightScore(s, g.home_id, g.away_id); if (x) g.live = x; soon(renderBoard); },
      { id: boardKey(g) + "|row", date: part.date, start: g.start || undefined, doubleheader: boardDH(g), full: false, every: 15000 }));
  }
  onLeave(() => { if (boardOffs === offs) { offs.forEach((off) => off()); boardOffs = []; } });
}
// two of the day's games in one folder: a doubleheader, told apart by start time
const boardDH = (g) => !!g.folder && partOf(g).games.filter((x) => x.folder === g.folder).length > 1;

// a scoreboard game's id: its record's (rec); on an older board, worked out as the records do (a second game of
// the same two teams that day gets -2); with a team outside the league, from the scoreboard's own id
function boardRecId(g) {
  if (g.rec) return g.rec;
  const P = partOf(g), same = P.games.filter((x) => x.home_id === g.home_id && x.away_id === g.away_id);
  const n = same.indexOf(g);
  return `${P.date}-${g.home_id}-${g.away_id}${n > 0 ? "-" + (n + 1) : ""}`;
}
const boardKey = (g) => (g.home_id && g.away_id ? boardRecId(g) : "sb-" + g.id);
// its page: the game's address, else the old live view by the scoreboard's id (which still lands)
const boardHref = (g) => (g.home_id && g.away_id ? `#g/${encodeURIComponent(boardRecId(g))}` : "#live/" + encodeURIComponent(g.id));
const short = (n) => (n || "").replace(/^University of /, "").replace(/ (University|College)$/, "").replace(/ University /, " ");

// where a game's clock stands, as the live card and game page say it: "End 2nd", "2nd · 12:34 left", or the period
const clockWords = (period, left, ended) => (!period ? "" : ended || left <= 0 && left != null ? `End ${PER(period)}` : left != null ? `${PER(period)} · ${mmss(left)} left` : PER(period));
// the same from a feed's header and newest play (LiveFeed.clockOf, as every row reads it); else the period only
const liveClock = (f, st) => { const c = LF && LF.clockOf ? LF.clockOf(f) : null; return c ? clockWords(c.period, c.left, c.ended) : PER(st.period); };

// One day's games as rows: the scoreboard's (every league game, and those with teams outside it), the build team's
// from season.json, and with no scoreboard, the followed teams' from their files. Each: {key, href, home, away,
// names, start, time, site, nofeed, link, past, live: {home, away, period, clock, started, done} | null}
const finalOf = (f) => f && { home: f.home, away: f.away, started: true, done: true };
function dayGames(date) {
  const part = boardPart(date), rows = [], past = date < todayET();
  for (const b of part ? part.games : []) {
    rows.push({ key: boardKey(b), href: boardHref(b), home: b.home_id || null, away: b.away_id || null, start: b.start || null,
      time: b.time || (b.start ? timeTxt(b.start) : ""), site: b.site ? short(b.site) : "", nofeed: !b.folder, link: b.folder ? "" : b.link || "",
      live: finalOf(b.final) || b.live || null, past,
      names: { home: b.home_team ? disp(b.home_team) : short(b.home), away: b.away_team ? disp(b.away_team) : short(b.away) } });
  }
  const ok = (x) => x.date === date && !x.tbd && x.status !== "postponed" && x.status !== "canceled";
  for (const T of part ? [] : teamsToday) for (const g of (T.games || []).filter(ok)) {
    if (!rows.some((x) => x.key === g.id)) rows.push({ ...recRow(g, finalOf(g.final) || cardState[g.id] || null), nofeed: !g.folder, past });
  }
  for (const g of S ? S.games.filter(ok) : []) {
    const rec = seasonRec(g);
    let row = rows.find((x) => x.key === rec.id);
    if (!row) rows.push(row = { ...recRow(rec, null), nofeed: !g.folder, past });
    row.href = gameHref(g);
    row.nofeed = row.nofeed && !g.folder;
    // what the app already knows of it: the final, or its live card's feed (the full one), from the home side
    const homeUs = rec.home === focusId();
    if (g.final) row.live = finalOf(rec.final);
    else if (live && live.game === g && live.walk && live.feed && live.feed.Game.HasStarted) {
      const st = live.walk.state;
      row.live = { home: homeUs ? st.us : st.them, away: homeUs ? st.them : st.us, period: st.period, started: true, done: !!(st.final || live.final),
        clock: liveClock(live.feed, st) };
    }
  }
  return rows;
}
// one game as a row: its state or start time (Eastern), both teams (each a link to its page; the teams you
// follow starred, the perspective team in its color as well), the score, and a link to the game's page. A game
// whose school runs no live stats we can read says so (with the school's own live stats page when it has one); a
// past day's game with no score yet says that, never a start time.
const isOn = (x) => !!(x && x.started && !x.done);
function scoreRow(x) {
  const L = x.live, v = viewId();
  const team = (k) => {
    const id = x[k], name = x.names[k] || nameOf(id);
    const label = id && teamRow(id) ? teamLink(id, name) : esc(name);
    return `${id && id === v ? `<span class="c-team">${label}</span>` : label}${followMarkOf(id)}`;
  };
  const clock = isOn(L) ? L.clock || (L.period ? PER(L.period) : "") : "", over = L && L.done, gone = x.past && !over;
  const when = gone ? "No score yet" : isOn(L) ? `<span class="c-live">Live</span>${clock ? "<br>" + esc(clock) : ""}` : over ? "Final" : x.time ? `${esc(x.time)} ET` : "Time TBA";
  const mine = (x.home && (x.home === v || ST.isFollowing(x.home))) || (x.away && (x.away === v || ST.isFollowing(x.away)));
  const nofeed = x.nofeed && !over && !gone ? (/^https:\/\//.test(x.link || "") && !/\.xml($|\?)/i.test(x.link)
    ? `<small class="nofeed">No live score here. <a href="${esc(x.link)}" target="_blank" rel="noopener">Live stats on the school's site<span class="sr"> (opens another site)</span></a></small>`
    : `<small class="nofeed">No live stats for this game: the score comes with the final.</small>`) : "";
  return `<div class="game${mine ? " is-followed" : ""}" data-game="${esc(x.key)}"><span class="d">${when}</span>
    <span class="o">${team("away")}<br>${team("home")}${x.site ? `<small>at ${esc(x.site)}</small>` : ""}${nofeed}</span>
    <span class="r">${L && L.started ? `${L.away}<br>${L.home}` : "–"}
      <a class="watch" href="${x.href}">${gone ? "Game page" : isOn(L) ? "Watch" : over ? "Recap" : "Win chances"}<span class="sr"> · ${esc(x.names.away || "")} at ${esc(x.names.home || "")}</span></a></span></div>`;
}
// a followed team's game (a team-file record) with its light-feed score, as a row
const recRow = (g, x) => ({ key: g.id, href: `#g/${encodeURIComponent(g.id)}`, home: g.home, away: g.away, start: g.start_utc,
  time: g.start_utc ? timeTxt(g.start_utc) : "", site: "", live: x, names: { home: nameOf(g.home), away: nameOf(g.away) } });

// Scores: today's games (or yesterday's, picked with the switch while the scoreboard has them). It tells apart
// a day with no games, a scoreboard that didn't load and one from another day (then: what it knows, a true
// message and Try again). Live games first, then those still to start (by start time), then the finished ones.
function renderBoard() {
  const el = $("#d3");
  if (!el) return;
  el.hidden = false;
  const t = todayET(), y = dayShift(t, -1);
  const today = boardPart(t), prev = boardPart(y);
  const showPrev = scoresDay === "prev" && !!prev;
  const date = showPrev ? y : t, part = showPrev ? prev : today;
  const rows = dayGames(date);
  const label = showPrev ? "yesterday" : "today";
  const sw = prev && prev.games.length ? `<nav class="seg" aria-label="Which day">${[["prev", "Yesterday"], ["today", "Today"]].map(([k, name]) =>
    `<a href="#scores" role="button" data-scores-day="${k}" aria-pressed="${(k === "prev") === showPrev}"${(k === "prev") === showPrev ? ' class="on"' : ""}>${name}</a>`).join("")}</nav>` : "";
  const head = `<div class="between"><h2 tabindex="-1">${esc(DIVISION)}women's hockey ${label}</h2>${rows.length ? `<span class="meta">${rows.length} game${rows.length === 1 ? "" : "s"}${rows.filter((x) => isOn(x.live)).length ? ` · ${rows.filter((x) => isOn(x.live)).length} live` : ""}</span>` : ""}</div>${sw}`;
  // the scoreboard has no list for today: say why, and offer to look again
  const missing = !part ? `<p class="empty" role="status">${!board ? "Today's full scoreboard isn't available right now." : "Today's games haven't loaded yet."}
      ${rows.length ? "Here's what this app already knows." : ""} <button type="button" data-board-retry>Try again</button></p>` : "";
  // a redraw (every feed's news) keeps the keyboard's place: the heading or the day switch
  const a = document.activeElement, keep = a && el.contains(a) && (a.tagName === "H2" ? "h2" : a.dataset.scoresDay ? `[data-scores-day="${a.dataset.scoresDay}"]` : "");
  const rank = (x) => (isOn(x.live) ? 0 : (x.live && x.live.done) || x.past ? 2 : 1);
  const games = rows.map((x, i) => ({ x, i })).sort((a, b) => rank(a.x) - rank(b.x) ||
    (a.x.start || "9").localeCompare(b.x.start || "9") || a.i - b.i).map((r) => r.x);
  const partial = part && part.listing === false ? `<p class="note">The list of games with live stats didn't load at the last update, so some live scores may not show.</p>` : "";
  el.innerHTML = head + (!rows.length ? missing || `<p class="empty">No games ${label}. Every team's schedule is under <a href="#teams">Teams</a>.</p>` : `${missing}
    <div class="games">${games.map(scoreRow).join("")}</div>${partial}
    <p class="note">${part ? `Every ${esc(DIVISION_NAME)}women's game ${label}, with scores straight from each game's official live stats where the school has them.` : ""} Times are Eastern (ET). Each game's button opens its page: Watch while it's on, Win chances before it starts, Recap once it's over.</p>`);
  if (keep && el.querySelector(keep)) el.querySelector(keep).focus();
}
