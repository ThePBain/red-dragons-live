"use strict";
// Games: the followed team's live card and chart, a game's own page, any D3 game followed live, and replays.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

// ---------- live tracker for any D3 game ----------
let otherTimer = null;
async function renderOtherGame(id) {
  clearTimeout(otherTimer);
  const app = $("#app");
  app.insertAdjacentHTML("beforeend", `<a class="back" href="#today">← Today</a><section class="panel" id="og"><p class="empty">Loading the game…</p></section>`);
  if (!board) board = await getBoard();
  const g = board && board.games.find((x) => String(x.id) === id);
  const el = $("#og");
  if (!g || !g.folder) { el.innerHTML = `<p class="empty">That game isn't on today's list any more.</p>`; return; }
  const names = { us: disp(g.home_team) || short(g.home), them: disp(g.away_team) || short(g.away) };
  const tick = async () => {
    if (route().page !== "live" || route().id !== id || !$("#og")) return;
    let feed = null;
    try { feed = await (await fetch(FEED(g.folder), { cache: "no-store" })).json(); } catch (e) {}
    if (route().page !== "live" || route().id !== id || !$("#og")) return;     // left this game while loading
    const ok = feed && feedDate(feed) === board.date && feedHas(feed, g.home) && feedHas(feed, g.away);
    drawOther(g, ok ? feed : null, names);
    otherTimer = setTimeout(tick, ok && feed.Game.HasStarted && !feed.Game.IsComplete ? POLL_LIVE : POLL_IDLE);
  };
  tick();
}

