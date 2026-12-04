"use strict";
// Games: one live view for any game, and the build team's finished games and replays. A game's page is
// #g/<id> (the old #live/<scoreboard id> lands there too); the followed team's live card (#live, on My teams,
// Scores and its team page) is the same view. Feeds come through LiveFeed (livefeed.js), one fetch per
// school's folder however many screens show its game.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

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
// one of today's scoreboard games as a record (its id is the game records' when both teams are in the league)
function boardRec(b) {
  const p = b.pre;                                 // the board's home team's view, as us/them
  return { id: b.home_id && b.away_id ? boardRecId(b) : "sb-" + b.id, date: board.date, start_utc: b.start || null,
    home: b.home_id || null, away: b.away_id || null, neutral: !!b.site, site: b.site || null, playoff: !!b.playoff, folder: b.folder || null,
    names: { home: disp(b.home_team) || short(b.home), away: disp(b.away_team) || short(b.away) }, canon: { home: b.home_team, away: b.away_team },
    pre: p ? { home: p.us, away: p.them, homeShots: p.usShots, awayShots: p.themShots } : null, pre_source: p ? "published" : null, final: null };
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
// the game's rates once we know who's in net and both power plays (odds.js goalieAdjust, withPP), from us
const preIn = (V, feed, side) => V.pre && O.withPP(feed && side ? O.goalieAdjust(V.pre, feed, side, V.usCanon, V.themCanon, S.goalies) : V.pre,
  V.usCanon, V.themCanon, S.pp);
const otherSide = (s) => (s === "HomeTeam" ? "VisitingTeam" : "HomeTeam");
const feedWho = (id, name, canon) => ({ id, name: canon || name, short: null, aliases: [name] });
// which side of a feed is "us": an exact match on either team (O.sideOf; the build team's own test for it),
// else the names' words, else the record's home team is the feed's
function usSideIn(feed, V) {
  const G = feed && feed.Game;
  if (!G) return null;
  const fid = S ? focusId() : null;
  if (fid && (V.usId === fid || V.themId === fid)) { const s = perspSide(feed); if (s) return V.usId === fid ? s : otherSide(s); }
  let s = O.sideOf(feed, feedWho(V.usId, V.us, V.usCanon));
  if (s) return s;
  if ((s = O.sideOf(feed, feedWho(V.themId, V.them, V.themCanon)))) return otherSide(s);
  // by team id (today.js feedSides), else the record's home team is the feed's
  const homeSide = feedSides(feed, V.rec.home, V.rec.away) === "flipped" ? "VisitingTeam" : "HomeTeam";
  return V.usHome ? homeSide : otherSide(homeSide);
}
// is this feed this game? (LiveFeed has already checked the date): either team found in it, or a feed that
// names no league team outside the game (today.js feedSides)
function feedIsGame(f, rec) {
  if (!f || !f.Game) return false;
  const V = viewOf(rec, null), fid = S ? focusId() : null;
  if (fid && (rec.home === fid || rec.away === fid) && perspSide(f)) return true;
  return !!(O.sideOf(f, feedWho(V.usId, V.us, V.usCanon)) || O.sideOf(f, feedWho(V.themId, V.them, V.themCanon)) ||
    feedSides(f, rec.home, rec.away) !== "other");
}

// ---------- live state ----------
// The followed team's game is `live` (app.js; scoremode.js writes it too). Any other game open on its page
// has its own state here, by game id: {feed, fetchedAt, clk, nPlays, changedAt, final, waiting, error}.
const gameStates = {};
// the walk through a game's feed from the view's side, and the rates it used (kept until the feed or side changes)
function walkFor(L, V) {
  const side = usSideIn(L.feed, V), c = L.view;
  if (c && c.feed === L.feed && c.side === side && c.usId === V.usId && c.final === !!L.final) return c;
  const pre = preIn(V, L.feed, side);
  let w = L.walk && L.walk.side === side ? L.walk : null;      // the followed game's own walk is from this side already
  if (!w) {
    w = O.walk(L.feed, null, pre, { side, playoff: V.playoff });
    if (L.final || (L.walk && L.walk.state.final)) w.state.final = true;
  }
  return (L.view = { feed: L.feed, side, usId: V.usId, final: !!L.final, pre, w });
}
// a failed fetch: the last feed stays on screen with this line under it
function feedError(s, lastAt) {
  const last = lastAt ? new Date(lastAt).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }) : null;
  const every = s.nextAt && s.checkedAt ? Math.max(1, Math.round((s.nextAt - s.checkedAt) / 1000)) : 0;
  return `Can't reach the official live stats right now${last ? ` (last update ${last})` : ""}. ${every ? `Trying again every ${every} seconds.` : "Trying again soon."}`;
}
// LiveFeed's answer into a game's state (an older copy it held back, or the same copy again, changes nothing)
function takeFeed(L, s, playoff) {
  if (s.feed && s.fetchedAt && s.fetchedAt !== L.fetchedAt) {
    const nPlays = (s.feed.Plays || []).length;
    L.changedAt = L.feed && L.nPlays === nPlays ? L.changedAt : Date.now();
    L.clk = clockTrack(L.feed ? L.clk : null, s.feed, playoff);
    L.feed = s.feed; L.nPlays = nPlays; L.fetchedAt = s.fetchedAt; L.view = null;
  }
  L.final = !!(L.feed && (L.feed.Game.IsComplete || s.phase === "final"));
  L.waiting = !L.feed && s.status === "waiting";
  L.error = s.status === "error" ? feedError(s, L.fetchedAt) : null;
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
    renderLive(); if (Math.floor(x) % 60 < DEMO_SPEED / 2) renderPlayer();
    if (!done) setTimeout(step, 500);
  };
  step();
}

