// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
// Fit the live model's in-game settings to real games, and check its calibration.
//   node tools/calibrate.js            -> prints results, writes data/calibration.json
// Games: data/pbp/*.json (every box score in the ratings crawl, converted by pbp.py).
// Each game is replayed from the home team's side; snapshots every 5 minutes (plus the last two
// minutes) are scored against how the game actually ended (win / tie / loss, OT goals count,
// shootouts are ties). Settings are fit on half the games and tested on the other half.
const fs = require("fs"), path = require("path");
const O = require("../web/odds.js");
const ROOT = path.join(__dirname, "..");
const R = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "ratings.json")));

// ---- pre-game rates from ratings.json (same formulas as ratings.py) ----
const [gm, sm] = [R.model.goals, R.model.shots];
const expect = (m, team, opp, hf) => Math.exp(m[0] + (m[2][team] || 0) - (m[3][opp] || 0) + m[1] * hf);
const blended = (team, opp, hf) => Math.exp(R.blend_goal_weight * Math.log(expect(gm, team, opp, hf)) +
  (1 - R.blend_goal_weight) * Math.log(expect(sm, team, opp, hf) * R.shooting_pct));

// ---- snapshots ----
const TIMES = [0, 300, 600, 900, 1200, 1500, 1800, 2100, 2400, 2700, 3000, 3300, 3420, 3540];
const absX = (p) => (p.Period <= 3 ? (p.Period - 1) * 1200 + p.ClockSeconds : 3600 + (p.Period - 4) * 1200 + p.ClockSeconds);
const games = [];
for (const f of fs.readdirSync(path.join(ROOT, "data", "pbp"))) {
  let feed;
  try { feed = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "pbp", f))); } catch (e) { continue; }
  const M = feed.Meta;
  if (!M || !feed.Plays || feed.Plays.length < 40) continue;
  const pre = { us: blended(M.home, M.away, 1), them: blended(M.away, M.home, 0),
                usShots: expect(sm, M.home, M.away, 1), themShots: expect(sm, M.away, M.home, 0) };
  const full = O.walk(feed, null, pre, { side: "HomeTeam" }).state;
  if (!full.final) continue;
  const outcome = full.us > full.them ? 0 : full.us < full.them ? 2 : 1;
  const snaps = [];
  for (const t of TIMES) {
    const w = O.walk(feed, null, null, { side: "HomeTeam", upTo: t });
    const st = w.state;
    if (st.final) break;
    const last = Math.max(0, ...feed.Plays.filter((p) => p.ClockSeconds >= 0 && absX(p) <= t).map(absX));
    st.period = Math.min(3, Math.floor(t / 1200) + 1); st.left = st.period * 1200 - t; st.elapsed = t;
    if (st.pp) { st.pp = { ...st.pp, left: st.pp.left - (t - last) }; if (st.pp.left <= 0) st.pp = null; }
    st.recent = { us: 0, them: 0 };
    for (const [x, tm] of w.shotLog) if (x > t - 600 && x <= t) st.recent[tm]++;
    snaps.push(JSON.parse(JSON.stringify(st)));
  }
  games.push({ date: M.date, home: M.home, away: M.away, pre, outcome, snaps });
}
games.sort((a, b) => (a.date < b.date ? -1 : 1));

// ---- scoring ----
function score(gs, params) {
  let ll = 0, br = 0, n = 0;
  for (const g of gs) for (const st of g.snaps) {
    const p = O.prob(g.pre, st, params);
    ll -= Math.log(Math.max(1e-6, p[g.outcome]));
    br += p.reduce((s, q, i) => s + (q - (i === g.outcome ? 1 : 0)) ** 2, 0);
    n++;
  }
  return { logloss: ll / n, brier: br / n, n };
}

const GRID = {
  pp: [1.6, 1.9, 2.2, 2.6, 3.0, 3.5], sh: [0.15, 0.3, 0.45, 0.6, 0.8],
  shotPrior: [6, 10, 14, 18, 25, 35, 50], shotWeight: [0, 0.3, 0.5, 0.6, 0.8, 1.0, 1.2],
  enFor: [1, 1.3, 1.6, 2, 2.5], enAgainst: [2, 3, 4.5, 6, 8],
  ot3v3: [1, 1.3, 1.6, 2], trail: [0.9, 1, 1.1, 1.2, 1.35, 1.5], lead: [0.7, 0.8, 0.9, 1, 1.1],
  recentWeight: [0, 0.15, 0.3, 0.5], recentPrior: [2, 4, 8],
};
function fit(gs, start) {
  let best = { ...start }, cur = score(gs, best).logloss;
  for (let pass = 0; pass < 3; pass++) {
    let moved = false;
    for (const [k, vals] of Object.entries(GRID)) {
      for (const v of vals) {
        const trial = { ...best, [k]: v }, s = score(gs, trial).logloss;
        if (s < cur - 1e-6) { cur = s; best = trial; moved = true; }
      }
    }
    if (!moved) break;
  }
  return best;
}

