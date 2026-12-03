// Honest test of the LIVE odds: replay every game of a past season through web/odds.js and score
// the odds every 2 minutes of game time against how the game ended (overtime counts; a shootout
// leaves it a tie). Settings are the ones the app uses now; they were fitted on other games.
//   node tools/evaluate_live.js 2025-26         (after tools/past_pbp.py and tools/live_pre.py)
//
// What it reports:
//  - each piece of the live model on its own (goalie in net, power-play strengths), against the model
//    without it and against score and clock only, with a 95% range from resampling whole games
//    (moments within a game aren't independent, so games are the unit)
//  - the odds the app publishes at puck drop (overtime and shootout included) against league-average
//    odds from the season before
//  - calibration, and a one-number recalibration (odds^a, renormalised) to see if stretching or
//    shrinking the odds would help. A change is only worth making if it helps on every season.
const fs = require("fs"), path = require("path");
const O = require("../web/odds.js");
const HERE = path.join(__dirname, "..");
const season = process.argv[2] || "2025-26";
const raw = JSON.parse(fs.readFileSync(path.join(HERE, "data", `live-eval-${season}.json`)));
const games = raw.games || raw, baseP = raw.base_p || null;

const BASIC = { ...O.DEFAULTS, shotWeight: 0, pp: 1, sh: 1, pp2: 1, enFor: 1, enAgainst: 1, lead: 1, trail: 1 };
const STEP = 120;

// the goalie each team started (the plays before the first shot; else the box score's busiest goalie)
const atPuckDrop = (feed) => {
  const i = (feed.Plays || []).findIndex((p) => p.Type === "Shot" || p.Type === "Goal");
  return { ...feed, Plays: (feed.Plays || []).slice(0, i < 0 ? 0 : i) };
};
const MODELS = {
  "score and clock only": { o: BASIC, pre: (g) => g.pre },
  "live model, no goalie or PP tables": { o: O.DEFAULTS, pre: (g) => g.pre },
  "+ goalie in net": { o: O.DEFAULTS, pre: (g, f) => O.goalieAdjust(g.pre, atPuckDrop(f), "HomeTeam", g.home, g.away, g.goalies) },
  "+ power-play strengths": { o: O.DEFAULTS, pre: (g) => O.withPP(g.pre, g.home, g.away, g.pp) },
  "full live model (app)": { o: O.DEFAULTS, pre: (g, f) => O.withPP(O.goalieAdjust(g.pre, atPuckDrop(f), "HomeTeam", g.home, g.away, g.goalies), g.home, g.away, g.pp) },
};
const APP = "full live model (app)";

// the game state every STEP seconds of game time (the same for every model)
function states(feed, g) {
  const full = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff });
  const st = full.state;
  const [fh, fa] = g.final;
  if (!(st.us === fh && st.them === fa) && !(g.so && st.us === st.them)) return [];   // incomplete play-by-play
  const end = Math.max(3600, st.elapsed);
  const out = [];
  for (let x = 0; x < Math.min(end, 3600 + 300); x += STEP) {
    if (x >= 3600 && !(st.elapsed > 3600)) break;                        // no overtime played
    const s = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff, upTo: x }).state;
    if (s.final) break;
    // move the clock to x (the walk stops at the last play before x)
    const period = x < 3600 ? Math.floor(x / 1200) + 1 : 4;
    const plen = period <= 3 ? 1200 : (g.playoff ? 1200 : 300);
    const base = period <= 3 ? (period - 1) * 1200 : 3600;
    out.push({ x, s: O.tick({ ...s, period, left: plen - (x - base), elapsed: x }, x - s.elapsed), close: Math.abs(s.us - s.them) <= 1 });
  }
  return out;
}

const nll = (p, y) => -Math.log(Math.max(1e-6, p[y]));
const temp = (p, a) => { const q = p.map((v) => Math.max(1e-9, v) ** a), s = q[0] + q[1] + q[2]; return q.map((v) => v / s); };
const TEMPS = [0.8, 0.9, 1, 1.1, 1.2, 1.3];

