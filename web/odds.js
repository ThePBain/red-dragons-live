// Live win probability for a hockey game, driven by the official live-stats feed.
// Pure functions: used by the web app and by test_odds.js (node).
//
// Model: each team's remaining goals are Poisson. Starting rates (goals per 60 on neutral ice)
// come from team ratings fitted to this season's results. During the game:
//  - shots on goal update each team's rate (a Bayesian blend of the pre-game shot rate and the
//    shots actually being generated), because shot volume is the best early read of who's
//    carrying play;
//  - power plays (and 5-on-3s), pulled goalies and 3-on-3 overtime change rates while they last;
//  - regular-season games tied after 60 play 5 minutes of 3-on-3, then stand as a tie
//    (a shootout decides standings points only); playoff overtime runs until a goal.
(function (root) {
  "use strict";
  const REG = 1200;

  // Fitted 2026-11-28 on 156 D3 women's games (tools/calibrate.js): a setting moved only where it
  // predicted better on both halves of the games. pp/sh kept at standard values (the data split).
  const DEFAULTS = {
    pp: 2.2, sh: 0.3, pp2: 3.6,            // goal-rate multipliers on a power play / 5-on-3
    enFor: 2.5, enAgainst: 2,              // pulled goalie: attacking team / team that pulled
    ot3v3: 1,                              // 3-on-3 overtime scored no faster than regulation here
    shotPrior: 50,                         // shots of prior evidence for the shot-rate update
    shotWeight: 0.6,                       // how much a shot-rate change moves the goal rate
    otMinutes: 5,
    trail: 1, lead: 1.1,                   // 3rd-period rate multipliers for the trailing / leading team
    recentWindow: 600, recentPrior: 4, recentWeight: 0,   // extra weight on the last 10 minutes of shots
    rateK: 1,                              // pace of the rest of the game (goals per minute x this)
    drawK: 1,                              // extra weight on a regulation tie (games are tighter than independent goals)
  };

  function poisson(l, n = 20) {
    const out = [];
    let p = Math.exp(-l);
    for (let k = 0; k < n; k++) { out.push(p); p *= l / (k + 1); }
    return out;
  }

  // Goal rates (per second) right now, given the pre-game rates and shots so far.
  // pre: {us, them, usShots, themShots} per 60; st: game state.
  function liveRates(pre, st, o = DEFAULTS) {
    let us = pre.us / 3600, them = pre.them / 3600;
    const t = Math.max(1, st.elapsed);                       // seconds of game played
    if (pre.usShots && pre.themShots && st.shots) {
      const upd = (prior60, seen) => {
        const exp = prior60 * t / 3600;                       // shots we'd expect by now
        return (o.shotPrior + seen) / (o.shotPrior + exp);    // >1 = generating more than expected
      };
      us *= Math.pow(upd(pre.usShots, st.shots.us), o.shotWeight);
      them *= Math.pow(upd(pre.themShots, st.shots.them), o.shotWeight);
      if (o.recentWeight && st.recent) {                      // who's been pressing lately
        const w = Math.min(t, o.recentWindow) / 3600;
        const r = (prior60, seen) => (o.recentPrior + seen) / (o.recentPrior + prior60 * w);
        us *= Math.pow(r(pre.usShots, st.recent.us), o.recentWeight);
        them *= Math.pow(r(pre.themShots, st.recent.them), o.recentWeight);
      }
    }
    // score effects: late, the team behind pushes and the team ahead sits back
    if (st.period >= 3 && st.us !== st.them && (o.trail !== 1 || o.lead !== 1)) {
      if (st.us > st.them) { us *= o.lead; them *= o.trail; } else { us *= o.trail; them *= o.lead; }
    }
    return [us, them];
  }

  // Probabilities [us win, tie, them win] from a state.
  // st: {period, left (seconds left in period), us, them (score), pp: {team:'us'|'them', left, two:bool}|null,
  //      en: {us:bool, them:bool}, shots: {us, them}, elapsed, final, playoff}
  function prob(pre, st, o = DEFAULTS) {
    const d = st.us - st.them;
    if (st.final) return d > 0 ? [1, 0, 0] : d < 0 ? [0, 0, 1] : [0, 1, 0];
    let [cu, ct] = liveRates(pre, st, o);
    if (o.rateK !== 1) { cu *= o.rateK; ct *= o.rateK; }
    const otLen = st.playoff ? REG : o.otMinutes * 60;
    if (st.period >= 4) return overtime(cu, ct, st.left, d, st.playoff, o, st.pp && { ...st.pp, f: (pre.ppf && pre.ppf[st.pp.team]) || 1 });
    const regLeft = (3 - st.period) * REG + st.left;
    // expected goals left, piece by piece: a power play and a pulled goalie can overlap (a 6-on-4)
    const ppAll = ppStretches(st);
    const pps = ppAll.filter((s) => s.a < regLeft).map((s) => ({ ...s, b: Math.min(s.b, regLeft) }));
    // each team's own power play x the other's penalty kill (pre.ppf, from season.json "pp"; tested on two seasons)
    const ppf = (tm) => (pre.ppf && pre.ppf[tm]) || 1;
    let mu = 1, mt = 1;                        // a pulled goalie lasts until a goal or the end (at most ~5 minutes)
    if (st.en && st.en.us) { mu *= o.enFor; mt *= o.enAgainst; }
    if (st.en && st.en.them) { mt *= o.enFor; mu *= o.enAgainst; }
    const enT = mu !== 1 || mt !== 1 ? Math.min(regLeft, 300) : 0;
    let lu = 0, lt = 0;
    const cuts = [...new Set([0, ...pps.flatMap((s) => [s.a, s.b]), enT, regLeft])].filter((x) => x <= regLeft).sort((a, b) => a - b);
    for (let k = 0; k + 1 < cuts.length; k++) {
      const a = cuts[k], len = cuts[k + 1] - a;
      let fu = 1, ft = 1;
      const s = pps.find((q) => a >= q.a && a < q.b);
      if (s) {
        const m = (s.pp.two ? o.pp2 : o.pp) * ppf(s.pp.team);
        if (s.pp.team === "us") { fu *= m; ft *= o.sh; } else { ft *= m; fu *= o.sh; }
      }
      if (a < enT) { fu *= mu; ft *= mt; }
      lu += cu * fu * len; lt += ct * ft * len;
    }
    const PU = poisson(lu), PT = poisson(lt);
    let w = 0, t = 0, l = 0;
    for (let i = 0; i < PU.length; i++) for (let j = 0; j < PT.length; j++) {
      const p = PU[i] * PT[j], x = d + i - j;
      if (x > 0) w += p; else if (x < 0) l += p; else t += p;
    }
    if (o.drawK !== 1) t *= o.drawK;
    const n = w + t + l; w /= n; t /= n; l /= n;
    // a power play still running when regulation ends carries into overtime
    const on = ppAll.find((s) => s.a <= regLeft && s.b > regLeft);
    const carry = on ? { ...on.pp, left: on.b - regLeft, f: ppf(on.pp.team) } : null;
    const ot = overtime(cu, ct, otLen, 0, st.playoff, o, carry);
    return [w + t * ot[0], t * ot[1], l + t * ot[2]];
  }

  function overtime(cu, ct, secs, d, playoff, o, pp) {
    if (d > 0) return [1, 0, 0];
    if (d < 0) return [0, 0, 1];
    // a power play in overtime (4-on-3 in 3-on-3 OT): its stretch first, then even strength
    const ppT = pp && pp.left > 0 ? Math.min(pp.left, secs) : 0, m = pp ? (pp.two ? o.pp2 : o.pp) * (pp.f || 1) : 1;
    const pu1 = pp && pp.team === "us" ? cu * m : cu * (pp ? o.sh : 1), pt1 = pp && pp.team === "them" ? ct * m : ct * (pp ? o.sh : 1);
    if (playoff) {                     // sudden death: who scores first
      const s = cu / (cu + ct);
      if (!ppT) return [s, 0, 1 - s];
      const g1 = 1 - Math.exp(-(pu1 + pt1) * ppT), s1 = pu1 / (pu1 + pt1);
      const w = g1 * s1 + (1 - g1) * s;
      return [w, 0, 1 - w];
    }
    const k = o.ot3v3;
    const a = k * (pu1 * ppT + cu * (secs - ppT)), b = k * (pt1 * ppT + ct * (secs - ppT));
    const pg = 1 - Math.exp(-(a + b)), pu = a + b > 0 ? a / (a + b) : 0.5;
    return [pg * pu, 1 - pg, pg * (1 - pu)];
  }

  // ---- reading the official feed ----
  // "Period END." (Sidearm), "End of period." / "End of 1st overtime period." (box scores), but
  // not "End of power play for POT.", which is also a Period play
  const isPeriodEnd = (n) => !/power.play/i.test(n) && /\bperiod end\b|\bend of (?:the )?(?:\w+ )*period\b/i.test(n);
  const isGameEnd = (n) => /\bgame end\b|\bend of game\b/i.test(n);
  const side = (feed, team) => {
    const g = feed.Game, m = (t) => ((t.Name || "") + " " + (t.Url || "")).toLowerCase().includes(team);
    return m(g.HomeTeam) ? "HomeTeam" : m(g.VisitingTeam) ? "VisitingTeam" : null;
  };
  // Which side of a feed is this team's: the team's id, name or short code (and any aliases) against the
  // feed team's Id (its abbreviation, like "WIL"), Name and Abbreviation, whole and case-insensitive. team is the
  // app's perspective object, {id, name, short, aliases?}. null when neither side matches, or both do (a
  // feed that can't say which team is which). side() above is left as it was: the goal alerts use it.
  function sideOf(feed, team) {
    const G = feed && feed.Game;
    if (!G || !team) return null;
    const norm = (v) => (v == null ? "" : String(v).trim().toLowerCase());
    const keys = [team.id, team.name, team.short].concat(Array.isArray(team.aliases) ? team.aliases : []).map(norm).filter(Boolean);
    const hit = (t) => !!t && [t.Id, t.Name, t.Abbreviation].some((v) => norm(v) !== "" && keys.indexOf(norm(v)) >= 0);
    const h = hit(G.HomeTeam), v = hit(G.VisitingTeam);
    return h && !v ? "HomeTeam" : v && !h ? "VisitingTeam" : null;
  }
  const abbrOf = (feed, sideName) => {
    const id = feed.Game[sideName] && feed.Game[sideName].Id;
    if (id) return id;
    for (const p of feed.Plays || []) {
      if ((p.Player || {}).Team !== sideName) continue;
      const m = /(?:by|on \S+) ([A-Z]{2,5})\b/.exec(p.Narrative || "");
      if (m) return m[1];
    }
    return null;
  };

  // Game headers differ: ClockSeconds counts up on some feeds and down on others (plays always
  // count up). Direction = whichever reading sits at or after the latest play in the period and
  // closest to it; null until there's a play to compare with (a pregame header of 0 or 1200 says
  // nothing about direction).
  // margin: how much closer to the last play one reading must be than the other (mid-period, both
  // readings can sit near it and a guess would lock in the wrong way for the whole game)
  // overtime length: 5 minutes in the regular season, 20 in the playoffs (when playoff is known)
  const perLen = (period, c, playoff) => (period <= 3 || playoff || (playoff == null && c > 300) ? REG : 300);
  function headerDir(feed, margin = 0, playoff = null) {
    const G = feed.Game || {}, c = +G.ClockSeconds || 0;
    const plen = perLen(G.Period || 1, c, playoff);
    const last = [...(feed.Plays || [])].reverse().find((p) => p.Period === G.Period && (p.ClockSeconds ?? -1) >= 0);
    if (!last) return null;
    const L = last.ClockSeconds;
    const up = c >= L - 5 ? Math.abs(c - L) : Infinity, down = plen - c >= L - 5 ? Math.abs(plen - c - L) : Infinity;
    if (up === down || Math.abs(up - down) < margin) return null;
    return up < down ? "up" : "down";
  }
  // seconds played in the current period by the header clock (dir from headerDir, or guessed)
  function headerElapsed(feed, dir, playoff = null) {
    const G = feed.Game || {}, c = +G.ClockSeconds || 0;
    const plen = perLen(G.Period || 1, c, playoff);
    dir = dir || headerDir(feed, 0, playoff) || "up";
    return dir === "down" ? plen - c : c;
  }

  // Move a walked state's clock up to the feed header's, only when the header can be trusted: a play
  // in the same period must show which way it counts, and it can't be far ahead of the last play.
  // (Williams' header counts down and sat at 20:00 into the 3rd on Dec 1, 2026; read as counting up,
  // that looked like the period was over and the goal alerts showed 100% and a 56% tie.)
  function headerClock(feed, st, playoff, maxAhead = 300) {
    const g = feed.Game || {};
    if (st.final || !(g.Period >= st.period) || g.ClockSeconds == null) return st;
    const dir = headerDir(feed, 60, !!playoff);
    if (!dir) return st;
    const plen = g.Period <= 3 ? REG : (playoff ? REG : 300);
    const played = Math.min(plen, headerElapsed(feed, dir, !!playoff));
    const last = [...(feed.Plays || [])].reverse().find((p) => p.Period === g.Period && (p.ClockSeconds ?? -1) >= 0);
    if (!last || played - last.ClockSeconds > maxAhead) return st;
    const base = g.Period <= 3 ? (g.Period - 1) * REG : 3600 + (g.Period - 4) * plen;
    if (base + played < st.elapsed) return st;          // only ever move time forward
    const dt = base + played - st.elapsed;
    return tick({ ...st, period: g.Period, left: Math.max(0, plen - played), elapsed: base + played }, dt);
  }

  // The power play in effect from the penalties being served: more penalties on one side = a power
  // play for the other; two more = a 5-on-3. Ends when the first of them does.
  function ppFrom(stack) {
    const u = stack.filter((p) => p.team === "us").length, t = stack.filter((p) => p.team === "them").length;
    if (u === t) return null;
    const tm = u > t ? "us" : "them", list = stack.filter((p) => p.team === tm);
    return { team: tm, left: Math.min(...list.map((p) => p.left)), two: Math.abs(u - t) >= 2 };
  }
  // The power plays from now on, as stretches {a, b, pp} in seconds from now. Taken from the penalties
  // being served when the state has them, so a 5-on-3 turns into a 5-on-4 when the first penalty ends
  // (not even strength); else the one power play the state gives.
  function ppStretches(st) {
    if (!st.pp || !(st.pp.left > 0)) return [];
    const stack = (st.ppStack || []).filter((p) => p.left > 0), now = ppFrom(stack);
    if (!now || now.team !== st.pp.team || now.two !== !!st.pp.two) return [{ a: 0, b: st.pp.left, pp: st.pp }];
    const out = [];
    let a = 0;
    for (const e of [...new Set(stack.map((p) => p.left))].sort((x, y) => x - y)) {
      const pp = ppFrom(stack.filter((p) => p.left > a));
      if (pp) out.push({ a, b: e, pp });
      a = e;
    }
    return out;
  }
  // Move a state's clock-dependent parts forward dt seconds between plays: every penalty runs down
  // on its own (a 5-on-3 becomes a 5-on-4 when the first one ends, not nothing).
  function tick(st, dt) {
    if (!(dt > 0)) return st;
    if (st.ppStack && st.ppStack.length) {
      const ppStack = st.ppStack.map((p) => ({ ...p, left: p.left - dt })).filter((p) => p.left > 0);
      return { ...st, ppStack, pp: ppFrom(ppStack) };
    }
    if (st.pp) { const left = st.pp.left - dt; return { ...st, pp: left > 0 ? { ...st.pp, left } : null }; }
    return st;
  }

  // a power play's start or end in a play's text; a Penalty play that is only that (some feeds log the power
  // play's lines, and "penalty complete", as Penalty plays)
  const PP_RE = /(Start|End) (?:of )?power play for (\w+)/, PP_ALL = /(Start|End) (?:of )?power play for (\w+)/g;
  const PP_ONLY = /^\s*(?:(?:Start|End) (?:of )?power play\b|.*penalty complete)/i;

  // Walk the play-by-play to a state at elapsed game second `upTo` (Infinity = latest).
  // Returns {state, events: [{x, kind, team, text}], series: [[x, pUs]]} when pre is given.
  function walk(feed, team, pre, opts = {}) {
    const us = opts.side || side(feed, team), themSide = us === "HomeTeam" ? "VisitingTeam" : "HomeTeam";
    const A = { us: abbrOf(feed, us), them: abbrOf(feed, themSide) };
    const st = { period: 1, left: REG, us: 0, them: 0, pp: null, ppStack: [], en: { us: false, them: false },
                 shots: { us: 0, them: 0 }, attempts: { us: 0, them: 0 }, elapsed: 0, final: false, playoff: !!opts.playoff,
                 recent: { us: 0, them: 0 } };
    const shotLog = [];   // [x, team] of shots on goal, for st.recent
    let ppGoal = null;    // the last power-play goal {team, x}
    const recentAt = (x) => {
      const win = (opts.recentWindow || DEFAULTS.recentWindow);
      st.recent = { us: 0, them: 0 };
      for (const [sx, t] of shotLog) if (sx > x - win && sx <= x) st.recent[t]++;
    };
    const events = [], series = [];
    const otLen = st.playoff ? REG : (opts.otMinutes || 5) * 60;
    const abs = (p) => (p.Period <= 3 ? (p.Period - 1) * REG + p.ClockSeconds : 3 * REG + (p.Period - 4) * otLen + p.ClockSeconds);
    const sync = (x, period) => {
      const prev = st.elapsed;
      st.elapsed = x; st.period = period;
      const plen = period <= 3 ? REG : (st.playoff ? REG : (opts.otMinutes || 5) * 60);
      st.left = Math.max(0, period <= 3 ? period * REG - x : plen - (x - 3 * REG - (period - 4) * otLen));
      // power plays tick down
      const dt = x - prev;
      st.ppStack = st.ppStack.map((p) => ({ ...p, left: p.left - dt })).filter((p) => p.left > 0);
      setPP();
    };
    const setPP = () => { st.pp = ppFrom(st.ppStack); };
    let lastPen = null;   // the penalty just called {x, len, dbl, major}: sets the power play's length
    const mark = (x) => { if (pre) series.push([x, prob(pre, st)[0]]); };
    if (pre) series.push([0, prob(pre, st)[0]]);
    const whoA = (ab) => (ab === A.us ? "us" : ab === A.them ? "them" : null);
    // a power play starting or ending (a line of its own, or the end of a penalty's play)
    const ppPlay = (nar, x) => {
      for (const m of nar.matchAll(PP_ALL)) {
        const t = whoA(m[2]);
        if (!t) continue;
        if (m[1] === "Start") {
          const L = lastPen && x - lastPen.x <= 5 ? lastPen : null;    // its penalty, if the feed said how long
          st.ppStack.push(L && L.major ? { team: t, left: 300, minor: false }
            : L && L.dbl ? { team: t, left: 240, minor: true, dbl: true } : { team: t, left: 120, minor: true });
        }
        else if (ppGoal && ppGoal.team === t && x - ppGoal.x <= 10) ppGoal = null;   // already ended by the goal
        else { const i = st.ppStack.findIndex((q) => q.team === t); if (i >= 0) st.ppStack.splice(i, 1); }
      }
      setPP();
      if (/Start (?:of )?power play for/.test(nar)) events.push({ p: st.period, x, kind: "pp", team: st.pp ? st.pp.team : null, text: nar });
    };
    for (const p of feed.Plays || []) {
      // a shootout (logged as Goal plays at clock -1) decides standings only: the game ended tied
      // (in the regular season anything after the one overtime is the shootout, however it's logged)
      if (/shootout/i.test(p.Narrative || "") || (p.ClockSeconds ?? 0) < 0 || (!st.playoff && p.Period > 4)) {
        if (!st.final) { st.final = true; mark(st.elapsed); }
        continue;
      }
      const x = abs(p);
      if (x > (opts.upTo ?? Infinity)) break;
      if (p.Period > st.period && pre) mark(x);
      sync(x, p.Period);
      const nar = p.Narrative || "", pl = p.Player || {};
      const who = pl.Team === us ? "us" : pl.Team === themSide ? "them" : null;
      if (p.Type === "Goal") {
        const t = who || (new RegExp("by " + A.us + "\\b").test(nar) ? "us" : "them");
        st[t]++;
        st.attempts[t]++; st.shots[t]++; shotLog.push([x, t]);
        // a power-play goal ends the minor it was scored on (feeds then log "End of power play"
        // for it too: remember the goal so that line doesn't end a second penalty on a 5-on-3)
        const pp = st.ppStack.findIndex((q) => q.team === t && q.minor);
        if (pp >= 0 && /POWER-PLAY/.test(nar)) {
          // a goal ends a minor; on a double minor it ends the first half (2:00 of it remain at most)
          if (st.ppStack[pp].dbl && st.ppStack[pp].left > 120) st.ppStack[pp] = { ...st.ppStack[pp], left: 120, dbl: false };
          else st.ppStack.splice(pp, 1);
          ppGoal = { team: t, x };
        }
        setPP();
        // the pulled goalie goes back once that team isn't behind (feeds log her return late)
        const o = t === "us" ? "them" : "us";
        if (st.en[t] && st[t] >= st[o]) st.en[t] = false;
        events.push({ p: st.period, x, kind: "goal", team: t, text: nar, num: pl.UniformNumber, name: [pl.FirstName, pl.LastName].filter(Boolean).join(" ") });
        if (st.period >= 4 && st.us !== st.them) st.final = true;
      } else if (p.Type === "Shot") {
        const t = who || (p.Team === us ? "us" : "them");
        st.attempts[t]++;
        if (/save /.test(nar)) { st.shots[t]++; shotLog.push([x, t]); }
      } else if (p.Type === "Penalty" && !PP_ONLY.test(nar)) {
        // a penalty; some feeds put the power play it gives in the same play ("Penalty on ... for Tripping
        // (2 min). Start of power play for UTC."): the penalty first, so the power play knows its length
        events.push({ p: st.period, x, kind: "penalty", team: who, text: nar, num: pl.UniformNumber });
        const what = nar.split(/\.\s+(?:Start|End) (?:of )?power play/i)[0];
        const mins = +((/(\d+)\s*min/i.exec(what) || [])[1] || 0);
        lastPen = { x, major: mins === 5 || /\bmajor\b/i.test(what), dbl: mins === 4 || /double minor/i.test(what) };
        if (PP_RE.test(nar)) ppPlay(nar, x);
      } else if (PP_RE.test(nar)) {
        ppPlay(nar, x);
      } else if (/EMPTY NET at goalie for (\w+)/.test(nar)) {
        const t = whoA(/EMPTY NET at goalie for (\w+)/.exec(nar)[1]);
        // late and not ahead = extra attacker; anything else is a delayed-penalty pull (seconds long)
        const late = st.period >= 3 && st.left <= 420, ahead = t && st[t] > st[t === "us" ? "them" : "us"];
        if (t && late && !ahead) { st.en[t] = true; events.push({ p: st.period, x, kind: "en", team: t, text: nar }); }
      } else if (p.Type === "Sub" && / at goalie for (\w+)/.test(nar) && !/no longer|EMPTY NET/.test(nar)) {
        const t = whoA(/ at goalie for (\w+)/.exec(nar)[1]);
        if (t) st.en[t] = false;
      } else if (isGameEnd(nar) || isPeriodEnd(nar)) {
        // same rules as the alert tracker: after the 3rd a decided game is over; a tied one
        // goes to OT, and a regular-season OT that ends tied stands as a tie
        if (st.period >= 3 && (st.us !== st.them || (st.period >= 4 && !opts.playoff))) st.final = true;
      }
      recentAt(x);
      mark(x);
    }
    recentAt(st.elapsed);
    return { state: st, events, series, abbr: A, side: us, shotLog };
  }

  // Who's in net: the goalie's save % this season against her team's (pulled hard toward average
  // until she's faced a few hundred shots), at half strength: tested on two seasons, it helped both.
  // factors: {team: {LASTNAME: multiplier on the goals she allows}} (season.json "goalies").
  function goalieInNet(feed, sideName) {
    const ab = abbrOf(feed, sideName);
    let name = null;
    for (const p of feed.Plays || []) {
      const m = / at goalie for (\w+)/.exec(p.Narrative || "");
      if (m && m[1] === ab && !/EMPTY NET|no longer/i.test(p.Narrative)) name = (p.Narrative.split(" at goalie")[0].split(",")[0] || "").trim();
    }
    if (!name) {      // some feeds don't log goalie changes: use the box score (most shots faced so far)
      const vals = (((feed.Stats || {})[sideName] || {}).PlayerGroups || {}).Goalies;
      const rows = ((vals && vals.Values) || []).map((r) => [r.Name || "", (+r.Saves || 0) + (+r.GoalsAllowed || 0)]);
      rows.sort((a, b) => b[1] - a[1]);
      if (rows.length) name = rows[0][0].replace(/^[A-Z]\.\s*/, "").split(",")[0];
    }
    return name ? name.toUpperCase().trim() : null;
  }
  function goalieAdjust(pre, feed, usSide, usTeam, themTeam, factors) {
    if (!pre || !feed || !factors) return pre;
    const themSide = usSide === "HomeTeam" ? "VisitingTeam" : "HomeTeam";
    const f = (team, side) => { const n = goalieInNet(feed, side); return (n && factors[team] && factors[team][n]) || 1; };
    const fUs = f(usTeam, usSide), fThem = f(themTeam, themSide);
    if (fUs === 1 && fThem === 1) return pre;
    return { ...pre, us: pre.us * fThem, them: pre.them * fUs, goalies: [fUs, fThem] };
  }

  // add both teams' power-play strength to a game's inputs: ppf.us = our power play x their penalty kill
  function withPP(pre, usTeam, themTeam, table) {
    if (!pre || !table) return pre;
    const t = (x) => table[x] || [1, 1];
    return { ...pre, ppf: { us: t(usTeam)[0] * t(themTeam)[1], them: t(themTeam)[0] * t(usTeam)[1] } };
  }

  const api = { REG, DEFAULTS, prob, liveRates, poisson, walk, side, sideOf, headerDir, headerElapsed, headerClock, tick, ppFrom, goalieInNet, goalieAdjust, withPP };
  if (typeof module !== "undefined") module.exports = api; else root.RinkOdds = api;
})(this);
