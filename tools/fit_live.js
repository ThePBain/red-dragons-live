// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
// Tune the live model's pace / tie / overtime settings honestly: fit on one season, test on another.
// Pregame inputs come from tools/live_pre.py (ratings from earlier games only).
//   node tools/fit_live.js 2025-26 2026-27     (fit season, test season)
const fs = require("fs"), path = require("path");
const O = require("../web/odds.js");
const HERE = path.join(__dirname, "..");
const [fitSeason, testSeason] = [process.argv[2] || "2025-26", process.argv[3] || "2026-27"];
const STEP = 120;

let skipped = 0;
function snapshots(season) {
  const games = JSON.parse(fs.readFileSync(path.join(HERE, "data", `live-eval-${season}.json`)));
  const out = [];
  for (const g of games) {
    let feed;
    try { feed = JSON.parse(fs.readFileSync(path.join(HERE, g.feed))); } catch (e) { continue; }
    if (!feed.Plays || feed.Plays.length < 20) continue;
    // official result; skip games whose play-by-play doesn't add up to the official score
    const full = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff }).state;
    const [fh, fa] = g.final, otGoal = !g.so && fh !== fa && full.us + full.them === fh + fa;
    if (!(full.us === fh && full.them === fa) && !(g.so && full.us === full.them)) { skipped++; continue; }
    const y = g.result;
    for (let x = 0; x < 3600; x += STEP) {
      const s = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff, upTo: x }).state;
      if (s.final) break;
      const per = Math.floor(x / 1200) + 1, dt = x - s.elapsed;
      const st = O.tick({ ...s, period: per, left: per * 1200 - x, elapsed: x }, dt);
      out.push({ pre: g.pre, st, y, tied: s.us === s.them });
    }
  }
  return out;
}

function score(snaps, o) {
  let ll = 0, br = 0, tp = 0, ta = 0;
  for (const s of snaps) {
    const p = O.prob(s.pre, s.st, o);
    ll -= Math.log(Math.max(1e-6, p[s.y]));
    br += [0, 1, 2].reduce((a, k) => a + (p[k] - (k === s.y ? 1 : 0)) ** 2, 0);
    tp += p[1]; ta += s.y === 1 ? 1 : 0;
  }
  const n = snaps.length;
  return { ll: ll / n, br: br / n, tiePred: tp / n, tieReal: ta / n, n };
}

const fitSnaps = snapshots(fitSeason), testSnaps = snapshots(testSeason);
console.log(`(${skipped} games skipped: play-by-play didn't match the official score)`);
console.log(`fit on ${fitSeason}: ${fitSnaps.length} moments · test on ${testSeason}: ${testSnaps.length} moments`);
const base = O.DEFAULTS;
const show = (label, o) => {
  const a = score(fitSnaps, o), b = score(testSnaps, o);
  console.log(`${label.padEnd(34)} fit ${a.ll.toFixed(4)} (ties ${(100 * a.tiePred).toFixed(1)}/${(100 * a.tieReal).toFixed(1)}%)   test ${b.ll.toFixed(4)} brier ${b.br.toFixed(4)} (ties ${(100 * b.tiePred).toFixed(1)}/${(100 * b.tieReal).toFixed(1)}%)`);
  return [a, b];
};
show("current settings", base);
let best = null;
for (const rateK of [0.8, 0.9, 1.0, 1.1, 1.2])
  for (const drawK of [0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.2, 1.4])
    for (const ot3v3 of [0.5, 1.0, 1.5, 2.0, 3.0]) {
      const o = { ...base, rateK, drawK, ot3v3 };
      const s = score(fitSnaps, o);
      if (!best || s.ll < best.s.ll) best = { o, s };
    }
console.log(`best on ${fitSeason}: rateK ${best.o.rateK}, drawK ${best.o.drawK}, ot3v3 ${best.o.ot3v3}`);
const [, t] = show("fitted settings", best.o);
fs.writeFileSync(path.join(HERE, "data", "live-fit.json"), JSON.stringify({
  fit: fitSeason, test: testSeason, params: { rateK: best.o.rateK, drawK: best.o.drawK, ot3v3: best.o.ot3v3 },
  test_log_loss: +t.ll.toFixed(4), test_log_loss_before: +score(testSnaps, base).ll.toFixed(4), moments: t.n }, null, 1));
