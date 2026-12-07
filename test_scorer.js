// node test_scorer.js — scorer mode: entries typed in at the rink must give the same odds as the
// official live feed. Each real game is turned into the entries a scorer would make (goals, shots on
// goal, penalties, pulled goalies, period ends), run back through the odds model, and compared.
const assert = require("assert");
const O = require("./web/odds.js");
const SC = require("./web/scorer.js");
const fs = require("fs");

const pre = { us: 2.5, them: 2.2, usShots: 30, themShots: 24 };
const near = (a, b, tol, msg) => assert.ok(Math.abs(a - b) <= tol, `${msg}: ${a} vs ${b}`);

// what a scorer at the game would have entered, from an official feed
function entriesFrom(feed) {
  const code = { [feed.Game.HomeTeam.Id || ""]: "home", [feed.Game.VisitingTeam.Id || ""]: "away" };
  const A = { home: null, away: null };
  const out = [], pulled = { home: false, away: false };
  let n = 0;
  const add = (p, kind, team, extra = {}) => out.push({ id: "t" + n, kind, team, period: p.Period, clock_seconds: p.ClockSeconds,
    created_at: n++, removed: false, player: null, penalty_seconds: null, ...extra });
  const teamOf = (p) => ({ HomeTeam: "home", VisitingTeam: "away" })[(p.Player || {}).Team || p.Team] || null;
  for (const p of feed.Plays || []) {
    const nar = p.Narrative || "";
    if (/shootout/i.test(nar) || (p.ClockSeconds ?? 0) < 0) break;
    if (p.Type === "Goal") add(p, "goal", teamOf(p) || "home");
    else if (p.Type === "Shot" && /save /.test(nar)) add(p, "shot", teamOf(p));
    else if (p.Type === "Penalty") {
      const mins = +((/(\d+)\s*min/i.exec(nar) || [])[1] || 2);
      add(p, "penalty", teamOf(p), { penalty_seconds: [2, 4, 5, 10].includes(mins) ? mins * 60 : 120 });
    } else if (/EMPTY NET at goalie for (\w+)/.test(nar)) {
      const t = code[/EMPTY NET at goalie for (\w+)/.exec(nar)[1]];
      if (t) { add(p, "goalie_pulled", t); pulled[t] = true; }
    } else if (p.Type === "Sub" && / at goalie for (\w+)/.test(nar) && !/no longer|EMPTY NET/.test(nar)) {
      const t = code[/ at goalie for (\w+)/.exec(nar)[1]];
      if (t && pulled[t]) { add(p, "goalie_back", t); pulled[t] = false; }
    } else if (/\bperiod end\b|\bend of (?:the )?(?:\w+ )*period\b/i.test(nar) && !/power.play/i.test(nar)) add(p, "period_end", null);
  }
  return out;
}

