"use strict";
// Scorer mode's screen (#score; scorer.js does the math: your entries become a feed), and what every screen needs
// of a game before game.js is here: a game as a record and from whose side (viewOf), its scoreboard, the build
// team's card, and game.js itself, loaded the first time something needs it.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

// ---------- game.js, loaded when it's first needed ----------
// A game's page, the live board and the chart (game.js) aren't on most visits' first screen: app.html keeps the
// address of each script that loads later in <template id="later">, and needScript(name, ready) loads one (ready:
// is it running yet?). The functions below draw what they can without game.js, else load it and hand over to its own
// (liveCard, gameRoute, liveTick...). sw.js saves every script at install, and warmLater this version's copy, so a
// game opens with no signal.
const gameReady = () => typeof liveCard === "function";
let gameFailed = 0;                        // when game.js last couldn't load (no signal, and no saved copy)
const laterSrcs = () => { const t = document.getElementById("later"); return t ? [...t.content.querySelectorAll("script[src]")].map((s) => s.getAttribute("src")) : []; };
const scriptLoads = {};                    // name: its load, while under way
function needScript(name, ready) {
  if (ready()) return Promise.resolve();
  if (!scriptLoads[name]) {
    scriptLoads[name] = new Promise((resolve, reject) => {
      const src = laterSrcs().find((s) => s.split("?")[0] === name);
      if (!src) { reject(new Error(`${name} isn't on the page`)); return; }
      const el = document.createElement("script");
      el.src = src;
      el.onload = () => (ready() ? resolve() : reject(new Error(`${name} didn't start`)));
      el.onerror = () => { el.remove(); reject(new Error(`${name} didn't load`)); };
      document.body.appendChild(el);
    }).catch((e) => { delete scriptLoads[name]; throw e; });         // a later need tries again
  }
  return scriptLoads[name];
}
const needGame = () => needScript("game.js", gameReady).catch((e) => { gameFailed = Date.now(); throw e; });
function warmLater() {
  if (navigator.serviceWorker && navigator.serviceWorker.controller) for (const src of laterSrcs()) fetch(src).catch(() => {});
}
window.addEventListener("load", () => setTimeout(warmLater, 4000));
// a panel that needs a script still loading (load: needGame, or () => needScript(...)): room kept for it (app.html:
// the page below barely moves when it fills in), "Loading" only if it takes a while, then draw(), or why not and a
// way to try again. what: [while loading, if it fails], as in ["the game", "this game"]
function waitForScript(el, load, draw, what) {
  if (el.dataset.sig === "wait") return;
  el.dataset.sig = "wait";
  el.setAttribute("aria-busy", "true");
  el.innerHTML = "";
  const slow = setTimeout(() => { if (el.dataset.sig === "wait") el.innerHTML = `<p class="empty">Loading ${esc(what[0])}…</p>`; }, 800);
  load().then(() => { clearTimeout(slow); el.removeAttribute("aria-busy"); el.dataset.sig = ""; draw(); },
    () => { clearTimeout(slow); el.removeAttribute("aria-busy"); el.dataset.sig = ""; el.innerHTML = loadFailed(what[1]); });
}
const waitForGame = (el, draw) => waitForScript(el, needGame, draw, ["the game", "this game"]);
// #g/<id>, #g-<date>, #live/<id> (app.js render)
function renderGame(r) {
  if (gameReady()) return gameRoute(r);
  const seq = renderSeq;
  $("#app").insertAdjacentHTML("beforeend", `<section class="panel" id="gameWait"></section>`);
  waitForGame($("#gameWait"), () => { if (seq !== renderSeq) return; const w = $("#gameWait"); if (w) w.remove(); gameRoute(r); });
}
// the followed team's card (#live): today's game live, else before it, else the last final (that one, and no game
// yet, without game.js)
function renderLive() {
  const el = $("#live");
  if (!el) return;
  const g = focusGame();
  if (!g) { el.innerHTML = `<p class="empty">No games scheduled yet. ${esc(persp.name)}'s games show up here as soon as the schedule is posted.</p>`; return; }
  syncFocusSub();                              // a live card on screen: today's game is followed while it's here
  if (g.final && !(live && live.game === g && live.walk)) return renderFinalCard(el, g);
  if (gameReady()) return liveCard(el, g);
  waitForGame(el, renderLive);
}
// Is anything using the build team's game today? Its live card on screen (My teams, Scores, its team page, its
// #g page; #live, #g and #score of that game all show it), the player card's live line, tonight's games that matter (#around),
// or a phone that follows either team (the goal-alert family: the card is a tap away all evening).
function focusSubWanted(g) {
  if ($("#live") || $("#player") || $("#around") || location.hash === "#score") return true;
  const f = ST.follows() || [];
  return f.includes(focusId()) || f.includes(slugOf(g.team || g.opponent));
}
// the build team's game today, followed live (its feed, or your scoring) while something uses it: game.js liveTick,
// loaded for it only then. Until then this looks again every minute (midnight can bring game day)
let tickLater = null;
const focusNeedsGame = (g) => !!(g && !DEMO && g.date === todayET() && !g.final && (scoringOn(g) || focusSubWanted(g)));
function tickLive() {
  if (gameReady()) return liveTick();
  clearTimeout(tickLater);
  if (DEMO || !S) return;
  if (focusNeedsGame(focusGame())) needGame().then(tickLive, () => { tickLater = setTimeout(tickLive, POLL_IDLE); });
  else tickLater = setTimeout(tickLive, POLL_IDLE);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && S && !DEMO) tickLive(); });
