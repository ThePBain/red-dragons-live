// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"use strict";
const S = window.RinkStats;
const $ = (id) => document.getElementById(id);
const video = $("video");

let game = null;      // /api/game payload
let clock = null;
let shifts = [];      // [[on, off|null]] in video seconds, sorted by on
let touches = [];     // [[start, end, outcome|null]] puck possessions, sorted by start
let holding = null;   // start time while F is held
let lastTouch = -1;   // index Q/W/E/R label (most recent or clicked)
let lineups = {};     // {faceoffVideoSec: true|false} answers to "is she on for this faceoff?"
let fos = [];         // faceoffs found from the clock
let reviewing = false, reviewIdx = -1, pauseAt = null;
let undoStack = [];   // JSON snapshots for Z
let hls = null;
let selected = -1;
let saveTimer = null;

const player = () => $("player").value.replace(/\D/g, "");
const lsKey = () => `rink-shifts:${game?.id}:${player()}`;

// ---------- loading ----------
async function api(path, opts) {
  const r = await fetch(path, opts);
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}

function showError(msg) { $("error").hidden = !msg; $("error").textContent = msg || ""; }

async function loadGames() {
  const games = await api("/api/games");
  const sel = $("game");
  sel.innerHTML = "";
  for (const g of games) {
    const o = document.createElement("option");
    o.value = g.id;
    const flags = [g.clockmap ? "" : "no clock map", g.feed ? "" : "no stats feed"].filter(Boolean).join(", ");
    o.textContent = `${g.date.slice(0, 10)} ${g.title.replace(/Wom[ae]n's Ice Hockey /, "")}` +
      (g.tagged.length ? `  ✓#${g.tagged.join(",#")}` : "") + (flags ? `  (${flags})` : "");
    o.disabled = !g.clockmap;
    sel.appendChild(o);
  }
  const want = new URLSearchParams(location.search).get("game") || games.find((g) => g.clockmap)?.id;
  if (want) { sel.value = want; await loadGame(want); }
}

async function loadGame(id) {
  showError("");
  game = await api(`/api/game/${id}`);
  if (!game.clockmap) { showError(`No clock map yet. Run: python3 clocksync.py ${id}`); return; }
  clock = S.makeClock(game.clockmap.samples, game.clockmap.ot_len);
  fos = S.faceoffs(game.clockmap.samples);
  reviewing = false; reviewIdx = -1; pauseAt = null;
  loadShifts();
  $("reportlink").href = `/report.html?player=${player()}&game=${id}`;
  attachVideo(game.streams);
  render();
}

function loadShifts() {
  const saved = game.shifts?.[player()]?.shifts;
  let local = null;
  try { local = JSON.parse(localStorage.getItem(lsKey()) || "null"); } catch {}
  // prefer whichever was edited last
  const savedAt = game.shifts?.[player()]?.updated || 0;
  const src = (local && local.updated > savedAt ? local : game.shifts?.[player()]) || {};
  shifts = src.shifts || saved || [];
  touches = src.touches || [];
  lineups = src.lineups || {};
  lastTouch = touches.length - 1;
  undoStack = [];
  selected = -1;
  const p = game.feed?.roster.find((r) => r.num === player());
  $("pname").textContent = p ? p.name : game.feed ? "not on this game's sheet" : "";
}

function attachVideo(streams) {
  if (hls) { hls.destroy(); hls = null; }
  const q = $("quality");
  q.innerHTML = "";
  for (const k of ["1080p", "720p", "540p", "270p"]) if (streams[k]) q.add(new Option(k, k));
  q.value = streams["720p"] ? "720p" : q.options[0]?.value;
  playStream(streams[q.value]);
}

function playStream(url, at) {
  const t = at ?? (clock.periodSpan(clock.periods[0])?.[0] ?? 0) - 5;
  const rate = Number($("speed").value);
  if (hls) hls.destroy();
  if (window.Hls && Hls.isSupported()) {
    hls = new Hls({ maxBufferLength: 60 });
    hls.loadSource(url);
    hls.attachMedia(video);
    hls.on(Hls.Events.ERROR, (_, d) => { if (d.fatal) showError(`Video error: ${d.details}`); });
  } else {
    video.src = url; // Safari plays HLS natively
  }
  video.addEventListener("loadedmetadata", () => { video.currentTime = Math.max(0, t); video.playbackRate = rate; }, { once: true });
}