function drawOther(g, feed, names) {
  const el = $("#og");
  if (!el) return;
  const pre = g.pre;
  const startSt = { period: 1, left: 1200, us: 0, them: 0, pp: null, en: { us: false, them: false }, shots: { us: 0, them: 0 }, elapsed: 0, final: false, playoff: !!g.playoff };
  const homeSide = feed && sameTeam(feed.Game.HomeTeam.Name, g.home) ? "HomeTeam" : "VisitingTeam";
  const preG = O.withPP(feed ? O.goalieAdjust(pre, feed, homeSide, g.home_team, g.away_team, S.goalies) : pre, g.home_team, g.away_team, S.pp);
  const w = feed && feed.Game.HasStarted ? O.walk(feed, null, preG, { side: homeSide, playoff: !!g.playoff }) : null;
  let st = w ? w.state : startSt;
  if (w && feed.Game.IsComplete) st.final = true;
  if (w) st = O.headerClock(feed, st, !!g.playoff);    // the header's clock, only when it can be trusted
  const [pw, pt, pl] = pre ? O.prob(preG, st) : [null, null, null];
  const clock = !w ? (g.time || "Today") : st.final ? "Final" + (st.period >= 4 ? " · OT" : "") : `${PER(st.period)} · ${mmss(st.left)}`;
  // the team color only for the perspective team (if it plays here); else the home side is the neutral
  // subject and the away side the opponent blue
  const homeP = isPersp(g.home_team), awayP = isPersp(g.away_team);
  const side = (key, label, rec) => `<div class="side ${key === "them" ? "r" : ""}"><span class="tn ${key === "us" ? (homeP ? "c-team" : "") : (awayP ? "c-team" : "c-opp")}">${tlink(key === "us" ? g.home_team : g.away_team, label)}</span><span class="ts">${key === "us" ? (g.site ? "Neutral" : "Home") : (g.site ? "Neutral" : "Away")}</span></div>`;
  const keep_ogChart = el.querySelector("#ogChart");
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${w ? (st.final ? "Final" : "Live") : "Today"}${g.site ? " · at " + esc(short(g.site)) : ""}</h2>
      ${w && !st.final ? `<span class="pill live">Live</span>` : w ? `<span class="pill">Final</span>` : ""}</div>
    <div class="sb">${side("us", names.us)}
      <div class="mid"><div class="score">${st.us}<span class="dash">–</span>${st.them}</div><div class="clk">${esc(clock)}</div></div>
      ${side("them", names.them)}</div>
    ${pre ? `<div class="probs">
        <div class="big${homeP ? "" : " subj"}"><span>${pct(pw)}</span><small>${esc(names.us)} wins</small></div>
        <div class="smalls">${st.final && st.us !== st.them ? "" : `<div><b>${pct(pt)}</b><small>Tie</small></div>`}
          <div><b class="${awayP ? "c-team" : "c-opp"}">${pct(pl)}</b><small>${esc(names.them)} wins</small></div></div>
      </div>
      <div class="bar" aria-hidden="true"><div style="width:${pw * 100}%;background:${homeP ? "var(--team-mark)" : "var(--fg)"}"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:${awayP ? "var(--team-mark)" : "var(--opp)"}"></div></div>`
      : `<p class="note">No odds for this game: one of the teams isn't in the ratings (not a Division III women's program we track).</p>`}
    ${w && pre ? `<canvas class="chart" id="ogChart" data-us="${esc(names.us)}" data-them="${esc(names.them)}" data-roles="${homeP ? "team" : "subject"},${awayP ? "team" : "opp"}" role="img" aria-label="${esc(names.us)} win probability through the game"></canvas>` : ""}
    </div>
    ${w ? `<div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${w.state.attempts.us}–${w.state.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays</small></div>
    </div>
    <ul class="log">${eventLog(w, g, true, names)}</ul>` : pre ? `<div class="stats3">
      <div class="stat"><b>${pre.us.toFixed(1)}–${pre.them.toFixed(1)}</b><small>expected goals</small></div>
      <div class="stat"><b>${Math.round(pre.usShots)}–${Math.round(pre.themShots)}</b><small>expected shots</small></div>
      <div class="stat"><b>${esc(g.time || "–")}</b><small>start</small></div></div>
      <p class="meta">This page follows the game by itself once the official live stats start.</p>` : ""}
    <p class="meta">${w ? "From the official live stats · refreshes every 20 seconds. " : ""}Odds are for ${esc(names.us)} (left) using the same model as ${esc(persp.name)}'s games.</p>`;
  { const n = el.querySelector("#ogChart"); if (keep_ogChart && n) n.replaceWith(keep_ogChart); }
  if (w && pre) drawChart($("#ogChart"), w.series.concat(st.final ? [] : [[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, g.playoff ? 1200 : 300);
}

// ---------- replay a finished game as if live ----------
async function startDemo(date) {
  const g = S.games.find((x) => x.date === date && x.final);
  if (!g) return;
  const sheet = await (await fetch(g.final.sheet)).json();
  const absX = (p) => (p.Period <= 3 ? (p.Period - 1) * 1200 + p.ClockSeconds : 3600 + (p.Period - 4) * 1200 + p.ClockSeconds);
  const endX = Math.max(3600, ...sheet.Plays.map(absX));
  demoGame = { ...g, final: undefined, demo: true };
  const us = perspSide(sheet), them = us === "HomeTeam" ? "VisitingTeam" : "HomeTeam";
  const t0 = Date.now();
  const step = () => {
    const x = Math.min(endX, ((Date.now() - t0) / 1000) * DEMO_SPEED);
    const plays = sheet.Plays.filter((p) => absX(p) <= x);
    const score = { HomeTeam: 0, VisitingTeam: 0 };
    for (const p of plays) if (p.Type === "Goal") score[(p.Player || {}).Team === them ? them : (p.Player || {}).Team === us ? us : us]++;
    const period = x >= 3600 ? 4 : Math.min(3, Math.floor(x / 1200) + 1);
    const done = x >= endX;
    const feed = { ...sheet, Plays: plays, Game: { ...sheet.Game, HasStarted: true, IsComplete: done, Period: period,
      ClockSeconds: period <= 3 ? x - (period - 1) * 1200 : x - 3600,
      HomeTeam: { ...sheet.Game.HomeTeam, Score: score.HomeTeam }, VisitingTeam: { ...sheet.Game.VisitingTeam, Score: score.VisitingTeam } } };
    const w = walkPersp(feed, g);
    if (done) w.state.final = true;
    live = { game: demoGame, feed, walk: w, fetchedAt: Date.now(), clockWall: Date.now() };
    if (!location.hash.startsWith("#g-")) { renderLive(); if (Math.floor(x) % 60 < DEMO_SPEED / 2) renderPlayer(); }
    if (!done) setTimeout(step, 500);
  };
  step();
}

// ---------- live ----------
let liveTimer = null;
async function tickLive() {
  clearTimeout(liveTimer);
  if (document.visibilityState !== "visible" && !DEMO) { liveTimer = setTimeout(tickLive, 60000); return; }   // screen off: rest
  const g = S && focusGame();
  let wait = POLL_IDLE;
  if (g && scoringOn(g)) {                   // you're scoring this game: the live card runs from your entries
    scorerLive(g);
    try { if (!location.hash.startsWith("#g-")) { renderLive(); renderPlayer(); } } catch (e) { console.error(e); }
    liveTimer = setTimeout(tickLive, 5000);
    return;
  }
  if (live && live.mine) live = null;        // stopped scoring (cleared, or switched to the official stats)
  if (g && g.date === todayET() && g.folder && !g.final) {
    try {
      const r = await fetch(FEED(g.folder, { own: true }), { cache: "no-store" });
      const feed = await r.json();
      if (scoringOn(g)) return tickLive();    // you started scoring while this was on its way: yours wins
      const ok = feedDate(feed) === g.date && perspSide(feed);
      // an older cached copy (fewer plays than we've already seen) would roll the score and odds
      // back: ignore it, unless it persists 90 s (then it's a real correction by the scorer)
      const older = ok && live && live.feed && live.game === g && (feed.Plays || []).length < (live.feed.Plays || []).length;
      if (older && Date.now() - (live.olderSince || (live.olderSince = Date.now())) < 90000) {
        wait = POLL_LIVE;
      } else if (ok) {
        const w = walkPersp(feed, g);
        if (feed.Game.IsComplete) w.state.final = true;
        const nPlays = (feed.Plays || []).length;
        const changedAt = live && live.game === g && live.nPlays === nPlays ? live.changedAt : Date.now();
        const before = live && live.game === g && live.walk ? live.walk.state : null;
        live = { game: g, feed, walk: w, fetchedAt: Date.now(), clk: clockTrack(live && live.clk, feed, !!g.playoff), nPlays, changedAt };
        // read goals and the final aloud for screen readers (the live region is announced politely)
        announceGoals(before, w.state, g);
        const plays = feed.Plays || [], lastPlay = plays[plays.length - 1] || {};
        const intermission = /period end|end of (?:the )?(?:\w+ )*period/i.test(lastPlay.Narrative || "");
        wait = !feed.Game.HasStarted || feed.Game.IsComplete ? POLL_IDLE : intermission ? 30000 : POLL_LIVE;
      } else {
        live = { game: g, waiting: true, fetchedAt: Date.now() };
      }
    } catch (e) {
      const last = live && live.fetchedAt && live.game === g ? new Date(live.fetchedAt).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }) : null;
      live = { ...(live && live.game === g ? live : {}), game: g, error: `Can't reach ${g.folder}'s live stats right now${last ? ` (last update ${last})` : ""}. Trying again every few seconds.` };
    }
    try { if (!location.hash.startsWith("#g-")) { renderLive(); renderPlayer(); if (around && $("#around")) renderAround(); } }
    catch (e) { console.error(e); }          // a display problem must never stop the live updates
  }
  liveTimer = setTimeout(tickLive, wait);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && S && !DEMO) tickLive(); });