const files = ["games/4840978.feed.json", ...fs.readdirSync("sheets").filter((f) => f.endsWith(".json")).map((f) => "sheets/" + f)];
let compared = 0;
for (const f of files) {
  const feed = JSON.parse(fs.readFileSync(f, "utf8"));
  if (!(feed.Plays || []).length || !O.side(feed, "cortland")) continue;
  const date = (() => { const [m, d, y] = (feed.Game.Date || "").split("/"); return `${y}-${m.padStart(2, "0")}-${d.padStart(2, "0")}`; })();
  const game = { date, home: feed.Game.HomeTeam.Name, away: feed.Game.VisitingTeam.Name, playoff: false };
  const mine = SC.toFeed(entriesFrom(feed), game);
  const a = O.walk(feed, "cortland", pre), b = O.walk(mine, "cortland", pre);
  assert.strictEqual(O.side(mine, "cortland"), O.side(feed, "cortland"), f);
  assert.deepStrictEqual([b.state.us, b.state.them], [a.state.us, a.state.them], f + " score");
  assert.deepStrictEqual(b.state.shots, a.state.shots, f + " shots on goal");
  assert.strictEqual(b.state.final, a.state.final, f + " final");
  assert.strictEqual(mine.Game.IsComplete, a.state.final, f + " over");
  // the odds through the game: the same after every entry (the official feed also has missed and
  // blocked shots, faceoffs and so on, so it has odds at more moments; compare where both have them).
  // Skipped: moments when the official feed's power plays disagree with the penalties it logged. Buffalo
  // State, Nov 21 (in both copies of that game): a COR power play started in the 2nd with no penalty
  // logged, and in the 3rd one penalty on BUF and two on COR logged as a 5-on-3 for BUF (it was 4-on-3)
  const at = (w, x) => { let v = w.series[0][1]; for (const [t, q] of w.series) if (t <= x + 1e-6) v = q; return v; };
  const ppAt = (fd, x) => { const s = O.walk(fd, "cortland", pre, { upTo: x }).state; return s.pp ? s.pp.team + (s.pp.two ? "2" : "") : ""; };
  let worst = 0, skipped = 0;
  for (const [x] of b.series) {
    if (ppAt(feed, x) !== ppAt(mine, x)) { skipped++; continue; }
    worst = Math.max(worst, Math.abs(at(a, x) - at(b, x)));
  }
  // Utica, Dec 4: a penalty taken late in the 1st and one at the end of the 3rd, where the official feed has
  // already cleared the power play at the period or game clock (1168-1200s and 3600s) and the entries still
  // show it running: 7 moments, all at those boundaries. Allowed for that game only; the odds gap below still applies.
  const allowed = f === "sheets/2026-12-04-utica.json" ? 7 : 4;
  assert.ok(skipped <= allowed, `${f}: ${skipped} moments with different power plays`);
  near(worst, 0, 0.005, f + " odds through the game");
  if (process.env.VERBOSE) console.log(f, "largest gap", worst.toFixed(4), "skipped", skipped);
  const pp = (w) => w.events.filter((e) => e.kind === "pp").length;
  assert.ok(Math.abs(pp(b) - pp(a)) <= 1, f + " power plays");    // (the missing Buffalo State penalty above)
  compared++;
}
assert.ok(compared >= 5, `only ${compared} games compared`);

// power plays: a goal on one ends it; a 10-minute misconduct gives none; a major runs its 5 minutes
const g = { date: "2026-12-04", home: "Cortland", away: "Utica", playoff: false };
const ev = (kind, team, period, clock, extra = {}) => ({ id: kind + clock, kind, team, period, clock_seconds: clock, created_at: clock, ...extra });
let w = O.walk(SC.toFeed([ev("penalty", "away", 1, 100, { penalty_seconds: 120 }), ev("goal", "home", 1, 130)], g), "cortland", pre);
assert.strictEqual(w.state.pp, null, "a power-play goal ends the minor");
assert.ok(/POWER-PLAY/.test(SC.toFeed([ev("penalty", "away", 1, 100, { penalty_seconds: 120 }), ev("goal", "home", 1, 130)], g).Plays[2].Narrative));
w = O.walk(SC.toFeed([ev("penalty", "away", 1, 100, { penalty_seconds: 600 }), ev("shot", "home", 1, 130)], g), "cortland", pre);
assert.strictEqual(w.state.pp, null, "no power play for a misconduct");
w = O.walk(SC.toFeed([ev("penalty", "away", 1, 100, { penalty_seconds: 300 }), ev("goal", "home", 1, 130), ev("shot", "home", 1, 200)], g), "cortland", pre);
assert.ok(w.state.pp && w.state.pp.team === "us", "a major keeps going after a goal");
// a goal at 4-on-4 isn't a power-play goal and ends nothing
const f44 = SC.toFeed([ev("penalty", "away", 1, 100), ev("penalty", "home", 1, 100), ev("goal", "home", 1, 130)], g);
assert.ok(!/POWER-PLAY/.test(f44.Plays[f44.Plays.length - 1].Narrative));

// what you type as the player never changes what the odds model reads (it reads "(5 min)", "major", "POWER-PLAY")
for (const player of ["#5 Minami", "Major", "#4 Min", "POWER-PLAY"]) {
  const f3 = SC.toFeed([ev("penalty", "away", 1, 100, { penalty_seconds: 120, player }), ev("goal", "home", 1, 130, { player })], g);
  const w3 = O.walk(f3, "cortland", pre);
  assert.strictEqual(w3.state.pp, null, `player "${player}": still a 2-minute minor that the goal ended`);
  assert.strictEqual(w3.events.find((e) => e.kind === "goal").name, player, "the player still shows in the play list");
}