// ---------- editing ----------
function snapshot() { undoStack.push(JSON.stringify({ shifts, touches, lineups })); if (undoStack.length > 200) undoStack.shift(); }

function openIndex() { return shifts.findIndex((s) => s[1] == null); }

function toggle() {
  const t = round(video.currentTime);
  const oi = openIndex();
  snapshot();
  if (oi >= 0) {
    const on = shifts[oi][0];
    if (t <= on) { shifts.splice(oi, 1); flash("Shift cancelled (off before on)"); }
    else { shifts[oi][1] = t; flash(`OFF · ${S.mmss(clock.abs(t) - clock.abs(on))} shift`); }
  } else {
    const inside = shifts.findIndex(([a, b]) => t >= a && t <= b);
    if (inside >= 0) { undoStack.pop(); flash("Already on a tagged shift here"); return; }
    shifts.push([t, null]);
    shifts.sort((a, b) => a[0] - b[0]);
    // an open shift must not run into the next tagged one
    flash("ON");
  }
  changed();
}

// ---- possession ----
function puckDown() {
  if (holding != null) return;
  holding = round(video.currentTime);
  $("badge").classList.add("puck");
}

function puckUp() {
  if (holding == null) return;
  const a = holding, b = Math.max(round(video.currentTime), a + 0.2);   // a tap = one-touch play
  holding = null;
  $("badge").classList.remove("puck");
  if (touches.some(([x, y]) => a < y && b > x)) { flash("Overlaps a tagged touch"); return; }
  snapshot();
  touches.push([a, round(b), null]);
  touches.sort((x, y) => x[0] - y[0]);
  lastTouch = touches.findIndex((t) => t[0] === a);
  flash(`Touch ${(b - a).toFixed(1)}s · Q pass W shot E lost R dump`);
  changed();
}

function setOutcome(o) {
  if (lastTouch < 0 || !touches[lastTouch]) { flash("No touch to label"); return; }
  snapshot();
  const t = touches[lastTouch];
  t[2] = t[2] === o ? null : o;
  flash(t[2] ? { pass: "Pass", shot: "Shot", lost: "Lost it", dump: "Dump / clear" }[o] : "Label cleared");
  changed();
}

// ---- moving between her shifts ----
function jumpShift(dir) {
  const t = video.currentTime;
  const starts = shifts.map(([a]) => a - 2).filter((a) => (dir > 0 ? a > t + 0.5 : a < t - 3));
  if (!starts.length) { flash(dir > 0 ? "No later shift" : "No earlier shift"); return; }
  video.currentTime = dir > 0 ? starts[0] : starts[starts.length - 1];
}

function shiftsOnlyGuard() {
  if (!$("onlyshifts").checked || video.paused || video.seeking || !shifts.length) return;
  const t = video.currentTime;
  if (shifts.some(([a, b]) => t >= a - 2.5 && t <= (b ?? Infinity) + 1)) return;
  const next = shifts.find(([a]) => a - 2 > t);
  if (next) video.currentTime = next[0] - 2;
  else { video.pause(); flash("End of her tagged shifts"); }
}

// ---- lineup review (piece 6) ----
// What the official sheet says around faceoff i: did she take it, who was our centre, and is
// she credited with anything before the next stoppage?
function evidence(i) {
  const f = fos[i], out = { took: false, centre: null, hints: [] };
  if (!game.feed) return out;
  const end = fos[i + 1] && fos[i + 1].period === f.period ? fos[i + 1].stopStart : f.vt + 120;
  const me = player();
  for (const e of game.feed.events) {
    if (e.period !== f.period) continue;
    if (e.type === "Faceoff" && Math.abs(clock.len(e.period) - e.elapsed - f.remaining) <= 3) {
      out.centre = e.nums[0] || null;
      if (e.nums.includes(me)) out.took = true;
      continue;
    }
    const vt = clock.videoTime(e.period, e.elapsed);
    if (vt == null || vt < f.vt - 1 || vt > end) continue;
    const when = S.mmss(clock.len(e.period) - e.elapsed);
    if ((e.type === "Shot" || e.type === "Penalty") && e.num === me && e.team === "us")
      out.hints.push(`${e.type === "Shot" ? "she shot" : "she took a penalty"} at ${when}`);
    if (e.type === "Goal" && e.onIce && e.onIce.includes(me))
      out.hints.push(`she was on the ice for a goal at ${when}`);
  }
  return out;
}