// per game: each model's odds at every moment
const perGame = [];
for (const g of games) {
  let feed;
  try { feed = JSON.parse(fs.readFileSync(path.join(HERE, g.feed))); } catch (e) { continue; }
  if (!feed.Plays || !feed.Plays.length) continue;
  const ss = states(feed, g);
  if (!ss.length) continue;
  const odds = {};
  for (const [name, m] of Object.entries(MODELS)) {
    const pre = m.pre(g, feed);
    odds[name] = ss.map((q) => O.prob(pre, q.s, m.o));
  }
  perGame.push({ g, ss, odds });
}

const res = {};
for (const name of Object.keys(MODELS)) {
  let ll = 0, br = 0, n = 0;
  const cal = Array.from({ length: 10 }, () => [0, 0, 0]);
  const byPer = { 1: [0, 0], 2: [0, 0], 3: [0, 0], OT: [0, 0] };
  const closeLL = [0, 0];
  for (const { g, ss, odds } of perGame) {
    ss.forEach((q, i) => {
      const p = odds[name][i], y = g.result, l = nll(p, y);
      ll += l; n++;
      br += [0, 1, 2].reduce((a, k) => a + (p[k] - (k === y ? 1 : 0)) ** 2, 0);
      const per = q.x < 1200 ? 1 : q.x < 2400 ? 2 : q.x < 3600 ? 3 : "OT";
      byPer[per][0] += l; byPer[per][1]++;
      if (q.close) { closeLL[0] += l; closeLL[1]++; }
      for (const [k, hit] of [[0, y === 0], [2, y === 2]]) {      // each side's win chance
        const b = Math.min(9, Math.floor(p[k] * 10));
        cal[b][0]++; cal[b][1] += p[k]; cal[b][2] += hit ? 1 : 0;
      }
    });
  }
  res[name] = { n, ll: ll / n, br: br / n, cal, byPer, close: closeLL[0] / closeLL[1] };
}

// 95% range of a difference in log loss per moment, resampling whole games (seeded, so reruns agree)
let seed = 12345;
const rand = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
function interval(lossA, lossB, counts, reps = 2000) {
  const G = lossA.length, diffs = [];
  for (let r = 0; r < reps; r++) {
    let d = 0, n = 0;
    for (let k = 0; k < G; k++) { const i = Math.floor(rand() * G); d += lossA[i] - lossB[i]; n += counts[i]; }
    diffs.push(d / Math.max(1, n));
  }
  diffs.sort((a, b) => a - b);
  const tot = lossA.reduce((a, v, i) => a + v - lossB[i], 0) / Math.max(1, counts.reduce((a, v) => a + v, 0));
  return { diff: +tot.toFixed(4), lo: +diffs[Math.floor(reps * 0.025)].toFixed(4), hi: +diffs[Math.floor(reps * 0.975)].toFixed(4) };
}
const gameLoss = (name, f = (p) => p, only = () => true) =>
  perGame.map(({ g, ss, odds }) => ss.reduce((a, q, i) => a + (only(q) ? nll(f(odds[name][i]), g.result) : 0), 0));
const counts = (only = () => true) => perGame.map(({ ss }) => ss.filter(only).length);
const allN = counts();
const compare = {};
for (const name of Object.keys(MODELS)) if (name !== APP) compare[`app vs ${name}`] = interval(gameLoss(APP), gameLoss(name), allN);
// the pieces on their own, against the model without them
const NONE = "live model, no goalie or PP tables";
compare["goalie in net vs without"] = interval(gameLoss("+ goalie in net"), gameLoss(NONE), allN);
compare["power-play strengths vs without"] = interval(gameLoss("+ power-play strengths"), gameLoss(NONE), allN);
// power-play strengths matter only during power plays: score those moments alone too
const onPP = (q) => !!q.s.pp, ppN = counts(onPP);
if (ppN.reduce((a, b) => a + b, 0)) compare["power-play strengths vs without, during power plays"] =
  interval(gameLoss("+ power-play strengths", undefined, onPP), gameLoss(NONE, undefined, onPP), ppN);

