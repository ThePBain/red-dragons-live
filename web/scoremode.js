"use strict";
// Scorer mode's screen (#score). scorer.js does the math: your entries become a feed.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

// ---------- scorer mode: you enter the game (scorer.js turns your entries into a feed) ----------
// Your entries are kept on this phone. While you're scoring a game, the live card runs from them
// instead of the official live stats (unless you switch back on the scoring page).
const usSide = (g) => (g.venue === "away" ? "away" : "home");
// the build team (season.json's team): its name keys this phone's saved entries (SC.keyOf), so it must stay
// exactly as the data spells it
const scoreGame = (g) => {
  const us = persp.team, them = g.team || g.opponent;
  const n = S.games.filter((x) => x.date === g.date && (x.team || x.opponent) === them).indexOf(g) + 1;   // a doubleheader's 2nd game: n = 2
  return { date: g.date, n, playoff: !!g.playoff, home: g.venue === "away" ? them : us, away: g.venue === "away" ? us : them };
};
const FRESH = 6 * 3600 * 1000;        // older entries (a practice run, an earlier game) aren't shown as live
const srcKey = (g) => "rdl-score-src-" + SC.keyOf(scoreGame(g));
const scorePref = (g) => { try { return localStorage.getItem(srcKey(g)); } catch (e) { return null; } };
const newestEntry = (all) => Math.max(0, ...all.map((e) => e.created_at || 0));
function scoringOn(g) {
  if (!SC || !g || g.final || g.demo || scorePref(g) === "official") return false;
  const all = SC.load(scoreGame(g)).filter((e) => !e.removed);
  return all.length > 0 && Date.now() - newestEntry(all) < FRESH;
}
function scorerLive(g) {
  const sg = scoreGame(g), feed = SC.toFeed(SC.load(sg), sg);
  const w = O.walk(feed, TEAM, livePre(g, feed), { playoff: g.playoff });
  if (feed.Game.IsComplete) w.state.final = true;
  const ck = feed.Scorer.clock, before = live && live.game === g && live.walk ? live.walk.state : null;
  live = { game: g, feed, walk: w, fetchedAt: Date.now(), changedAt: Date.now(), nPlays: feed.Plays.length, mine: true,
    // the clock runs on from your last entry for at most 5 game minutes (about 9 real ones), then waits for you
    clk: { p: ck.p, e: ck.e, t: ck.t || Date.now(), rate: SC.RATE, cap: 300, running: ck.running && !w.state.final, whistle: false, dir: "up" } };
  announceGoals(before, w, g);
}
// read goals, a new period and the final aloud for screen readers (the live region is announced politely), with
// the followed team's win chance after it: before is the last state, w the walk now (game.js sayChange)
function announceGoals(before, w, g) {
  if (!before) return;
  const s = w.series && w.series.length ? w.series[w.series.length - 1][1] : null;
  sayChange(playSnap(before), w, { us: persp.name, them: g.opponent }, s == null ? null : { name: persp.name, p: s });
}