// Learn her line from answers so far: how often is she on when centre c takes the draw?
function suggestion(i) {
  const ev = evidence(i);
  if (ev.took) return { on: true, why: "she took this faceoff (official sheet)" };
  if (!ev.centre) return null;
  let yes = 0, no = 0;
  fos.forEach((f, j) => {
    if (j === i || lineups[f.vt] == null) return;
    if (evidence(j).centre !== ev.centre) return;
    lineups[f.vt] ? yes++ : no++;
  });
  if (yes + no < 3) return null;
  const p = yes / (yes + no);
  if (p >= 0.7) return { on: true, why: `#${ev.centre} took the draw; she was on for ${yes} of ${yes + no} of #${ev.centre}'s faceoffs` };
  if (p <= 0.2) return { on: false, why: `#${ev.centre} took the draw; she was off for ${no} of ${yes + no} of #${ev.centre}'s faceoffs` };
  return null;
}

function autoAnswer() {
  // faceoffs she took herself are certain
  let n = 0;
  fos.forEach((f, i) => { if (lineups[f.vt] == null && evidence(i).took) { lineups[f.vt] = true; n++; } });
  return n;
}

function goReview(i) {
  if (!fos.length) { flash("No faceoffs found in the clock map"); return; }
  reviewIdx = Math.max(0, Math.min(fos.length - 1, i));
  const f = fos[reviewIdx];
  video.currentTime = Math.max(f.stopStart, f.vt - 5);
  pauseAt = f.vt + 1.5;
  video.play();
  render();
}

function toggleReview() {
  reviewing = !reviewing;
  if (reviewing) {
    const n = autoAnswer();
    const t = video.currentTime;
    let i = fos.findIndex((f) => f.vt >= t - 2 && lineups[f.vt] == null);
    if (i < 0) i = fos.findIndex((f) => lineups[f.vt] == null);
    goReview(i < 0 ? 0 : i);
    if (n) changed();
    flash(n ? `Lineup review · ${n} answered from the sheet` : "Lineup review");
  } else { pauseAt = null; flash("Review off"); render(); }
}

function answer(v) {
  if (!reviewing || reviewIdx < 0) return;
  snapshot();
  const f = fos[reviewIdx];
  lineups[f.vt] = v;
  changed();
  flash(v ? `On for ${gameLabel(f.vt)}` : `Off for ${gameLabel(f.vt)}`);
  const next = fos.findIndex((g, j) => j > reviewIdx && lineups[g.vt] == null);
  goReview(next >= 0 ? next : reviewIdx + 1);
}

function draft() {
  const drafts = S.draftShifts(fos, lineups, clock);
  snapshot();
  let added = 0, flagged = 0;
  for (const d of drafts) {
    if (shifts.some(([a, b]) => d.on < (b ?? Infinity) && d.off > a)) continue;   // keep what you tagged
    shifts.push(d.capped ? [round(d.on), round(d.off), "check"] : [round(d.on), round(d.off)]);
    added++; if (d.capped) flagged++;
  }
  shifts.sort((a, b) => a[0] - b[0]);
  if (!added) { undoStack.pop(); flash("No new shifts to draft"); return; }
  changed();
  flash(`Drafted ${added} shift${added > 1 ? "s" : ""}${flagged ? ` · ${flagged} end${flagged > 1 ? "s" : ""} to check (⚠)` : ""}`);
}