// (every second, app.js, and as a page with the player card draws, hub.js)
function syncFocusSub() {
  if (gameReady()) syncLiveSub();
  else if (S && !scriptLoads["game.js"] && Date.now() - gameFailed > POLL_IDLE && focusNeedsGame(focusGame())) tickLive();
}
// Is the build team's card following its game today (game.js focusSubOn)? Never before game.js is here: today.js
// asks it for each followed team's card, and until then (or if game.js can't load) that card says the changes
function focusSubNeeded(g) { return gameReady() && focusSubOn(g); }
function redrawGame() { if (gameReady()) redrawOpenGame(); }
function gameIsLive() { return gameReady() && openGameLive(); }
function startDemo(date) { needGame().then(() => demoReplay(date), () => renderLive()); }

// ---------- saying what changed, for screen readers (the #sr live region; app.js announce) ----------
// A goal (and whose), a new period and the final, with the score: the open game's page (game.js speakGame), the
// build team's card (game.js announceGoals) and the other followed teams' cards on My teams (today.js) say them.
// Said once per change, politely.
// a goal's scorer as the walk has it: a name, or (scorer mode) the number typed
const scorerName = (e) => (/^\d+$/.test(String(e.name).trim()) ? "#" + String(e.name).trim() : nameCase(e.name));
const playSnap = (st) => ({ us: st.us, them: st.them, period: st.period, final: !!st.final });
// before: playSnap of the last state said; w: the walk now; names: {us, them}; chance: {name, p} or null
function sayChange(before, w, names, chance) {
  if (!before || !w || typeof announce !== "function") return;
  const s = w.state, out = [];
  const line = `${names.us} ${s.us}, ${names.them} ${s.them}`;
  const was = before.us + before.them, now = s.us + s.them;
  if (now > was) {
    const t = s.us > before.us && s.them > before.them ? null : s.us > before.us ? "us" : "them";
    const g = w.events.filter((e) => e.kind === "goal").pop();
    const by = t && g && g.team === t && g.name ? `, scored by ${scorerName(g)}` : "";
    out.push(t ? `${names[t]} goal${by}.` : "Goals for both teams.");
  } else if (now < was || s.us !== before.us) out.push("The score was corrected.");
  if (s.final && !before.final) out.push(`Final${s.period >= 4 ? " in overtime" : ""}: ${line}.`);
  else if (!s.final) {
    if (s.period > before.period) out.push(s.period <= 3 ? `The ${PER(s.period)} period is under way.` : `${s.period === 4 ? "Overtime" : PER(s.period)} is under way.`);
    if (out.length) out.push(`${line}.` + (chance ? ` ${chance.name} has a ${pct(chance.p)} chance to win.` : ""));
  }
  if (out.length) announce(out.join(" "));
}

