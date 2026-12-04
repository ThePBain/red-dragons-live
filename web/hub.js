"use strict";
// Each team's page, #t/<id>[/schedule|players|stats|race]: any team in the league, from data/teams/<id>.json
// (its games as neutral records, roster, season totals and each player's line in every box score, conference
// table, NCAA outlook, and the next opponent's scouting card from that team's own file). The build's own team
// (season.json) adds what only it has, matched to its games by game id: the live card, its player card's live
// line, replays and ice time. Every section shows only when its data exists.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

// How each conference's points and automatic bid are known comes from its data/conferences/<id>.json (rules with
// a status and link, labels, automatic_bid), fetched for the Standings section (confTable, hubRace). Without
// that file the table says only what the team file shows: points where it has them, records where it doesn't.

// ---------- player (the build's team: per-game lines) ----------
// a player shown because a link named them (#t/<team>/players/<n>): highlighted for this view, never saved as
// your pick (only tapping a chip saves one)
let linkedPlayer = null;
// the team's points leader (goals + assists, then goals): the default player until you pick one
function topScorer() {
  const nums = Object.keys(S.players || {});
  return nums.sort((a, b) => ((S.players[b].g || 0) + (S.players[b].a || 0)) - ((S.players[a].g || 0) + (S.players[a].a || 0))
    || (S.players[b].g || 0) - (S.players[a].g || 0))[0] || null;
}
function renderPlayer() {
  const el = $("#player");
  if (!el) return;
  if (typeof syncFocusSub === "function") syncFocusSub();      // the player card follows the build team's game live
  const nums = Object.keys(S.players).sort((a, b) => +a - +b);
  if (!S.players[player]) player = topScorer() || nums[0];
  const pick = linkedPlayer && S.players[linkedPlayer] ? linkedPlayer : player;      // the one shown
  const p = S.players[pick] || {}, name = S.roster[pick] || "#" + pick;
  // logged games
  const logged = S.games.filter((g) => g.video && g.video.tags && g.video.tags[pick] && g.video.tags[pick].summary);
  const tsum = (k) => logged.reduce((n, g) => n + (g.video.tags[pick].summary[k] || 0), 0);
  const toi = logged.length ? tsum("toi") / logged.length : null;
  const est = S.est_toi && S.est_toi[pick] && S.est_toi[pick].goals ? S.est_toi[pick] : null;
  const poss = logged.length ? logged.reduce((n, g) => n + ((g.video.tags[pick].summary.possession || {}).time || 0), 0) / logged.length : null;
  // live line
  let liveLine = "";
  if (live && live.walk && live.feed.Game.HasStarted) {
    const side = perspSide(live.feed);
    const sk = ((((live.feed.Stats || {})[side] || {}).PlayerGroups || {}).Skaters || {}).Values || [];   // (your scoring has no box score)
    const row = sk.find((r) => r.Uni === pick);
    const done = live.walk.state.final;
    if (row) liveLine = `<p class="meta">${done ? `<span class="pill">Final</span> tonight` : `<span class="pill live">Live</span> today`}: <b>${num(row.Goals)}G ${num(row.Assists)}A</b>, ${num(row.Shots)} SOG (${num(row.ShotAttempts)} att), +/- ${esc(row.PlusMinus || 0)}, ${num(row.BlockShot)} blk${num(row.FaceoffWon) + num(row.FaceoffLost) ? `, FO ${num(row.FaceoffWon)}-${num(row.FaceoffLost)}` : ""}</p>`;
  }
  const byGame = S.games.filter((g) => g.final).map((g) => ({ g, line: (S.lines && S.lines[pick] || {})[g.date] }));
  el.innerHTML = `
    <div class="between"><h2>Player</h2></div>
    <div class="chips" role="tablist" aria-label="Pick a player">${nums.map((n) => `<button role="tab" aria-selected="${n === pick}" data-num="${esc(n)}" class="${n === pick ? "on" : ""}">#${esc(n)} ${esc((S.roster[n] || "").replace(/^\w\.\s*/, ""))}</button>`).join("")}</div>
    <h3>#${esc(pick)} ${esc(name)}</h3>
    ${liveLine}
    <div class="stats3">
      <div class="stat"><b>${p.g ?? 0}–${p.a ?? 0}</b><small>goals – assists (${p.gp ?? 0} gp)</small></div>
      <div class="stat"><b>${p.sog ?? 0}</b><small>shots on goal · ${p.att ?? 0} att</small></div>
      <div class="stat"><b>${signed(p.pm ?? 0)}</b><small>+/- · ${p.pim ?? 0} PIM · ${p.blk ?? 0} blk</small></div>
      ${toi != null ? `<div class="stat"><b>${mmss(toi)}</b><small>ice time / game (from ${logged.length} game${logged.length === 1 ? "" : "s"} logged shift by shift)</small></div>`
        : est ? `<div class="stat"><b>~${est.toi.toFixed(0)} min</b><small>est. ice time / game (±${est.se.toFixed(0)})</small></div>` : ""}
      ${poss == null ? "" : `<div class="stat"><b>${poss.toFixed(1)}s</b><small>with the puck / game</small></div>`}
      ${p.fow + p.fol ? `<div class="stat"><b>${Math.round((100 * p.fow) / (p.fow + p.fol))}%</b><small>faceoffs ${p.fow}-${p.fol}</small></div>` : ""}
    </div>
    ${est && toi == null ? `<p class="note">Estimated from the box scores: on the ice for ${est.on} of the ${est.goals} goals in ${esc(persp.name)}'s games, and the share of goals a player is on the ice for tracks the share of the game spent on the ice. Rough with this few goals; exact ice time comes only from games whose video has been logged shift by shift.</p>` : ""}
    ${(() => {
      // ice time and puck columns only once one of the player's games is logged (otherwise every row is "–")
      const tagOf = (g) => g.video && g.video.tags && g.video.tags[pick] && g.video.tags[pick].summary;
      const tags = byGame.some(({ g }) => tagOf(g));
      return `<div class="tbl"><table>
      <thead><tr><th scope="col">Game</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th><th scope="col">+/-</th>${tags ? `<th scope="col">TOI</th><th scope="col">Puck</th>` : ""}</tr></thead>
      <tbody>${byGame.map(({ g, line }) => {
        const t = tagOf(g);
        return `<tr><td><a href="${gameHref(g)}">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))} ${vs(g)} ${esc(g.opponent)}</a></td>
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
    player = b.dataset.num; linkedPlayer = null; savePlayer(player);
    if (/^#t\/[^/]+\/players\/[^/]+$/.test(location.hash))
      try { history.replaceState(history.state, "", location.hash.replace(/\/[^/]+$/, "")); } catch (e) {}
    renderPlayer(); const on = el.querySelector(".chips .on"); on && on.scrollIntoView({ inline: "center", block: "nearest" });
  }));
}

