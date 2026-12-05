"use strict";
// The Standings tab: what matters, the conference tables (the build team's conference with its race and
// bracket), and the NCAA projection.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

// the perspective team's name as the pipeline's files spell it (null: none, or not a league team)
function viewTeam() {
  const v = viewId();
  if (!v) return null;
  if (S && v === focusId()) return persp.team;
  const t = TEAMS && TEAMS.teams.find((x) => x.slug === v);
  return t ? t.team : null;
}

// ---------- a conference: the perspective team's, or one picked from the list ----------
// From data/conferences/<id>.json: the table, then the race and the projected bracket where the conference's
// rules let it be simulated, then its rules, each saying how it's known (sourced, with the link; inferred;
// assumed). The build team's conference keeps season.json's race and bracket (renderRace) and its own "Rules used,
// and where they come from" (every source link it always had), with the file's labels under the race's heading.
// A conference whose file can't be had shows its table from a member's team file (hub.js confTable): plainer,
// never blank.
async function renderConference(sub) {
  const seq = renderSeq;
  const el = $("#confs");
  if (!el) return;
  const own = S && S.focus && S.focus.conference;
  const pick = () => (sub === "conf" ? (viewId() ? confOfTeam(viewId()) : null) : confName(sub));
  const isOwn = (c) => !!(c && own && slugOf(c) === slugOf(own) && S.standings);
  if (!isOwn(pick())) {
    el.innerHTML = `<p class="empty">Loading the conferences…</p>`;
    await teamsLoading;
    if (seq !== renderSeq) return;
  }
  const conf = pick();
  // the list to choose from: every conference with at least two teams (a table needs two)
  const confs = TEAMS ? TEAMS.conferences.filter((c) => TEAMS.teams.filter((t) => t.conf === c).length > 1) : [];
  const chooser = confs.length ? `<nav class="confs" aria-label="Conferences">${confs.map((c) => {
    const on = conf && c === conf;
    return `<a href="#standings/${slugOf(c)}"${on ? ' class="on" aria-current="page"' : ""}>${esc(c)}</a>`;
  }).join("")}</nav>` : "";
  if (isOwn(conf)) {
    el.outerHTML = `<section class="panel" id="confs">${chooser}</section><section class="panel" id="race"></section>`;
    if (!chooser) $("#confs").remove();
    renderRace();
    ownConfRules(conf, seq);
    return;
  }
  if (!conf) {
    el.innerHTML = TEAMS ? `<h2>Conferences</h2>${chooser}<p class="empty">Pick a conference to see its table.</p>`
      : `<p class="empty">The conference tables aren't available right now. Pull down to try again.</p>`;
    return;
  }
  const members = TEAMS.teams.filter((t) => t.conf === conf);
  const v = viewId(), inIt = v && members.some((t) => t.slug === v) ? v : null;
  const C = await loadConf(conf);
  if (seq !== renderSeq || !$("#confs")) return;
  if (C && Array.isArray(C.table) && C.table.length) {
    el.innerHTML = chooser;
    el.insertAdjacentHTML("afterend", confPage(C, inIt));
    scrollHints();
    foldNotes();
    return;
  }
  // no conference file (or no table in it): the table from a member's team file
  const T = members.length ? await loadTeam(inIt || members[0].slug) : null;
  if (seq !== renderSeq || !$("#confs")) return;
  if (!T || !T.conference || !T.conference.length) {
    el.innerHTML = `${chooser}${independent(conf) ? `<p class="empty">Independents have no conference table.</p>`
      : T || C ? `<p class="empty">No ${esc(conf)} table yet this season.</p>` : loadFailed("this table")}`;
    return;
  }
  el.innerHTML = chooser;
  el.insertAdjacentHTML("afterend", confTable(T, inIt, C));
  scrollHints();
}

