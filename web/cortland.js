"use strict";
// The team tab: players, team stats and scouting, and the schedule (the perspective team's own data).
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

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
    const side = perspSide(live.feed);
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
    ${est && toi == null ? `<p class="note">Estimated from the box scores: on the ice for ${est.on} of the ${est.goals} goals in ${esc(persp.name)}'s games, and the share of goals a player is on the ice for tracks the share of the game she plays. Rough with this few goals; tag a game on the Mac for exact ice time.</p>` : ""}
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
    player = b.dataset.num; savePlayer(player);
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
      <div class="bar thin" aria-hidden="true" style="margin-top:5px"><div style="width:${pw * 100}%;background:var(--team-mark)"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:var(--opp)"></div></div></span>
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

// ---------- scouting and team stats ----------
const pctOr = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
const formChips = (last) => last.map((x) => `<span class="pill" title="${esc(dateTxt(x.date, { month: "short", day: "numeric" }))} ${x.home ? "vs" : "at"} ${esc(disp(x.opp))}" style="${x.gf > x.ga ? "background:var(--positive);color:var(--panel)" : x.gf < x.ga ? "background:var(--negative-soft);color:var(--negative)" : ""}">${x.gf > x.ga ? "W" : x.gf < x.ga ? "L" : "T"} ${x.gf}-${x.ga}</span>`).join(" ");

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
  el.innerHTML = `<div class="between"><h2>${esc(persp.name)} team stats</h2><span class="meta">${t.gp} games</span></div>${teamStatsHTML(t, persp.name)}
    <a class="more" href="#t/${esc(persp.id)}">Every ${esc(persp.name)} player and the conference table</a>`;
}
