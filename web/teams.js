"use strict";
// The Teams tab (search every D3 team and player) and each team's page.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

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
  const teamRow = (t) => `<a class="trow" href="#t/${t.slug}"><span><b>${esc(disp(t.team))}${followMark(t.team)}</b><small>${esc(t.conf)} · ${esc(t.record)}</small></span>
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
      const href = s === persp.id && S.players[num] ? `#cortland` : `#t/${s}/${encodeURIComponent(num)}`;
      return `<a class="trow" href="${href}" data-num="${esc(num)}" data-team="${esc(s)}"><span><b>${esc(nameCase(n))}</b><small>#${esc(num)} · ${esc(disp((bySlug[s] || {}).team || s))}</small></span><span class="r">→</span></a>`;
    }).join("")}</div>` : ""}
    ${!teams.length && !people.length ? `<p class="empty">Nothing matches “${esc(teamQuery)}”.</p>` : ""}`;
  box.querySelectorAll(`a[data-team="${CSS.escape(persp.id)}"]`).forEach((a) => (a.onclick = () => {
    if (S.players[a.dataset.num]) { player = a.dataset.num; savePlayer(player); }
  }));
}

// ---------- one team ----------
const teamCache = {};
async function renderTeamPage(slug, num) {
  const app = $("#app");
  app.insertAdjacentHTML("beforeend", `<a class="back" href="#teams">← All teams</a><section class="panel" id="tp"><p class="empty">Loading the team…</p></section>`);
  let T = teamCache[slug];
  if (!T) {
    try { T = teamCache[slug] = await (await fetch(`data/teams/${slug}.json?v=${(document.querySelector('meta[name="rdl-version"]') || {}).content || ""}`)).json(); }
    catch (e) { const tp = $("#tp"); if (tp) tp.innerHTML = loadFailed("this team"); return; }
  }
  if (route().slug !== slug) return;          // moved on while loading
  const p = (x) => (x == null ? "–" : x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
  const d = (s) => esc(dateTxt(s, { month: "short", day: "numeric" }));
  const where = (v) => (v === "away" ? "at" : "vs");
  const place = T.conference.findIndex((r) => r.team === T.team) + 1;
  const us = isPersp(T.team);       // the perspective team: its own tab has more
  // the page team's own marks: the team color only if it is the perspective team, else a neutral subject color;
  // its opponents in blue, unless the opponent is the perspective team
  const subj = us ? "var(--team-mark)" : "var(--fg)";
  const oppMark = (opp) => (isPersp(opp) ? "var(--team-mark)" : "var(--opp)");
  const pageRow = us ? "is-perspective" : "is-page-team";
  const res = (g) => `${g.gf > g.ga ? "W" : g.gf < g.ga ? "L" : "T"} ${g.gf}–${g.ga}${g.so ? " SO" : g.ot ? " OT" : ""}`;
  const resC = (g) => (g.gf > g.ga ? "res-w" : g.gf < g.ga ? "res-l" : "res-t");
  const clip = (rows, n, cls = "") => rows.map((r, i) => (i >= n ? r.replace("<tr", '<tr class="x"').replace('<div class="game', '<div class="x game') : r)).join("") ;
  const moreBtn = (count, n, label) => (count > n ? `<button class="showall" data-n="${count}">Show all ${count} ${label}</button>` : "");
  const st = T.stats;
  const upRows = T.upcoming.map((g) => `<div class="game"><span class="d">${d(g.date)}</span>
      <span class="o">${where(g.venue)} ${tlink(g.opp)}<small>${g.conf ? esc(T.conf) + " game" : "non-conference"}${g.venue === "neutral" ? " · neutral site" : ""}</small>
        <div class="bar thin" aria-hidden="true" style="margin-top:5px"><div style="width:${g.win * 100}%;background:${subj}"></div><div style="width:${g.tie * 100}%;background:var(--tie)"></div><div style="width:${g.loss * 100}%;background:${oppMark(g.opp)}"></div></div></span>
      <span class="r">${pct(g.win)}<small>to win</small></span></div>`);
  const doneRows = [...T.results].reverse().map((g) => `<div class="game"><span class="d">${d(g.date)}</span>
      <span class="o">${where(g.venue)} ${tlink(g.opp)}<small>${g.post ? "playoffs" : g.conf ? esc(T.conf) + " game" : "non-conference"}</small></span>
      <span class="r ${resC(g)}">${res(g)}</span></div>`);
  const skaters = (st && st.skaters) || [];
  const skRows = skaters.map((s) => `<tr class="${num && s.num === num ? "is-selected " + pageRow : ""}"><td>#${esc(s.num)} ${esc(nameCase(s.name))}</td><td>${s.gp}</td><td>${s.g}</td><td>${s.a}</td><td>${s.g + s.a}</td><td>${s.sog}</td></tr>`);
  const hl = num ? skaters.findIndex((s) => s.num === num) : -1;
  const showN = Math.max(8, hl + 1);
  const tp = $("#tp");
  if (!tp) return;                            // drawn again meanwhile (a second render of this page replaced it)
  tp.outerHTML = `
    <section class="panel">
      <div class="between"><h2>${esc(T.conf)}</h2>${us ? `<a class="more" href="#cortland">Open the ${esc(persp.name)} tab</a>` : ""}</div>
      <h3>${esc(T.name || T.team)}</h3>
      <div class="stats3">
        <div class="stat"><b>${esc(T.record)}</b><small>record vs D3 · ${esc(T.conf_record)} in ${esc(T.conf)}</small></div>
        <div class="stat"><b>${T.npi_rank ? "#" + T.npi_rank : "–"}</b><small>NPI rank of ${T.teams}${T.npi ? ` (${T.npi.toFixed(1)})` : ""}</small></div>
        <div class="stat"><b>${place ? "#" + place : "–"}</b><small>in the ${esc(T.conf)} table</small></div>
        <div class="stat"><b>${T.rating ? "#" + T.rating.rank : "–"}</b><small>team rating${T.rating ? ` · ${T.rating.gf60.toFixed(1)}–${T.rating.ga60.toFixed(1)} goals` : ""}</small></div>
        <div class="stat"><b>${T.ncaa ? p(T.ncaa.field) : "–"}</b><small>makes the NCAA field</small></div>
        <div class="stat"><b>${T.ncaa ? p(T.ncaa.champion) : "–"}</b><small>wins the national title</small></div>
      </div>
      ${T.vs_cortland.length ? `<p class="meta">vs ${esc(persp.name)} this season: ${T.vs_cortland.map((g) => `<b>${g.gf < g.ga ? esc(persp.name) + " won" : g.gf > g.ga ? "lost to" : "tied"}</b> ${g.ga}–${g.gf} (${d(g.date)})`).join(", ")}</p>` : ""}
    </section>
    ${upRows.length ? `<section class="panel"><h2>Coming up</h2><div class="games clip">${clip(upRows, 4)}</div>${moreBtn(upRows.length, 4, "games")}
      <p class="note">Win odds from the team ratings (home ice included; regular-season games can end in a tie).</p></section>` : ""}
    ${doneRows.length ? `<section class="panel"><h2>Results</h2><div class="games clip">${clip(doneRows, 6)}</div>${moreBtn(doneRows.length, 6, "results")}</section>` : ""}
    ${st ? `<section class="panel"><div class="between"><h2>Team stats</h2><span class="meta">${st.gp} box scores</span></div>${teamStatsHTML(st, T.team)}</section>` : ""}
    ${skaters.length ? `<section class="panel"><h2>Players</h2>
      <div class="tbl clip"><table><thead><tr><th scope="col">Player</th><th scope="col">GP</th><th scope="col">G</th><th scope="col">A</th><th scope="col">Pts</th><th scope="col">SOG</th></tr></thead><tbody>${clip(skRows, showN)}</tbody></table></div>
      ${moreBtn(skRows.length, showN, "players")}
      ${st.goalies.length ? `<div class="tbl"><table><thead><tr><th scope="col">Goalie</th><th scope="col">GP</th><th scope="col">Saves</th><th scope="col">GA</th><th scope="col">Sv%</th></tr></thead><tbody>
        ${st.goalies.map((k) => `<tr class="${num && k.num === num ? "is-selected " + pageRow : ""}"><td>#${esc(k.num)} ${esc(nameCase(k.name))}</td><td>${k.gp}</td><td>${k.saves}</td><td>${k.ga}</td><td>${k.sv != null ? k.sv.toFixed(3) : "–"}</td></tr>`).join("")}</tbody></table></div>` : ""}
      <p class="note">From the box scores we have for this team (${st.gp} game${st.gp === 1 ? "" : "s"}).</p></section>` : ""}
    ${T.conference.length ? `<section class="panel"><h2>${esc(T.conf)} table</h2>
      <div class="tbl"><table><thead><tr><th scope="col">Team</th><th scope="col">Record</th><th scope="col">Pts</th></tr></thead><tbody>
        ${T.conference.map((r) => `<tr class="${r.team === T.team ? pageRow : followClass(r.team)}"><td>${r.team === T.team ? esc(disp(r.team)) : tlink(r.team)}${followMark(r.team)}</td><td>${esc(r.rec)}</td><td>${r.pts}</td></tr>`).join("")}</tbody></table></div>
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
  if (hl >= 0) { const tr = document.querySelector("tr.is-selected"); tr && tr.scrollIntoView({ block: "center" }); }
}