let scEdit = null;                    // the entry open in the editor
let scClearAt = 0;                    // "tap again to delete": armed until this time
let scOk = null;                      // the last tap, shown briefly under the buttons: {text, until}
// What's typed in the open editor and not saved yet: a tap on another button redraws the page, and
// the typing must survive it (the editor is redrawn from the saved entry otherwise)
function scDraft() {
  const f = $("#scForm");
  if (!f || !f.dataset.id) return null;
  const v = {};
  for (const el of f.elements) if (el.name) v[el.name] = el.value;
  return { id: f.dataset.id, v };             // the entry this form was typed for (not whatever opens next)
}
function renderScorer() {
  $("#app").insertAdjacentHTML("beforeend", `${backHome()}<section class="panel" id="scorer"></section>`);
  drawScorer();
}
function scorerClock() {
  const c = $("#scorer .clk"), g = S && focusGame();
  if (!c || !g || !SC) return;
  const sg = scoreGame(g), all = SC.load(sg);
  if (!SC.ordered(all, g.playoff).length || SC.toFeed(all, sg).Game.IsComplete) return;
  const now = SC.estimate(all, sg);
  c.textContent = `${PER(now.period)} · ~${mmss(SC.perLen(now.period, g.playoff) - now.clock_seconds)} left`;
}
function drawScorer() {
  const el = $("#scorer");
  if (!el) return;
  const draft = scDraft();
  const g = focusGame();
  if (!g || g.demo || !SC) { el.innerHTML = `<p class="empty">There's no game to score right now.</p>`; return; }
  const sg = scoreGame(g), all = SC.load(sg), entries = SC.ordered(all, g.playoff);
  const us = usSide(g), them = us === "home" ? "away" : "home";
  const name = { [us]: persp.name, [them]: g.opponent };
  const feed = SC.toFeed(all, sg), score = { home: feed.Game.HomeTeam.Score, away: feed.Game.VisitingTeam.Score };
  const now = SC.estimate(all, sg), over = feed.Game.IsComplete;
  const newest = newestEntry(entries), old = entries.length > 0 && Date.now() - newest >= FRESH;
  const out = SC.goalieOut(all, g.playoff), armed = scClearAt > Date.now();
  const clockTxt = over ? "Final" : entries.length ? `${PER(now.period)} · ~${mmss(SC.perLen(now.period, g.playoff) - now.clock_seconds)} left` : "Not started";
  const btn = (kind, t, label) => `<button type="button" class="scb${kind === "goal" ? " goal" : ""}" data-add="${kind}" data-team="${t}"${over ? " disabled" : ""}>${label}</button>`;
  const col = (t) => `<div class="sccol"><h3 class="${t === us ? "c-cor" : "c-opp"}">${esc(name[t])}</h3>
    ${btn("goal", t, "Goal")}${btn("shot", t, "Shot on goal")}${btn("penalty", t, "Penalty")}
    ${btn(out[t] ? "goalie_back" : "goalie_pulled", t, out[t] ? "Goalie back in" : "Pull goalie")}</div>`;
  const who = (e) => (e.player ? ` (${e.player})` : "");
  const label = (e) => e.kind === "goal" ? `${name[e.team]} goal${who(e)}` : e.kind === "shot" ? `${name[e.team]} shot on goal`
    : e.kind === "penalty" ? `${name[e.team]} penalty, ${(e.penalty_seconds || 120) / 60} min${who(e)}`
    : e.kind === "goalie_pulled" ? `${name[e.team]} pulls the goalie` : e.kind === "goalie_back" ? `${name[e.team]} goalie back in` : `End of ${PER(e.period)}`;
  const when = (e) => `${PER(e.period)} <small>${mmss(SC.perLen(e.period, g.playoff) - e.clock_seconds)} left</small>`;   // as the game's plays show it
  const off = scorePref(g) === "official";
  el.innerHTML = `
    <div class="between"><h2>Scoring, ${esc(dateTxt(g.date))}</h2><span class="pill">${over ? "Final" : "On this phone"}</span></div>
    ${old ? `<div class="scold"><p class="warn">These ${entries.length} entries are from ${esc(new Date(newest).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }))}, so they aren't shown as live. Clear them to score this game fresh.</p>
      <button type="button" data-clear>${armed ? "Tap again to delete them" : "Clear old entries"}</button></div>` : ""}
    ${scoreboard(g, score[us], score[them], clockTxt)}
    <div class="scgrid">${col(us)}${col(them)}</div>
    <p class="scok" id="scOk" aria-hidden="true">${scOk && scOk.until > Date.now() ? esc(scOk.text) : ""}</p>
    <div id="scEdit"></div>
    ${over ? `<p class="meta"><b>Final.</b> To reopen the game, undo or edit the last entry.${feed.Scorer.after ? ` ${feed.Scorer.after} ${feed.Scorer.after === 1 ? "entry" : "entries"} after the final ${feed.Scorer.after === 1 ? "isn't" : "aren't"} counted.` : ""}</p>` : ""}
    <div class="row"><button type="button" data-add="period_end"${over ? " disabled" : ""}>End of ${PER(now.period)}</button>
      <button type="button" data-undo${entries.length ? "" : " disabled"}>Undo last</button></div>
    ${g.folder && entries.length ? `<p class="meta">The Today page shows ${off ? "the official live stats" : "your scoring"}.
      <button type="button" class="showall" data-src="${off ? "mine" : "official"}">${off ? "Show my scoring" : "Show the official live stats"}</button></p>` : ""}
    <h3>Your entries</h3>
    <ul class="log scl">${entries.length ? entries.slice().reverse().map((e) => `<li><span class="t">${when(e)}</span><span class="${e.team === us ? "c-cor" : e.team === them ? "c-opp" : ""}">${esc(label(e))}</span><button type="button" class="sce" data-edit="${esc(e.id)}" aria-label="Edit ${esc(label(e))}">Edit</button></li>`).join("")
      : `<li class="none"><span class="empty">Tap what happens: goals, shots on goal, penalties, pulled goalies. The live card runs the win chances from your entries.</span></li>`}</ul>
    <p class="note">Each tap is saved on this phone at once, at the time on the clock above, which runs on from your last entry at a typical pace. A goal or a penalty opens an editor, so you can set the scoreboard's exact time and the player. For now your entries stay on this phone.</p>
    ${entries.length && !old ? `<button type="button" class="showall" data-clear>${armed ? `Tap again to delete all ${entries.length} entries` : "Clear all entries"}</button>` : ""}`;
  const e = scEdit && all.find((x) => x.id === scEdit && !x.removed);
  if (e) drawEditor(g, e, name, us, them, draft && draft.id === e.id ? draft.v : null); else scEdit = null;
  bindScorer(el, g, sg);
}
function drawEditor(g, e, name, us, them, typed = null) {
  const plen = SC.perLen(e.period, g.playoff), periods = [];
  for (let p = 1; p <= (g.playoff ? 7 : 4); p++) periods.push(`<option value="${p}"${p === e.period ? " selected" : ""}>${PER(p)}</option>`);
  const title = { goal: "Goal", shot: "Shot on goal", penalty: "Penalty", goalie_pulled: "Goalie pulled", goalie_back: "Goalie back in", period_end: "End of period" }[e.kind];
  const PENS = { 120: "2 min", 240: "4 min (double minor)", 300: "5 min (major)", 600: "10 min (misconduct: no power play)" };
  $("#scEdit").innerHTML = `<form class="scedit" id="scForm" data-id="${esc(e.id)}" novalidate>
    <h3>${title}</h3>
    ${e.team ? `<label>Team <select name="team">${[us, them].map((t) => `<option value="${t}"${t === e.team ? " selected" : ""}>${esc(name[t])}</option>`).join("")}</select></label>` : ""}
    <label>Period <select name="period">${periods.join("")}</select></label>
    <label>Time left on the scoreboard <span class="scnudge"><input name="left" inputmode="numeric" autocomplete="off" value="${mmss(plen - e.clock_seconds)}">
      <button type="button" data-nudge="-10" aria-label="10 seconds less left">−10 s</button><button type="button" data-nudge="10" aria-label="10 seconds more left">+10 s</button></span></label>
    ${e.kind === "goal" || e.kind === "penalty" ? `<label>Player (optional) <input name="player" maxlength="40" autocomplete="off" placeholder="Number or name" value="${esc(e.player || "")}"></label>` : ""}
    ${e.kind === "penalty" ? `<label>Length <select name="pen">${SC.PEN.map((s) => `<option value="${s}"${s === (e.penalty_seconds || 120) ? " selected" : ""}>${PENS[s]}</option>`).join("")}</select></label>` : ""}
    <p class="warn" id="scErr" hidden></p>
    <div class="row"><button type="submit">Save</button><button type="button" data-remove="${esc(e.id)}">Remove entry</button><button type="button" data-close>Close</button></div>
  </form>`;
  if (typed) {                                      // what you'd typed before the page redrew
    const f = $("#scForm");
    for (const [k, v] of Object.entries(typed)) if (f.elements[k]) f.elements[k].value = v;
  }
}
// Save what's typed in the open editor, if the time reads right (before another entry's editor opens)
function saveDraft(g, sg, draft) {
  if (!draft) return;
  const period = +draft.v.period, cs = SC.parseLeft(draft.v.left, SC.perLen(period, g.playoff));
  if (cs == null) return;
  const ch = { period, clock_seconds: cs };
  if ("team" in draft.v) ch.team = draft.v.team;
  if ("player" in draft.v) ch.player = String(draft.v.player || "").trim().slice(0, 40) || null;
  if ("pen" in draft.v) ch.penalty_seconds = +draft.v.pen;
  SC.update(sg, draft.id, ch);
}
function bindScorer(el, g, sg) {
  const changed = () => { drawScorer(); tickLive(); };
  el.onsubmit = (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target), period = +f.get("period"), plen = SC.perLen(period, g.playoff);
    const cs = SC.parseLeft(f.get("left"), plen);
    if (cs == null) { const x = $("#scErr"); x.textContent = `Type the time left like 14:22 (at most ${mmss(plen)}).`; x.hidden = false; return; }
    const ch = { period, clock_seconds: cs };
    if (f.has("team")) ch.team = f.get("team");
    if (f.has("player")) ch.player = String(f.get("player") || "").trim().slice(0, 40) || null;
    if (f.has("pen")) ch.penalty_seconds = +f.get("pen");
    SC.update(sg, scEdit, ch);
    scEdit = null;
    changed();
  };
  el.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b || b.type === "submit") return;
    const d = b.dataset;
    if (d.nudge) {
      const f = $("#scForm"), plen = SC.perLen(+f.elements.period.value, g.playoff);
      const cs = SC.parseLeft(f.elements.left.value, plen);
      if (cs == null) return;
      f.elements.left.value = mmss(Math.min(plen, Math.max(0, plen - cs + +d.nudge)));
      return;
    }
    if (d.add) {
      const draft = scDraft();
      if (draft && (d.add === "goal" || d.add === "penalty")) saveDraft(g, sg, draft);   // its editor is about to close
      const at = SC.estimate(SC.load(sg), sg);
      if (d.add === "period_end") at.clock_seconds = SC.perLen(at.period, g.playoff);
      const e = SC.add(sg, { kind: d.add, team: d.team || null, period: at.period, clock_seconds: at.clock_seconds, penalty_seconds: d.add === "penalty" ? 120 : null });
      if (d.add === "goal" || d.add === "penalty") scEdit = e.id;
      const said = `Added: ${b.textContent}${d.team ? ", " + (d.team === usSide(g) ? persp.name : g.opponent) : ""}`;
      announce(said + ".");
      scOk = { text: `✓ ${said}`, until: Date.now() + 2500 };
      setTimeout(() => { const o = $("#scOk"); if (o && scOk && scOk.until <= Date.now()) o.textContent = ""; }, 2600);
      changed();
      const ed = $("#scForm h3"), same = $(`#scorer button[data-add="${d.add}"]${d.team ? `[data-team="${d.team}"]` : ""}`);
      if (ed) { ed.tabIndex = -1; ed.focus({ preventScroll: true }); $("#scEdit").scrollIntoView({ block: "nearest" }); }
      else if (same) same.focus({ preventScroll: true });
      return;
    }
    if ("undo" in d) {
      const last = SC.load(sg).filter((e) => !e.removed).sort((a, c) => (c.created_at || 0) - (a.created_at || 0))[0];
      if (last) SC.update(sg, last.id, { removed: true });
      scEdit = null;
      return changed();
    }
    if (d.edit) { scEdit = d.edit; drawScorer(); const f = $("#scEdit"); f && f.scrollIntoView({ block: "nearest" }); return; }
    if (d.remove) { SC.update(sg, d.remove, { removed: true }); scEdit = null; return changed(); }
    if ("close" in d) { scEdit = null; return drawScorer(); }
    if (d.src) {
      try { if (d.src === "official") localStorage.setItem(srcKey(g), "official"); else localStorage.removeItem(srcKey(g)); } catch (e) {}
      return changed();
    }
    if ("clear" in d) {
      if (scClearAt > Date.now()) { SC.clear(sg); scClearAt = 0; scEdit = null; return changed(); }
      scClearAt = Date.now() + 4000;
      drawScorer();
      setTimeout(() => { if (location.hash === "#score") drawScorer(); }, 4100);
    }
  };
}

// A page that couldn't load: why (no connection, or the site), and a way to try again
function loadFailed(what) {
  const off = navigator.onLine === false;
  setTimeout(() => { const b = $("#retry"); if (b) b.onclick = render; }, 0);
  return `<p class="empty">${off ? `No connection, and ${what} isn't saved on this phone yet.` : `Couldn't load ${what}.`}</p>
    <button type="button" id="retry" class="showall">Try again</button>`;
}