// how each rule is known, in words (never color alone). A rule marked sourced shows as sourced only with its link.
const RULE_STATUS = { sourced: "Sourced", inferred: "Inferred", assumed: "Assumed" };
const httpUrl = (u) => (typeof u === "string" && /^https?:\/\//.test(u) ? u : null);
const capFirst = (s) => String(s || "").replace(/^./, (c) => c.toUpperCase());
// the conference's labels ("Points inferred", "Tiebreak assumed", "Rules sourced"), for the top of its table: a
// list, so a screen reader announces it with its name
function confLabels(C) {
  const L = C && Array.isArray(C.labels) ? C.labels.filter((x) => typeof x === "string" && x) : [];
  return L.length ? `<ul class="labels" role="list" aria-label="How the rules are known">${L.map((x) => `<li class="pill">${esc(capFirst(x))}</li>`).join("")}</ul>` : "";
}
// a rule's links: its "sources" list when it has one, else its "source" (source first, so the main link leads)
function ruleLinks(r) {
  const all = [r.source || r.source_url, ...(Array.isArray(r.sources) ? r.sources : [])].map(httpUrl).filter(Boolean);
  return [...new Set(all)];
}
const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return ""; } };
// rules as a list: each one's plain sentence, how it's known (read out as "Status: …") and, where there are any,
// the links it comes from (one: "Source"; several: each by its site, or "Source 2" where two share a site)
function rulesList(rules) {
  return `<ul class="rules">${(rules || []).filter((r) => r && r.text).map((r) => {
    const urls = ruleLinks(r);
    const st = RULE_STATUS[r.status] ? r.status : "assumed";
    const shown = st === "sourced" && !urls.length ? "No source recorded" : RULE_STATUS[st];
    const one = st === "sourced" ? "Source" : "What it's based on";
    const hosts = urls.map(hostOf);
    const links = urls.length === 1 ? ` <a href="${esc(urls[0])}" target="_blank" rel="noopener">${one}</a>`
      : urls.length ? ` <span>${st === "sourced" ? "Sources" : "Based on"}: ${urls.map((u, i) => {
        const h = hosts[i], label = h && hosts.indexOf(h) === hosts.lastIndexOf(h) ? h : `Source ${i + 1}`;
        return `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(label)}</a>`;
      }).join(" · ")}</span>` : "";
    return `<li data-rule="${esc(r.rule)}" data-status="${st === "sourced" && !urls.length ? "unsourced" : st}"><span class="sr">Status: </span><span class="pill rst">${esc(shown)}</span><span class="sr">. </span>
      <span>${esc(r.text)}${links}${r.note ? `<small class="meta">${esc(capFirst(r.note))}</small>` : ""}</span></li>`;
  }).join("")}</ul>`;
}
const RULES_KEY = "Sourced: a published rule or announcement says so (linked). Inferred: worked out from published results, a source whose link isn't recorded, or a published rule followed only in part or in its own way. Assumed: nothing published was found, so it's our best guess.";
function rulesPanel(C) {
  const rules = (C.rules || []).filter((r) => r && r.text);
  if (!rules.length) return "";
  return `<section class="panel" id="confrules"><h2>${esc(C.code)} rules</h2>
    <p class="meta">What the standings and simulations use, and how each is known.</p>
    ${rulesList(rules)}
    <p class="note">${RULES_KEY}</p></section>`;
}
// the build team's conference: its file's labels under the race's heading, in the space renderRace kept for them
// (drawn with the table when the file was already here). Its rules stay the race's own "Rules used, and where they
// come from", which has every source the family's page always had; no second rules list.
async function ownConfRules(conf, seq) {
  const race = $("#race");
  if (!race || !race.querySelector(".labels[data-wait]")) return;
  const C = await loadConf(conf);
  const spot = $("#race .labels[data-wait]");
  if (seq !== renderSeq || !spot) return;
  const labels = confLabels(C);
  if (labels) spot.outerHTML = labels; else spot.remove();
}
// renderRace's line under its heading: the labels if the conference's file is here, else room kept for them
const raceLabels = () => confLabels(confNow(focusConf())) || `<ul class="labels" data-wait aria-hidden="true"></ul>`;

// a team id's name as the pipeline's files spell it (for tlink, followClass and the brackets), and its row class
const teamNameOf = (id) => (teamRow(id) || {}).team || nameOf(id);
const followClassOf = (id) => (id && id === viewId() ? "is-perspective" : id && ST.isFollowing(id) ? "is-followed" : "");

// a table row's points: a total that splits a shootout whose winner isn't known yet is marked provisional ("9.5*")
const unsettled = (r) => !!(r && Number.isInteger(r.so_unknown) && r.so_unknown > 0);
const ptsCell = (r) => (!r || r.pts == null ? "–" : `${esc(r.pts)}${unsettled(r) ? `<span aria-hidden="true">*</span><span class="sr"> (provisional)</span>` : ""}`);
const SPLIT_NOTE = "* Provisional: includes a shootout whose winner isn't known yet, so its points are split evenly between the two teams until it is.";
// rows in standings order: most points first (a provisional total counts as it stands), then the given order
const byPoints = (rows, pts) => rows.map((r, i) => [r, i]).sort((a, b) => ((pts(b[0]) ?? -1) - (pts(a[0]) ?? -1)) || a[1] - b[1]).map((x) => x[0]);

// what the table can't show: conference games missing from our schedule (schedule_gap), members with no season
const confGaps = (C) => (C.schedule_gap && C.schedule_gap.text ? `<p class="note" id="confgap">${esc(C.schedule_gap.text)}</p>` : "") +
  (Array.isArray(C.not_playing) ? C.not_playing.filter((x) => x && x.text).map((x) => `<p class="note">${esc(x.text)}${x.source ? ` <a href="${esc(x.source)}" target="_blank" rel="noopener">Source</a>` : ""}</p>`).join("") : "");