// Is the game clock running? The feed has no flag for it and only updates in jumps, so:
//  - stopped when the newest play is a whistle (goal, penalty, end of period, timeout) at the
//    current clock, or when the clock hasn't moved for 25 seconds;
//  - running (at the rate it actually moved between updates) when it just moved;
//  - stale cached copies that jump backwards are ignored.
const STOPS = /^(Goal|Penalty)$/;
const WHISTLE = /end of period|period end|timeout|time out|stoppage|icing|offside/i;
function clockTrack(prev, feed, playoff = false) {
  // which way the header counts: decided once a play shows it clearly, then kept
  const dir = (prev && prev.dir) || (feed.Game.HasStarted ? headerDir(feed, 60, playoff) : null);
  const now = Date.now(), P = feed.Game.Period || 1;
  const plays0 = (feed.Plays || []).filter((p) => p.Period === P && (p.ClockSeconds ?? -1) >= 0);
  if (!dir)                                  // direction unknown yet: trust only the plays
    return { p: P, e: plays0.length ? plays0[plays0.length - 1].ClockSeconds : 0, t: now, rate: 1, running: false, whistle: false, dir: null };
  const e = headerElapsed(feed, dir, playoff);
  const plays = (feed.Plays || []).filter((p) => p.Period === P && (p.ClockSeconds ?? -1) >= 0);
  const last = plays[plays.length - 1];
  // a header far ahead of the last play is stuck or misread (Williams, Dec 1, 2026: 20:00 into the 3rd,
  // counting down): trust only the plays, and don't let that reading decide which way the header counts
  if (e - (last ? last.ClockSeconds : 0) > 300)
    return { p: P, e: last ? last.ClockSeconds : 0, t: now, rate: 1, running: false, whistle: false, dir: (prev && prev.dir) || null };
  // ("... penalty complete." is a Penalty play in some feeds but no whistle)
  const whistle = !!last && last.ClockSeconds >= e - 2 &&
    ((STOPS.test(last.Type) && !/penalty complete/i.test(last.Narrative || "")) || WHISTLE.test(last.Narrative || ""));
  if (!prev || prev.p !== P || !prev.dir) return { p: P, e, t: now, rate: 1, running: !whistle && e > 0, whistle, dir };
  if (e < prev.e - 0.5) {                                                            // stale copy: ignore it...
    const n = (prev.back || 0) + 1;                // ...unless it keeps going backwards: then the direction was
    return n >= 4 ? clockTrack(null, feed, playoff) : { ...prev, back: n, whistle: prev.whistle };   // guessed wrong; decide again
  }
  if (e > prev.e + 0.5) {                                                            // moved: running
    const rate = Math.min(1, Math.max(0.3, (e - prev.e) / Math.max(1, (now - prev.t) / 1000)));
    return { p: P, e, t: now, rate, running: !whistle, whistle, dir };
  }
  return { ...prev, dir, running: prev.running && !whistle && now - prev.t < 25000, whistle };   // unchanged
}

// Live state now: the feed's clock, plus (only while the clock is judged to be running) the time
// since it last moved, at the rate it was moving, capped at 25 seconds.
function liveNow() {
  const w = live.walk, f = live.feed, st = { ...w.state, en: { ...w.state.en }, shots: { ...w.state.shots } };
  if (st.final || !f.Game.HasStarted) return { st, est: 0 };
  const period = Math.max(st.period, f.Game.Period || 1);
  const plen = period <= 3 ? 1200 : (live.game.playoff ? 1200 : 300);
  const ck = live.clk;
  // the header's clock counts only in its own period (one still on the last period says nothing about this one)
  let clock = Math.max(ck && ck.p === period ? ck.e : 0, period === st.period ? plen - st.left : 0);
  const est = ck && ck.running && ck.p === period ? Math.min(ck.cap || 25, Math.max(0, ck.rate * (Date.now() - ck.t) / 1000)) : 0;
  clock = Math.min(plen, clock + est);
  const base = period <= 3 ? (period - 1) * 1200 : 3600 + (period - 4) * plen;
  const dt = base + clock - st.elapsed;
  st.period = period; st.left = plen - clock; st.elapsed = base + clock;
  const ticked = O.tick(st, dt);                  // each penalty runs down on its own
  st.pp = ticked.pp; st.ppStack = ticked.ppStack;
  return { st, est };
}

