"use strict";
// The Teams tab: search every D3 team and player, browse by conference, and follow teams (the team picker).
// Each team's own page is in hub.js.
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

// a conference's full name when the data spells it out (teams.json conference_names: code -> name), else its code
const confFull = (c) => (TEAMS && TEAMS.conference_names && typeof TEAMS.conference_names[c] === "string" && TEAMS.conference_names[c]) || c;
// "Full name (CODE)" where both are known and differ; the code alone otherwise
const confLabel = (c) => (confFull(c) !== c ? `${confFull(c)} (${c})` : c);
// the search: every word typed appears in the team's name (either spelling) or its conference (code or name)
const searchHit = (q) => { const words = q.trim().toLowerCase().split(/\s+/); return (s) => words.every((w) => s.toLowerCase().includes(w)); };
const matchTeams = (q) => { const hit = searchHit(q); return TEAMS.teams.filter((t) => hit(`${t.team} ${disp(t.team)} ${t.conf} ${confFull(t.conf)}`)); };
// every team A to Z by the name the app shows
const byName = (list) => [...list].sort((a, b) => disp(a.team).localeCompare(disp(b.team), "en"));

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
  // a team: its page, and a Follow toggle beside it (a button can't sit inside the link). Under its conference's
  // heading (grouped) a row says only the record; in search results, the conference too
  const teamRow = (t, grouped) => `<div class="trow"><a class="tgo" href="#t/${t.slug}"><span><b>${esc(disp(t.team))}${followMark(t.team)}</b><small>${grouped ? "" : esc(confFull(t.conf)) + " · "}${esc(t.record)}</small></span>
    <span class="r">${t.npi_rank ? `#${t.npi_rank}<small>NPI</small>` : ""}</span></a>${followBtn(t.slug, disp(t.team), " sm")}</div>`;
  if (!q) {
    const by = {};
    for (const t of TEAMS.teams) (by[t.conf] = by[t.conf] || []).push(t);
    const order = TEAMS.conferences.filter((c) => by[c]);
    box.innerHTML = `<p class="note">Tap Follow to put a team on My teams. Grouped by conference, each ranked by the NCAA Power Index (NPI), the ranking the NCAA uses to pick at-large teams for its tournament.</p>
      ${order.map((c) => `<h4 class="grp">${esc(confLabel(c))}</h4><div class="tlist">${by[c].map((t) => teamRow(t, true)).join("")}</div>`).join("")}`;
    return;
  }
  const hit = searchHit(q);
  const teams = matchTeams(q);
  const bySlug = Object.fromEntries(TEAMS.teams.map((t) => [t.slug, t]));
  const people = (PLAYERS || []).filter(([n, num, s]) => hit(`${n} ${(bySlug[s] || {}).team || ""}`) || q === "#" + num && false).slice(0, 25);
  box.innerHTML = `${teams.length ? `<h4 class="grp">Teams</h4><div class="tlist">${teams.map((t) => teamRow(t)).join("")}</div>` : ""}
    ${people.length ? `<h4 class="grp">Players</h4><div class="tlist">${people.map(([n, num, s]) => {
      const href = `#t/${s}/players/${encodeURIComponent(num)}`;
      return `<a class="trow" href="${href}" data-num="${esc(num)}" data-team="${esc(s)}"><span><b>${esc(pname(n))}</b><small>#${esc(num)} · ${esc(disp((bySlug[s] || {}).team || s))}</small></span><span class="r">→</span></a>`;
    }).join("")}</div>` : ""}
    ${!teams.length && !people.length ? `<p class="empty">Nothing matches “${esc(teamQuery)}”.</p>` : ""}`;
  box.querySelectorAll(`a[data-team="${CSS.escape(focusId())}"]`).forEach((a) => (a.onclick = () => {
    if (S.players[a.dataset.num]) { player = a.dataset.num; savePlayer(player); }
  }));
}