// ---------- the build team's schedule rows (season.json games; My teams uses them) ----------
function scheduleRow(g) {
  const t = todayET();
  if (g.final) {
    const pw = pregameThen(g)[0];
    return `<a class="game" href="${gameHref(g)}"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
      <span class="o">${vs(g)} ${g.rank ? "#" + g.rank + " " : ""}${esc(g.opponent)}<small>win chance before the game ${pct(pw)}, ${esc(g.final.source)}</small></span>
      <span class="r ${resCls(g.final)}">${resultTxt(g.final)}<small>replay</small></span></a>`;
  }
  if (g.status === "postponed") return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
    <span class="o">${vs(g)} ${esc(g.opponent)}<small>new date to be announced</small></span><span class="r">Postponed</span></div>`;
  if (g.tbd) return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
    <span class="o">${esc(g.opponent)}<small>opponent not set yet</small></span><span class="r">–</span></div>`;
  const [pw, pt, pl] = pregame(g);
  return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}<br>${g.tba ? "TBA" : esc(timeTxt(g.start))}</span>
    <span class="o">${vs(g)} ${g.rank ? "#" + g.rank + " " : ""}${tlink(g.team || g.opponent, g.opponent)}<small>${g.oppRating ? esc(g.oppRating.record) : ""}${g.date === t ? " · today" : ""}</small>
      <div class="bar thin" aria-hidden="true" style="margin-top:5px"><div style="width:${pw * 100}%;background:var(--team-mark)"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:var(--opp)"></div></div></span>
    <span class="r">${pct(pw)}<small>to win</small></span></div>`;
}

// ---------- scouting and team stats ----------
const pctOr = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
const formChips = (last) => last.map((x) => `<span class="pill" title="${esc(dateTxt(x.date, { month: "short", day: "numeric" }))} ${x.home ? "vs" : "at"} ${esc(disp(x.opp))}" style="${x.gf > x.ga ? "background:var(--positive);color:var(--panel)" : x.gf < x.ga ? "background:var(--negative-soft);color:var(--negative)" : ""}">${x.gf > x.ga ? "W" : x.gf < x.ga ? "L" : "T"} ${x.gf}-${x.ga}</span>`).join(" ");

function scoutingBlock(g) {
  const t = S.scouting && S.scouting[g.team];
  if (!t) return "";
  const c = coverTxt(teamNow[slugOf(g.team)]);        // how much of their season that is, once their file is here
  return scoutDetails(t, g.opponent, c ? `From ${c}' box scores.` : `From ${t.gp} box score${t.gp > 1 ? "s" : ""} of their season.`, knownTeam(g.team) ? slugOf(g.team) : null);
}
// A scouting card: form, rates, top scorers and goalies (the fields season.json's scouting and every team file's
// stats share), what it's from (cover) and a link to the team's page (its id, or null)
function scoutDetails(t, oppName, cover, oppId) {
  return `<details><summary>Scouting ${esc(oppName)}</summary>
    <div style="display:flex;flex-direction:column;gap:10px;margin-top:10px">
      <div class="row">${formChips(t.last5)}</div>
      <div class="stats3">
        <div class="stat"><b>${t.gf.toFixed(1)}–${t.ga.toFixed(1)}</b><small>goals for–against / game</small></div>
        <div class="stat"><b>${Math.round(t.sf)}–${Math.round(t.sa)}</b><small>shots for–against / game</small></div>
        <div class="stat"><b>${pctOr(t.pp.pct)} · ${pctOr(t.pk.pct)}</b><small>power play · penalty kill</small></div>
      </div>
      <div class="tbl"><table><thead><tr><th scope="col">Top scorers</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th></tr></thead><tbody>
        ${t.top.slice(0, 4).map((p) => `<tr><td>#${esc(p.num)} ${esc(nameCase(p.name))}</td><td>${p.g}</td><td>${p.a}</td><td>${p.sog}</td></tr>`).join("")}
      </tbody></table></div>
      ${t.goalies.length ? `<p class="meta">Goalies: ${t.goalies.map((k) => `<b>#${esc(k.num)} ${esc(nameCase(k.name))}</b> ${k.sv != null ? k.sv.toFixed(3) : "–"} in ${k.gp} gp`).join(" · ")}</p>` : ""}
      <p class="note">${esc(cover)} ${oppId ? `<a href="#t/${esc(oppId)}">Full ${esc(oppName)} page</a>` : ""}</p>
    </div></details>`;
}
// "from 2 of 6 games" (box_scores: {have, games}); null for a file without it
const coverTxt = (T) => (T && T.box_scores && whole(T.box_scores.games) ? `${whole(T.box_scores.have)} of ${whole(T.box_scores.games)} games` : null);
// any matchup's scouting card, from the opponent's own team file (its stats), or "" without one
function scoutOf(O, oppId) {
  const t = O && O.stats;
  if (!t || !t.gp || !Array.isArray(t.last5) || !Array.isArray(t.top) || !t.pp || !t.pk) return "";
  const c = coverTxt(O);
  return scoutDetails({ ...t, goalies: t.goalies || [] }, O.name || nameOf(oppId), c ? `From ${c}' box scores.` : `From ${t.gp} box score${t.gp > 1 ? "s" : ""}.`, oppId);
}
// the team page's next game: its opponent's scouting card below the game's card, once that team's file is here
async function hubScout(T, id, seq) {
  const g = hubNextGame(T), el = $("#hubscout");
  if (!g || !el) return;
  const opp = oppOf(g, id), O = await loadTeam(opp);
  if (seq !== renderSeq || !el.isConnected) return;
  const html = scoutOf(O, opp);
  if (html) { el.innerHTML = html; el.hidden = false; }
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

// ---------- one game from a team's side (neutral game records) ----------
// [win, tie, loss] for team id in game g, from its pregame rates (stored from the home team's side); null without them
function winChance(g, id) {
  const p = g.pre;
  if (!p) return null;
  const home = g.home === id;
  const pre = home ? { us: p.home, them: p.away, usShots: p.homeShots, themShots: p.awayShots }
    : { us: p.away, them: p.home, usShots: p.awayShots, themShots: p.homeShots };
  return O.prob(pre, startState(g));
}
const oppOf = (g, id) => (g.home === id ? g.away : g.home);
const whereTxt = (g, id) => (g.neutral || g.home === id ? "vs" : "at");
// the older per-team rows (results[], upcoming[]) say what the game record doesn't yet: conference game,
// playoffs, overtime or shootout. Matched by date and opponent.
function gameExtra(T, g, opp) {
  const same = (r) => r.date === g.date && slugOf(r.opp) === opp;
  return (g.final ? (T.results || []).find(same) : (T.upcoming || []).find(same)) || null;
}
// a team id as its name (teams.json), and as a link to its page when there is one
function nameOf(id) {
  const t = TEAMS && TEAMS.teams.find((x) => x.slug === id);
  return t ? disp(t.team) : id === focusId() ? persp.name : String(id || "").replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
const linkOf = (id) => (TEAMS && TEAMS.teams.some((x) => x.slug === id) ? `<a class="tl" href="#t/${esc(id)}">${esc(nameOf(id))}</a>` : esc(nameOf(id)));

function gameLine(T, g, id) {
  const opp = oppOf(g, id), ex = gameExtra(T, g, opp), t = todayET();
  const d = esc(dateTxt(g.date, { month: "short", day: "numeric" }));
  const kind = ex ? (ex.post ? "playoffs" : ex.conf ? `${esc(T.conf)} game` : "non-conference") : g.playoff ? "playoffs" : "";
  if (g.final) {
    const home = g.home === id, gf = home ? g.final.home : g.final.away, ga = home ? g.final.away : g.final.home;
    const pre = g.pre_source === "published" ? winChance(g, id) : null;      // only what was shown before the game
    const sg = id === focusId() ? seasonGame(g.id) : null;
    const small = [kind, pre ? `win chance before the game ${pct(pre[0])}` : ""].filter(Boolean).join(" · ");
    return `<div class="game"><span class="d">${d}</span>
      <span class="o">${whereTxt(g, id)} ${linkOf(opp)}${small ? `<small>${small}</small>` : ""}</span>
      <a class="r ${gf > ga ? "res-w" : gf < ga ? "res-l" : "res-t"}" href="#g/${esc(g.id)}">${gf > ga ? "W" : gf < ga ? "L" : "T"} ${gf}–${ga}${ex && ex.so ? " SO" : ex && ex.ot ? " OT" : ""}<small>${sg && sg.final && sg.final.sheet ? "replay" : "details"}</small></a></div>`;
  }
  const p = winChance(g, id);
  const mine = isView(id) ? "var(--team-mark)" : "var(--fg)", theirs = isView(opp) ? "var(--team-mark)" : "var(--opp)";
  const small = [kind, g.neutral ? "neutral site" : "", g.date === t ? "today" : g.date < t ? "no result yet" : ""].filter(Boolean).join(" · ");
  return `<div class="game"><span class="d">${d}<br>${g.start_utc ? esc(timeTxt(g.start_utc)) + " ET" : "TBA"}</span>
    <span class="o">${whereTxt(g, id)} ${linkOf(opp)}${small ? `<small>${small}</small>` : ""}
      ${p ? `<div class="bar thin" aria-hidden="true" style="margin-top:5px"><div style="width:${p[0] * 100}%;background:${mine}"></div><div style="width:${p[1] * 100}%;background:var(--tie)"></div><div style="width:${p[2] * 100}%;background:${theirs}"></div></div>` : ""}</span>
    <a class="r" href="#g/${esc(g.id)}">${p ? pct(p[0]) : "–"}<small>${p ? "win chance" : "details"}</small></a></div>`;
}

// the team's game today, else its next one: a card on top of its schedule. Once today's game is on (its feed, as
// the team page, Scores or My teams last read it), the card says so, with the score, instead of the pregame odds.
const hubNextGame = (T) => { const t = todayET(); return T.games.find((x) => !x.final && x.date >= t) || null; };
// today's scoreboard game for a game record (the file can be dated the day before after midnight: today.js boardPart)
const hubBoardGame = (g) => { const P = boardPart(todayET()); return P ? P.games.find((x) => x.home_id && x.away_id && boardRecId(x) === g.id) || null : null; };
function hubLiveOf(g) {
  const b = hubBoardGame(g);
  const folder = (b && b.folder) || g.folder;
  const seen = [cardState[g.id], b && b.live];
  if (LF && folder) for (const k of [g.id + "|hub", g.id, g.id + "|card", g.id + "|row"]) {
    const s = LF.peek(folder, { id: k });
    seen.push(s ? lightScore(s, g.home, g.away) : null);
  }
  const xs = seen.filter((x) => x && x.started);
  return xs.find((x) => x.done) || xs[0] || null;          // any copy that has seen the final wins
}
function nextCard(T, id) {
  const t = todayET();
  const g = hubNextGame(T);
  if (!g) return "";
  const today = g.date === t, opp = oppOf(g, id), p = winChance(g, id);
  const x = today ? hubLiveOf(g) : null;
  if (x) {
    const on = !x.done;
    return `<section class="panel" id="hubnext">
    <div class="between"><h2>${on ? "Live now" : "Final"}, ${esc(dateTxt(g.date))}</h2>${on ? `<span class="pill live">Live</span>` : ""}</div>
    <p class="meta"><b>${esc(nameOf(g.away))} ${x.away}, ${esc(nameOf(g.home))} ${x.home}</b>${on && x.period ? ` · ${PER(x.period)}` : ""}</p>
    <a class="more" href="#g/${esc(g.id)}">${on ? "Follow the game" : "Game page"}</a></section>`;
  }
  return `<section class="panel" id="hubnext">
    <div class="between"><h2>${today ? "Today" : "Next game"}, ${esc(dateTxt(g.date))}</h2>${today ? `<span class="pill">Game day</span>` : ""}</div>
    <p class="meta"><b>${whereTxt(g, id)} ${linkOf(opp)}</b> · ${g.start_utc ? esc(timeTxt(g.start_utc)) + " ET" : "time not set yet"}${g.neutral ? " · neutral site" : ""}</p>
    ${p ? `<div class="stats3">
      <div class="stat"><b>${pct(p[0])}</b><small>win chance, ${esc(nameOf(id))}</small></div>
      ${g.playoff ? "" : `<div class="stat"><b>${pct(p[1])}</b><small>tie</small></div>`}
      <div class="stat"><b>${pct(p[2])}</b><small>win chance, ${esc(nameOf(opp))}</small></div></div>` : ""}
    <a class="more" href="#g/${esc(g.id)}">${today ? "Follow the game" : "Game page"}</a></section>`;
}

// today's game on the card above: its score from the light feed while the page is on screen (LiveFeed shares
// the fetch with Scores and My teams), redrawn only when what the card says changes
async function watchHubNext(T, id, seq) {
  const t = todayET(), g = hubNextGame(T);
  if (!g || g.date !== t || !LF) return;
  if (!board) board = await getBoard();
  if (seq !== renderSeq) return;
  const b = hubBoardGame(g);
  const folder = (b && b.folder) || g.folder;
  if (!folder) return;
  let shown = nextCard(T, id);
  const draw = (s) => {
    const x = lightScore(s, g.home, g.away);
    if (x) cardState[g.id] = x;
    const el = $("#hubnext"), html = nextCard(T, id);
    if (!el || html === shown) return;
    shown = html;
    const had = el.contains(document.activeElement);
    el.outerHTML = html;
    if (had) { const a = $("#hubnext a.more"); if (a) a.focus({ preventScroll: true }); }
  };
  draw({});                                  // what the scoreboard or another page already knows
  const off = LF.subscribe(folder, draw, { id: g.id + "|hub", date: t, start: g.start_utc || (b && b.start) || undefined,
    doubleheader: T.games.filter((x) => x.date === t).length > 1, full: false, every: 60000 });
  onLeave(off);
}

// "vs <perspective team> this season": results and the next meeting, from the perspective team's side
function h2hLine(T, id) {
  const v = viewId();
  if (!v || v === id) return "";
  const meet = (T.games || []).filter((g) => g.home === v || g.away === v);
  if (!meet.length) return "";
  const vn = nameOf(v), d = (s) => esc(dateTxt(s, { month: "short", day: "numeric" }));
  const done = meet.filter((g) => g.final).map((g) => {
    const a = g.home === v ? g.final.home : g.final.away, b = g.home === v ? g.final.away : g.final.home;
    return `<b>${a > b ? esc(vn) + " won" : a < b ? esc(vn) + " lost" : "tied"}</b> ${a}–${b} (${d(g.date)})`;
  });
  const next = meet.find((g) => !g.final && g.date >= todayET());
  return `<p class="meta" id="h2h">vs ${esc(vn)} this season: ${done.join(", ") || "no games played yet"}${next ? ` · next meeting ${d(next.date)}` : ""}</p>`;
}

// ---------- the hub ----------
const HUB_SUBS = [["schedule", "Schedule"], ["players", "Players"], ["stats", "Stats"], ["race", "Standings"]];
// which sections this team has data for, in order
function hubSubs(T, id) {
  const rich = id === focusId() && S;
  const has = {
    schedule: (T.games && T.games.length) || (rich && S.games.length),
    players: (T.stats && T.stats.skaters && T.stats.skaters.length) || (T.roster && T.roster.length) || (rich && Object.keys(S.players || {}).length),
    stats: T.stats && T.stats.gp,
    race: (T.conference && T.conference.length) || T.ncaa || T.npi_rank,
  };
  return HUB_SUBS.filter(([k]) => has[k]).map(([k]) => k);
}
function hubHead(T, id, name) {
  const conf = T.conf_record && (T.conference || []).length ? ` · ${esc(T.conf_record)} in conference` : "";
  return `<section class="panel" id="hubhead">
    <div class="between hubtop"><div><h2>${esc(name)}</h2>
      <p class="meta">${esc(T.conf)}${T.record ? ` · ${esc(T.record)}` : ""}${conf}</p></div>
      ${followBtn(id, name)}</div>
    ${h2hLine(T, id)}
  </section>`;
}
const clipRows = (rows, n) => rows.map((r, i) => (i >= n ? r.replace("<tr", '<tr class="x"').replace('<div class="game', '<div class="x game') : r)).join("");
const moreBtn = (count, n, label) => (count > n ? `<button class="showall" data-n="${count}">Show all ${count} ${label}</button>` : "");

function hubSchedule(T, id) {
  const up = T.games.filter((g) => !g.final), done = T.games.filter((g) => g.final).reverse();
  const upRows = up.map((g) => gameLine(T, g, id)), doneRows = done.map((g) => gameLine(T, g, id));
  const name = T.name || nameOf(id);
  // a school that doesn't publish live stats: its home games have no live score here (its away games may)
  const noLive = T.live_stats === false ? `<p class="meta" id="nolive">${esc(name)}'s home games have no live score here: the school doesn't publish live stats, so those games show only the final score.</p>` : "";
  return `${id === focusId() ? `<section class="panel" id="live"></section>` : nextCard(T, id) + (hubNextGame(T) ? `<section class="panel" id="hubscout" hidden></section>` : "")}
    <section class="panel" id="sched">
    <h2>Schedule</h2>${noLive}${upRows.length ? `<div class="games clip">${clipRows(upRows, 6)}</div>${moreBtn(upRows.length, 6, "games")}` : `<p class="empty">No games left on the schedule.</p>`}
    ${doneRows.length ? `<h2>Results</h2><div class="games clip">${clipRows(doneRows, 8)}</div>${moreBtn(doneRows.length, 8, "results")}` : ""}
    <p class="note">Win chances from the team ratings (home ice included; regular-season games can end in a tie). Tap a game for its page.</p></section>`;
}

// ---------- any team's player card: season totals and a game log from the team file's lines ----------
// lines (data-contracts §3): per box score, "goals assists shots +/-" for a skater, "saves goals-against" for a
// goalie ("" didn't play; "0" played, every number 0); box score i is games[lines.games[i]] (null: a game
// against a team outside the league). The key is the player's number, or the name without one.
const lineKey = (r) => (r.num ? String(r.num) : String(r.name || ""));
function playerLines(T, key, goalie) {
  const L = T.lines;
  if (!L || !Array.isArray(L.games)) return [];
  const raw = ((goalie ? L.goalies : L.skaters) || {})[key];
  const cells = typeof raw === "string" ? raw.split(",") : [];
  return L.games.map((gi, i) => ({ g: Number.isInteger(gi) ? (T.games || [])[gi] || null : null,
    n: cells[i] ? cells[i].split(" ").map(num) : null })).filter((x) => x.n);
}
// the players with a card: skaters, then goalies, each {key, num, name, goalie, row}
function cardPlayers(T) {
  const st = T.stats || {};
  return [...(st.skaters || []).map((r) => ({ row: r, goalie: false })), ...(st.goalies || []).map((r) => ({ row: r, goalie: true }))]
    .map((x) => ({ ...x, key: lineKey(x.row), num: x.row.num ? String(x.row.num) : "", name: nameCase(x.row.name) }))
    .filter((x) => x.key && playerLines(T, x.key, x.goalie).length);
}
let linkedTeamPlayer = null;        // as linkedPlayer, for any other team's card
function teamPlayerCard(T, id) {
  const el = $("#pcard");
  if (!el) return;
  const all = cardPlayers(T);
  if (!all.length) { el.remove(); return; }
  const saved = S ? ST.player(id, S.season) : null;
  const find = (k) => (k ? all.find((x) => x.key === k) : null);
  const p = find(linkedTeamPlayer) || find(saved) || all[0];
  const lines = playerLines(T, p.key, p.goalie);
  const gameCell = ({ g }) => (g ? `<a href="#g/${esc(g.id)}">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))} ${whereTxt(g, id)} ${esc(nameOf(oppOf(g, id)))}</a>` : "A game outside the league");
  const sum = (k) => lines.reduce((n, x) => n + (x.n[k] || 0), 0);
  let stats, table;
  if (p.goalie) {
    const sv = sum(0), ga = sum(1);
    stats = `<div class="stat"><b>${sv + ga ? (sv / (sv + ga)).toFixed(3) : "–"}</b><small>save percentage (${lines.length} gp)</small></div>
      <div class="stat"><b>${sv}</b><small>saves</small></div><div class="stat"><b>${ga}</b><small>goals against</small></div>`;
    table = `<thead><tr><th scope="col">Game</th><th scope="col">Saves</th><th scope="col">GA</th><th scope="col">Sv%</th></tr></thead>
      <tbody>${lines.map((x) => `<tr><td>${gameCell(x)}</td><td>${x.n[0] || 0}</td><td>${x.n[1] || 0}</td><td>${(x.n[0] || 0) + (x.n[1] || 0) ? ((x.n[0] || 0) / ((x.n[0] || 0) + (x.n[1] || 0))).toFixed(3) : "–"}</td></tr>`).join("")}</tbody>`;
  } else {
    stats = `<div class="stat"><b>${sum(0)}–${sum(1)}</b><small>goals – assists (${lines.length} gp)</small></div>
      <div class="stat"><b>${sum(2)}</b><small>shots on goal</small></div><div class="stat"><b>${signed(sum(3))}</b><small>+/-</small></div>`;
    table = `<thead><tr><th scope="col">Game</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th><th scope="col">+/-</th></tr></thead>
      <tbody>${lines.map((x) => `<tr><td>${gameCell(x)}</td><td>${x.n[0] || 0}</td><td>${x.n[1] || 0}</td><td>${x.n[2] || 0}</td><td>${signed(x.n[3] || 0)}</td></tr>`).join("")}</tbody>`;
  }
  const label = (x) => `${x.num ? "#" + x.num + " " : ""}${x.name.replace(/^\w\.\s*/, "")}${x.goalie ? " (G)" : ""}`;
  el.innerHTML = `<div class="between"><h2>Player</h2></div>
    <div class="chips" role="tablist" aria-label="Pick a player">${all.map((x) => `<button role="tab" aria-selected="${x === p}" data-pkey="${esc(x.key)}" class="${x === p ? "on" : ""}">${esc(label(x))}</button>`).join("")}</div>
    <h3>${p.num ? "#" + esc(p.num) + " " : ""}${esc(p.name)}${p.goalie ? " · goalie" : ""}</h3>
    <div class="stats3">${stats}</div>
    <div class="tbl"><table>${table}</table></div>
    <p class="note">Game by game from the box scores we have for ${esc(T.name || nameOf(id))}${coverTxt(T) ? ` (${coverTxt(T)})` : ""}.</p>`;
  const sel = el.querySelector(".chips .on");
  if (sel) { const row = sel.parentNode, a = sel.getBoundingClientRect(), b = row.getBoundingClientRect(); row.scrollLeft += a.left - b.left - (b.width - a.width) / 2; }
  el.querySelectorAll("[data-pkey]").forEach((b) => (b.onclick = () => {
    linkedTeamPlayer = null;
    if (S) ST.setPlayer(id, S.season, b.dataset.pkey);
    if (/^#t\/[^/]+\/players\/[^/]+$/.test(location.hash))
      try { history.replaceState(history.state, "", location.hash.replace(/\/[^/]+$/, "")); } catch (e) {}
    teamPlayerCard(T, id);
    const on = el.querySelector(".chips .on"); on && on.focus({ preventScroll: true });
  }));
}

function hubPlayers(T, id, num) {
  const rich = id === focusId() && S && S.lines && Object.keys(S.lines).length;     // the build team: season.json's card (live line, ice time)
  const card = !rich && cardPlayers(T).length;                                       // any other team: its file's lines
  const st = T.stats, skaters = (st && st.skaters) || [], goalies = (st && st.goalies) || [];
  const pageRow = isView(id) ? "is-perspective" : "is-page-team";
  const sel = (n) => (num && n === num ? ` class="is-selected ${pageRow}"` : "");
  const hl = num ? skaters.findIndex((s) => s.num === num) : -1, showN = Math.max(10, hl + 1);
  let table = "";
  if (skaters.length) {
    const rows = skaters.map((s) => `<tr${sel(s.num)}><td>#${esc(s.num)} ${esc(nameCase(s.name))}</td><td>${s.gp}</td><td>${s.g}</td><td>${s.a}</td><td>${s.g + s.a}</td><td>${s.sog}</td></tr>`);
    table = `<div class="tbl clip"><table><thead><tr><th scope="col">Player</th><th scope="col">GP</th><th scope="col">G</th><th scope="col">A</th><th scope="col">Pts</th><th scope="col">SOG</th></tr></thead><tbody>${clipRows(rows, showN)}</tbody></table></div>
      ${moreBtn(rows.length, showN, "players")}
      ${goalies.length ? `<div class="tbl"><table><thead><tr><th scope="col">Goalie</th><th scope="col">GP</th><th scope="col">Saves</th><th scope="col">GA</th><th scope="col">Sv%</th></tr></thead><tbody>
        ${goalies.map((k) => `<tr${sel(k.num)}><td>#${esc(k.num)} ${esc(nameCase(k.name))}</td><td>${k.gp}</td><td>${k.saves}</td><td>${k.ga}</td><td>${k.sv != null ? k.sv.toFixed(3) : "–"}</td></tr>`).join("")}</tbody></table></div>` : ""}
      <p class="note">Season totals from the box scores we have for this team (${coverTxt(T) || `${st.gp} game${st.gp === 1 ? "" : "s"}`}).</p>`;
  } else if (T.roster && T.roster.length) {
    table = `<div class="tbl"><table><thead><tr><th scope="col">Player</th><th scope="col">Position</th><th scope="col">GP</th></tr></thead><tbody>
      ${T.roster.map((r) => `<tr${sel(r.num)}><td>#${esc(r.num)} ${esc(nameCase(r.name))}</td><td>${r.pos === "goalie" ? "Goalie" : "Skater"}</td><td>${r.gp}</td></tr>`).join("")}</tbody></table></div>`;
  }
  return `${rich ? `<section class="panel" id="player"></section>` : card ? `<section class="panel" id="pcard"></section>` : ""}
    ${table ? `<section class="panel" id="roster"><h2>${rich || card ? "Every player" : "Players"}</h2>${table}</section>` : ""}`;
}

function hubStats(T, name) {
  const st = T.stats;
  const c = coverTxt(T);
  return `<section class="panel" id="team"><div class="between"><h2>${esc(name)} team stats</h2><span class="meta">${c ? `box scores for ${c}` : `${st.gp} box scores`}</span></div>${teamStatsHTML(st, name)}</section>`;
}

// the conference table, labelled with how sure we are of its points (C: the conference's file, or null)
function confTable(T, id, C) {
  if (!T.conference || !T.conference.length) return "";
  const noRules = C ? C.table_order === "record" : T.conference.every((r) => r.pts == null);
  const pts = C && (C.rules || []).find((r) => r.rule === "points");
  const how = pts && { sourced: "Points use the conference's published system.",
    inferred: "The conference doesn't publish its points system; these are the points that add up in its published standings.",
    assumed: "Nothing published says how the conference awards points; these are our best guess." }[pts.status];
  const pageRow = isView(id) ? "is-perspective" : "is-page-team";
  const rows = T.conference.map((r) => {
    const me = (r.slug || slugOf(r.team)) === id;
    // a total that splits a shootout whose winner isn't known yet is provisional: "9.5*" (standings.js ptsCell)
    const pts = typeof ptsCell === "function" ? ptsCell(r) : r.pts == null ? "–" : esc(r.pts);
    return `<tr class="${me ? pageRow : followClass(r.team)}"><td>${me ? esc(disp(r.team)) : tlink(r.team)}${followMark(r.team)}</td><td>${esc(r.rec)}</td>${noRules ? "" : `<td>${pts}</td>`}</tr>`;
  }).join("");
  const split = !noRules && typeof unsettled === "function" && T.conference.some(unsettled) ? `<p class="note" data-split>${esc(SPLIT_NOTE)}</p>` : "";
  const note = noRules ? "Conference games played so far, as wins, losses and ties. The order is our estimate."
    : `Conference games played so far.${how ? " " + how : ""}`;
  return `<section class="panel" id="conftable"><h2>${esc(T.conf)} table</h2>
    ${noRules ? `<p class="meta">This conference's points system isn't recorded here, so the table shows W-L-T only.</p>` : C && typeof confLabels === "function" ? confLabels(C) : ""}
    <div class="tbl"><table><thead><tr><th scope="col">Team</th><th scope="col">W-L-T</th>${noRules ? "" : `<th scope="col">Pts</th>`}</tr></thead><tbody>${rows}</tbody></table></div>
    <p class="note">${note}</p>${split}
    ${C && !noRules ? `<a class="more" href="#standings/${esc(slugOf(C.code || T.conf))}">The ${esc(T.conf)}'s rules and how each is known</a>` : ""}</section>`;
}

function hubRace(T, id, C) {
  // simulated chances in whole points, never "0%" or "100%" for what can still happen
  const p = (x) => (x == null ? "–" : x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  const place = (T.conference || []).findIndex((r) => (r.slug || slugOf(r.team)) === id) + 1;
  // its conference's champion gets no automatic bid: only when the conference's file says so (without the file,
  // the automatic-bid chance shows only if there is one, and nothing is claimed about the conference)
  const noAQ = C ? C.automatic_bid === false : null;
  const showAQ = noAQ === false || (noAQ == null && T.ncaa && T.ncaa.aq > 0);
  return `<section class="panel" id="stand"><h2>Where they stand</h2>
      <div class="stats3">
        <div class="stat"><b>${esc(T.record || "–")}</b><small>record${T.conf_record && (T.conference || []).length ? ` · ${esc(T.conf_record)} in conference` : ""}</small></div>
        <div class="stat"><b>${T.npi_rank ? "#" + whole(T.npi_rank) : "–"}</b><small>NPI rank of ${whole(T.teams)}${T.npi ? ` (${T.npi.toFixed(1)})` : ""}</small></div>
        ${place ? `<div class="stat"><b>#${place}</b><small>in the ${esc(T.conf)} table</small></div>` : ""}
        <div class="stat"><b>${T.rating ? "#" + whole(T.rating.rank) : "–"}</b><small>team rating${T.rating ? ` · ${T.rating.gf60.toFixed(1)}–${T.rating.ga60.toFixed(1)} goals` : ""}</small></div>
        ${T.ncaa ? `<div class="stat"><b>${p(T.ncaa.field)}</b><small>makes the NCAA field</small></div>
        <div class="stat"><b>${p(T.ncaa.champion)}</b><small>wins the national title</small></div>` : ""}
      </div>
      ${id === focusId() && S.standings ? `<a class="more" href="#standings">The conference race and playoff bracket</a>` : ""}
    </section>
    ${confTable(T, id, C)}
    ${T.ncaa ? `<section class="panel"><div class="between"><h2>NCAA outlook</h2><a class="more" href="#standings/ncaa">Full bracket</a></div>
      <div class="stats3">
        ${!showAQ ? "" : `<div class="stat"><b>${p(T.ncaa.aq)}</b><small>wins the ${esc(T.conf)} (automatic bid)</small></div>`}
        <div class="stat"><b>${p(T.ncaa.at_large)}</b><small>gets an at-large bid</small></div>
        <div class="stat"><b>${p(T.ncaa.semis)}</b><small>reaches the national semifinals</small></div>
      </div>
      ${noAQ ? `<p class="note">${independent(T.conf) ? "No automatic bid as an independent" : `The ${esc(T.conf)} champion doesn't get an automatic bid`}, so an at-large bid is the way in.</p>` : ""}</section>` : ""}`;
}

async function renderHub(id, sub, num) {
  const seq = renderSeq, app = $("#app");
  const mine = ST.isFollowing(id);
  // Back: the page you came from; opened cold, My teams for a team you follow, else every team
  app.insertAdjacentHTML("beforeend", `${backLink(mine ? "#home" : "#teams", mine ? "My teams" : "All teams")}<section class="panel" id="tp"><p class="empty">Loading the team…</p></section>`);
  await teamsLoading;
  const unknown = TEAMS && !TEAMS.teams.some((t) => t.slug === id);     // not a team in the league (a mistyped link)
  const T = unknown ? null : await loadTeam(id);
  if (seq !== renderSeq) return;              // moved on while loading (or drawn again)
  const tp = $("#tp");
  if (!tp) return;
  if (unknown) { tp.innerHTML = `<p class="empty">There's no team at this address. Find it under <a href="#teams">Teams</a>.</p>`; return; }
  if (!T) { tp.innerHTML = loadFailed("this team"); return; }
  const name = T.name || disp(T.team) || nameOf(id);
  const subs = hubSubs(T, id), s = subs.includes(sub) ? sub : subs[0];
  // the Standings section: its conference's file (rule labels, automatic bid), null if it can't be had
  const C = s === "race" ? await loadConf(T.conf) : null;
  if (seq !== renderSeq || !$("#tp")) return;
  if (s && mine) ST.set("sub:" + id, s);
  const seg = subs.length > 1 ? `<nav class="seg pg" aria-label="${esc(name)} sections">${subs.map((k) => {
    const label = HUB_SUBS.find((x) => x[0] === k)[1];
    return `<a href="#t/${esc(id)}/${k}" class="${k === s ? "on" : ""}"${k === s ? ' aria-current="page"' : ""}>${label}</a>`;
  }).join("")}</nav>` : "";
  let body;
  if (s === "schedule") body = T.games && T.games.length ? hubSchedule(T, id) : `<section class="panel" id="live"></section>`;
  else if (s === "players") body = hubPlayers(T, id, num);
  else if (s === "stats") body = hubStats(T, name);
  else if (s === "race") body = hubRace(T, id, C);
  else body = `<section class="panel"><p class="empty">No games or stats for ${esc(name)} yet this season.</p></section>`;
  tp.outerHTML = hubHead(T, id, name) + seg + body;
  if ($("#hubnext")) watchHubNext(T, id, seq);
  if ($("#hubscout")) hubScout(T, id, seq);
  if ($("#pcard")) { linkedTeamPlayer = num || null; teamPlayerCard(T, id); }
  if ($("#live")) renderLive();
  if ($("#player")) { linkedPlayer = num && S.players[num] ? num : null; renderPlayer(); }
  document.querySelectorAll("#app .showall").forEach((b) => (b.onclick = () => {
    const prev = b.previousElementSibling;
    const box = prev && prev.classList.contains("clip") ? prev : b.parentNode.querySelector(".clip:not(.open)");
    if (box) box.classList.add("open");
    b.remove();
  }));
  document.title = `${name}${s ? " · " + HUB_SUBS.find((x) => x[0] === s)[1] : ""} · ${SITE}`;
  // one Follow control on a team page: its own button at the top (no floating chip over the page)
  setFollowChip([]);
  requestAnimationFrame(restoreScroll);
  if (num) { const tr = document.querySelector("#roster tr.is-selected"); tr && tr.scrollIntoView({ block: "center" }); }
  foldNotes();
}