function renderReview() {
  const el = $("review");
  const answered = fos.filter((f) => lineups[f.vt] != null).length;
  const onCount = fos.filter((f) => lineups[f.vt] === true).length;
  const head = `<div class="note">${fos.length} faceoffs found · ${answered} answered · on for ${onCount}</div>`;
  if (!reviewing || !fos[reviewIdx]) {
    el.innerHTML = head + `<div class="rv-btns" style="margin-top:8px"><button id="rv-start">Start review (V)</button>
      <button id="rv-draft" ${onCount ? "" : "disabled"}>Draft shifts (D)</button></div>
      <div class="note" style="margin-top:6px">Jumps to each faceoff: say whether #${esc(player())} is lining up. Faster than watching the whole game; changes on the fly still need a look.</div>`;
  } else {
    const f = fos[reviewIdx], a = lineups[f.vt], ev = evidence(reviewIdx), sg = suggestion(reviewIdx);
    el.innerHTML = head + `<div class="rv-q">Faceoff ${reviewIdx + 1}/${fos.length} · ${S.periodName(f.period)} ${S.mmss(f.remaining)}<br>Is #${esc(player())} on the ice?</div>
      <div class="rv-btns"><button class="yes ${a === true ? "sel" : ""}" id="rv-y">Y · on</button><button class="${a === false ? "nosel" : ""}" id="rv-n">N · off</button>
      <button id="rv-prev">◀</button><button id="rv-next">▶</button><button id="rv-replay">Replay</button><button id="rv-stop">Done</button></div>
      ${ev.centre ? `<div class="note" style="margin-top:6px">Our centre: #${esc(ev.centre)}</div>` : ""}
      ${sg ? `<div class="sugg">Suggestion: ${sg.on ? "on" : "off"} (${esc(sg.why)}) · Enter to accept</div>` : ""}
      ${ev.hints.map((h) => `<div class="hint">Sheet: ${esc(h)} → she's on at some point before the next whistle</div>`).join("")}`;
  }
}

const esc = (x) => String(x ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

$("review").addEventListener("click", (e) => {
  const id = e.target.id;
  e.target.blur?.();
  if (id === "rv-start" || id === "rv-stop") toggleReview();
  else if (id === "rv-draft") draft();
  else if (id === "rv-y") answer(true);
  else if (id === "rv-n") answer(false);
  else if (id === "rv-prev") goReview(reviewIdx - 1);
  else if (id === "rv-next") goReview(reviewIdx + 1);
  else if (id === "rv-replay") goReview(reviewIdx);
});

function undo() {
  if (!undoStack.length) { flash("Nothing to undo"); return; }
  ({ shifts, touches, lineups } = JSON.parse(undoStack.pop()));
  lineups = lineups || {};
  lastTouch = Math.min(lastTouch, touches.length - 1);
  changed();
  flash("Undone");
}

function changed() {
  render();
  const body = { player: player(), shifts, touches, lineups, updated: Date.now() };
  try { localStorage.setItem(lsKey(), JSON.stringify(body)); } catch {}
  clearTimeout(saveTimer);
  $("saved").textContent = "saving…";
  saveTimer = setTimeout(async () => {
    try {
      const st = S.computeStats(shifts, game.feed, clock, player());
      body.summary = { toi: st.toi, shifts: st.shifts, ev: st.ev, pp: st.pp, pk: st.pk, gf: st.gf, ga: st.ga,
                       sf: st.sf, sa: st.sa, cf: st.cf, ca: st.ca, plusMinus: st.plusMinus };
      const ps = S.computePossession(touches, shifts, game.feed, clock, player());
      body.summary.possession = { time: ps.time, touches: ps.count, ...ps.byOutcome };
      const r = await api(`/api/game/${game.id}/shifts`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      game.shifts[player()] = body;
      $("saved").textContent = `saved ${r.saved.slice(11)}`;
    } catch (e) { $("saved").textContent = `not saved (${e.message}) — kept in browser`; }
  }, 700);
}

const round = (t) => Math.round(t * 10) / 10;

function seek(dt) { video.currentTime = Math.max(0, video.currentTime + dt); }

function jumpPeriod(dir) {
  const t = video.currentTime;
  const starts = clock.periods.map((p) => clock.periodSpan(p)[0] - 3);
  const target = dir > 0 ? starts.find((s) => s > t + 1) : [...starts].reverse().find((s) => s < t - 5);
  if (target != null) video.currentTime = target;
}

let flashTimer;
function flash(msg) {
  const f = $("flash");
  f.textContent = msg;
  f.classList.add("show");
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => f.classList.remove("show"), 900);
}

// ---------- rendering ----------
function gameLabel(t) {
  const g = clock.gameTime(t);
  if (!g) return "–";
  return g.remaining < 0.5 ? `End ${S.periodName(g.period)}` : `${S.periodName(g.period)} ${S.mmss(g.remaining)}`;
}

function render() {
  if (!clock) return;
  const now = video.currentTime;
  const st = S.computeStats(shifts, game.feed, clock, player(), now);
  $("toi").textContent = S.mmss(st.toi);
  $("nshifts").textContent = st.shifts;
  $("avg").textContent = S.mmss(st.avg);
  const per = clock.periods.map((p) => `<tr><td class="dim">${S.periodName(p)}</td><td>${S.mmss(st.byPeriod[p] || 0)}</td></tr>`).join("");
  $("toitable").innerHTML = per + (game.feed
    ? `<tr><td class="dim">Even strength</td><td>${S.mmss(st.ev)}</td></tr>
       <tr><td class="dim">Power play</td><td>${S.mmss(st.pp)}</td></tr>
       <tr><td class="dim">Penalty kill</td><td>${S.mmss(st.pk)}</td></tr>` : "") +
    `<tr><td class="dim">Longest shift</td><td>${S.mmss(st.longest)}</td></tr>`;

  if (game.feed) {
    $("ontable").innerHTML = `
      <tr><td class="dim">Goals for / against</td><td>${st.gf} / ${st.ga}</td></tr>
      <tr><td class="dim">+/- (from your tags)</td><td>${st.plusMinus > 0 ? "+" : ""}${st.plusMinus}</td></tr>
      <tr><td class="dim">Shots on goal for / against</td><td>${st.sf} / ${st.sa}</td></tr>
      <tr><td class="dim">Shot attempts for / against</td><td>${st.cf} / ${st.ca}</td></tr>
      <tr><td class="dim">Attempt share</td><td>${st.cf + st.ca ? Math.round(100 * st.cf / (st.cf + st.ca)) + "%" : "–"}</td></tr>`;
    $("checks").innerHTML = st.checks.map((c, i) =>
      `<div data-t="${c.vt}">⚠ ${S.periodName(c.e.period)} ${S.mmss(clock.len(c.e.period) - c.e.elapsed)} goal (${c.e.team === "us" ? "for" : "against"}):
       official sheet has her ${c.feedSays ? "<b>on</b>" : "<b>off</b>"} the ice, your tags say ${c.tagged ? "on" : "off"}. Click to check.</div>`).join("");
  } else {
    $("ontable").innerHTML = `<tr><td class="note">No stats feed saved for this game, so no shots/goals while on ice.</td></tr>`;
    $("checks").innerHTML = "";
  }

  const list = $("shifts");
  if (!shifts.length) list.innerHTML = `<div class="empty">No shifts yet. Play the video and press <kbd>S</kbd> when she steps on the ice.</div>`;
  else list.innerHTML = st.rows.map((r, i) => {
    const open = shifts[i][1] == null;
    return `<div class="shift ${open ? "open" : ""} ${i === selected ? "sel" : ""}" data-i="${i}">
      <span class="n">${i + 1}</span>
      <span class="when" data-seek-to="${r.on}">${gameLabel(r.on)} → ${open ? "on ice" : gameLabel(r.off)}</span>
      <span class="len">${S.mmss(r.toi)}${shifts[i][2] === "check" ? ` <span class="chk" title="Drafted: she may have changed on the fly. Check this end.">⚠ end?</span>` : ""}</span>
      <button data-del="${i}" title="Delete">✕</button>
      <div class="nudge">
        on <button data-nudge="${i},0,-1">−1s</button><button data-nudge="${i},0,1">+1s</button><button data-set="${i},0">= now</button>
        &nbsp;off <button data-nudge="${i},1,-1">−1s</button><button data-nudge="${i},1,1">+1s</button><button data-set="${i},1">= now</button>
      </div></div>`;
  }).join("");
  renderPossession(st);
  renderReview();
  drawTimeline(st);
}

function renderPossession(st) {
  const ps = S.computePossession(touches, shifts, game.feed, clock, player());
  $("ptime").textContent = ps.time < 60 ? `${ps.time.toFixed(1)}s` : S.mmss(ps.time);
  $("pcount").textContent = ps.count;
  $("pavg").textContent = `${ps.avg.toFixed(1)}s`;
  const o = ps.byOutcome;
  const pct = (n) => (ps.count ? ` (${Math.round(100 * n / ps.count)}%)` : "");
  $("ptable").innerHTML =
    clock.periods.map((p) => `<tr><td class="dim">${S.periodName(p)}</td><td>${(ps.byPeriod[p] || 0).toFixed(1)}s</td></tr>`).join("") +
    `<tr><td class="dim">Touches per shift</td><td>${st.shifts ? (ps.count / st.shifts).toFixed(1) : "–"}</td></tr>
     <tr><td class="dim">Longest touch</td><td>${ps.longest.toFixed(1)}s</td></tr>
     <tr><td class="dim">Ended in: pass</td><td>${o.pass}${pct(o.pass)}</td></tr>
     <tr><td class="dim">shot</td><td>${o.shot}${pct(o.shot)}</td></tr>
     <tr><td class="dim">lost it</td><td>${o.lost}${pct(o.lost)}</td></tr>
     <tr><td class="dim">dump / clear</td><td>${o.dump}${pct(o.dump)}</td></tr>
     <tr><td class="dim">not labelled</td><td>${o.none}</td></tr>`;
  $("pchecks").innerHTML =
    ps.shotsNoTouch.map((s) => `<div data-t="${s.vt}">⚠ ${S.periodName(s.e.period)} ${S.mmss(clock.len(s.e.period) - s.e.elapsed)}: official sheet has her shooting, but no touch is tagged just before. Click to check.</div>`).join("") +
    (ps.outside.length ? `<div data-t="${touches[ps.outside[0]][0] + 8}">⚠ ${ps.outside.length} touch${ps.outside.length > 1 ? "es are" : " is"} outside her tagged shifts (marked ⚠ in Touches). Click for the first.</div>` : "");
  const L = { pass: "Q", shot: "W", lost: "E", dump: "R" };
  $("touches").innerHTML = !touches.length
    ? `<div class="empty">No touches yet. Hold <kbd>F</kbd> while she has the puck.</div>`
    : ps.rows.map((r) => `<div class="touch ${ps.outside.includes(r.i) ? "out" : ""}" data-ti="${r.i}">
        <span class="when" data-seek-to="${r.a}">${gameLabel(r.a)}</span>
        <span>${r.len.toFixed(1)}s</span>
        <span class="oc">${S.OUTCOMES.map((k) => `<button data-oc="${r.i},${k}" title="${k} (${L[k]})" class="${r.outcome === k ? (r.auto ? "auto" : "on") : ""}">${k}</button>`).join("")}</span>
        <button data-tdel="${r.i}" title="Delete">✕</button></div>`).join("");
}

function tick() {
  if (clock) {
    const t = video.currentTime;
    $("clock").textContent = gameLabel(t);
    const on = shifts.some(([a, b]) => t >= a && (b == null ? true : t <= b));
    $("badge").textContent = holding != null ? "PUCK" : on ? `#${player()} ON` : "OFF";
    $("badge").classList.toggle("on", on);
  }
  shiftsOnlyGuard();
  if (pauseAt != null && video.currentTime >= pauseAt) { video.pause(); pauseAt = null; }
  requestAnimationFrame(tick);
}
setInterval(() => { if (!video.paused && openIndex() >= 0) render(); else if (!video.paused) drawTimeline(); }, 1000);