// a stray tap after the final doesn't reopen the game, and isn't counted
const fin = SC.toFeed([ev("goal", "home", 3, 500), ev("period_end", null, 3, 1200), ev("shot", "away", 4, 30)], g);
assert.ok(fin.Game.IsComplete);
assert.strictEqual(fin.Scorer.after, 1);
assert.ok(O.walk(fin, "cortland", pre).state.final);
assert.strictEqual(O.walk(fin, "cortland", pre).state.shots.them, 0);

// a doubleheader's second game keeps its own entries
assert.notStrictEqual(SC.keyOf({ ...g, n: 1 }), SC.keyOf({ ...g, n: 2 }));
assert.strictEqual(SC.keyOf({ ...g, n: 1 }), SC.keyOf(g));

// removed entries don't count; entries typed in late slot into game order
let f2 = SC.toFeed([ev("goal", "home", 2, 500), ev("goal", "away", 1, 300, { removed: true }), ev("goal", "away", 1, 900)], g);
assert.deepStrictEqual([f2.Game.HomeTeam.Score, f2.Game.VisitingTeam.Score], [1, 1]);
assert.deepStrictEqual(f2.Plays.map((p) => p.Period), [1, 2]);

// the game ends: a decided 3rd, an overtime goal, a regular-season overtime that ends tied
assert.ok(SC.toFeed([ev("goal", "home", 3, 500), ev("period_end", null, 3, 1200)], g).Game.IsComplete);
assert.ok(!SC.toFeed([ev("goal", "home", 3, 500), ev("goal", "away", 3, 600), ev("period_end", null, 3, 1200)], g).Game.IsComplete);
assert.ok(SC.toFeed([ev("period_end", null, 3, 1200), ev("goal", "away", 4, 100)], g).Game.IsComplete);
assert.ok(SC.toFeed([ev("period_end", null, 3, 1200), ev("period_end", null, 4, 300)], g).Game.IsComplete);
assert.ok(!SC.toFeed([ev("period_end", null, 3, 1200), ev("period_end", null, 4, 1200)], { ...g, playoff: true }).Game.IsComplete);

// the clock runs on from the last entry at the usual pace, stops at the end of the period, and waits
// out the intermission
const t0 = 1_000_000;
const e1 = { ...ev("shot", "home", 1, 600), created_at: t0 };
assert.deepStrictEqual(SC.estimate([e1], g, t0 + 100_000), { period: 1, clock_seconds: 600 + Math.round(100 * SC.RATE) });
assert.deepStrictEqual(SC.estimate([e1], g, t0 + 10_000_000), { period: 1, clock_seconds: 1200 });
const e2 = { ...ev("period_end", null, 1, 1200), created_at: t0 };
assert.deepStrictEqual(SC.estimate([e2], g, t0 + 60_000), { period: 2, clock_seconds: 0 });
assert.deepStrictEqual(SC.estimate([e2], g, t0 + (SC.INTERMISSION + 100) * 1000), { period: 2, clock_seconds: Math.round(100 * SC.RATE) });
assert.deepStrictEqual(SC.estimate([], g, t0), { period: 1, clock_seconds: 0 });

// the scoreboard's time left -> seconds played
assert.strictEqual(SC.parseLeft("14:22", 1200), 1200 - 862);
assert.strictEqual(SC.parseLeft("1422", 1200), 1200 - 862);
assert.strictEqual(SC.parseLeft("45", 1200), 1200 - 45);
assert.strictEqual(SC.parseLeft("21:00", 1200), null);
assert.strictEqual(SC.parseLeft("3:75", 1200), null);
assert.strictEqual(SC.parseLeft("5:00", 300), 0);
for (const bad of ["", "   ", "abc", "1:2:3", "12:3", "14:22x", null, undefined]) assert.strictEqual(SC.parseLeft(bad, 1200), null, `"${bad}" is refused, never 0:00`);

// team codes that the odds model can read back, even for look-alike names
assert.deepStrictEqual(SC.codes("Cortland", "Utica"), { home: "COR", away: "UTI" });
assert.deepStrictEqual(SC.codes("SUNY Potsdam", "SUNY Plattsburgh"), { home: "HOME", away: "AWAY" });

console.log(`scorer mode: ${compared} real games give the same odds from typed-in entries; all checks passed`);
