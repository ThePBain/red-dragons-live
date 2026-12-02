// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
// Live-model setting variants vs the app's, scored on every season with play-by-play (like
// tools/evaluate_live.js, every 2 minutes of game time against the final result). Only late-game
// moments are scored (3rd period, last 7 minutes) when testing pulled-goalie settings.
//   node tools/try_live.js
const fs = require("fs"), path = require("path");
const O = require("../web/odds.js");
const HERE = path.join(__dirname, "..");
const STEP = 60;
const VARIANTS = {
  "app now": {},
  "enFor 2.9, enAgainst 3.5 (measured)": { enFor: 2.9, enAgainst: 3.5 },
  "enAgainst 3": { enAgainst: 3 },
  "enAgainst 3.5": { enAgainst: 3.5 },
  "enFor 2.9": { enFor: 2.9 },
};
for (const season of ["2025-26", "2026-27"]) {
  const f = path.join(HERE, "data", `live-eval-${season}.json`);
  if (!fs.existsSync(f)) continue;
  const games = JSON.parse(fs.readFileSync(f));
  const snaps = [];
  for (const g of games) {
    let feed; try { feed = JSON.parse(fs.readFileSync(path.join(HERE, g.feed))); } catch (e) { continue; }
    if (!feed.Plays || feed.Plays.length < 20) continue;
    const full = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff }).state;
    const [fh, fa] = g.final;
    if (!(full.us === fh && full.them === fa) && !(g.so && full.us === full.them)) continue;
    for (let x = 3180; x < 3600; x += STEP) {
      const s = O.walk(feed, null, g.pre, { side: "HomeTeam", playoff: g.playoff, upTo: x }).state;
      if (s.final) break;
      const dt = x - s.elapsed, st = O.tick({ ...s, period: 3, left: 3600 - x, elapsed: x }, dt);
      snaps.push({ pre: g.pre, st, y: g.result, en: !!(s.en && (s.en.us || s.en.them)) });
    }
  }
  const en = snaps.filter((s) => s.en);
  console.log(`\n${season}: ${snaps.length} late moments, ${en.length} with a pulled goalie`);
  for (const [name, v] of Object.entries(VARIANTS)) {
    const o = { ...O.DEFAULTS, ...v };
    const ll = (arr) => arr.reduce((a, s) => a - Math.log(Math.max(1e-6, O.prob(s.pre, s.st, o)[s.y])), 0) / arr.length;
    console.log(`  ${name.padEnd(38)} all late ${ll(snaps).toFixed(4)}   pulled goalie ${ll(en).toFixed(4)}`);
  }
}