function drawTimeline(st) {
  const cv = $("timeline");
  const dpr = devicePixelRatio || 1;
  const W = cv.clientWidth, H = cv.clientHeight;
  if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
  const c = cv.getContext("2d");
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.clearRect(0, 0, W, H);
  const dur = video.duration || game.clockmap.samples.at(-1)[0] + 60;
  const x = (t) => (t / dur) * W;
  const css = getComputedStyle(document.documentElement);
  // periods
  for (const p of clock.periods) {
    const [a, b] = clock.periodSpan(p);
    c.fillStyle = "#232830"; c.fillRect(x(a), 18, x(b) - x(a), H - 30);
    c.fillStyle = "#9aa1ab"; c.font = "11px -apple-system, sans-serif"; c.fillText(S.periodName(p), x(a) + 3, 13);
  }
  // power plays
  if (game.feed) {
    const pp = S.ppWindows(game.feed.events, clock);
    for (const [k, col] of [["us", "#4ea1ff55"], ["them", "#f08a3c55"]]) {
      for (const [a0, a1] of pp[k]) {
        const p = clock.periods.find((p) => a0 >= clock.start(p) && a0 < clock.start(p) + clock.len(p));
        if (!p) continue;
        const v0 = clock.videoTime(p, a0 - clock.start(p)), v1 = clock.videoTime(p, Math.min(a1, clock.start(p) + clock.len(p)) - clock.start(p));
        c.fillStyle = col; c.fillRect(x(v0), H - 12, Math.max(1, x(v1) - x(v0)), 6);
      }
    }
  }
  // shifts
  c.fillStyle = css.getPropertyValue("--red");
  for (const [a, b] of shifts) c.fillRect(x(a), 24, Math.max(1.5, x(b ?? video.currentTime) - x(a)), H - 42);
  // faceoffs: answered on = red, off = grey, unanswered = faint
  for (const f of fos) {
    const a = lineups[f.vt];
    c.fillStyle = a === true ? "#e0353f" : a === false ? "#6b727c" : "#ffffff33";
    c.fillRect(x(f.vt) - 1, H - 5, 2, 4);
  }
  // touches
  c.fillStyle = "#f0b429";
  for (const [a, b] of touches) c.fillRect(x(a), 20, Math.max(1.5, x(b) - x(a)), 4);
  // goals
  if (game.feed) for (const e of game.feed.events) {
    if (e.type !== "Goal") continue;
    const vt = clock.videoTime(e.period, e.elapsed);
    c.fillStyle = e.team === "us" ? "#2fbf71" : "#f08a3c";
    c.beginPath(); c.moveTo(x(vt), 18); c.lineTo(x(vt) - 4, 10); c.lineTo(x(vt) + 4, 10); c.fill();
  }
  // playhead
  c.fillStyle = "#fff"; c.fillRect(x(video.currentTime) - 1, 4, 2, H - 6);
}

