// Honest test of the LIVE odds: replay every game of a past season through web/odds.js and score
// the odds every 2 minutes of game time against how the game ended (overtime counts; a shootout
// leaves it a tie). Settings are the ones the app uses now; they were fitted on other games.
//   node tools/evaluate_live.js 2025-26         (after tools/past_pbp.py and tools/live_pre.py)
const fs = require("fs"), path = require("path");
const O = require("../web/odds.js");
const HERE = path.join(__dirname, "..");
const season = process.argv[2] || "2025-26";
const games = JSON.parse(fs.readFileSync(path.join(HERE, "data", `live-eval-${season}.json`)));

const BASIC = { ...O.DEFAULTS, shotWeight: 0, pp: 1, sh: 1, pp2: 1, enFor: 1, enAgainst: 1, lead: 1, trail: 1 };
const MODELS = { "score and clock only": BASIC, "full live model (app)": O.DEFAULTS };
const STEP = 120;

function stateAt(w, x) { return w; }

function snapshots(feed, g, o) {
  // walk the whole game once to get the result, then walk up to each sample time
  const full = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff });
  const st = full.state;
  const [fh, fa] = g.final;
  if (!(st.us === fh && st.them === fa) && !(g.so && st.us === st.them)) return [];   // incomplete play-by-play
  const y = g.result;
  const end = Math.max(3600, st.elapsed);
  const out = [];
  for (let x = 0; x < Math.min(end, 3600 + 300); x += STEP) {
    if (x >= 3600 && !(st.elapsed > 3600)) break;                        // no overtime played
    const w = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff, upTo: x });
    const s = w.state;
    if (s.final) break;
    // move the clock to x (the walk stops at the last play before x)
    const period = x < 3600 ? Math.floor(x / 1200) + 1 : 4;
    const plen = period <= 3 ? 1200 : (g.playoff ? 1200 : 300);
    const base = period <= 3 ? (period - 1) * 1200 : 3600;
    const dt = x - s.elapsed;
    const ss = { ...s, period, left: plen - (x - base), elapsed: x };
    if (ss.pp) { ss.pp = { ...ss.pp, left: ss.pp.left - dt }; if (ss.pp.left <= 0) ss.pp = null; }
    out.push({ x, p: O.prob(g.pre, ss, o), y, close: Math.abs(s.us - s.them) <= 1 });
  }
  return out;
}

const res = {};
for (const [name, o] of Object.entries(MODELS)) {
  let ll = 0, br = 0, n = 0;
  const cal = Array.from({ length: 10 }, () => [0, 0, 0]);
  const byPer = { 1: [0, 0], 2: [0, 0], 3: [0, 0], OT: [0, 0] };
  const closeLL = [0, 0];
  for (const g of games) {
    let feed;
    try { feed = JSON.parse(fs.readFileSync(path.join(HERE, g.feed))); } catch (e) { continue; }
    if (!feed.Plays || !feed.Plays.length) continue;
    for (const s of snapshots(feed, g, o)) {
      const q = Math.max(1e-6, s.p[s.y]);
      ll -= Math.log(q); n++;
      br += [0, 1, 2].reduce((a, k) => a + (s.p[k] - (k === s.y ? 1 : 0)) ** 2, 0);
      const per = s.x < 1200 ? 1 : s.x < 2400 ? 2 : s.x < 3600 ? 3 : "OT";
      byPer[per][0] -= Math.log(q); byPer[per][1]++;
      if (s.close) { closeLL[0] -= Math.log(q); closeLL[1]++; }
      for (const [k, hit] of [[0, s.y === 0], [2, s.y === 2]]) {      // each side's win chance
        const b = Math.min(9, Math.floor(s.p[k] * 10));
        cal[b][0]++; cal[b][1] += s.p[k]; cal[b][2] += hit ? 1 : 0;
      }
    }
  }
  res[name] = { n, ll: ll / n, br: br / n, cal, byPer, close: closeLL[0] / closeLL[1] };
}

console.log(`\n== ${season}: ${games.length} games, odds every ${STEP / 60} minutes of game time, scored against the final result ==`);
for (const [name, r] of Object.entries(res))
  console.log(`${name.padEnd(24)} ${r.n} moments  log loss ${r.ll.toFixed(4)}  Brier ${r.br.toFixed(4)}  close games ${r.close.toFixed(4)}  ` +
    Object.entries(r.byPer).map(([k, v]) => `${k}: ${(v[0] / Math.max(1, v[1])).toFixed(3)}`).join("  "));
const r = res["full live model (app)"];
console.log("\ncalibration of the app's live odds (each side's win chance):");
r.cal.forEach(([c, sp, hit], i) => c && console.log(`  ${String(i * 10).padStart(2)}-${(i + 1) * 10}%  ${String(c).padStart(6)}  predicted ${(100 * sp / c).toFixed(0)}%  actual ${(100 * hit / c).toFixed(0)}%`));
fs.writeFileSync(path.join(HERE, "data", `live-evaluation-${season}.json`), JSON.stringify(
  Object.fromEntries(Object.entries(res).map(([k, v]) => [k, { moments: v.n, log_loss: +v.ll.toFixed(4), brier: +v.br.toFixed(4), close_games: +v.close.toFixed(4),
    calibration: v.cal.map(([c, sp, hit], i) => ({ range: `${i * 10}-${(i + 1) * 10}%`, n: c, predicted: c ? +(sp / c).toFixed(3) : null, actual: c ? +(hit / c).toFixed(3) : null })) }])), null, 1));