// ---------- a game, and whose side its page takes ----------
// The build team's season.json game as a neutral record (the home team's side, as in the team files), with the
// season game kept as .season for what only it has (scouting, the opponent's rank, the rating range, replays)
function seasonRec(g) {
  const me = focusId(), opp = slugOf(g.team || g.opponent);
  const home = g.venue === "away" ? opp : me, away = home === me ? opp : me, flip = home !== me;
  const p = g.pre, f = g.final;
  const pre = p ? (flip ? { home: p.them, away: p.us, homeShots: p.themShots, awayShots: p.usShots }
    : { home: p.us, away: p.them, homeShots: p.usShots, awayShots: p.themShots }) : null;
  return { id: g.nid || `${g.date}-${home}-${away}`, date: g.date, start_utc: g.tba || !g.start ? null : new Date(g.start).toISOString(),
    home, away, neutral: g.venue === "neutral", playoff: !!g.playoff, folder: g.folder || null, pre, pre_source: pre ? "published" : null,
    final: f ? (flip ? { home: f.them, away: f.us } : { home: f.us, away: f.them }) : null, season: g };
}
const teamRow = (id) => (TEAMS && id ? TEAMS.teams.find((x) => x.slug === id) : null) || null;
const teamLink = (id, label) => (teamRow(id) ? `<a class="tl" href="#t/${esc(id)}">${esc(label)}</a>` : esc(label));
// Whose side a game takes ("us"): the perspective team when it plays (in its color); else the home team, with
// home/away wording and no team color. pv: the perspective team's id (the phone's own unless given).
function viewOf(rec, pv = viewId()) {
  const mine = !!pv && (pv === rec.home || pv === rec.away);
  const usId = mine ? pv : rec.home, usHome = usId === rec.home, themId = usHome ? rec.away : rec.home;
  const g = rec.season || null, fid = S ? focusId() : null;
  const name = (id, k) => (g ? (id === fid ? persp.name : g.opponent) : (rec.names && rec.names[k]) || nameOf(id));
  const canon = (id, k) => (fid && id === fid ? persp.team : g ? g.team : (rec.canon && rec.canon[k]) || (teamRow(id) || {}).team || null);
  const usK = usHome ? "home" : "away", themK = usHome ? "away" : "home", p = rec.pre;
  const pre = p ? (usHome ? { us: p.home, them: p.away, usShots: p.homeShots, themShots: p.awayShots }
    : { us: p.away, them: p.home, usShots: p.awayShots, themShots: p.homeShots }) : null;
  return { rec, g, mine, usId, themId, usHome, us: name(usId, usK), them: name(themId, themK),
    usCanon: canon(usId, usK), themCanon: canon(themId, themK), pre, playoff: !!rec.playoff };
}
// After the last game (no game left on the schedule, playoff slots included): a short season
// wrap-up above the last final, until next season's schedule is posted.
function seasonWrap() {
  const t = todayET();
  if (demoGame || S.games.some((g) => !g.final && g.status !== "postponed" && g.status !== "canceled" && g.date >= t)) return "";
  const done = S.games.filter((g) => g.final);
  if (!done.length || done[done.length - 1].date >= t) return "";
  const gf = done.reduce((a, g) => a + g.final.us, 0), ga = done.reduce((a, g) => a + g.final.them, 0);
  const top = topScorer(), tp = top && S.players[top];
  const name = top ? esc(nameCase((S.roster[top] || "#" + top).replace(/^\w\.\s*/, ""))) : "";
  const tr = S.track_record && S.track_record.games ? S.track_record : null;
  return `<div class="wrapup">
    <div class="between"><h2>Season over</h2><span class="meta">${esc(S.season || "")}</span></div>
    <div class="stats3">
      <div class="stat"><b>${record()}</b><small>record</small></div>
      <div class="stat"><b>${gf}-${ga}</b><small>goals for and against</small></div>
      ${tp ? `<div class="stat"><b>${(tp.g || 0) + (tp.a || 0)}</b><small>points, ${name} (#${esc(top)})</small></div>` : ""}
    </div>
    ${tr ? `<p class="meta" style="margin:8px 0 0">The win chances' track record this season: ${tr.games} league game${tr.games === 1 ? "" : "s"} logged before ${tr.games === 1 ? "it was" : "they were"} played, favorite won ${Math.round(tr.favorite_won * 100)}%.</p>` : ""}
    <p class="meta" style="margin:8px 0 0">Next season's games show up here as soon as the schedule is posted. <a href="#t/${esc(focusId())}/schedule">Every result</a> · <a href="#t/${esc(focusId())}/players">Player stats</a></p>
  </div>`;
}

function renderFinalCard(el, g) {
  const V = viewOf(seasonRec(g)), f = V.rec.final;
  el.dataset.sig = "";
  el.innerHTML = seasonWrap() + `<div class="hero">
    <div class="between"><h2>Last game, ${esc(dateTxt(g.date))}</h2><span class="pill">Final</span></div>
    ${scoreboard(V, V.usHome ? f.home : f.away, V.usHome ? f.away : f.home, "Final" + (g.final.ot ? " · OT" : ""))}
    </div>
    <div class="row"><a class="more" href="${gameHref(g)}">See the win chance chart and everyone's stats</a>
    <a class="more" href="?demo=${g.date}">Replay it in the live tracker</a></div>`;
}
// The two teams and the score (us == null: before the game, the middle shows when the puck drops: clock =
// "4:00 PM", or null if not set). V: a game's view (viewOf); a build team's season game is shown from its side.
function scoreboard(V, us, them, clock) {
  if (!V.rec) V = viewOf(seasonRec(V), focusId());
  const [hm, ap] = String(clock || "").split(" ");
  const mid = us == null
    ? `<div class="score pre">${clock ? `${esc(hm)}<small>${esc(ap || "")}</small>` : "TBA"}</div><div class="clk">${clock ? (V.g ? "Puck drop" : "Puck drop (ET)") : "Time not set"}</div>`
    : `<div class="score">${us}<span class="dash">–</span>${them}</div><div class="clk">${esc(clock)}</div>`;
  const fid = S ? focusId() : null;
  const venue = (home) => (V.rec.neutral ? "Neutral" : home ? "Home" : "Away");
  const recOf = (id) => (fid && id === fid ? record() : V.g ? (V.g.oppRating ? V.g.oppRating.record : "") : (teamRow(id) || {}).record || "");
  const rank = (id) => (V.g && V.g.rank && id !== fid ? "#" + V.g.rank + " " : "");
  const usRec = recOf(V.usId), themRec = recOf(V.themId), nw = (r) => `<span class="nw">${esc(r)}</span>`;   // a record never splits
  // a side's name sized to fit it (app.html .tn): --ch, its longest word's letters
  const ch = (name) => ` style="--ch:${Math.max(4, ...String(name).split(/\s+/).map((w) => w.length))}"`;
  // the perspective team (its own name, in its color) on the left; with none, the home team, and both are links
  return `<div class="sb">
    <div class="side"${ch(V.us)}><span class="tn${V.mine ? " c-team" : ""}">${rank(V.usId)}${V.mine ? esc(V.us) : teamLink(V.usId, V.us)}</span><span class="ts">${venue(V.usHome)}${usRec ? " · " + nw(usRec) : ""}</span></div>
    <div class="mid">${mid}</div>
    <div class="side r"${ch(V.them)}><span class="tn c-opp">${rank(V.themId)}${teamLink(V.themId, V.them)}</span><span class="ts">${V.mine ? nw(themRec) : venue(!V.usHome) + (themRec ? " · " + nw(themRec) : "")}</span></div>
  </div>`;
}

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