// ---------- events ----------
document.addEventListener("keydown", (e) => {
  if (!clock || e.target.tagName === "INPUT" || e.metaKey || e.ctrlKey) return;
  const k = e.key.toLowerCase();
  const map = {
    " ": () => (video.paused ? video.play() : video.pause()),
    s: toggle, z: undo,
    f: () => { if (!e.repeat) puckDown(); },
    q: () => setOutcome("pass"), w: () => setOutcome("shot"), e: () => setOutcome("lost"), r: () => setOutcome("dump"),
    "[": () => jumpShift(-1), "]": () => jumpShift(1),
    v: toggleReview, d: draft,
    y: () => answer(true), n: () => (reviewing ? answer(false) : jumpPeriod(1)),
    enter: () => { if (reviewing) { const sg = suggestion(reviewIdx); if (sg) answer(sg.on); else flash("No suggestion here"); } },
    ",": () => reviewing && goReview(reviewIdx - 1), ".": () => reviewing && goReview(reviewIdx + 1),
    o: () => { $("onlyshifts").checked = !$("onlyshifts").checked; flash($("onlyshifts").checked ? "Playing her shifts only" : "Playing everything"); },
    arrowleft: () => seek(e.shiftKey ? -1 : -5), arrowright: () => seek(e.shiftKey ? 1 : 5),
    j: () => seek(-30), l: () => seek(30), p: () => jumpPeriod(-1),
    1: () => setSpeed(1), 2: () => setSpeed(1.5), 3: () => setSpeed(2), 4: () => setSpeed(3),
  };
  if (map[k]) { e.preventDefault(); map[k](); }
});