// ---------- the followed team's game, live ----------
// Runs once a minute (and when scoring starts or stops): today's game gets a LiveFeed subscription while
// something uses it (focusSubWanted). Scorer mode and ?demo replays don't use the feed.
let liveTimer = null, liveSub = null;          // liveSub: {key, off}
const dropLiveSub = () => { if (liveSub) { liveSub.off(); liveSub = null; } };
// Is anything using the build team's game today? Its live card on screen (My teams, Scores, its team page, its
// #g page; #live, #g and #score of that game all show it), the player card's live line, tonight's games that matter (#around),
// or a phone that follows either team (the goal-alert family: the card is a tap away all evening).
function focusSubWanted(g) {
  if ($("#live") || $("#player") || $("#around") || location.hash === "#score") return true;
  const f = ST.follows() || [];
  return f.includes(focusId()) || f.includes(slugOf(g.team || g.opponent));
}
const focusSubNeeded = (g) => !!(g && LF && !DEMO && g.date === todayET() && g.folder && !g.final && !scoringOn(g) && focusSubWanted(g));
// keep the subscription in step with the screen: at once when a live card appears (renderLive), and a
// moment after the page changes (pages that load something draw their live card a little later)
let syncQueued = false;
function syncFocusSub() {
  if (syncQueued || DEMO || !S || document.visibilityState !== "visible") return;
  if (focusSubNeeded(focusGame()) === !!liveSub) return;
  syncQueued = true;
  setTimeout(() => { syncQueued = false; tickLive(); }, 0);
}
window.addEventListener("hashchange", () => setTimeout(syncFocusSub, 2000));
function tickLive() {
  clearTimeout(liveTimer);
  if (DEMO || !S) return;
  if (document.visibilityState !== "visible") { liveTimer = setTimeout(tickLive, POLL_IDLE); return; }   // screen off: rest (LiveFeed pauses too)
  const g = focusGame();
  if (g && scoringOn(g)) {                   // you're scoring this game: the live card runs from your entries
    dropLiveSub();
    scorerLive(g);
    try { renderLive(); renderPlayer(); } catch (e) { console.error(e); }
    liveTimer = setTimeout(tickLive, 5000);
    return;
  }
  if (live && live.mine) live = null;        // stopped scoring (cleared, or switched to the official stats)
  if (focusSubNeeded(g)) {
    const rec = seasonRec(g), key = `${rec.id}|${g.folder}|${S.games.indexOf(g)}`;
    if (!liveSub || liveSub.key !== key) {
      dropLiveSub();
      // a doubleheader: two games in this folder today, told apart by start time
      const doubleheader = S.games.filter((x) => x.date === g.date && !x.tbd && x.status !== "postponed" && x.status !== "canceled").length > 1;
      liveSub = { key, off: LF.subscribe(g.folder, (s) => onFocusFeed(g, s),
        { id: rec.id, date: g.date, start: rec.start_utc || undefined, doubleheader, match: (f) => !!perspSide(f) }) };
    }
  } else dropLiveSub();
  liveTimer = setTimeout(tickLive, POLL_IDLE);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && S && !DEMO) tickLive(); });

// a new answer from the followed game's feed
function onFocusFeed(g, s) {
  if (DEMO || scoringOn(g) || (live && live.mine)) return;    // your scoring wins
  const same = live && live.game === g;
  if (s.feed && s.fetchedAt && !(same && live.feed === s.feed && live.fetchedAt === s.fetchedAt)) {
    const feed = s.feed, w = walkPersp(feed, g);
    if (feed.Game.IsComplete || s.phase === "final") w.state.final = true;
    const nPlays = (feed.Plays || []).length;
    const changedAt = same && live.nPlays === nPlays ? live.changedAt : Date.now();
    const before = same && live.walk ? live.walk.state : null;
    live = { game: g, feed, walk: w, fetchedAt: s.fetchedAt, clk: clockTrack(same ? live.clk : null, feed, !!g.playoff), nPlays, changedAt };
    // read goals and the final aloud for screen readers (the live region is announced politely)
    announceGoals(before, w.state, g);
  } else if (!s.feed && s.status === "waiting") live = { game: g, waiting: true, fetchedAt: Date.now() };
  if (live && live.game === g) live.error = s.status === "error" ? feedError(s, live.walk ? live.fetchedAt : null) : null;
  else if (s.status === "error") live = { game: g, error: feedError(s, null) };
  // a doubleheader's first game is over: the second one takes over the front page
  if (s.phase === "final" && S.games.some((x) => x !== g && x.date === g.date && !x.final && S.games.indexOf(x) > S.games.indexOf(g))) {
    feedDone.add(g); setTimeout(tickLive, 0);
  }
  try { renderLive(); renderPlayer(); if (around && $("#around")) renderAround(); if ($("#d3")) soon(renderBoard); }
  catch (e) { console.error(e); }          // a display problem must never stop the live updates
}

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