// puck drop: the odds the app publishes before the game (overtime and shootout included)
const drop = perGame.map(({ g, ss, odds }) => ({ p: odds[APP][0], y: g.result, x: ss[0].x })).filter((d) => d.x === 0);
const puck = { games: drop.length, log_loss: +(drop.reduce((a, d) => a + nll(d.p, d.y), 0) / drop.length).toFixed(4) };
if (baseP) {
  puck.league_average = +(drop.reduce((a, d) => a + nll(baseP, d.y), 0) / drop.length).toFixed(4);
  puck.vs_league_average = interval(drop.map((d) => nll(d.p, d.y)), drop.map((d) => nll(baseP, d.y)), drop.map(() => 1));
}
puck.ties = { predicted: +(drop.reduce((a, d) => a + d.p[1], 0) / drop.length).toFixed(3), actual: +(drop.filter((d) => d.y === 1).length / drop.length).toFixed(3) };

// recalibration: the app's odds^a, renormalised
const recal = Object.fromEntries(TEMPS.map((a) => [a, +(gameLoss(APP, (p) => temp(p, a)).reduce((x, y) => x + y, 0) / res[APP].n).toFixed(4)]));

console.log(`\n== ${season}: ${perGame.length} games, odds every ${STEP / 60} minutes of game time, scored against the final result ==`);
for (const [name, r] of Object.entries(res))
  console.log(`${name.padEnd(36)} ${r.n} moments  log loss ${r.ll.toFixed(4)}  Brier ${r.br.toFixed(4)}  close games ${r.close.toFixed(4)}  ` +
    Object.entries(r.byPer).map(([k, v]) => `${k}: ${(v[0] / Math.max(1, v[1])).toFixed(3)}`).join("  "));
console.log("\ndifferences in log loss per moment (negative = the first is better), 95% range from resampling games:");
for (const [k, v] of Object.entries(compare)) console.log(`  ${k.padEnd(56)} ${v.diff >= 0 ? "+" : ""}${v.diff.toFixed(4)}  [${v.lo.toFixed(4)}, ${v.hi.toFixed(4)}]`);
console.log(`\npuck drop (the published pregame odds, overtime included): ${puck.games} games  log loss ${puck.log_loss}` +
  (baseP ? `  league average ${puck.league_average}  difference ${puck.vs_league_average.diff} [${puck.vs_league_average.lo}, ${puck.vs_league_average.hi}]` : "") +
  `  ties ${(100 * puck.ties.predicted).toFixed(0)}% predicted, ${(100 * puck.ties.actual).toFixed(0)}% actual`);
console.log("\nrecalibration (odds^a): " + Object.entries(recal).map(([a, v]) => `a=${a} ${v.toFixed(4)}`).join("  "));
const r = res[APP];
console.log("\ncalibration of the app's live odds (each side's win chance):");
r.cal.forEach(([c, sp, hit], i) => c && console.log(`  ${String(i * 10).padStart(2)}-${(i + 1) * 10}%  ${String(c).padStart(6)}  predicted ${(100 * sp / c).toFixed(0)}%  actual ${(100 * hit / c).toFixed(0)}%`));
fs.writeFileSync(path.join(HERE, "data", `live-evaluation-${season}.json`), JSON.stringify({
  games: perGame.length, step_seconds: STEP,
  models: Object.fromEntries(Object.entries(res).map(([k, v]) => [k, { moments: v.n, log_loss: +v.ll.toFixed(4), brier: +v.br.toFixed(4), close_games: +v.close.toFixed(4),
    calibration: v.cal.map(([c, sp, hit], i) => ({ range: `${i * 10}-${(i + 1) * 10}%`, n: c, predicted: c ? +(sp / c).toFixed(3) : null, actual: c ? +(hit / c).toFixed(3) : null })) }])),
  differences: compare, puck_drop: puck, recalibration: recal }, null, 1));