// a conference page from its file: table, race and bracket (when simulated), rules
function confPage(C, me) {
  const byPts = C.table_order === "points";
  const rows = C.table.map((r) => {
    const name = nameOf(r.id);
    return `<tr class="${r.id === me ? "is-perspective" : followClassOf(r.id)}"><td>${r.id === me ? esc(name) : teamLink(r.id, name)}${followMarkOf(r.id)}</td><td>${esc(r.rec)}</td>${byPts ? `<td>${ptsCell(r)}</td>` : ""}</tr>`;
  }).join("");
  const pts = (C.rules || []).find((r) => r.rule === "points");
  const note = !byPts ? "Conference games played so far, as wins, losses and ties. The order is our estimate."
    : `Conference games played so far.${pts ? ` Points: ${esc(pts.text)} (${esc((RULE_STATUS[pts.status] || "Assumed").toLowerCase())}; see the rules below).` : ""}`;
  const split = byPts && C.table.some(unsettled) ? `<p class="note" data-split>${SPLIT_NOTE}</p>` : "";
  const table = `<section class="panel" id="conftable"><h2>${esc(C.code)} table</h2>
    ${confLabels(C)}${byPts ? "" : `<p class="meta">This conference's points system isn't recorded here, so the table shows W-L-T only.</p>`}
    <div class="tbl"><table><thead><tr><th scope="col">Team</th><th scope="col">W-L-T</th>${byPts ? `<th scope="col" aria-sort="descending">Pts</th>` : ""}</tr></thead><tbody>${rows}</tbody></table></div>
    <p class="note">${note}</p>${split}${confGaps(C)}</section>`;
  // every conference's rules, a record-ordered one's too (its automatic bid, its tournament format and how each is known)
  return table + (C.race && C.race.teams && C.race.teams.length ? confRace(C) : "") + rulesPanel(C);
}

// a simulated conference race (data/conferences race) and its projected bracket from the format's template
function confRace(C) {
  const R = C.race, B = C.bracket, p = pctTxt;
  const now = Object.fromEntries(C.table.map((r) => [r.id, r]));
  const byes = B && whole(B.byes) > 0 && R.teams.some((t) => t.bye != null);
  const sims = whole(R.sims).toLocaleString();
  // listed like the table: by points so far, tied teams in the table's (tiebreak) order, so both read the same
  const ptsNow = (t) => (now[t.id] && typeof now[t.id].pts === "number" ? now[t.id].pts : null);
  const at = Object.fromEntries(C.table.map((r, i) => [r.id, i]));
  const listed = byPoints([...R.teams].sort((a, b) => ((at[a.id] ?? 1e9) - (at[b.id] ?? 1e9)) || (+b.proj_points || 0) - (+a.proj_points || 0)), ptsNow);
  const rows = listed.map((t) => `<tr class="${followClassOf(t.id)}"><td>${teamLink(t.id, nameOf(t.id))}${followMarkOf(t.id)}</td>
      <td>${ptsCell(now[t.id])}</td><td>${whole(t.proj_points)}</td><td>${p(t.first)}</td>
      ${byes ? `<td>${t.bye == null ? "–" : p(t.bye)}</td>` : ""}<td>${p(t.playoffs)}</td><td>${p(t.title)}</td></tr>`).join("");
  const title = C.automatic_bid ? "Title (NCAA bid)" : "Title";
  return `<section class="panel" id="confrace"><div class="between"><h2>${esc(C.code)} race</h2><span class="meta">${sims} simulated seasons</span></div>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Team</th><th scope="col" aria-sort="descending">Pts</th><th scope="col">Proj.</th><th scope="col">1st</th>
      ${byes ? `<th scope="col">Bye</th>` : ""}<th scope="col">Playoffs</th><th scope="col">${title}</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="note">In order of points so far (tied teams in table order). "Proj." is projected points after the rest of the season is played out ${sims} times with the team ratings.${byes ? ` Bye: a top-${whole(B.byes)} finish.` : ""}${B ? ` Playoffs: one of the ${whole(B.teams)} teams in the conference tournament.` : ""} Title: wins the conference tournament${C.automatic_bid ? " and its automatic NCAA bid" : ""}. The rules these use, and how sure each is, are below.</p>${listed.some((t) => unsettled(now[t.id])) ? `<p class="note">${SPLIT_NOTE}</p>` : ""}
    ${B ? confBracket(C) : ""}</section>`;
}

// the tournament drawn from its template (bracket by seed), with the seeds the season most likely ends with: the
// race's teams in projected-points order. Later rounds name where each team comes from; the last box is the
// likeliest champion.
function confBracket(C) {
  const R = C.race, B = C.bracket;
  if (!B.rounds || B.rounds.length < 2) return "";
  const seedSlot = (n) => {
    const t = R.teams[n - 1];
    return t ? { team: teamNameOf(t.id), seed: n, num: pctTxt((t.places || [])[n - 1] || 0) } : { seed: n };
  };
  const gameName = (gid) => {
    for (const rd of B.rounds) {
      const g = rd.games.find((x) => x.id === gid);
      if (g) return esc(g.slots.every((x) => x.seed) ? `${whole(g.slots[0].seed)} v ${whole(g.slots[1].seed)}` : capFirst(rd.name).replace(/s$/, ""));
    }
    return esc(gid);
  };
  const host = (rd) => (rd.series ? "series at the higher seed" : rd.host === "highest_seed_left" ? "at the highest seed left"
    : rd.host === "semifinal_site" ? "where the semifinals were played" : "at the higher seed");
  const cols = B.rounds.map((rd, c) => {
    const prev = c ? B.rounds[c - 1].games.map((g) => g.id) : [];
    const used = new Set();
    const cards = rd.games.map((g) => {
      const from = [], slots = g.slots.map((x) => {
        if (x.seed) { from.push(null); return seedSlot(whole(x.seed)); }
        if (x.winner) { const k = prev.indexOf(x.winner); from.push(k >= 0 ? k : null); if (k >= 0) used.add(k); return { sub: `winner of ${gameName(x.winner)}` }; }
        const k = prev.findIndex((id, i) => !used.has(i) && (x.lowest_seed_of || x.highest_seed_of || []).includes(id));
        if (k >= 0) used.add(k);
        from.push(k >= 0 ? k : null);
        return { sub: x.lowest_seed_of ? "lowest seed left" : "highest seed left" };
      });
      return { from, slots };
    });
    return { title: capFirst(rd.name), sub: c ? host(rd) : `${host(rd)} · chance of each seed`, cards };
  });
  const title = Object.fromEntries(R.teams.map((t) => [teamNameOf(t.id), t.title]));
  const ch = likeliest(Object.keys(title), (t) => title[t]);
  return `<h2 style="margin-top:6px">Projected bracket</h2>
    <p class="bk-legend">The seeds the season most likely ends with, and each team's chance of finishing in that place. ${B.reseed ? "The winners are reseeded: the top seed meets the lowest seed left. " : ""}The last box is the likeliest champion and its chance.</p>
    ${bracketHTML("bk-c-" + esc(C.id), cols, { ...ch, seed: (R.teams.findIndex((t) => teamNameOf(t.id) === ch.team) + 1) || "", headSub: C.automatic_bid ? `wins the ${C.code} and its NCAA bid` : `wins the ${C.code}` })}`;
}