function renderLive() {
  const el = $("#live");
  if (!el) return;
  const g = focusGame();
  if (!g) { el.innerHTML = `<p class="empty">No games scheduled yet. ${esc(persp.name)}'s games show up here as soon as the schedule is posted.</p>`; return; }
  const isToday = g.date === todayET();
  const haveLive = live && live.game === g && live.walk;
  if (g.final && !haveLive) return renderFinalCard(el, g);
  if (!haveLive || !live.feed.Game.HasStarted) return renderPregame(el, g, isToday);

  const { st, est } = liveNow();
  const w = live.walk, opp = g.opponent;
  const pre = livePre(g, live.feed);
  const [pw, pt, pl] = O.prob(pre, st);
  const final = st.final;
  const lastSeen = Math.round((Date.now() - live.fetchedAt) / 1000);
  const clockTxt = final ? "Final" + (st.period >= 4 ? " · OT" : "") : st.left <= 0 ? `End ${PER(st.period)}` : `${PER(st.period)} · ${est > 3 ? "~" : ""}${mmss(st.left)}`;
  const next = (team) => {
    const s2 = { ...st, [team]: st[team] + 1, final: st.period >= 4 };
    if (st.pp && st.pp.team === team) s2.pp = null;
    return O.prob(pre, s2)[0];
  };
  // the odds and the power-play clock change every second while the clock runs: they're redrawn in place,
  // and the card is rebuilt only when the game itself changes (so taps and screen readers keep their place)
  const oddsHtml = `${probsBlock(pw, pt, pl, opp, g.playoff)}
    ${!final ? `<div class="swing"><span>If ${esc(persp.name)} scores next: <b>${pct(next("us"))}</b></span><span>If ${esc(opp)} scores next: <b>${pct(next("them"))}</b></span></div>` : ""}
    ${!final ? whyMoved(w, st, pw, opp) : ""}`;
  const ppHtml = st.pp && !final ? `<div class="ppline ${st.pp.team === "us" ? "c-team" : "c-opp"}">${st.pp.team === "us" ? esc(persp.name) : esc(opp)} ${st.pp.two ? "5-on-3" : "power play"} · ~${mmss(st.pp.left)} left</div>` : "";
  const sig = [g.date, st.us, st.them, st.period, final, st.pp && st.pp.team, st.pp && st.pp.two, st.en.us, st.en.them,
    w.events.length, staleFor(), live.clk && live.clk.running, est > 3, live.error || "", !!live.mine, !!(live.mine && est >= live.clk.cap - 0.5)].join("|");
  if (el.dataset.sig === sig && el.querySelector("#liveChart")) {          // same game state: clock, odds, power play
    const c = el.querySelector(".clk"); if (c) c.textContent = clockTxt;
    const m = el.querySelector("#liveMeta"); if (m) m.firstChild.textContent = live.mine ? "From your scoring on this phone" : `Official live stats, checked ${agoTxt(lastSeen)}`;
    for (const [id, html] of [["#liveOdds", oddsHtml], ["#livePP", ppHtml]]) {
      const n = el.querySelector(id);
      if (n && n._html !== html) { n.innerHTML = html; n._html = html; }
    }
    if (!final) drawChart(el.querySelector("#liveChart"), w.series.concat([[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, g.playoff ? 1200 : 300);
    return;
  }
  el.dataset.sig = sig;
  const keep_liveChart = el.querySelector("#liveChart");
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${final ? "Final" : "Live"}, ${esc(dateTxt(g.date))}</h2>
      <span class="pill ${final ? "" : "live"}">${final ? "Final" : g.demo ? "Replay" : live.mine ? "Your scoring" : "Live"}</span></div>
    ${scoreboard(g, st.us, st.them, clockTxt)}
    <div id="livePP" style="display:contents">${ppHtml}</div>
    ${st.en.us || st.en.them ? `<div class="ppline">${st.en.us ? esc(persp.name) : esc(opp)} goalie pulled</div>` : ""}
    <div id="liveOdds" style="display:contents">${oddsHtml}</div>
    ${!final && live.error ? `<p class="warn">${esc(live.error)}</p>` : ""}
    ${!final && live.mine && est >= live.clk.cap - 0.5 ? `<p class="warn">No entries for a while, so the clock has stopped at its estimate. <a href="#score">Add what's happened</a> to move it on.</p>` : ""}
    ${!final && staleFor() ? `<p class="warn">No new plays from the official live stats for ${staleFor()} min. The scorer may be behind; the odds are as of the last play.</p>` : ""}
    <canvas class="chart" id="liveChart" data-us="${esc(persp.name)}" data-them="${esc(opp)}" role="img" aria-label="${esc(persp.name)} win probability through the game"></canvas>
    </div>
    ${tideTurn(w, g, opp)}
    ${tip("chart", "Tip: press and drag across the chart to see the score and odds at any moment.")}
    <div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${w.state.attempts.us}–${w.state.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays (${esc(persp.short || w.abbr.us || "US")}–${esc(w.abbr.them || "OPP")})</small></div>
    </div>
    <ul class="log">${eventLog(w, g, true)}</ul>
    ${g.demo ? `<p class="meta"><b>Replay</b> of the ${esc(dateTxt(g.date))} game at ${DEMO_SPEED}× speed, through the same live tracker you'll see on game day. <a href="./">Back to the season</a></p>`
      : live.mine ? `<p class="meta" id="liveMeta">From your scoring on this phone<span>${final ? "" : est > 3 ? ". Clock estimated between your entries." : ""}</span></p>
        <a class="more" href="#score">${final ? "Your entries" : "Keep scoring"}</a>`
      : `<p class="meta" id="liveMeta">Official live stats, checked ${agoTxt(lastSeen)}<span>${final ? "" : live.clk && !live.clk.running ? ". Clock stopped." : est > 3 ? ". Clock running, estimated between updates." : ""}</span></p>
        ${final ? "" : `<a class="more" href="#score">Live stats stopped? Score it yourself</a>`}`}`;
  { const n = el.querySelector("#liveChart"); if (keep_liveChart && n) n.replaceWith(keep_liveChart); }
  drawChart($("#liveChart"), w.series.concat(final ? [] : [[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, g.playoff ? 1200 : 300);
}

// Minutes since the feed last added a play, when that's long enough to worry about (but not
// during an intermission, when no plays are expected).
function staleFor() {
  if (!live || !live.changedAt || !live.feed || !live.feed.Game.HasStarted) return 0;
  const plays = live.feed.Plays || [], last = plays[plays.length - 1] || {};
  if (/period end|end of (?:the )?(?:\w+ )*period|game end/i.test(last.Narrative || "")) return 0;
  const m = Math.floor((Date.now() - live.changedAt) / 60000);
  return m >= 4 ? m : 0;
}

// One line on why the odds moved lately: the change over the last 5 minutes of game time and
// what happened in it (goals, power plays, pulled goalies), else the shots in that stretch.
function whyMoved(w, st, pw, opp) {
  const from = st.elapsed - 300;
  if (from < 60 || !w.series.length) return "";
  let then = w.series[0][1];
  for (const [x, q] of w.series) if (x <= from) then = q;
  const delta = Math.round((pw - then) * 100);
  if (Math.abs(delta) < 3) return "";
  const name = (t) => (t === "us" ? persp.name : opp);
  // exact kinds ("penalty" must not count as a pulled goalie); goals first, they move odds most
  const KINDS = { goal: 0, pp: 1, en: 2 };
  const evs = w.events.filter((e) => e.x > from && e.x <= st.elapsed && e.kind in KINDS)
    .sort((a, b) => KINDS[a.kind] - KINDS[b.kind] || a.x - b.x).slice(0, 2).sort((a, b) => a.x - b.x);
  let why;
  if (evs.length) {
    why = evs.map((e) => e.kind === "goal" ? `${name(e.team)} goal` : e.kind === "pp" ? `${e.team ? name(e.team) + " power play" : "power play"}` : `${name(e.team)} pulled the goalie`).join(", then ");
  } else {
    const sh = { us: 0, them: 0 };
    for (const [x, t] of w.shotLog || []) if (x > from && x <= st.elapsed) sh[t]++;
    why = `shots ${sh.us}–${sh.them} in that stretch` + (sh.us === sh.them ? " and the clock running down" : "");
  }
  return `<p class="why">${delta > 0 ? "Up" : "Down"} ${Math.abs(delta)} points in the last 5 minutes of play: ${esc(why)}.</p>`;
}

function renderPregame(el, g, isToday) {
  const [pw, pt, pl] = pregame(g);
  const opp = g.opponent, rr = g.oppRating;
  const waiting = isToday && live && live.waiting;
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${isToday ? "Today" : "Next game"}, ${esc(dateTxt(g.date))}</h2>
      ${isToday ? `<span class="pill">${waiting ? "Waiting for live stats" : "Game day"}</span>` : ""}</div>
    ${scoreboard(g, null, null, g.tba ? null : timeTxt(g.start))}
    ${probsBlock(pw, pt, pl, opp, g.playoff)}
    </div>
    <div class="stats3">
      <div class="stat"><b>${g.pre.us.toFixed(1)}–${g.pre.them.toFixed(1)}</b><small>expected goals</small></div>
      <div class="stat"><b>${Math.round(g.pre.usShots)}–${Math.round(g.pre.themShots)}</b><small>expected shots</small></div>
      <div class="stat"><b>${rr ? esc(rr.record) : "–"}</b><small>${esc(opp)} record</small></div>
    </div>
    ${g.range && g.range[1] - g.range[0] >= 0.08 ? `<p class="meta">The ratings are still settling, so this is an estimate: ${esc(persp.name)}'s chance is likely between ${Math.round(g.range[0] * 100)}% and ${Math.round(g.range[1] * 100)}%.</p>` : ""}
    <p class="meta">${isToday ? (g.folder ? "This page follows the game by itself once the official live stats start." : "No live stats feed is known for this game's host, but you can score it yourself.") : "Opening odds from this season's results. On game day this page follows the game by itself."}</p>
    <a class="more" href="#score">Score this game yourself</a>
    ${scoutingBlock(g)}`;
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
    ${tr ? `<p class="meta" style="margin:8px 0 0">The odds' track record this season: ${tr.games} D3 games logged before they were played, favorite won ${Math.round(tr.favorite_won * 100)}%.</p>` : ""}
    <p class="meta" style="margin:8px 0 0">Next season's games show up here as soon as the schedule is posted. <a href="#cortland/schedule">Every result</a> · <a href="#cortland/players">Player stats</a></p>
  </div>`;
}

function renderFinalCard(el, g) {
  el.innerHTML = seasonWrap() + `<div class="hero">
    <div class="between"><h2>Last game, ${esc(dateTxt(g.date))}</h2><span class="pill">Final</span></div>
    ${scoreboard(g, g.final.us, g.final.them, "Final" + (g.final.ot ? " · OT" : ""))}
    </div>
    <div class="row"><a class="more" href="#g-${g.date}">See the odds chart and everyone's stats</a>
    <a class="more" href="?demo=${g.date}">Replay it in the live tracker</a></div>`;
}

// us == null: before the game, the middle shows when the puck drops (clock = "4:00 PM", or null if not set)
function scoreboard(g, us, them, clock) {
  const rr = g.oppRating;
  const [hm, ap] = String(clock || "").split(" ");
  const mid = us == null
    ? `<div class="score pre">${clock ? `${esc(hm)}<small>${esc(ap || "")}</small>` : "TBA"}</div><div class="clk">${clock ? "Puck drop" : "Time not set"}</div>`
    : `<div class="score">${us}<span class="dash">–</span>${them}</div><div class="clk">${esc(clock)}</div>`;
  return `<div class="sb">
    <div class="side"><span class="tn c-team">${esc(persp.name)}</span><span class="ts">${g.venue === "home" ? "Home" : g.venue === "away" ? "Away" : "Neutral"} · ${record()}</span></div>
    <div class="mid">${mid}</div>
    <div class="side r"><span class="tn c-opp">${g.rank ? "#" + g.rank + " " : ""}${tlink(g.team || g.opponent, g.opponent)}</span><span class="ts">${rr ? esc(rr.record) : ""}</span></div>
  </div>`;
}

function probsBlock(pw, pt, pl, opp, playoff) {
  return `<div class="probs">
      <div class="big"><span>${pct(pw)}</span><small>${esc(persp.name)} wins</small></div>
      <div class="smalls">${playoff && pt < 0.0005 ? "" : `<div><b>${pct(pt)}</b><small>Tie</small></div>`}
        <div><b class="c-opp">${pct(pl)}</b><small>${esc(opp)} wins</small></div></div>
    </div>
    <div class="bar" aria-hidden="true"><div style="width:${pw * 100}%;background:var(--team-mark)"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:var(--opp)"></div></div>`;
}

// The tide turned: the last goal that carried the team's chance across 50% (the one the result
// rests on), or, if no goal ever did, the goal that moved it most. Only the new look shows it.
function tideTurn(w, g, opp) {
  if (!lookNew() || !w.series.length) return "";
  const before = (x) => { let v = w.series[0][1]; for (const [t, p] of w.series) { if (t < x) v = p; else break; } return v; };
  const after = (x) => { let v = w.series[0][1]; for (const [t, p] of w.series) { if (t <= x + 0.01) v = p; else break; } return v; };
  const goals = w.events.filter((e) => e.kind === "goal").map((e) => ({ e, a: before(e.x), b: after(e.x) }));
  if (!goals.length) return "";
  const crossed = goals.filter((q) => (q.a < 0.5) !== (q.b < 0.5));
  const turn = crossed.length ? crossed[crossed.length - 1]
    : goals.reduce((m, q) => (Math.abs(q.b - q.a) > Math.abs(m.b - m.a) ? q : m));
  const e = turn.e, otLen = g.playoff ? 1200 : 300;
  const per = e.p || (e.x >= 3600 ? 4 + Math.floor((e.x - 3600) / otLen) : Math.floor(e.x / 1200) + 1);
  const within = per <= 3 ? e.x - (per - 1) * 1200 : e.x - 3600 - (per - 4) * otLen;
  const when = `with ${mmss((per <= 3 ? 1200 : otLen) - within)} left in ${per <= 3 ? "the " + PER(per) : PER(per)}`;
  const team = e.team === "us" ? persp.name : opp;
  const who = e.name ? `${e.name}'s goal${e.team === "us" ? "" : " for " + team}` : `${team}'s goal`;
  return `<div class="turn"><b>${crossed.length ? "The tide turned" : "The biggest swing came"} ${esc(when)}</b>
    <span>${esc(who)} took ${esc(persp.name)} from ${pct(turn.a)} to ${pct(turn.b)}.</span></div>`;
}

function ppSummary(events) {
  const n = { us: 0, them: 0 };
  for (const e of events) if (e.kind === "pp" && e.team) n[e.team]++;
  return `${n.us}–${n.them}`;
}

function eventLog(w, g, newestFirst, names) {
  const at = (x) => { let v = w.series.length ? w.series[0][1] : 0.5; for (const [t, p] of w.series) if (t <= x + 0.01) v = p; return v; };
  const name = (t) => (names ? names[t] : t === "us" ? persp.name : g.opponent);
  // the perspective team's lines in its color; on another game's page (names given) its home side is neutral
  const cls = (t) => (!names ? (t === "us" ? "c-team" : t === "them" ? "c-opp" : "")
    : t === "us" ? (isPersp(g.home_team) ? "c-team" : "") : t === "them" ? (isPersp(g.away_team) ? "c-team" : "c-opp") : "");
  const rows = w.events.filter((e) => e.kind !== "penalty").map((e) => {
    const otLen = g.playoff ? 1200 : 300;
    const per = e.p || (e.x >= 3600 ? 4 + Math.floor((e.x - 3600) / otLen) : Math.floor(e.x / 1200) + 1);
    const plen = per <= 3 ? 1200 : otLen;
    const within = per <= 3 ? e.x - (per - 1) * 1200 : e.x - 3600 - (per - 4) * otLen;
    let txt = e.kind === "goal" ? `${name(e.team)} goal${e.name ? " (" + e.name + (e.num ? " #" + e.num : "") + ")" : ""}`
      : e.kind === "pp" ? `${e.team ? name(e.team) + " power play" : "Power play"}` : e.kind === "en" ? `${name(e.team)} pulls the goalie` : e.text;
    return `<li><span class="t">${PER(per)} ${mmss(plen - within)}</span><span class="${cls(e.team)}">${esc(txt)}</span><span class="p" title="${esc(names ? names.us : persp.name)} win odds after this">${pct(at(e.x))}</span></li>`;
  });
  if (!rows.length) return `<li><span></span><span class="empty">Goals and power plays show up here with the odds at that moment.</span><span></span></li>`;
  return (newestFirst ? rows.reverse() : rows).join("");
}

// ---------- chart ----------
function drawChart(cv, series, events, endX, otLen = 300) {
  if (!cv) return;
  if (series && series.length) {             // what the chart shows, for screen readers
    const ps = series.map((s) => s[1]), who = cv.dataset.us || (persp && persp.name) || "";
    cv.setAttribute("aria-label", `${who} win chance through the game: ${pct(ps[0])} at the start, ${pct(ps[ps.length - 1])} now ` +
      `(high ${pct(Math.max(...ps))}, low ${pct(Math.min(...ps))})`);
  }
  const r = Math.min(window.devicePixelRatio || 1, 2), W = cv.clientWidth, H = cv.clientHeight;
  if (!W) return;
  cv.width = Math.round(W * r); cv.height = Math.round(H * r);
  const g = cv.getContext("2d"); g.setTransform(r, 0, 0, r, 0, 0);
  const cs = getComputedStyle(cv), col = (n) => cs.getPropertyValue(n).trim();
  // whose colors each side gets (data-roles="us,them"): "team" only for the perspective team; another game's
  // home side is the neutral "subject", its away side the opponent. Unset: the perspective team's own game.
  const roles = (cv.dataset.roles || "team,opp").split(",");
  const role = (t) => (t === "us" ? roles[0] : t === "them" ? roles[1] : null);
  const MARK = { team: "--team-mark", subject: "--fg", opp: "--opp" };
  const mark = (t) => col(MARK[role(t)] || "--tie");
  const water = (t) => col({ team: "--tide-us", subject: "--muted", opp: "--tide-them" }[role(t)]);
  const usSoft = col({ team: "--team-soft", subject: "--sunk", opp: "--opp-soft" }[roles[0]]);
  const [chipBg, chipFg] = { team: ["--team", "--on-team"], subject: ["--fg", "--panel"], opp: ["--opp", "--panel"] }[roles[0]].map(col);
  const padL = 38, padT = 16, padB = 14, T = Math.max(3600, endX || 3600);
  const X = (x) => padL + (x / T) * (W - padL - 6), Y = (p) => padT + (1 - p) * (H - padT - padB);
  g.font = "500 11px Barlow,system-ui,sans-serif"; g.textBaseline = "middle";
  [0, 0.25, 0.5, 0.75, 1].forEach((v) => {
    g.strokeStyle = col("--line"); g.lineWidth = 1; g.setLineDash(v === 0.5 ? [4, 4] : []);
    g.beginPath(); g.moveTo(padL, Y(v)); g.lineTo(W - 6, Y(v)); g.stroke();
    g.fillStyle = col("--muted"); g.textAlign = "right"; g.fillText(v * 100 + "%", padL - 6, Y(v));
  });
  g.setLineDash([]); g.textAlign = "left"; g.textBaseline = "alphabetic";
  const labels = T > 3600 ? ["1st", "2nd", "3rd", "OT"] : ["1st", "2nd", "3rd"];
  labels.forEach((s, i) => {
    if (i) { g.strokeStyle = col("--line"); g.beginPath(); g.moveTo(X(i * 1200), padT); g.lineTo(X(i * 1200), H - padB); g.stroke(); }
    g.fillStyle = col("--muted"); g.fillText(s, X(i * 1200) + 5, 11);
  });
  if (!series.length) return;
  // power plays (2:00 or until a goal ends them) and pulled goalies, as bands along the top
  const lastX = series[series.length - 1][0];
  for (const e of events) {
    if (e.kind !== "pp" && e.kind !== "en") continue;
    let end = e.kind === "pp" ? e.x + 120 : lastX;
    const ends = events.find((f) => f.x > e.x && (f.kind === "goal" || (e.kind === "en" && f.kind === "en")));
    if (ends && ends.x < end) end = ends.x;
    g.globalAlpha = 0.28; g.fillStyle = mark(e.team);
    g.fillRect(X(e.x), padT - 6, Math.max(2, X(Math.min(end, lastX)) - X(e.x)), 4);
    g.globalAlpha = 1;
  }
  const last = series[series.length - 1];
  const trace = () => { g.beginPath(); series.forEach(([x, p], i) => (i ? g.lineTo(X(x), Y(p)) : g.moveTo(X(x), Y(p)))); };
  if (col("--tide") === "on") {
    // the new look (look.css): the chance as two bodies of water, the followed team's below the
    // line and the opponent's above, with a light line where they meet and the even line on top
    trace(); g.lineTo(X(last[0]), Y(1)); g.lineTo(X(series[0][0]), Y(1)); g.closePath(); g.fillStyle = water("them"); g.fill();
    trace(); g.lineTo(X(last[0]), Y(0)); g.lineTo(X(series[0][0]), Y(0)); g.closePath(); g.fillStyle = water("us"); g.fill();
    trace(); g.strokeStyle = col("--tide-line"); g.lineWidth = 2.5; g.lineJoin = "round"; g.stroke();
    g.strokeStyle = col("--tide-line"); g.globalAlpha = 0.6; g.lineWidth = 1; g.setLineDash([4, 4]);
    g.beginPath(); g.moveTo(X(series[0][0]), Y(0.5)); g.lineTo(X(last[0]), Y(0.5)); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
  } else {
    trace(); g.strokeStyle = mark("us"); g.lineWidth = 2.25; g.lineJoin = "round"; g.stroke();
    g.lineTo(X(last[0]), Y(0)); g.lineTo(X(series[0][0]), Y(0)); g.closePath(); g.fillStyle = usSoft; g.fill();
  }
  for (const e of events) {
    if (e.kind !== "goal") continue;
    g.fillStyle = mark(e.team === "us" ? "us" : "them"); g.strokeStyle = col("--panel"); g.lineWidth = 2;
    g.beginPath(); g.arc(X(e.x), H - padB + 5, 4.5, 0, 7); g.fill(); g.stroke();
  }
  g.fillStyle = mark("us"); g.beginPath(); g.arc(X(last[0]), Y(last[1]), 4, 0, 7); g.fill();
  // remember this drawing so a finger or mouse can scrub back through the game
  cv._chart = { args: [series, events, endX], lastX: last[0], toX: (px) => ((px - padL) / (W - padL - 6)) * T };
  bindChart(cv);
  const hx = chartHover[cv.id];
  if (hx == null) return;
  // the odds, score and clock at that moment
  let ph = series[0][1];
  for (const [x, q] of series) { if (x <= hx + 0.01) ph = q; else break; }
  const goals = { us: 0, them: 0 };
  for (const e of events) if (e.kind === "goal" && e.x <= hx) goals[e.team]++;
  // overtime periods are 5 minutes (regular season) or 20 (playoffs, as many as it takes)
  const per = hx < 3600 ? Math.floor(hx / 1200) + 1 : 4 + Math.min(Math.max(0, Math.ceil((hx - 3600) / otLen) - 1), 9);
  const left = hx < 3600 ? 1200 - (hx - (per - 1) * 1200) : Math.max(0, otLen - (hx - 3600 - (per - 4) * otLen));
  const us = cv.dataset.us || "", them = cv.dataset.them || "";
  const cx = X(hx), cy = Y(ph), bottom = H - padB;
  // crosshair: a quiet line top to bottom and a ringed dot on the odds line
  g.strokeStyle = col("--muted"); g.globalAlpha = 0.55; g.lineWidth = 1;
  g.beginPath(); g.moveTo(cx, padT - 8); g.lineTo(cx, bottom); g.stroke(); g.globalAlpha = 1;
  g.fillStyle = mark("us"); g.strokeStyle = col("--panel"); g.lineWidth = 2.5;
  g.beginPath(); g.arc(cx, cy, 5.5, 0, 7); g.fill(); g.stroke();
  const pill = (x, y, w, h, r) => { g.beginPath(); g.roundRect ? g.roundRect(x, y, w, h, r) : g.rect(x, y, w, h); };
  // the value, big, with the score then underneath, in a chip beside the dot (flips left near the edge)
  const val = pct(ph);
  const score = `${persp && us === persp.name && persp.short ? persp.short : us} ${goals.us}–${goals.them}${them ? " " + them : ""}`;
  g.textBaseline = "middle"; g.textAlign = "left";
  g.font = "700 18px 'Barlow Condensed',Barlow,system-ui,sans-serif"; const w1 = g.measureText(val).width;
  g.font = "600 10.5px Barlow,system-ui,sans-serif"; const w2 = g.measureText(score).width;
  const vw = Math.max(w1, w2) + 16, vh = 38;
  let vx = cx + 11; if (vx + vw > W - 4) vx = cx - 11 - vw;
  const vy = Math.max(padT - 6, Math.min(bottom - vh - 14, cy - vh / 2));
  g.fillStyle = chipBg; pill(vx, vy, vw, vh, 8); g.fill();
  g.fillStyle = chipFg;                                   // --on-team: text on the team color (the board sets its own)
  g.font = "700 18px 'Barlow Condensed',Barlow,system-ui,sans-serif"; g.fillText(val, vx + 8, vy + 13);
  g.globalAlpha = 0.9; g.font = "600 10.5px Barlow,system-ui,sans-serif"; g.fillText(score, vx + 8, vy + 28); g.globalAlpha = 1;
  // the moment, as a pill on the time axis
  const when = `${PER(per)} ${mmss(left)}`;
  g.font = "600 11px Barlow,system-ui,sans-serif";
  const tw = g.measureText(when).width + 12, th = 18;
  const tx = Math.max(2, Math.min(W - tw - 2, cx - tw / 2)), ty = bottom - th / 2 + 2;
  g.fillStyle = col("--fg"); pill(tx, ty, tw, th, 9); g.fill();
  g.fillStyle = col("--panel"); g.textAlign = "center"; g.fillText(when, tx + tw / 2, ty + th / 2 + 0.5);
  g.textAlign = "left";
}

// Scrubbing: press (or hover with a mouse) and slide along the chart to see earlier odds. Up-and-
// down drags still scroll the page. The chart is redrawn every second while a game is live, so
// the position is kept per chart (by id) rather than on the canvas element.
const chartHover = {};
function bindChart(cv) {
  if (cv._bound) return;
  cv._bound = true;
  cv.style.touchAction = "pan-y";
  const redraw = () => { const c = cv._chart; if (c && cv.isConnected) drawChart(cv, ...c.args); else { const n = document.getElementById(cv.id); if (n && n._chart) drawChart(n, ...n._chart.args); } };
  const at = (ev) => {
    const c = cv._chart; if (!c) return null;
    const x = c.toX(ev.clientX - cv.getBoundingClientRect().left);
    return Math.max(0, Math.min(c.lastX, x));
  };
  const move = (ev) => { const x = at(ev); if (x == null) return; chartHover[cv.id] = x; redraw(); if (!seenTip("chart")) markTip("chart"); };
  cv.addEventListener("pointerdown", move);
  cv.addEventListener("pointermove", (ev) => { if (ev.pointerType === "mouse" || ev.buttons) move(ev); });
  const clear = () => { chartHover[cv.id] = null; redraw(); };
  cv.addEventListener("pointerleave", (ev) => { if (ev.pointerType === "mouse") clear(); });
  cv.addEventListener("pointerup", (ev) => { if (ev.pointerType !== "mouse") setTimeout(clear, 2500); });
  cv.addEventListener("pointercancel", clear);
  // iPhone Safari: also follow the finger through touch events directly
  const tmove = (ev) => { const t = ev.touches[0]; if (t) move({ clientX: t.clientX }); };
  cv.addEventListener("touchstart", tmove, { passive: true });
  cv.addEventListener("touchmove", tmove, { passive: true });
  cv.addEventListener("touchend", () => setTimeout(clear, 2500), { passive: true });
}

// ---------- one game ----------
async function renderGamePage(date) {
  const g = S.games.find((x) => x.date === date && x.final);
  const app = $("#app");
  app.insertAdjacentHTML("beforeend", `<a class="back" href="#cortland/schedule">← Schedule</a><section class="panel" id="gamePanel"><p class="empty">Loading the game…</p></section><section class="panel" id="gameLines"></section>`);
  if (!g) { $("#gamePanel").innerHTML = `<p class="empty">No finished game on ${esc(date)}.</p>`; return; }
  let feed;
  try { feed = await (await fetch(g.final.sheet)).json(); } catch (e) { if ($("#gamePanel")) $("#gamePanel").innerHTML = loadFailed("this game's stats"); return; }
  if (!$("#gamePanel") || location.hash !== `#g-${date}`) return;     // moved on while it loaded
  const w = walkPersp(feed, g);
  const st = w.state, [pw] = pregame(g);
  const end = Math.max(3600, st.elapsed);
  $("#gamePanel").innerHTML = `<div class="hero">
    <div class="between"><h2>${esc(dateTxt(g.date))} · ${g.venue === "home" ? "Home" : "Away"}</h2><span class="pill">${esc(g.final.source)}</span></div>
    ${scoreboard(g, g.final.us, g.final.them, "Final" + (g.final.ot ? " · OT" : ""))}
    <p class="meta">Opening odds: <b>${esc(persp.name)} ${pct(pw)}</b> · the line below is the model replayed through the real play-by-play. <a href="?demo=${g.date}">Watch it play out in the live tracker</a></p>
    <canvas class="chart" id="gameChart" data-us="${esc(persp.name)}" data-them="${esc(g.opponent)}" role="img" aria-label="${esc(persp.name)} win probability through the game"></canvas>
    </div>
    ${tideTurn(w, g, g.opponent)}
    ${tip("chart", "Tip: press and drag across the chart to see the score and odds at any moment.")}
    <div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${st.attempts.us}–${st.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays</small></div>
    </div>
    <ul class="log">${eventLog(w, g, false)}</ul>`;
  drawChart($("#gameChart"), w.series, w.events, end, g.playoff ? 1200 : 300);
  const side = w.side;
  const rows = feed.Stats[side].PlayerGroups.Skaters.Values.slice().sort((a, b) => num(b.Points) - num(a.Points) || num(b.Shots) - num(a.Shots));
  const tags = (g.video && g.video.tags) || {};
  $("#gameLines").innerHTML = `<h2>${esc(persp.name)} players</h2><div class="tbl"><table>
    <thead><tr><th scope="col">Player</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th><th scope="col">Att</th><th scope="col">+/-</th><th scope="col">Blk</th><th scope="col">FO</th><th scope="col">TOI</th></tr></thead>
    <tbody>${rows.map((r) => `<tr class="${r.Uni === player ? "is-selected" : ""}"><td>#${esc(r.Uni)} ${esc(r.Name)}</td><td>${num(r.Goals)}</td><td>${num(r.Assists)}</td><td>${num(r.Shots)}</td><td>${num(r.ShotAttempts)}</td><td>${esc(r.PlusMinus || 0)}</td><td>${num(r.BlockShot)}</td><td>${num(r.FaceoffWon) + num(r.FaceoffLost) ? num(r.FaceoffWon) + "-" + num(r.FaceoffLost) : ""}</td><td>${tags[r.Uni] && tags[r.Uni].summary ? mmss(tags[r.Uni].summary.toi) : ""}</td></tr>`).join("")}</tbody></table></div>
    ${Object.keys(tags).length ? `<p class="note">TOI comes from shifts tagged on the replay.</p>` : ""}`;
  window.onresize = () => drawChart($("#gameChart"), w.series, w.events, end, g.playoff ? 1200 : 300);
}

window.addEventListener("resize", () => { if (live && live.walk && !location.hash.startsWith("#g-")) renderLive(); });