// ---- two-fold: fit on half, test on the other half ----
const A = games.filter((_, i) => i % 2 === 0), B = games.filter((_, i) => i % 2 === 1);
const D = { ...O.DEFAULTS };
const fitA = fit(A, D), fitB = fit(B, D);
const outOfSample = {
  defaults: (score(A, D).logloss * A.length + score(B, D).logloss * B.length) / games.length,
  fitted: (score(B, fitA).logloss * B.length + score(A, fitB).logloss * A.length) / games.length,
};
const noShots = { ...D, shotWeight: 0, recentWeight: 0 };
// final settings: a change is kept only if it helps on BOTH halves (so noise in one half can't
// move the model)
function robustFit(start) {
  let best = { ...start }, a = score(A, best).logloss, b = score(B, best).logloss;
  for (let pass = 0; pass < 3; pass++) {
    let moved = false;
    for (const [k, vals] of Object.entries(GRID)) {
      let pick = null;
      for (const v of vals) {
        const trial = { ...best, [k]: v }, ta = score(A, trial).logloss, tb = score(B, trial).logloss;
        if (ta < a - 1e-5 && tb < b - 1e-5 && (!pick || ta + tb < pick.ta + pick.tb)) pick = { v, ta, tb };
      }
      if (pick) { best = { ...best, [k]: pick.v }; a = pick.ta; b = pick.tb; moved = true; }
    }
    if (!moved) break;
  }
  return best;
}
const finalParams = robustFit(D);
const all = { defaults: score(games, D), fitted: score(games, finalParams), pregameOnly: score(games, noShots) };

// ---- calibration table (home win probability, fitted settings) ----
const buckets = Array.from({ length: 10 }, () => ({ p: 0, won: 0, n: 0 }));
for (const g of games) for (const st of g.snaps) {
  const p = O.prob(g.pre, st, finalParams)[0], b = buckets[Math.min(9, Math.floor(p * 10))];
  b.p += p; b.won += g.outcome === 0 ? 1 : 0; b.n++;
}
const table = buckets.map((b, i) => ({ range: `${i * 10}-${i * 10 + 10}%`, n: b.n,
  predicted: b.n ? +(b.p / b.n).toFixed(3) : null, actual: b.n ? +(b.won / b.n).toFixed(3) : null }));

const changed = Object.fromEntries(Object.entries(finalParams).filter(([k, v]) => D[k] !== v).map(([k, v]) => [k, [D[k], v]]));
const out = { games: games.length, snapshots: all.fitted.n, outOfSample, all, params: finalParams, changed, calibration: table,
  fitHalves: { A: fitA, B: fitB }, updated: new Date().toISOString().slice(0, 10) };
fs.writeFileSync(path.join(ROOT, "data", "calibration.json"), JSON.stringify(out, null, 1));
console.log(`${games.length} games, ${all.fitted.n} snapshots`);
console.log(`out of sample log loss: current settings ${outOfSample.defaults.toFixed(4)} -> fitted ${outOfSample.fitted.toFixed(4)}`);
console.log(`all games: pre-game only ${all.pregameOnly.logloss.toFixed(4)}, current ${all.defaults.logloss.toFixed(4)}, fitted ${all.fitted.logloss.toFixed(4)} (Brier ${all.defaults.brier.toFixed(4)} -> ${all.fitted.brier.toFixed(4)})`);
console.log("changed settings:", JSON.stringify(changed));
console.log("half A fit:", JSON.stringify(Object.fromEntries(Object.entries(fitA).filter(([k, v]) => D[k] !== v))));
console.log("half B fit:", JSON.stringify(Object.fromEntries(Object.entries(fitB).filter(([k, v]) => D[k] !== v))));
console.log("calibration (home win %):");
for (const r of table) console.log(`  ${r.range.padEnd(8)} n=${String(r.n).padStart(4)}  predicted ${r.predicted ?? "-"}  actual ${r.actual ?? "-"}`);