// ---------- conference race ----------
function renderRace() {
  const el = $("#race"), R = S.standings;
  if (!R) { el.remove(); return; }
  const rec = (r) => r.map((x) => (Number.isInteger(x) ? x : x.toFixed(0))).join("-");
  const p = pctTxt;
  el.innerHTML = `<div class="between"><h2>${esc(focusConf() || "Conference")} race</h2><span class="meta">${whole(R.games_left)} conference games left</span></div>
    ${raceLabels()}
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Team</th><th scope="col">Record</th><th scope="col" aria-sort="descending">Pts</th><th scope="col">Proj.</th><th scope="col">1st</th><th scope="col">Top 2</th></tr></thead><tbody>
    ${byPoints(R.table, (r) => (typeof r.points === "number" ? r.points : null)).map((r) => `<tr class="${followClass(r.team)}"><td>${tlink(r.team)}${followMark(r.team)}</td><td>${rec(r.now)}${r.ol ? `<small> (${r.ol} OTL)</small>` : ""}</td><td>${r.points}</td>
      <td>${Math.round(r.proj_points)}</td><td>${p(r.first)}</td><td>${p(r.top2)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note">Conference games only, in order of points so far (tied teams by projected points). "Proj." is projected points after the rest of the season is played out ${R.sims.toLocaleString()} times with the team ratings. ${R.rules ? `Points: ${esc(R.rules.points)}.` : ""}</p>
    ${bracketBlock(R)}`;
}

// ---------- brackets: one drawing for the build team's conference playoffs and the NCAA tournament ----------
// cols: [{title, sub, cards: [{slots: [slot, slot], from: [k | null, k | null]}]}]: from[j] is the card in the
// column before whose winner fills slot j (null: a bye, or the first round). The second column's slots each
// get a lane; a first-round game sits on the lane of the slot it feeds; every later card sits midway
// between the cards that feed it. champ: {team, num, sub} for the last box. slot: {team, seed, num, sub, win, lose}
const BK = { w: 176, gap: 30, slot: 44, head: 44, lane: 100, bye: 50 };
function bracketHTML(id, cols, champ, focusTeam = viewTeam()) {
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
  const line = (x1, y1, x2, y2, hot) => paths.push(`<path d="M${x1} ${y1}H${x1 + gap / 2}V${y2}H${x2}" fill="none" stroke="${hot ? "var(--team-mark)" : "var(--line)"}" stroke-width="${hot ? 2 : 1.5}"/>`);
  for (let c = 1; c < cols.length; c++) cols[c].cards.forEach((card, i) => card.from.forEach((k, j) => {
    if (k == null || mid[c - 1][k] == null) return;
    const t = card.slots[j].team;
    line(X(c - 1) + w, mid[c - 1][k], X(c), slotY(c, i, j), t === focusTeam && winner(cols[c - 1].cards[k]) === t);
  }));
  const last = cols.length - 1;
  if (champ) line(X(last) + w, mid[last][0], X(last + 1), mid[last][0], champ.team === focusTeam && winner(cols[last].cards[0]) === focusTeam);
  const slotHTML = (s) => `<div class="bk-slot${s.win ? " win" : ""}${s.lose ? " lose" : ""}${s.team && followClass(s.team) ? " " + followClass(s.team) : ""}">
      <span class="bk-seed">${s.seed || ""}</span>
      <span class="bk-team"><b>${s.team ? `<span class="bk-name">${tlink(s.team)}</span>${followMark(s.team)}` : "–"}</b>${s.sub ? `<small>${s.sub}</small>` : ""}</span>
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
  if (sc) sc.scrollTo({ left: Math.max(0, +b.dataset.x - 4), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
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
const npiTxt = (x) => (typeof x === "number" && isFinite(x) ? x.toFixed(1) : "–");
const pctTxt = (x) => (x == null ? "–" : x >= 0.995 ? ">99%" : x > 0 && x < 0.005 ? "<1%" : Math.round(x * 100) + "%");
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

// ---------- the build team's conference playoff bracket (focusConf) ----------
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
  const drawn = fin ? bracketHTML("bk-conf", [
    { title: "First round", sub: "chance to win the game", cards: r1 },
    { title: "Semifinals", sub: "reseeded · chance to be here", cards: semis },
    { title: "Final", sub: "at the higher seed", cards: [fin] },
  ], { ...ch, seed: seedOf(ch.team), headSub: `wins the ${focusConf() || "conference"} and its NCAA bid` }) : "";
  const us = R.table.find((r) => isPersp(r.team));
  return `<h2 style="margin-top:6px">Playoff bracket</h2>
    <p class="bk-legend">The most likely way the playoffs go, from the seeds the season most likely ends with. <b>Bold</b>: projected to advance.</p>
    ${drawn}
    ${us ? `<div class="stats3">
      <div class="stat"><b>${p(us.playoffs.semis)}</b><small>${esc(persp.name)} reaches the semis</small></div>
      <div class="stat"><b>${p(us.playoffs.final)}</b><small>reaches the final</small></div>
      <div class="stat"><b>${p(us.playoffs.champion)}</b><small>wins the ${esc(focusConf() || "conference")} (and the automatic NCAA bid)</small></div>
    </div>` : ""}
    <p class="note">First round: each team's chance to win that game. Semifinals onward: the likeliest team in each spot and its chance to get there ("or" names the next likeliest). The semifinals are reseeded, so the top seed meets the lowest seed left. Every number comes from ${R.sims.toLocaleString()} simulated seasons and playoffs, seeding uncertainty included (playoff overtime runs until a goal).</p>
    ${R.rules ? `<details class="rules-used"><summary>Rules used, and where they come from</summary><div class="note" style="margin-top:8px">
      <p style="margin:0 0 6px"><b>Format:</b> ${esc(R.rules.format)}.</p>
      <p style="margin:0 0 6px"><b>Points:</b> ${esc(R.rules.points)}. Checked: every team's points in USCHO's 2025-26 and current tables add up this way.</p>
      <p style="margin:0 0 6px"><b>Tiebreakers (assumed):</b> ${esc(R.rules.tiebreak_assumed)}. ${esc(R.rules.tiebreak_note || `${focusConf() || "The conference"}'s tiebreaker policy isn't published anywhere we could find.`)}</p>
      <p style="margin:0">Sources: ${R.rules.sources.map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join(" · ")}</p>
    </div></details>` : ""}`;
}

// ---------- what matters for the team ----------
// The perspective team's (with none, the build team's). The build team's comes from season.json, as it always has
// (renderMatters below, unchanged); any other team's from data/matters/<id>.json (renderMattersFor).
function renderMatters() {
  const el = $("#matters"), M = S.ncaa && S.ncaa.what_matters;
  if (!el) return;
  const v = viewId();
  if (v && v !== focusId()) { renderMattersFor(v); return; }
  if (!M) { el.remove(); return; }
  const p = pctTxt;
  const d = (s) => esc(dateTxt(s, { weekday: "short", month: "short", day: "numeric" }));
  const ord = (n) => whole(n) + (["th", "st", "nd", "rd"][whole(n)] || "th");
  const label = (g, r) => (r === "tie" ? "Tie" : isPersp(r) ? `${persp.name} wins` : g.own ? `${disp(r)} wins` : `${disp(r)} wins`);
  const delta = (x, base) => { const v = Math.round((x - base) * 100); return v ? `<small class="${v > 0 ? "up" : "down"}">${v > 0 ? "+" : ""}${v}</small>` : ""; };
  const games = M.games.map((g) => `<div class="kg">
      <div class="between"><span><b>${tlink(g.away)} at ${tlink(g.home)}</b><small class="meta"> · ${d(g.date)}${g.conf && focusConf() ? ` · ${esc(focusConf())}` : ""}</small></span>
        ${g.own ? `<span class="pill">${esc(persp.name)} game</span>` : ""}</div>
      <div class="ifs">${g.if.map((o) => `<div class="if"><span>${esc(label(g, o.result))}</span>
        <span><b>${p(o.field)}</b>${delta(o.field, M.base.field)}<small>NCAA</small></span>
        <span><b>${p(o.top2)}</b>${delta(o.top2, M.base.top2)}<small>${esc(focusConf() || "conference")} top 2</small></span></div>`).join("")}</div>
    </div>`).join("");
  const maxF = Math.max(...M.by_finish.map((r) => r.field), 0.01);
  el.innerHTML = `<div class="between"><h2>What matters for ${esc(persp.name)}</h2><span class="meta">Now ${p(M.base.field)} to make the NCAA, ${p(M.base.top2)} top 2</span></div>
    ${games ? `<p class="note">The games in the next ${whole(M.days)} days that move ${esc(persp.name)}'s chances most: ${esc(persp.name)}'s NCAA chance and its chance of a top-2 ${esc(focusConf() || "conference")} seed (a bye and a home semifinal) after each result, with the change from today. Other teams' games matter through the NCAA Power Index: when a team loses, every team that played it gets a weaker strength of schedule, and conference rivals of ${esc(persp.name)}'s at-large competitors move too.</p>${games}` : `<p class="empty">No games in the next ${whole(M.days)} days move ${esc(persp.name)}'s chances much.</p>`}
    <h2 style="margin-top:4px">If ${esc(persp.name)} finishes…</h2>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">${esc(focusConf() || "Conference")} finish</th><th scope="col">How likely</th><th scope="col">NCAA chance</th><th scope="col"></th></tr></thead><tbody>
      ${M.by_finish.map((r) => `<tr><td>${ord(r.seed)}${r.seed > 6 ? " (out of the playoffs)" : r.seed <= 2 ? " (bye)" : ""}</td><td>${p(r.chance)}</td><td>${p(r.field)}</td>
        <td style="width:35%"><div class="bar thin"><div style="width:${(r.field / maxF) * 100}%;background:var(--team-mark)"></div></div></td></tr>`).join("")}
    </tbody></table></div>
    <h2 style="margin-top:4px">If ${esc(persp.name)} wins…</h2>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Of ${whole(M.games_left)} regular-season games left</th><th scope="col">How likely</th><th scope="col">NCAA chance</th></tr></thead><tbody>
      ${M.by_wins.map((r) => `<tr><td>${whole(r.wins)} win${whole(r.wins) === 1 ? "" : "s"}</td><td>${p(r.chance)}</td><td>${p(r.field)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note">All from the same ${whole(S.ncaa.sims).toLocaleString()} simulated seasons as the brackets below: each simulated season is sorted by what happened in it. NCAA chance includes winning the ${esc(focusConf() || "conference")}'s automatic bid.</p>`;
}

// What matters for any team, from its data/matters/<id>.json (team ids, its conference's own bye count): the key
// games of the next weeks with its NCAA chance (and bye chance, where its conference has byes) after each result,
// then the same by conference finish and by wins. A missing file: says so and points to the tables.
async function renderMattersFor(id) {
  const seq = renderSeq, el = $("#matters");
  el.innerHTML = `<p class="empty">Loading what matters for ${esc(nameOf(id))}…</p>`;
  const M = await loadMatters(id);
  await teamsLoading;
  if (seq !== renderSeq || !$("#matters")) return;
  const name = nameOf(id);
  if (!M || !Array.isArray(M.games)) {
    el.innerHTML = `<h2>What matters for ${esc(name)}</h2><p class="empty">This isn't available right now. Pull down to try again, or see the <a href="#standings/conf">conference table</a> and the <a href="#standings/ncaa">NCAA picture</a>.</p>`;
    return;
  }
  const p = pctTxt, conf = M.conference || confOfTeam(id) || "conference";
  const byesN = whole(M.byes), playoffN = whole(M.playoff_teams), days = whole(M.days);
  const hasBye = byesN > 0 && M.base && M.base.bye != null;
  const byeTxt = hasBye ? `${conf} bye (top ${byesN})` : "";
  const d = (s) => esc(dateTxt(s, { weekday: "short", month: "short", day: "numeric" }));
  const delta = (x, base) => { if (x == null || base == null) return ""; const v = Math.round((x - base) * 100); return v ? `<small class="${v > 0 ? "up" : "down"}">${v > 0 ? "+" : ""}${v}</small>` : ""; };
  const label = (r) => (r === "tie" ? "Tie" : `${nameOf(r)} wins`);
  const games = M.games.map((g) => `<div class="kg">
      <div class="between"><span><b>${teamLink(g.away, nameOf(g.away))} at ${teamLink(g.home, nameOf(g.home))}</b><small class="meta"> · ${d(g.date)}${g.conf ? ` · ${esc(conf)}` : ""}</small></span>
        ${g.own ? `<span class="pill">${esc(name)} game</span>` : ""}</div>
      <div class="ifs">${(g.if || []).map((o) => `<div class="if${hasBye ? "" : " two"}"><span>${esc(label(o.result))}</span>
        <span><b>${p(o.field)}</b>${delta(o.field, M.base.field)}<small>NCAA</small></span>
        ${hasBye ? `<span><b>${o.bye == null ? "–" : p(o.bye)}</b>${delta(o.bye, M.base.bye)}<small>${esc(conf)} bye</small></span>` : ""}</div>`).join("")}</div>
    </div>`).join("");
  const fin = M.by_finish || [], wins = M.by_wins || [];
  const maxF = Math.max(...fin.map((r) => r.field), 0.01);
  el.innerHTML = `<div class="between"><h2>What matters for ${esc(name)}</h2><span class="meta">Now ${p(M.base.field)} to make the NCAA${hasBye ? `, ${p(M.base.bye)} ${esc(conf)} bye` : ""}</span></div>
    ${games ? `<p class="note">The games in the next ${days} days that move ${esc(name)}'s chances most: its NCAA chance${hasBye ? ` and its chance of a ${esc(byeTxt)}` : ""} after each result, with the change from today. Other teams' games matter through the NCAA Power Index: when a team loses, every team that played it gets a weaker strength of schedule, and conference rivals of ${esc(name)}'s at-large competitors move too.</p>${games}` : `<p class="empty">No games in the next ${days} days move ${esc(name)}'s chances much.</p>`}
    ${fin.length ? `<h2 style="margin-top:4px">If ${esc(name)} finishes…</h2>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">${esc(conf)} finish</th><th scope="col">How likely</th><th scope="col">NCAA chance</th><th scope="col"></th></tr></thead><tbody>
      ${fin.map((r) => { const k = whole(r.seed); return `<tr><td>${ordinal(k)}${playoffN && k > playoffN ? " (out of the playoffs)" : byesN && k <= byesN ? " (bye)" : ""}</td><td>${p(r.chance)}</td><td>${p(r.field)}</td>
        <td style="width:35%"><div class="bar thin"><div style="width:${(r.field / maxF) * 100}%;background:var(--muted)"></div></div></td></tr>`; }).join("")}
    </tbody></table></div>` : `<p class="meta">No conference finishes here: ${independent(conf) ? "independents have no conference table, so only the NCAA chances are simulated" : "with no rules recorded for the conference, its standings aren't simulated, only the NCAA chances"}.</p>`}
    ${wins.length ? `<h2 style="margin-top:4px">If ${esc(name)} wins…</h2>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Of ${whole(M.games_left)} regular-season games left</th><th scope="col">How likely</th><th scope="col">NCAA chance</th></tr></thead><tbody>
      ${wins.map((r) => `<tr><td>${whole(r.wins)} win${whole(r.wins) === 1 ? "" : "s"}</td><td>${p(r.chance)}</td><td>${p(r.field)}</td></tr>`).join("")}
    </tbody></table></div>` : ""}
    <p class="note">All from the same ${whole(M.sims).toLocaleString()} simulated seasons as the NCAA bracket: each simulated season is sorted by what happened in it.${M.base.aq > 0 ? ` NCAA chance includes winning the ${esc(conf)}'s automatic bid.` : ""}</p>`;
  foldNotes();
}

// ---------- NCAA tournament projection ----------
// Its numbers (field size, byes, at-large picks, the finals host and year) come from the tournament descriptor
// (data/league.json tournament); without it, from the projected bracket itself. The perspective team is
// highlighted wherever it appears, and its outlook leads.
async function renderNcaa() {
  const seq = renderSeq, el = $("#ncaa"), N = S.ncaa;
  if (!el) return;
  if (!N || !N.bracket) { el.remove(); return; }
  const B = N.bracket, row = Object.fromEntries(N.table.map((r) => [r.team, r]));
  const vt = viewTeam(), us = vt ? row[vt] : null;           // the perspective team's outlook (none: just the picture)
  el.innerHTML = `<p class="empty">Loading the NCAA picture…</p>`;
  const [L, UC] = await Promise.all([loadLeague(), us ? loadConf(us.conf) : null]);
  if (seq !== renderSeq || !$("#ncaa")) return;
  const D = (L && L.tournament && L.tournament.kind === "ncaa" && L.tournament) || {};
  const int = (x, d) => (Number.isInteger(x) && x > 0 ? x : d);
  // without the descriptor, from the bracket: the seeded teams (byes) and two teams in each first-round game, and
  // the bracket's own list of at-large picks
  const fieldN = int(D.field_size, B.seeds.length + 2 * B.first_round.length);
  const byesN = int(D.byes, B.quarters.filter((q) => q.host).length);
  const atLarge = int(D.at_large, (B.at_large || []).length);
  const when = D.selection_day && /^\d{4}-\d\d-\d\d$/.test(D.selection_day) ? dateTxt(D.selection_day, { month: "long" }) : "";
  const year = int(D.year, 0);
  const hostId = typeof D.host === "string" && teamRow(D.host) ? D.host : null;
  const p = pctTxt;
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
  const site = hostId ? nameOf(hostId) : (B.finals_site || "").split(" (")[0];
  const drawn = bracketHTML("bk-ncaa", [
    { title: "First round", sub: "chance to win the game", cards: r1 },
    { title: "Quarterfinals", sub: "at the higher seed · chance to be here", cards: qf },
    { title: "Frozen Four", sub: site ? `at ${site}` : "", cards: ff },
    { title: "Championship", sub: site ? `at ${site}` : "", cards: [fin] },
  ], { ...ch, headSub: "in this bracket" });
  // its conference gives no automatic bid: as the conference's file says, or without it, as the bracket's list of
  // automatic bids (one per conference that has one) says
  const noAQ = !!us && (UC ? UC.automatic_bid === false : !Object.prototype.hasOwnProperty.call(B.aq || {}, us.conf));
  const indie = !!us && independent(us.conf);
  // the likeliest teams, plus every team the bracket or the "first teams out" line names, so none is unexplained
  const named = new Set([...(B.first_out || []), ...B.seeds.map((x) => x.team), ...G.flatMap((m) => [m.home, m.away])]);
  const top = new Set(N.table.filter((r) => r.field >= 0.01).slice(0, 18).map((r) => r.team));
  const list = N.table.filter((r) => top.has(r.team) || named.has(r.team));
  const outs = (B.first_out || []).filter((t) => row[t]);
  const seedTxt = B.seeds.filter((x) => typeof x.npi === "number").map((x) => `${whole(x.seed)} ${esc(disp(x.team))} ${npiTxt(x.npi)}`).join(", ");
  const dRules = Array.isArray(D.rules) ? D.rules.filter((r) => r && r.text) : [];
  el.innerHTML = `<div class="between"><h2>NCAA tournament</h2><span class="meta">${whole(fieldN)} teams${when || year ? `, ${esc([when, year || ""].filter(Boolean).join(" "))}` : ""}</span></div>
    ${us ? `<div class="stats3">
      <div class="stat"><b>${p(us.field)}</b><small>${esc(disp(us.team))} makes the NCAA field</small></div>
      ${noAQ ? `<div class="stat"><b>${p(us.at_large)}</b><small>at-large bid (${indie ? "no automatic bid as an independent" : `the ${esc(us.conf)} has no automatic bid`})</small></div>`
        : `<div class="stat"><b>${p(us.aq)} + ${p(us.at_large)}</b><small>${esc(us.conf)} title (automatic bid) + at-large bid</small></div>`}
      <div class="stat"><b>${p(us.semis)}</b><small>reaches the Frozen Four${site ? ` (at ${esc(site)})` : ""}</small></div>
    </div>` : ""}
    <h2 style="margin-top:6px">Projected bracket</h2>
    <p class="bk-legend">The most likely ${fieldN}-team field. Seeds come from projected NPI, each team's average NPI at the end of the simulated seasons, so they can differ from today's NPI in the table below${seedTxt ? ` (${seedTxt})` : ""}. The top ${byesN} get byes. <b>Bold</b>: projected to advance.${outs.length ? ` First teams out (in the table below): ${outs.map((t) => esc(disp(t))).join(", ")}.` : ""}</p>
    ${drawn}
    <p class="note">First round: each team's chance to win that game. Quarterfinals onward: the likeliest team in each spot and its chance to get there in this bracket ("or" names the next likeliest). The title chances in the table below come from all ${N.sims.toLocaleString()} simulated seasons, so they also count fields that differ from this one.</p>
    <div class="tbl"><table class="tight"><thead><tr><th scope="col">Team</th><th scope="col"><abbr title="NCAA Power Index">NPI</abbr></th><th scope="col">Makes it</th><th scope="col">Auto bid</th><th scope="col">At-large</th><th scope="col">Bye</th><th scope="col">Title</th></tr></thead><tbody>
      ${list.map((r) => `<tr class="${followClass(r.team)}"><td>${tlink(r.team)}${followMark(r.team)}<small class="meta"> ${esc(r.conf)}</small></td><td>${r.npi_now.toFixed(1)}</td>
        <td>${p(r.field)}</td><td>${p(r.aq)}</td><td>${p(r.at_large)}</td><td>${p(r.bye)}</td><td>${p(r.champion)}</td></tr>`).join("")}
      ${us && !list.includes(us) ? `<tr class="is-perspective"><td>${esc(disp(us.team))}${followMark(us.team)}<small class="meta"> ${esc(us.conf)}</small></td><td>${us.npi_now.toFixed(1)}</td><td>${p(us.field)}</td><td>${p(us.aq)}</td><td>${p(us.at_large)}</td><td>${p(us.bye)}</td><td>${p(us.champion)}</td></tr>` : ""}
    </tbody></table></div>
    ${Object.values(N.schedule_gaps || {}).filter((g) => g && g.withheld && g.text).map((g) => `<p class="note" data-gap>${esc(g.text)}</p>`).join("")}
    <p class="note">NPI is the NCAA Power Index today, computed with the committee's published formula from every ${DIVISION}game so far. Makes it: chance to make the ${fieldN}-team field; Auto bid: as a conference champion (the automatic qualifier); At-large: as one of the ${atLarge} at-large picks; Bye: a top-${byesN} seed.</p>
    <details><summary>Rules used, checks, and what's approximated</summary><div class="note" style="margin-top:8px">
      <p style="margin:0 0 6px"><b>Field:</b> ${esc(N.rules.field)}</p>
      <p style="margin:0 0 6px"><b>NPI:</b> ${esc(N.rules.npi)}</p>
      <p style="margin:0 0 6px"><b>Bracket:</b> ${esc(N.rules.bracket)}</p>
      <p style="margin:0 0 6px"><b>Checked:</b> ${N.rules.checks.map(esc).join(" ")}</p>
      ${dRules.length ? `<p style="margin:0 0 6px"><b>The tournament${year ? ` (${year})` : ""}:</b></p>${rulesList(dRules)}` : ""}
      <p style="margin:0 0 6px"><b>Conference tournaments:</b> each conference's page has its table and, where its rules are recorded, its format and how sure each rule is: ${(TEAMS ? TEAMS.conferences.filter((c) => TEAMS.teams.filter((t) => t.conf === c).length > 1) : Object.keys(N.conference_rules || {})).map((c) => `<a href="#standings/${esc(slugOf(c))}">${esc(c)}</a>`).join(" · ")}.</p>
      <p style="margin:0 0 6px"><b>Approximations:</b></p><ul style="margin:0 0 6px;padding-left:18px">${N.rules.approximations.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
      <p style="margin:0">Sources: ${N.rules.sources.map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join(" · ")}</p>
    </div></details>`;
  scrollHints();
  foldNotes();
}