// ---------- the team picker: choose the teams you follow, from any screen ----------
// A sheet over the page (a modal <dialog>: Escape or Done closes it, and focus goes back to the button that
// opened it). A line saying what the app is, your teams first, in order (the first is your main team: the app
// takes its side; Move up changes the order), then the search, then every team A to Z. Each team is a toggle (aria-pressed,
// a filled or open star and the words, never color alone). Opened by any [data-picker] button.
let pickerFrom = null, pickerBefore = "", pickerQuery = "", pickerOn = false;
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-picker]");
  if (b) { e.preventDefault(); openPicker(b); return; }
  const m = e.target.closest("[data-moveup]");
  if (m) moveUp(m.dataset.moveup);
});
function openPicker(from) {
  if (!TEAMS) { location.hash = "#teams"; return; }          // the list isn't here yet: the Teams tab is the same list
  let d = $("#picker");
  if (!d) {
    document.body.insertAdjacentHTML("beforeend", `<dialog id="picker" class="picker" aria-labelledby="pkh">
      <div class="pk-head"><h2 id="pkh" tabindex="-1">Your teams</h2><button type="button" class="pk-done">Done</button></div>
      <div class="pk-body"><p class="meta" id="pkwhat"></p><div id="pkmine"></div>
        <input id="pq" class="search" type="search" placeholder="Search a team or conference" autocomplete="off" aria-label="Search teams" aria-controls="pres">
        <div id="pres"></div></div></dialog>`);
    d = $("#picker");
    d.querySelector(".pk-done").onclick = closePicker;
    d.addEventListener("close", pickerClosed);          // (however it closed)
    d.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); closePicker(); } });
    const q = d.querySelector("#pq");
    q.oninput = () => { pickerQuery = q.value; drawPickerList(); };
  }
  pickerFrom = from || document.activeElement;
  pickerOn = true;
  pickerBefore = JSON.stringify(ST.follows());
  pickerQuery = "";
  d.querySelector("#pq").value = "";
  const what = d.querySelector("#pkwhat");
  if (what) what.textContent = `${SITE} follows ${DIVISION_NAME}${leagueWords()}: live scores, win chances, standings and NCAA tournament chances for the teams you pick.`;
  drawPickerMine(); drawPickerList();
  if (typeof d.showModal === "function") d.showModal(); else d.setAttribute("open", "");
  d.querySelector(".pk-body").scrollTop = 0;
  d.querySelector("#pkh").focus();
}
function closePicker() {
  const d = $("#picker");
  if (!d) return;
  if (typeof d.close === "function") d.close(); else d.removeAttribute("open");
  pickerClosed();
}
function pickerClosed() {
  if (!pickerOn) return;
  pickerOn = false;
  // the page behind shows the new teams (the prompt goes, cards come); focus goes back where it was. The first
  // teams followed from Scores' "Follow a team" prompt: a line where it was says they're on My teams (no jump)
  if (pickerBefore === "[]" && ST.follows().length && pickerFrom && pickerFrom.closest && pickerFrom.closest("#followprompt")) promptDone = true;
  if (JSON.stringify(ST.follows()) !== pickerBefore) render();
  const back = pickerFrom && pickerFrom.isConnected ? pickerFrom : document.querySelector("#followdone a, #app [data-picker]");
  pickerFrom = null;
  if (back) back.focus(); else focusPage();
}
// the league in words as the page's header has them (the part after the team and division it puts in front)
function leagueWords() {
  const e = document.querySelector(".eyebrow"), c = document.querySelector("#ctx");
  const w = e ? e.textContent.slice(c ? c.textContent.length : 0).trim() : "";
  return w || "hockey";
}
// a picker row: the whole row is the toggle. Its name is the team and the word it shows ("<team> Follow", "<team>
// Following" once on, aria-pressed agreeing), so it holds the visible label; the conference and record are only
// what it shows
const pickRow = (t) => {
  const on = ST.isFollowing(t.slug), name = disp(t.team);
  return `<button type="button" class="pkrow" data-follow="${esc(t.slug)}" data-name="${esc(name)}" aria-pressed="${on}">
    <span class="fs" aria-hidden="true">${on ? "★" : "☆"}</span><span class="pkn"><b>${esc(name)}</b><small aria-hidden="true">${esc(confFull(t.conf))}${t.record ? " · " + esc(t.record) : ""}</small></span>
    <span class="fl">${on ? "Following" : "Follow"}</span></button>`;
};
function drawPickerMine() {
  const box = $("#pkmine");
  if (!box) return;
  const f = ST.follows(), main = ST.persp ? ST.persp() : f[0];
  box.innerHTML = f.length ? `<ol class="pkmine">${f.map((id, i) => `<li><span class="pkn"><b>${esc(nameOf(id))}</b>${id === main ? "<small>Main team: the app takes its side</small>" : ""}</span>
      ${i ? `<button type="button" class="sm" data-moveup="${esc(id)}" aria-label="Move ${esc(nameOf(id))} up">↑ Up</button>` : ""}
      ${followBtn(id, nameOf(id), " sm")}</li>`).join("")}</ol>`
    : `<p class="meta">You don't follow any teams yet. Tap a team below to follow it; its games come first under My teams.</p>`;
}
function drawPickerList() {
  const box = $("#pres");
  if (!box) return;
  const q = pickerQuery.trim();
  if (q) {
    const teams = matchTeams(q);
    box.innerHTML = teams.length ? `<div class="tlist">${teams.map(pickRow).join("")}</div>` : `<p class="empty">No team matches “${esc(q)}”.</p>`;
    return;
  }
  // every team A to Z, under its first letter (each row names its conference)
  const by = {};
  for (const t of byName(TEAMS.teams)) { const k = (disp(t.team)[0] || "#").toUpperCase(); (by[k] = by[k] || []).push(t); }
  box.innerHTML = `<p class="meta">Every team, A to Z.</p>` +
    Object.keys(by).map((k) => `<h3 class="grp">${esc(k)}</h3><div class="tlist">${by[k].map(pickRow).join("")}</div>`).join("");
}
// a team followed or not from anywhere while the picker is open: redraw your teams, keep the keyboard in place
function pickerChanged(b) {
  const d = $("#picker");
  if (!d || !d.open) return;
  drawPickerMine();
  if (b && !b.isConnected) {          // its row in your teams went: the same team in the list below, else the search
    const same = d.querySelector(`#pres [data-follow="${CSS.escape(b.dataset.follow)}"]`);
    (same || d.querySelector("#pq")).focus();
  }
}
function moveUp(id) {
  const f = ST.follows(), i = f.indexOf(id);
  if (i < 1) return;
  f.splice(i, 1); f.splice(i - 1, 0, id);
  ST.setFollows(f);
  renderHeader();                     // the first team is whose side the app takes
  drawPickerMine();
  const b = document.querySelector(`#pkmine [data-moveup="${CSS.escape(id)}"]`) || document.querySelector(`#pkmine [data-follow="${CSS.escape(id)}"]`);
  if (b) b.focus();
  announce(i - 1 === 0 ? `${nameOf(id)} is now your main team.` : `Moved ${nameOf(id)} up.`);
}
