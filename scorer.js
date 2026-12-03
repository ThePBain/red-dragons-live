// Scorer mode: you enter a game yourself (goals, shots, penalties, pulled goalies, period ends) when
// there's no live feed or it has stopped. Your entries are turned into the same kind of feed the
// schools publish (Sidearm's game.json), so the odds, chart and play list run exactly as they do
// for an official feed: nothing in the odds model knows the difference.
//
// An entry has the same fields as a row of the shared score_events table (supabase/001_scorer_mode.sql):
//   {id, kind, team: "home"|"away", period, clock_seconds (elapsed in the period), penalty_seconds,
//    player, removed, created_at (ms)}
// For now entries are kept on this phone only (localStorage), one list per game.
(function (root) {
  const REG = 1200;
  const RATE = 0.55;          // game-clock seconds per real second while play goes on (a 20-minute period takes ~36 min)
  const INTERMISSION = 900;   // real seconds between periods before the clock is assumed to start again
  const KINDS = ["goal", "shot", "penalty", "goalie_pulled", "goalie_back", "period_end"];
  const PEN = [120, 240, 300, 600];

  const perLen = (period, playoff) => (period <= 3 || playoff ? REG : 300);
  const abs = (e, playoff) => (e.period <= 3 ? (e.period - 1) * REG + e.clock_seconds
    : 3 * REG + (e.period - 4) * perLen(4, playoff) + e.clock_seconds);
  const other = (t) => (t === "home" ? "away" : "home");
  const SIDE = { home: "HomeTeam", away: "VisitingTeam" };

  // the entries that count, in game order (same moment: in the order they were entered)
  function ordered(events, playoff) {
    return (events || []).filter((e) => !e.removed && KINDS.includes(e.kind))
      .map((e, i) => [e, i]).sort((a, b) => abs(a[0], playoff) - abs(b[0], playoff) || (a[0].created_at || 0) - (b[0].created_at || 0) || a[1] - b[1])
      .map(([e]) => e);
  }

  // short team codes for the play text ("GOAL by COR"); the odds model reads them back
  function codes(home, away) {
    const c = (n) => String(n || "").toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3);
    let h = c(home), a = c(away);
    if (h.length < 2 || a.length < 2 || h === a) { h = "HOME"; a = "AWAY"; }
    return { home: h, away: a };
  }

  // Where the game is: the period, the clock at the last entry, and (unless play is stopped for
  // the intermission) when that was, so the app can run the clock on between entries.
  function clockAt(list, playoff) {
    const last = list[list.length - 1];
    if (!last) return { p: 1, e: 0, t: null, running: false };
    if (last.kind === "period_end")
      return { p: last.period + 1, e: 0, t: (last.created_at || 0) + INTERMISSION * 1000, running: true, intermission: true };
    return { p: last.period, e: Math.min(perLen(last.period, playoff), last.clock_seconds), t: last.created_at || 0, running: true };
  }

  // The game clock now (period, seconds elapsed in it), for prefilling a new entry.
  function estimate(events, game, now = Date.now()) {
    const ck = clockAt(ordered(events, game.playoff), game.playoff);
    const run = ck.t == null ? 0 : Math.max(0, (now - ck.t) / 1000) * RATE;
    return { period: ck.p, clock_seconds: Math.round(Math.min(perLen(ck.p, game.playoff), ck.e + run)) };
  }

  // Does this entry end the game? The same rules the odds model and the goal alerts use: after the 3rd a
  // decided game is over; an overtime goal ends it; a regular-season overtime that ends tied stands as a tie.
  function ends(e, score, playoff) {
    if (e.kind === "goal" && e.period >= 4) return true;
    return e.kind === "period_end" && e.period >= 3 && (score.home !== score.away || (e.period >= 4 && !playoff));
  }

  // The entries as a Sidearm-style feed. game: {date: "YYYY-MM-DD", home, away (team names), playoff}.
  // Entries after the end of the game (a stray tap after the final) don't count.
  // The player stays out of the play text: the odds model reads that text ("(5 min)", "major",
  // "POWER-PLAY"), and a name or number typed in must never change what it reads.
  function toFeed(events, game) {
    const playoff = !!game.playoff, all = ordered(events, playoff), C = codes(game.home, game.away);
    const score = { home: 0, away: 0 };
    let pens = [];                       // power plays running: {team (the one with the extra skater), end, minor, dbl}
    const plays = [], list = [];
    let over = false;
    for (const e of all) {
      if (over) break;
      list.push(e);
      const x = abs(e, playoff), side = SIDE[e.team], code = C[e.team];
      const base = { Period: e.period, ClockSeconds: e.clock_seconds, Team: side };
      const pl = { Team: side, FirstName: "", LastName: e.player || "" };
      pens = pens.filter((p) => p.end > x);
      if (e.kind === "goal") {
        score[e.team]++;
        // a power-play goal ends the minor it was scored on (a double minor's first half)
        const mine = pens.filter((p) => p.team === e.team).length, theirs = pens.filter((p) => p.team !== e.team).length;
        const ppGoal = mine > theirs;
        if (ppGoal) {
          const i = pens.findIndex((p) => p.team === e.team && p.minor);
          if (i >= 0) { if (pens[i].dbl && pens[i].end - x > 120) pens[i] = { ...pens[i], end: x + 120, dbl: false }; else pens.splice(i, 1); }
        }
        plays.push({ ...base, Type: "Goal", Player: pl, Narrative: `GOAL by ${code}${ppGoal ? ", POWER-PLAY" : ""}.` });
      } else if (e.kind === "shot") {
        plays.push({ ...base, Type: "Shot", Player: pl, Narrative: `Shot by ${code}, save by goalie.` });
      } else if (e.kind === "penalty") {
        const len = PEN.includes(e.penalty_seconds) ? e.penalty_seconds : 120;
        plays.push({ ...base, Type: "Penalty", Player: pl, Narrative: `Penalty on ${code} (${len / 60} min${len === 300 ? ", major" : ""}).` });
        if (len !== 600) {               // a 10-minute misconduct gives no power play
          const t = other(e.team);
          pens.push({ team: t, end: x + len, minor: len !== 300, dbl: len === 240 });
          plays.push({ ...base, Team: SIDE[t], Type: "Info", Narrative: `Start of power play for ${C[t]}.` });
        }
      } else if (e.kind === "goalie_pulled") {
        plays.push({ ...base, Type: "Sub", Narrative: `EMPTY NET at goalie for ${code}.` });
      } else if (e.kind === "goalie_back") {
        plays.push({ ...base, Type: "Sub", Narrative: `Goalie at goalie for ${code}.` });
      } else if (e.kind === "period_end") {
        plays.push({ ...base, Team: null, Type: "Info", Narrative: `End of period ${e.period}.` });
        // the next period starts at once, as in the schools' feeds (unless that was the end of the game)
        if (!ends(e, score, playoff)) plays.push({ Period: e.period + 1, ClockSeconds: 0, Team: null, Type: "Info", Narrative: "Period START." });
      }
      over = ends(e, score, playoff);
    }
    const ck = clockAt(list, playoff), [y, m, d] = String(game.date || "").split("-");
    return {
      Game: {
        Date: y ? `${+m}/${+d}/${y}` : "", HasStarted: list.length > 0, IsComplete: over,
        Period: ck.p, ClockSeconds: ck.e,
        HomeTeam: { Name: game.home, Id: C.home, Score: score.home },
        VisitingTeam: { Name: game.away, Id: C.away, Score: score.away },
      },
      Plays: plays,
      Scorer: { clock: ck, entries: list.length, after: all.length - list.length },
    };
  }

  // Which goalie is out, per team, by the last entry about it.
  function goalieOut(events, playoff) {
    const out = { home: false, away: false };
    for (const e of ordered(events, playoff)) {
      if (e.kind === "goalie_pulled") out[e.team] = true;
      else if (e.kind === "goalie_back") out[e.team] = false;
    }
    return out;
  }

  // "14:22" (time left on the scoreboard) <-> seconds elapsed in the period
  function parseLeft(txt, plen) {
    const digits = String(txt ?? "").trim();
    if (!/^\d{1,2}:\d{2}$|^\d{1,4}$/.test(digits)) return null;     // empty, letters, "1:2:3": ask again, never 0:00
    let mm, ss;
    if (digits.includes(":")) [mm, ss] = digits.split(":").map(Number);
    else { const n = digits.padStart(3, "0"); mm = +n.slice(0, -2); ss = +n.slice(-2); }
    if (!(ss < 60) || !Number.isFinite(mm)) return null;
    const left = mm * 60 + ss;
    return left > plen ? null : plen - left;
  }

  // ---------- this phone's copy ----------
  const keyOf = (game) => `${game.date}|${game.home}|${game.away}${game.n > 1 ? "|" + game.n : ""}`;   // n: a doubleheader's 2nd game
  const store = () => { try { return root.localStorage; } catch (e) { return null; } };
  function load(game) {
    const s = store();
    try { return JSON.parse((s && s.getItem("rdl-score-" + keyOf(game))) || "[]"); } catch (e) { return []; }
  }
  function save(game, events) { const s = store(); if (s) s.setItem("rdl-score-" + keyOf(game), JSON.stringify(events)); }
  function add(game, entry, now = Date.now()) {
    const events = load(game);
    const e = { id: "l" + now.toString(36) + Math.random().toString(36).slice(2, 6), removed: false, player: null,
      penalty_seconds: null, ...entry, created_at: now };
    events.push(e);
    save(game, events);
    return e;
  }
  function update(game, id, changes) {
    const events = load(game).map((e) => (e.id === id ? { ...e, ...changes } : e));
    save(game, events);
  }
  function clear(game) { const s = store(); if (s) s.removeItem("rdl-score-" + keyOf(game)); }

  const api = { KINDS, PEN, RATE, INTERMISSION, perLen, ordered, codes, estimate, toFeed, goalieOut, parseLeft,
    keyOf, load, save, add, update, clear };
  if (typeof module !== "undefined") module.exports = api; else root.RinkScorer = api;
})(this);
