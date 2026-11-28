// node test_odds.js — the live odds model against real games.
const assert = require("assert");
const O = require("./web/odds.js");
const near = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) <= tol, `${a} vs ${b}`);
const start = { period: 1, left: 1200, us: 0, them: 0, pp: null, en: { us: false, them: false }, shots: { us: 0, them: 0 }, elapsed: 0, final: false };

// 1. probabilities are a distribution; equal teams are symmetric; playoff games can't tie
let p = O.prob({ us: 2.5, them: 2.5 }, start);
near(p[0] + p[1] + p[2], 1, 1e-9);
near(p[0], p[2], 1e-9);
p = O.prob({ us: 2.5, them: 2.5 }, { ...start, playoff: true });
near(p[1], 0, 1e-12);

// 2. a power play helps the team that has it; a lead late is nearly safe; pulled goalie cuts both ways
const mid = { ...start, period: 3, left: 600, elapsed: 3000 };
const even = O.prob({ us: 2.5, them: 2.5 }, mid)[0];
assert.ok(O.prob({ us: 2.5, them: 2.5 }, { ...mid, pp: { team: "us", left: 120 } })[0] > even);
assert.ok(O.prob({ us: 2.5, them: 2.5 }, { ...mid, pp: { team: "them", left: 120 } })[0] < even);
assert.ok(O.prob({ us: 2.5, them: 2.5 }, { ...mid, us: 1, left: 30, elapsed: 3570 })[0] > 0.95);
const trail = { ...mid, them: 1, left: 90, elapsed: 3510 };
assert.ok(O.prob({ us: 2.5, them: 2.5 }, { ...trail, en: { us: true, them: false } })[1] >
          O.prob({ us: 2.5, them: 2.5 }, trail)[1]);   // pulling the goalie raises the chance of tying

// 3. outshooting your expected pace raises your rate
const pre = { us: 2.5, them: 2.5, usShots: 28, themShots: 28 };
const [a] = O.liveRates(pre, { elapsed: 1200, shots: { us: 18, them: 5 } });
const [b] = O.liveRates(pre, { elapsed: 1200, shots: { us: 9, them: 9 } });
assert.ok(a > b);

// 4. real games replay to their real results and shot totals
const games = [
  ["./games/4840978.feed.json", 3, 2, 39, 25],       // Buffalo State, live feed
  ["./sheets/2026-11-24-elmira.json", 2, 1, 20, 32],  // Elmira, box score (matches the old page's Elmira shots)
  ["./sheets/2026-11-07-nazareth.json", 2, 3, null, null],
];
for (const [f, us, them, su, st] of games) {
  const w = O.walk(require(f), "cortland", pre);
  assert.strictEqual(w.state.us, us, f);
  assert.strictEqual(w.state.them, them, f);
  assert.ok(w.state.final, f + " final");
  if (su != null) { assert.strictEqual(w.state.shots.us, su, f); assert.strictEqual(w.state.shots.them, st, f); }
  near(w.series[w.series.length - 1][1], us > them ? 1 : 0, 1e-9);
  for (const [, q] of w.series) assert.ok(q >= 0 && q <= 1);
}
// Elmira pulled its goalie late, trailing
const el = O.walk(require("./sheets/2026-11-24-elmira.json"), "cortland", pre);
// only the real late pull counts (its 1st-period delayed-penalty pull must not)
assert.deepStrictEqual(el.events.filter((e) => e.kind === "en").map((e) => [e.team, e.x]), [["them", 3486]]);
assert.ok(Math.max(...el.series.filter((q) => q[0] < 1200).map((q) => q[1])) < 0.6);
// partial replay: state at the end of the 2nd period
const mid2 = O.walk(require("./games/4840978.feed.json"), "cortland", pre, { upTo: 2400 });
assert.strictEqual(mid2.state.us + mid2.state.them, 4);   // 1-1 after one, 3-1 after two
assert.ok(!mid2.state.final);
console.log("ok");