document.addEventListener("keyup", (e) => { if (e.key.toLowerCase() === "f") puckUp(); });
window.addEventListener("blur", puckUp);   // don't leave a touch running if focus leaves the page

function setSpeed(r) { video.playbackRate = r; $("speed").value = String(r); flash(`${r}×`); }

$("toggle").onclick = toggle;
$("puck").addEventListener("pointerdown", puckDown);
$("puck").addEventListener("pointerup", puckUp);
$("puck").addEventListener("pointerleave", puckUp);
$("prevs").onclick = () => jumpShift(-1);
$("nexts").onclick = () => jumpShift(1);
document.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => {
  document.querySelectorAll("[data-tab]").forEach((x) => x.classList.toggle("active", x === b));
  $("shifts").hidden = b.dataset.tab !== "shifts";
  $("touches").hidden = b.dataset.tab !== "touches";
}));
$("pchecks").addEventListener("click", (e) => {
  const d = e.target.closest("[data-t]");
  if (d) { video.currentTime = Number(d.dataset.t) - 8; video.play(); }
});
$("touches").addEventListener("click", (e) => {
  const b = e.target.closest("button, .when, .touch");
  if (!b) return;
  if (b.dataset.tdel) { snapshot(); touches.splice(Number(b.dataset.tdel), 1); lastTouch = touches.length - 1; return changed(); }
  if (b.dataset.oc) { const [i, k] = b.dataset.oc.split(","); lastTouch = Number(i); return setOutcome(k); }
  if (b.dataset.seekTo) video.currentTime = Number(b.dataset.seekTo) - 2;
  const row = e.target.closest(".touch");
  if (row) lastTouch = Number(row.dataset.ti);
});
$("prevp").onclick = () => jumpPeriod(-1);
$("nextp").onclick = () => jumpPeriod(1);
$("speed").onchange = (e) => (video.playbackRate = Number(e.target.value));
$("quality").onchange = (e) => playStream(game.streams[e.target.value], video.currentTime);
document.querySelectorAll("[data-seek]").forEach((b) => (b.onclick = () => seek(Number(b.dataset.seek))));
$("game").onchange = (e) => { history.replaceState(null, "", `?game=${e.target.value}`); loadGame(e.target.value).catch((x) => showError(x.message)); };
$("player").onchange = () => { if (game) { loadShifts(); render(); } };
video.addEventListener("seeked", () => render());
video.addEventListener("pause", () => render());