// A game's state now (L: its live state, w: its walk from the side shown): the feed's clock, plus (only while
// the clock is judged to be running) the time since it last moved, at the rate it was moving, capped at 25 s.
function liveNow(L = live, w = L.walk, playoff = !!(L.game && L.game.playoff)) {
  const f = L.feed, st = { ...w.state, en: { ...w.state.en }, shots: { ...w.state.shots } };
  if (st.final || !f.Game.HasStarted) return { st, est: 0 };
  const period = Math.max(st.period, f.Game.Period || 1);
  const plen = period <= 3 ? 1200 : (playoff ? 1200 : 300);
  const ck = L.clk;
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

// the followed team's card (#live): today's game live, else before it, else the last final
function renderLive() {
  const el = $("#live");
  if (!el) return;
  const g = focusGame();
  if (!g) { el.innerHTML = `<p class="empty">No games scheduled yet. ${esc(persp.name)}'s games show up here as soon as the schedule is posted.</p>`; return; }
  const isToday = g.date === todayET();
  syncFocusSub();                              // a live card on screen: today's game is followed while it's here
  const haveLive = live && live.game === g && live.walk;
  if (g.final && !haveLive) return renderFinalCard(el, g);
  const V = viewOf(seasonRec(g));
  const mine = live && live.game === g;
  // livefeed.js didn't load: say so on game day rather than wait for live stats that won't come
  const noFeed = isToday && !LF && !DEMO && !g.final ? NO_LIVEFEED : null;
  if (!haveLive || !live.feed.Game.HasStarted) return pregameCard(el, V, { today: isToday, waiting: isToday && !!mine && !!live.waiting, error: (mine && live.error) || noFeed });
  drawBoard(el, V, live, "liveChart");
}
const NO_LIVEFEED = "Live updates didn't load. Pull down to refresh.";

// The live board for any game: score and clock, win chances (when both teams are rated), what moved them,
// the chart, shots, power plays and the goals. el keeps the board between redraws: the clock, win chances
// and power-play clock change every second while the clock runs and are redrawn in place; the board is
// rebuilt only when the game itself changes (so taps and screen readers keep their place).
function drawBoard(el, V, L, chartId) {
  const rec = V.rec, g = V.g, { w, pre } = walkFor(L, V);
  const { st, est } = liveNow(L, w, V.playoff);
  const [pw, pt, pl] = pre ? O.prob(pre, st) : [null, null, null];
  const final = st.final;
  const lastSeen = Math.round((Date.now() - L.fetchedAt) / 1000);
  const clockTxt = final ? "Final" + (st.period >= 4 ? " · OT" : "") : st.left <= 0 ? `End ${PER(st.period)}` : `${PER(st.period)} · ${est > 3 ? "~" : ""}${mmss(st.left)}`;
  // a goal next: the perspective team's chance either way; with no perspective team, each team's own chance if it scores
  const next = (team, k) => {
    const s2 = { ...st, [team]: st[team] + 1, final: st.period >= 4 };
    if (st.pp && st.pp.team === team) s2.pp = null;
    return O.prob(pre, s2)[k];
  };
  const swing = V.mine ? `<span>If ${esc(V.us)} scores next: <b>${pct(next("us", 0))}</b></span><span>If ${esc(V.them)} scores next: <b>${pct(next("them", 0))}</b></span>`
    : `<span>If ${esc(V.us)} scores next: <b>${esc(V.us)} ${pct(next("us", 0))}</b></span><span>If ${esc(V.them)} scores next: <b>${esc(V.them)} ${pct(next("them", 2))}</b></span>`;
  const oddsHtml = pre ? `${probsBlock(pw, pt, pl, V)}
    ${!final ? `<div class="swing">${swing}</div>` : ""}
    ${!final ? whyMoved(w, st, pw, V) : ""}` : `<p class="note">${noChances}</p>`;
  const ppHtml = st.pp && !final ? `<div class="ppline ${st.pp.team === "us" ? (V.mine ? "c-team" : "") : "c-opp"}">${st.pp.team === "us" ? esc(V.us) : esc(V.them)} ${st.pp.two ? "5-on-3" : "power play"} · ~${mmss(st.pp.left)} left</div>` : "";
  const stale = staleFor(L);
  const sig = [rec.id, V.usId, st.us, st.them, st.period, final, st.pp && st.pp.team, st.pp && st.pp.two, st.en.us, st.en.them,
    w.events.length, stale, L.clk && L.clk.running, est > 3, L.error || "", !!L.mine, !!(L.mine && est >= L.clk.cap - 0.5)].join("|");
  if (el.dataset.sig === sig && (!pre || el.querySelector("#" + chartId))) {          // same game state: clock, win chances, power play
    const c = el.querySelector(".clk"); if (c) c.textContent = clockTxt;
    const m = el.querySelector("#liveMeta"); if (m) m.firstChild.textContent = L.mine ? "From your scoring on this phone" : `Official live stats, checked ${agoTxt(lastSeen)}`;
    for (const [id, html] of [["#liveOdds", oddsHtml], ["#livePP", ppHtml]]) {
      const n = el.querySelector(id);
      if (n && n._html !== html) { n.innerHTML = html; n._html = html; }
    }
    if (!final && pre) drawChart(el.querySelector("#" + chartId), w.series.concat([[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, V.playoff ? 1200 : 300);
    return;
  }
  el.dataset.sig = sig;
  const keep = el.querySelector("#" + chartId);
  const abbr = V.mine && S && V.usId === focusId() && persp.short ? persp.short : w.abbr.us;
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${final ? "Final" : "Live"}, ${esc(dateTxt(rec.date))}${rec.site ? " · at " + esc(short(rec.site)) : ""}</h2>
      <span class="pill ${final ? "" : "live"}">${final ? "Final" : g && g.demo ? "Replay" : L.mine ? "Your scoring" : "Live"}</span></div>
    ${scoreboard(V, st.us, st.them, clockTxt)}
    <div id="livePP" style="display:contents">${ppHtml}</div>
    ${st.en.us || st.en.them ? `<div class="ppline">${st.en.us ? esc(V.us) : esc(V.them)} goalie pulled</div>` : ""}
    <div id="liveOdds" style="display:contents">${oddsHtml}</div>
    ${!final && L.error ? `<p class="warn">${esc(L.error)}</p>` : ""}
    ${!final && L.mine && est >= L.clk.cap - 0.5 ? `<p class="warn">No entries for a while, so the clock has stopped at its estimate. <a href="#score">Add what's happened</a> to move it on.</p>` : ""}
    ${!final && stale ? `<p class="warn">No new plays from the official live stats for ${stale} min. The scorer may be behind; the win chances are as of the last play.</p>` : ""}
    ${pre ? `<canvas class="chart" id="${chartId}" data-us="${esc(V.us)}" data-them="${esc(V.them)}"${chartRoles(V)} role="img" aria-label="${esc(V.us)} win chance through the game"></canvas>` : ""}
    </div>
    ${pre ? tideTurn(w, V) : ""}
    ${pre ? tip("chart", "Tip: press and drag across the chart to see the score and win chance at any moment.") : ""}
    <div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${w.state.attempts.us}–${w.state.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays${abbr && w.abbr.them ? ` (${esc(abbr)}–${esc(w.abbr.them)})` : ""}</small></div>
    </div>
    <ul class="log">${eventLog(w, V, true)}</ul>
    ${g && g.demo ? `<p class="meta"><b>Replay</b> of the ${esc(dateTxt(rec.date))} game at ${DEMO_SPEED}× speed, through the same live tracker you'll see on game day. <a href="./">Back to the season</a></p>`
      : L.mine ? `<p class="meta" id="liveMeta">From your scoring on this phone<span>${final ? "" : est > 3 ? ". Clock estimated between your entries." : ""}</span></p>
        <a class="more" href="#score">${final ? "Your entries" : "Keep scoring"}</a>`
      : `<p class="meta" id="liveMeta">Official live stats, checked ${agoTxt(lastSeen)}<span>${final ? "" : L.clk && !L.clk.running ? ". Clock stopped." : est > 3 ? ". Clock running, estimated between updates." : ""}</span></p>
        ${final || !g ? "" : `<a class="more" href="#score">Live stats stopped? Score it yourself</a>`}`}`;
  { const n = el.querySelector("#" + chartId); if (keep && n) n.replaceWith(keep); }
  if (pre) drawChart(el.querySelector("#" + chartId), w.series.concat(final ? [] : [[st.elapsed, pw]]), w.events, st.period >= 4 ? st.elapsed : 3600, V.playoff ? 1200 : 300);
}
// the chart's color roles (drawChart): the team color only for the build team's own side when it's this
// phone's perspective team (the one team whose color the app knows); anyone else's side is neutral
const chartRoles = (V) => (V.mine && V.usId === focusId() && viewId() === focusId() ? "" : ' data-roles="subject,opp"');
const noChances = "No win chances for this game: one of the teams isn't in the ratings (not a program in the league we track).";

// Minutes since the feed last added a play, when that's long enough to worry about (but not
// during an intermission, when no plays are expected).
function staleFor(L = live) {
  if (!L || !L.changedAt || !L.feed || !L.feed.Game.HasStarted) return 0;
  const plays = L.feed.Plays || [], last = plays[plays.length - 1] || {};
  if (/period end|end of (?:the )?(?:\w+ )*period|game end/i.test(last.Narrative || "")) return 0;
  const m = Math.floor((Date.now() - L.changedAt) / 60000);
  return m >= 4 ? m : 0;
}

// One line on why the win chance moved lately: the change over the last 5 minutes of game time and
// what happened in it (goals, power plays, pulled goalies), else the shots in that stretch.
function whyMoved(w, st, pw, V) {
  const from = st.elapsed - 300;
  if (from < 60 || !w.series.length) return "";
  let then = w.series[0][1];
  for (const [x, q] of w.series) if (x <= from) then = q;
  const delta = Math.round((pw - then) * 100);
  if (Math.abs(delta) < 3) return "";
  const name = (t) => (t === "us" ? V.us : V.them);
  // exact kinds ("penalty" must not count as a pulled goalie); goals first, they move the chances most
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
  // with no perspective team, say whose chance moved
  return `<p class="why">${V.mine ? "" : esc(V.us) + " "}${V.mine ? (delta > 0 ? "Up" : "Down") : delta > 0 ? "up" : "down"} ${Math.abs(delta)} points in the last 5 minutes of play: ${esc(why)}.</p>`;
}

// Before a game: the start time, the win chances (from the perspective team's side, else the home team's)
// and what they rest on. today: it's game day; waiting: the game's feed folder still shows another game;
// error: its live stats can't be reached right now.
function pregameCard(el, V, { today = false, waiting = false, error = null } = {}) {
  const rec = V.rec, g = V.g, pre = V.pre;
  const [pw, pt, pl] = pre ? O.prob(pre, startState(rec)) : [null, null, null];
  const clock = g ? (g.tba ? null : timeTxt(g.start)) : rec.start_utc ? timeTxt(rec.start_utc) : null;
  const label = today ? "Today" : g ? "Next game" : "";
  const meta = today ? (error === NO_LIVEFEED ? "" : rec.folder ? "This page follows the game by itself once the official live stats start."
    : `No live stats feed is known for this game's host${g ? ", but you can score it yourself" : ""}.`)
    : rec.date < todayET() ? "No final score for this game has come in yet."
    : `Win chances from this season's results (home ice included).${rec.folder ? " On game day this page follows the game by itself." : ""}`;
  const html = `<div class="hero">
    <div class="between"><h2>${label ? label + ", " : ""}${esc(dateTxt(rec.date))}${rec.playoff ? " · Playoffs" : ""}</h2>
      ${today ? `<span class="pill">${waiting ? "Waiting for live stats" : "Game day"}</span>` : ""}</div>
    ${scoreboard(V, null, null, clock)}
    ${pre ? probsBlock(pw, pt, pl, V) : `<p class="note">${noChances}</p>`}
    ${today && error ? `<p class="warn">${esc(error)}</p>` : ""}
    </div>
    ${pre ? `<div class="stats3">
      <div class="stat"><b>${pre.us.toFixed(1)}–${pre.them.toFixed(1)}</b><small>expected goals</small></div>
      <div class="stat"><b>${Math.round(pre.usShots)}–${Math.round(pre.themShots)}</b><small>expected shots</small></div>
      ${g ? `<div class="stat"><b>${g.oppRating ? esc(g.oppRating.record) : "–"}</b><small>${esc(g.opponent)} record</small></div>` : ""}
    </div>` : ""}
    ${g && V.mine && V.usId === focusId() && g.range && g.range[1] - g.range[0] >= 0.08 ? `<p class="meta">The ratings are still settling, so this is an estimate: ${esc(persp.name)}'s chance is likely between ${Math.round(g.range[0] * 100)}% and ${Math.round(g.range[1] * 100)}%.</p>` : ""}
    ${meta ? `<p class="meta">${meta}</p>` : ""}
    ${g && !g.demo ? `<a class="more" href="#score">Score this game yourself</a>
    ${scoutingBlock(g)}` : ""}`;
  // redrawn every second on game day (app.js): rewrite only when it changes, so an open Scouting section,
  // a tap or a screen reader keeps its place (drawBoard and the final cards set their own sig)
  if (el.dataset.sig === "pregame" && el._pregame === html) return;
  el.dataset.sig = "pregame"; el._pregame = html;
  el.innerHTML = html;
}

// A finished game that isn't one of the build team's (those have their own page): the final score, the win
// chances before it (saying where they come from), and, when its feed still holds it, the chart through it.
function finalCard(el, V, L) {
  const rec = V.rec, f = rec.final, us = V.usHome ? f.home : f.away, them = V.usHome ? f.away : f.home;
  const have = L && L.feed && L.feed.Game.HasStarted && L.feed.Plays && L.feed.Plays.length;
  const wv = have ? walkFor(L, V) : null, w = wv && wv.w;
  const [pw] = V.pre ? O.prob(V.pre, startState(rec)) : [null];
  const ot = w && w.state.period >= 4;
  const said = rec.pre_source === "published" ? "as published before the game"
    : "worked out after the game from the games before it (never shown before puck drop)";
  el.dataset.sig = "";
  el.innerHTML = `<div class="hero">
    <div class="between"><h2>${esc(dateTxt(rec.date))}${rec.playoff ? " · Playoffs" : ""}</h2><span class="pill">Final</span></div>
    ${scoreboard(V, us, them, "Final" + (ot ? " · OT" : ""))}
    ${V.pre ? `<p class="meta">Win chance at the start: <b>${esc(V.us)} ${pct(pw)}</b>, ${said}.${w ? " The line below is the model replayed through the official play-by-play." : ""}</p>` : ""}
    ${w && V.pre ? `<canvas class="chart" id="gChart" data-us="${esc(V.us)}" data-them="${esc(V.them)}"${chartRoles(V)} role="img" aria-label="${esc(V.us)} win chance through the game"></canvas>` : ""}
    </div>
    ${w ? `${V.pre ? tideTurn(w, V) : ""}
    <div class="stats3">
      <div class="stat"><b>${w.state.shots.us}–${w.state.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${w.state.attempts.us}–${w.state.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays</small></div>
    </div>
    <ul class="log">${eventLog(w, V, false)}</ul>` : ""}
    <p class="meta">Final score from the official results.</p>`;
  if (w && V.pre) drawChart($("#gChart"), w.series, w.events, Math.max(3600, w.state.elapsed), V.playoff ? 1200 : 300);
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
  const usRec = recOf(V.usId), themRec = recOf(V.themId);
  // the perspective team (its own name, in its color) on the left; with none, the home team, and both are links
  return `<div class="sb">
    <div class="side"><span class="tn${V.mine ? " c-team" : ""}">${rank(V.usId)}${V.mine ? esc(V.us) : teamLink(V.usId, V.us)}</span><span class="ts">${venue(V.usHome)}${usRec ? " · " + esc(usRec) : ""}</span></div>
    <div class="mid">${mid}</div>
    <div class="side r"><span class="tn c-opp">${rank(V.themId)}${teamLink(V.themId, V.them)}</span><span class="ts">${V.mine ? esc(themRec) : venue(!V.usHome) + (themRec ? " · " + esc(themRec) : "")}</span></div>
  </div>`;
}

// the win chances from us (V: the game's view): the perspective team in its color, else the home team, plain
function probsBlock(pw, pt, pl, V) {
  return `<div class="probs">
      <div class="big${V.mine ? "" : " subj"}"><span>${pct(pw)}</span><small>${esc(V.us)} wins</small></div>
      <div class="smalls">${V.playoff && pt < 0.0005 ? "" : `<div><b>${pct(pt)}</b><small>Tie</small></div>`}
        <div><b class="c-opp">${pct(pl)}</b><small>${esc(V.them)} wins</small></div></div>
    </div>
    <div class="bar" aria-hidden="true"><div style="width:${pw * 100}%;background:${V.mine ? "var(--team-mark)" : "var(--fg)"}"></div><div style="width:${pt * 100}%;background:var(--tie)"></div><div style="width:${pl * 100}%;background:var(--opp)"></div></div>`;
}

// The tide turned: the last goal that carried us's chance across 50% (the one the result rests on), or, if
// no goal ever did, the goal that moved it most. Only the new look shows it.
function tideTurn(w, V) {
  if (!lookNew() || !w.series.length) return "";
  const before = (x) => { let v = w.series[0][1]; for (const [t, p] of w.series) { if (t < x) v = p; else break; } return v; };
  const after = (x) => { let v = w.series[0][1]; for (const [t, p] of w.series) { if (t <= x + 0.01) v = p; else break; } return v; };
  const goals = w.events.filter((e) => e.kind === "goal").map((e) => ({ e, a: before(e.x), b: after(e.x) }));
  if (!goals.length) return "";
  const crossed = goals.filter((q) => (q.a < 0.5) !== (q.b < 0.5));
  const turn = crossed.length ? crossed[crossed.length - 1]
    : goals.reduce((m, q) => (Math.abs(q.b - q.a) > Math.abs(m.b - m.a) ? q : m));
  const e = turn.e, otLen = V.playoff ? 1200 : 300;
  const per = e.p || (e.x >= 3600 ? 4 + Math.floor((e.x - 3600) / otLen) : Math.floor(e.x / 1200) + 1);
  const within = per <= 3 ? e.x - (per - 1) * 1200 : e.x - 3600 - (per - 4) * otLen;
  const when = `with ${mmss((per <= 3 ? 1200 : otLen) - within)} left in ${per <= 3 ? "the " + PER(per) : PER(per)}`;
  const team = e.team === "us" ? V.us : V.them;
  const who = e.name ? `${e.name}'s goal${e.team === "us" ? "" : " for " + team}` : `${team}'s goal`;
  return `<div class="turn"><b>${crossed.length ? "The tide turned" : "The biggest swing came"} ${esc(when)}</b>
    <span>${esc(who)} took ${esc(V.us)} from ${pct(turn.a)} to ${pct(turn.b)}.</span></div>`;
}

function ppSummary(events) {
  const n = { us: 0, them: 0 };
  for (const e of events) if (e.kind === "pp" && e.team) n[e.team]++;
  return `${n.us}–${n.them}`;
}

// goals, power plays and pulled goalies, each with us's win chance after it (none when the game has no chances)
function eventLog(w, V, newestFirst) {
  const at = (x) => { let v = w.series.length ? w.series[0][1] : 0.5; for (const [t, p] of w.series) if (t <= x + 0.01) v = p; return v; };
  const name = (t) => (t === "us" ? V.us : V.them);
  // the perspective team's lines in its color; with no perspective team, the home side is plain
  const cls = (t) => (t === "us" ? (V.mine ? "c-team" : "") : t === "them" ? "c-opp" : "");
  const otLen = V.playoff ? 1200 : 300;
  const rows = w.events.filter((e) => e.kind !== "penalty").map((e) => {
    const per = e.p || (e.x >= 3600 ? 4 + Math.floor((e.x - 3600) / otLen) : Math.floor(e.x / 1200) + 1);
    const plen = per <= 3 ? 1200 : otLen;
    const within = per <= 3 ? e.x - (per - 1) * 1200 : e.x - 3600 - (per - 4) * otLen;
    let txt = e.kind === "goal" ? `${name(e.team)} goal${e.name ? " (" + e.name + (e.num ? " #" + e.num : "") + ")" : ""}`
      : e.kind === "pp" ? `${e.team ? name(e.team) + " power play" : "Power play"}` : e.kind === "en" ? `${name(e.team)} pulls the goalie` : e.text;
    return `<li><span class="t">${PER(per)} ${mmss(plen - within)}</span><span class="${cls(e.team)}">${esc(txt)}</span><span class="p"${w.series.length ? ` title="${esc(V.us)} win chance after this">${pct(at(e.x))}` : ">"}</span></li>`;
  });
  if (!rows.length) return `<li><span></span><span class="empty">Goals and power plays show up here${w.series.length ? " with the win chance at that moment" : ""}.</span><span></span></li>`;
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
  // the neutral side's water is its own ink, as its marks (look.css: --muted is too close to the opponent's marks)
  const water = (t) => col({ team: "--tide-us", subject: "--fg", opp: "--tide-them" }[role(t)]);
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
  // ringed in the board's dark, so the dot shows on water of its own color (a neutral side's)
  g.fillStyle = mark("us"); g.strokeStyle = col("--panel"); g.lineWidth = 2;
  g.beginPath(); g.arc(X(last[0]), Y(last[1]), 4, 0, 7); g.fill(); g.stroke();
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

// ---------- one game: #g/<id> (and the old #g-<date>, the build team's game that day) ----------
async function renderGame(r) {
  const seq = renderSeq, app = $("#app");
  app.insertAdjacentHTML("beforeend", `<a class="back" id="gback" href="#scores">← Scores</a><section class="panel" id="gamePanel"><p class="empty">Loading the game…</p></section><section class="panel" id="gameLines" hidden></section>`);
  let id = r.id, sg = null, bg = null;
  if (r.live != null) {
    // the old address of one of today's scoreboard games (#live/<its scoreboard id>): its record's address
    // when both teams are in the league, else the game from the scoreboard alone
    if (!board) board = await getBoard();
    await teamsLoading;
    if (seq !== renderSeq) return;
    const b = board && board.date === todayET() ? board.games.find((x) => String(x.id) === r.live) : null;
    if (!b) { const p = $("#gamePanel"); if (p) p.innerHTML = `<p class="empty">That game isn't on today's list any more. Every team's schedule is under <a href="#teams">Teams</a>.</p>`; return; }
    if (b.home_id && b.away_id) {
      id = boardRecId(b);
      try { history.replaceState(history.state, "", `${location.pathname}${location.search}#g/${encodeURIComponent(id)}`); lastPage = location.hash; } catch (e) {}
    } else bg = boardRec(b);
  }
  if (!id && !bg) {
    // an old by-date link: the build team's first game that day, at its new address once its id is known
    await focusLoading;
    if (seq !== renderSeq) return;
    sg = S.games.find((g) => g.date === r.date && g.nid) || S.games.find((g) => g.date === r.date) || null;
    if (sg && sg.nid) {
      id = sg.nid;
      try { history.replaceState(history.state, "", `${location.pathname}${location.search}#g/${encodeURIComponent(id)}`); lastPage = location.hash; } catch (e) {}
    }
  } else if (id) {
    await focusLoading;
    if (seq !== renderSeq) return;
    sg = seasonGame(id);
  }
  if (sg) {
    const back = $("#gback"), rec = seasonRec(sg), pv = viewId();
    if (pv === focusId()) {                    // the build team's own phone: its schedule, as it always was
      if (back) { back.href = `#t/${focusId()}/schedule`; back.textContent = `← ${persp.name} schedule`; }
      setFollowChip([{ id: focusId(), name: persp.name }]);
    } else {                                   // anyone else: the game as any other game's page
      if (back && pv && (pv === rec.home || pv === rec.away)) { back.href = `#t/${encodeURIComponent(pv)}`; back.textContent = `← ${nameOf(pv)}`; }
      setFollowChip([rec.home, rec.away].filter(Boolean).map((t) => ({ id: t, name: nameOf(t) })));
    }
    if (sg.final) return seasonGamePage(sg, seq);
    if (sg === focusGame() && sg.date === todayET()) {         // today's game: the followed team's live card
      const p = $("#gamePanel");
      if (p) { p.outerHTML = `<section class="panel" id="live"></section>`; renderLive(); }
      return;
    }
  }
  if (!id && !bg) {
    const p = $("#gamePanel");
    // the build team's game that day without its id (its team file didn't load): the card before it, from season.json
    if (p && sg) pregameCard(p, viewOf(seasonRec(sg)), { today: sg.date === todayET() });
    else if (p) p.innerHTML = `<p class="empty">No game on ${esc(dateTxt(r.date))}.</p>`;
    return;
  }
  return gamePage(id, bg, seq);
}

// the build team's finished game: the win chance chart through the real play-by-play, and its players' lines
// (shown from that team's side: its players' table is the page's point)
async function seasonGamePage(g, seq) {
  let feed;
  try { feed = await (await fetch(g.final.sheet)).json(); } catch (e) { if ($("#gamePanel")) $("#gamePanel").innerHTML = loadFailed("this game's stats"); return; }
  if (seq !== renderSeq || !$("#gamePanel")) return;     // moved on while it loaded
  // the build team's own phone: its side, as it always was. Anyone else: the perspective team's side when it
  // plays, else the home team's (viewOf), with no team color; the players table stays the build team's.
  const own = viewId() === focusId();
  const V = own ? viewOf(seasonRec(g), focusId()) : viewOf(seasonRec(g));
  const w = own ? walkPersp(feed, g) : walkFor({ feed, final: true }, V).w;
  if (!own) w.state.final = true;
  const st = w.state, [pw] = own ? pregame(g) : V.pre ? O.prob(V.pre, startState(V.rec)) : [null];
  const end = Math.max(3600, st.elapsed);
  const f = V.rec.final, us = own ? g.final.us : V.usHome ? f.home : f.away, them = own ? g.final.them : V.usHome ? f.away : f.home;
  const where = own ? (g.venue === "home" ? "Home" : "Away") : V.rec.neutral ? "Neutral site" : V.mine ? (V.usHome ? "Home" : "Away") : "";
  const chart = own || V.pre;
  $("#gamePanel").innerHTML = `<div class="hero">
    <div class="between"><h2>${esc(dateTxt(g.date))}${where ? " · " + where : ""}</h2><span class="pill">${esc(g.final.source)}</span></div>
    ${scoreboard(V, us, them, "Final" + (g.final.ot ? " · OT" : ""))}
    ${chart ? `<p class="meta">Win chance at the start: <b>${esc(V.us)} ${pct(pw)}</b> · the line below is the model replayed through the real play-by-play. <a href="?demo=${g.date}">Watch it play out in the live tracker</a></p>
    <canvas class="chart" id="gameChart" data-us="${esc(V.us)}" data-them="${esc(V.them)}"${own ? "" : chartRoles(V)} role="img" aria-label="${esc(V.us)} win chance through the game"></canvas>` : ""}
    </div>
    ${chart ? tideTurn(w, V) : ""}
    ${chart ? tip("chart", "Tip: press and drag across the chart to see the score and win chance at any moment.") : ""}
    <div class="stats3">
      <div class="stat"><b>${st.shots.us}–${st.shots.them}</b><small>shots on goal</small></div>
      <div class="stat"><b>${st.attempts.us}–${st.attempts.them}</b><small>shot attempts</small></div>
      <div class="stat"><b>${ppSummary(w.events)}</b><small>power plays</small></div>
    </div>
    <ul class="log">${eventLog(w, V, false)}</ul>`;
  drawChart($("#gameChart"), w.series, w.events, end, g.playoff ? 1200 : 300);
  const side = own ? w.side : walkPersp(feed, g).side;       // the build team's players, whichever side the page takes
  const rows = feed.Stats[side].PlayerGroups.Skaters.Values.slice().sort((a, b) => num(b.Points) - num(a.Points) || num(b.Shots) - num(a.Shots));
  const tags = (g.video && g.video.tags) || {};
  const lines = $("#gameLines");
  lines.hidden = false;
  lines.innerHTML = `<h2>${esc(persp.name)} players</h2><div class="tbl"><table>
    <thead><tr><th scope="col">Player</th><th scope="col">G</th><th scope="col">A</th><th scope="col">SOG</th><th scope="col">Att</th><th scope="col">+/-</th><th scope="col">Blk</th><th scope="col">FO</th><th scope="col">TOI</th></tr></thead>
    <tbody>${rows.map((r) => `<tr class="${own && r.Uni === player ? "is-selected" : ""}"><td>#${esc(r.Uni)} ${esc(r.Name)}</td><td>${num(r.Goals)}</td><td>${num(r.Assists)}</td><td>${num(r.Shots)}</td><td>${num(r.ShotAttempts)}</td><td>${esc(r.PlusMinus || 0)}</td><td>${num(r.BlockShot)}</td><td>${num(r.FaceoffWon) + num(r.FaceoffLost) ? num(r.FaceoffWon) + "-" + num(r.FaceoffLost) : ""}</td><td>${tags[r.Uni] && tags[r.Uni].summary ? mmss(tags[r.Uni].summary.toi) : ""}</td></tr>`).join("")}</tbody></table></div>
    ${Object.keys(tags).length ? `<p class="note">TOI comes from shifts tagged on the replay.</p>` : ""}`;
  window.onresize = () => drawChart($("#gameChart"), w.series, w.events, end, g.playoff ? 1200 : 300);
}

// ---------- any game's page: #g/<id> ----------
// The game's record (from the home or away team's file; today's scoreboard fills in the live-stats folder),
// then, by where the game is: the live board while it's on, the final (with its chart while the folder's feed
// still holds it), or the card before it. Live games follow their feed through LiveFeed while the page is open.
let openGame = null;                    // the record on screen (redrawn every second while it's live)
async function findRec(id) {
  const ids = splitGameId(id);
  for (const tid of ids ? [ids.home, ids.away] : []) {
    const T = await loadTeam(tid);
    const g = T && (T.games || []).find((x) => x.id === id);
    // a doubleheader: two of this team's games that day (in the same folder), told apart by start time
    if (g) return { rec: { ...g }, dh: T.games.filter((x) => x.date === g.date).length > 1 };
  }
  return { rec: null, dh: false };
}
async function gamePage(id, bg, seq) {
  await teamsLoading;
  if (seq !== renderSeq) return;
  let { rec, dh } = bg ? { rec: bg, dh: false } : await findRec(id);
  const today = todayET();
  if (rec && rec.date === today && !rec.final) {
    // today's scoreboard knows today's live-stats folder (and is the only record of a game outside the league)
    if (!board) board = await getBoard();
    const b = board && board.date === today ? board.games.find((x) => x.home_id && x.away_id && boardRecId(x) === rec.id) : null;
    if (b) {
      rec.folder = b.folder || rec.folder; rec.start_utc = rec.start_utc || b.start || null;
      dh = dh || board.games.filter((x) => x.folder && x.folder === b.folder).length > 1;
    }
  } else if (!rec && id) {
    if (!board) board = await getBoard();
    const b = board && board.date === today ? board.games.find((x) => x.home_id && x.away_id && boardRecId(x) === id) : null;
    if (b) rec = boardRec(b);
  }
  if (seq !== renderSeq) return;
  const panel = $("#gamePanel");
  if (!panel) return;
  if (!rec) { panel.innerHTML = `<p class="empty">We can't find that game. It may have moved to another date; the teams' schedules have the latest.</p>`; return; }
  setFollowChip([rec.home, rec.away].filter(Boolean).map((t) => ({ id: t, name: nameOf(t) })));
  const L = gameStates[rec.id] || (gameStates[rec.id] = {});
  openGame = rec;
  onLeave(() => { if (openGame === rec) openGame = null; });
  const ago = (Date.parse(today) - Date.parse(rec.date)) / 86400000;
  // live today; or finished in the last week, while the folder's feed may still hold it (asked once, for the chart)
  const follow = LF && rec.folder && ((rec.date === today && !rec.final) || (rec.final && ago >= 0 && ago <= 6));
  if (follow) {
    let off = null;
    const cb = (s) => {
      if (seq !== renderSeq) return;
      takeFeed(L, s, !!rec.playoff);
      if (rec.final && s.status !== "loading" && off) { off(); off = null; }      // a final needs one answer
      try { drawGamePage(rec); } catch (e) { console.error(e); }
    };
    off = LF.subscribe(rec.folder, cb, { id: rec.id, date: rec.date, start: rec.start_utc || undefined, doubleheader: dh, match: (f) => feedIsGame(f, rec) });
    onLeave(() => { if (off) { off(); off = null; } });
  }
  drawGamePage(rec);
}
function drawGamePage(rec) {
  const el = $("#gamePanel");
  if (!el || openGame !== rec) return;
  const L = gameStates[rec.id] || {}, V = viewOf(rec);
  if (rec.final) return finalCard(el, V, L);
  if (L.feed && L.feed.Game.HasStarted) return drawBoard(el, V, L, "gChart");
  const today = rec.date === todayET();
  pregameCard(el, V, { today, waiting: !!L.waiting, error: L.error || (today && rec.folder && !LF ? NO_LIVEFEED : null) });
}
// every second while the game on screen is live (app.js)
function redrawGame() { if (gameIsLive()) try { drawGamePage(openGame); } catch (e) { console.error(e); } }
const gameIsLive = () => { const L = openGame && gameStates[openGame.id]; return !!(L && L.feed && L.feed.Game.HasStarted && !L.final && !openGame.final); };

window.addEventListener("resize", () => { if (live && live.walk) renderLive(); if (openGame) drawGamePage(openGame); });