$("timeline").addEventListener("click", (e) => {
  const r = e.target.getBoundingClientRect();
  video.currentTime = ((e.clientX - r.left) / r.width) * (video.duration || 0);
});
$("checks").addEventListener("click", (e) => {
  const d = e.target.closest("[data-t]");
  if (d) { video.currentTime = Number(d.dataset.t) - 10; video.play(); }
});
$("shifts").addEventListener("click", (e) => {
  const b = e.target.closest("button, .when, .shift");
  if (!b) return;
  if (b.dataset.del) { snapshot(); shifts.splice(Number(b.dataset.del), 1); selected = -1; return changed(); }
  if (b.dataset.nudge) {
    const [i, end, d] = b.dataset.nudge.split(",").map(Number);
    if (shifts[i][end] == null) return;
    snapshot(); shifts[i][end] = round(shifts[i][end] + d);
    if (end === 1) shifts[i].length = 2;   // you've looked at the end: clear the draft flag
    video.currentTime = shifts[i][end];
    return changed();
  }
  if (b.dataset.set) {
    const [i, end] = b.dataset.set.split(",").map(Number);
    snapshot(); shifts[i][end] = round(video.currentTime);
    if (end === 1) shifts[i].length = 2;
    if (shifts[i][1] != null && shifts[i][1] <= shifts[i][0]) { shifts[i] = [shifts[i][1], shifts[i][0]]; }
    shifts.sort((a, b2) => a[0] - b2[0]);
    return changed();
  }
  if (b.dataset.seekTo) { video.currentTime = Number(b.dataset.seekTo) - 2; }
  const row = e.target.closest(".shift");
  if (row) { selected = Number(row.dataset.i) === selected ? -1 : Number(row.dataset.i); render(); }
});
window.addEventListener("resize", () => clock && render());

{
  const q = new URLSearchParams(location.search);
  if (q.get("player")) $("player").value = q.get("player");
}
$("player").addEventListener("change", () => ($("reportlink").href = `/report.html?player=${player()}${game ? `&game=${game.id}` : ""}`));
loadGames().catch((e) => showError(`Couldn't load games: ${e.message}. Is server.py running?`));
requestAnimationFrame(tick);
