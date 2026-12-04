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

// 5. a power-play goal on a 5-on-3 ends one penalty, not both (feeds log "End of power play" after the goal)
const synth = (plays, game = {}) => ({ Game: { Period: 1, ClockSeconds: 0, HomeTeam: { Id: "COR", Name: "Cortland" },
  VisitingTeam: { Id: "WIL", Name: "Williams" }, ...game }, Plays: plays,
  Stats: { HomeTeam: { PlayerGroups: { Skaters: { Values: [] } } }, VisitingTeam: { PlayerGroups: { Skaters: { Values: [] } } } } });
const pp53 = O.walk(synth([
  { Period: 1, ClockSeconds: 100, Type: "Penalty", Narrative: "Start of power play for COR." },
  { Period: 1, ClockSeconds: 110, Type: "Penalty", Narrative: "Start of power play for COR." },
  { Period: 1, ClockSeconds: 130, Type: "Goal", Narrative: "GOAL by COR Johnson,Kate, POWER-PLAY.", Player: { Team: "HomeTeam" } },
  { Period: 1, ClockSeconds: 130, Type: "Penalty", Narrative: "End of power play for COR." },
]), "cortland", pre, { side: "HomeTeam" });
assert.ok(pp53.state.pp && pp53.state.pp.team === "us" && !pp53.state.pp.two, "still a 5-on-4 after the goal");

// 6. header clocks: count-down and count-up feeds read the same time played
const down = synth([{ Period: 2, ClockSeconds: 400, Type: "Shot", Narrative: "Shot" }], { Period: 2, ClockSeconds: 790 });
const up = synth([{ Period: 2, ClockSeconds: 400, Type: "Shot", Narrative: "Shot" }], { Period: 2, ClockSeconds: 410 });
assert.strictEqual(O.headerDir(down), "down");
assert.strictEqual(O.headerElapsed(down), 410);
assert.strictEqual(O.headerElapsed(up), 410);
assert.strictEqual(O.headerDir(synth([], { ClockSeconds: 0 })), null);   // pregame: can't tell yet
// mid-period both readings sit near the last play (598): don't decide on that
const midP = synth([{ Period: 1, ClockSeconds: 598, Type: "Shot", Narrative: "Shot" }], { Period: 1, ClockSeconds: 605 });
assert.strictEqual(O.headerDir(midP, 60), null);
assert.strictEqual(O.headerDir(up, 60), "up");
assert.strictEqual(O.headerDir(down, 60), "down");
// and the alerts' odds script uses it (Williams counted down: 299 = 4:59 left)
const { execFileSync } = require("child_process");
const out = JSON.parse(execFileSync("node", ["tools/live_odds.js", JSON.stringify(pre)],
  { input: JSON.stringify(synth([{ Period: 3, ClockSeconds: 1000, Type: "Shot", Narrative: "Shot" }], { Period: 3, ClockSeconds: 120 })) }));
assert.strictEqual(out.period, 3);
const late = O.prob(pre, { ...start, period: 3, left: 120, elapsed: 3480 });
near(out.p[0], late[0], 1e-6);
// a count-down header sitting at 20:00 early in a period is not "the period is over" (Dec 1, 2026 at Williams)
const lead = [{ Period: 2, ClockSeconds: 591, Type: "Goal", Narrative: "Goal by COR Bertrand,Carlen", Player: { Team: "HomeTeam" } },
  { Period: 2, ClockSeconds: 1200, Type: "Period", Narrative: "Period END." }];
const run = (plays, game) => JSON.parse(execFileSync("node", ["tools/live_odds.js", JSON.stringify(pre)], { input: JSON.stringify(synth(plays, game)) }));
let r = run(lead, { Period: 3, ClockSeconds: 1200 });                  // new period, no plays yet
assert.ok(r.p[0] < 0.95 && (3 - r.period) * 1200 + r.left === 1200, `start of the 3rd up 1-0 read as ${JSON.stringify(r)}`);
r = run([...lead, { Period: 3, ClockSeconds: 0, Type: "Period", Narrative: "Period START." },
  { Period: 3, ClockSeconds: 168, Type: "Goal", Narrative: "Goal by WIL Rosenberg,Zoe", Player: { Team: "VisitingTeam" } }],
  { Period: 3, ClockSeconds: 1200 });                                  // header still 20:00 after a goal at 2:48
assert.ok(r.left > 1000, `1-1 early in the 3rd read as ${r.left}s left`);
r = run([...lead, { Period: 3, ClockSeconds: 168, Type: "Shot", Narrative: "Shot" }], { Period: 3, ClockSeconds: 1000 });   // a working countdown
assert.strictEqual(r.left, 1000);

// 7. a pulled goalie on a power play (6-on-4) helps more than either alone; OT power plays count
const late3 = { ...start, period: 3, left: 90, elapsed: 3510, them: 1 };
const ppOnly = O.prob(pre, { ...late3, pp: { team: "us", left: 90 } })[0];
const enOnly = O.prob(pre, { ...late3, en: { us: true, them: false } })[0];
const both = O.prob(pre, { ...late3, pp: { team: "us", left: 90 }, en: { us: true, them: false } })[0];
assert.ok(both > ppOnly && both > enOnly, `6-on-4 ${both} vs PP ${ppOnly} / EN ${enOnly}`);
const otEven = O.prob(pre, { ...start, period: 4, left: 300, elapsed: 3600 });
const otPP = O.prob(pre, { ...start, period: 4, left: 300, elapsed: 3600, pp: { team: "us", left: 120 } });
assert.ok(otPP[0] > otEven[0] && otPP[2] < otEven[2]);
const poEven = O.prob(pre, { ...start, period: 4, left: 1200, elapsed: 3600, playoff: true });
const poPP = O.prob(pre, { ...start, period: 4, left: 1200, elapsed: 3600, playoff: true, pp: { team: "them", left: 120 } });
assert.ok(poPP[0] < poEven[0]);
near(poPP[0] + poPP[2], 1, 1e-9);
// without a pulled goalie or power play nothing changed: equal teams still symmetric
near(O.prob({ us: 2.5, them: 2.5 }, mid)[0], O.prob({ us: 2.5, them: 2.5 }, mid)[2], 1e-9);
console.log("ok");

// 7. check-up fixes (Dec 2026)
{
  // a 5-on-3 becomes a 5-on-4 when the first penalty ends between plays, not even strength
  const w = O.walk(synth([
    { Period: 1, ClockSeconds: 100, Type: "Period", Narrative: "Start of power play for COR." },
    { Period: 1, ClockSeconds: 150, Type: "Period", Narrative: "Start of power play for COR." },
    { Period: 1, ClockSeconds: 200, Type: "Shot", Narrative: "Shot" },
  ]), "cortland", pre, { side: "HomeTeam" });
  assert.ok(w.state.pp.two);
  const later = O.tick(w.state, 21);                    // 221 s: the first penalty (100 + 120) is over
  assert.ok(later.pp && later.pp.team === "us" && !later.pp.two && later.pp.left === 49, JSON.stringify(later.pp));
  // a power play running past the end of regulation counts in overtime
  const endReg = { ...start, period: 3, left: 10, elapsed: 3590, pp: { team: "us", left: 120 } };
  const noPP = O.prob(pre, { ...endReg, pp: { team: "us", left: 5 } })[0];
  assert.ok(O.prob(pre, endReg)[0] > noPP + 0.02, "OT power play ignored");
  // the pulled goalie is back once her team ties it, even if the feed logs her late
  const en = O.walk(synth([
    { Period: 3, ClockSeconds: 1000, Type: "Goal", Narrative: "Goal by WIL X", Player: { Team: "VisitingTeam" } },
    { Period: 3, ClockSeconds: 1100, Type: "Sub", Narrative: "EMPTY NET at goalie for COR." },
    { Period: 3, ClockSeconds: 1150, Type: "Goal", Narrative: "Goal by COR Y", Player: { Team: "HomeTeam" } },
  ]), "cortland", pre, { side: "HomeTeam" });
  assert.strictEqual(en.state.en.us, false);
  // a major (when the feed says so) runs 5 minutes and a goal doesn't end it
  const maj = O.walk(synth([
    { Period: 1, ClockSeconds: 100, Type: "Penalty", Narrative: "Penalty on Smith, Ann WIL 5 minutes for Checking." },
    { Period: 1, ClockSeconds: 100, Type: "Period", Narrative: "Start of power play for COR." },
    { Period: 1, ClockSeconds: 160, Type: "Goal", Narrative: "Goal by COR X (POWER-PLAY)", Player: { Team: "HomeTeam" } },
  ]), "cortland", pre, { side: "HomeTeam" });
  assert.ok(maj.state.pp && maj.state.pp.left === 240, JSON.stringify(maj.state.pp));
  // some feeds put the power play in the penalty's own play: the penalty is still a penalty, and its length
  // still sets the power play's (a major here: 5 minutes, not the 2 a bare "Start of power play" gets)
  const one = O.walk(synth([
    { Period: 1, ClockSeconds: 100, Type: "Penalty", Narrative: "Penalty on WIL Smith,Ann for Checking (5 min). Start of power play for COR.", Player: { Team: "VisitingTeam", UniformNumber: "7" } },
    { Period: 1, ClockSeconds: 160, Type: "Goal", Narrative: "Goal by COR X (POWER-PLAY)", Player: { Team: "HomeTeam" } },
  ]), "cortland", pre, { side: "HomeTeam" });
  assert.deepStrictEqual(one.events.filter((e) => e.kind !== "goal").map((e) => [e.kind, e.team]), [["penalty", "them"], ["pp", "us"]]);
  assert.ok(one.state.pp && one.state.pp.left === 240, JSON.stringify(one.state.pp));
  // a Penalty play that only ends a power play is no penalty
  const end = O.walk(synth([
    { Period: 1, ClockSeconds: 100, Type: "Penalty", Narrative: "Penalty on WIL Smith,Ann for Tripping (2 min). Start of power play for COR.", Player: { Team: "VisitingTeam" } },
    { Period: 1, ClockSeconds: 150, Type: "Penalty", Narrative: "End of power play for COR." },
  ]), "cortland", pre, { side: "HomeTeam" });
  assert.strictEqual(end.events.filter((e) => e.kind === "penalty").length, 1);
  assert.strictEqual(end.state.pp, null);
  console.log("ok check-up fixes");
}

// 8. O.sideOf: which side of a feed is the app's perspective team, by id, name or short code, exact and
// case-insensitive, the same from home or away. New tests pass the side to walk(), not a name.
{
  const persp = { id: "cortland", name: "Cortland", short: "COR" };
  const fs = require("fs");
  const saved = ["./games/4840978.feed.json", ...fs.readdirSync("./sheets").filter((f) => f.endsWith(".json")).map((f) => "./sheets/" + f)];
  for (const f of saved) {             // every saved game: the same side the old substring test finds
    const feed = require(f);
    assert.ok(O.sideOf(feed, persp), f);
    assert.strictEqual(O.sideOf(feed, persp), O.side(feed, "cortland"), f);
  }
  // the same game seen from the other bench: home and visitors swapped, every play and stat line with them
  const flip = (feed) => {
    const sw = (t) => (t === "HomeTeam" ? "VisitingTeam" : t === "VisitingTeam" ? "HomeTeam" : t);
    return { ...feed, Game: { ...feed.Game, HomeTeam: feed.Game.VisitingTeam, VisitingTeam: feed.Game.HomeTeam },
      Plays: (feed.Plays || []).map((p) => (p.Player ? { ...p, Player: { ...p.Player, Team: sw(p.Player.Team) } } : p)),
      Stats: feed.Stats ? { HomeTeam: feed.Stats.VisitingTeam, VisitingTeam: feed.Stats.HomeTeam } : feed.Stats };
  };
  for (const f of ["./games/4840978.feed.json", "./sheets/2026-11-24-elmira.json"]) {
    const a = require(f), b = flip(a);
    const sa = O.sideOf(a, persp), sb = O.sideOf(b, persp);
    assert.ok(sa && sb && sa !== sb, `${f}: ${sa} / ${sb}`);
    const other = (s) => (s === "HomeTeam" ? "VisitingTeam" : "HomeTeam");
    assert.strictEqual(O.sideOf(a, { id: "x", name: a.Game[other(sa)].Name, short: null }), other(sa), f);   // the opponent, by name
    const wa = O.walk(a, null, pre, { side: sa }), wb = O.walk(b, null, pre, { side: sb });
    assert.deepStrictEqual([wb.state.us, wb.state.them, wb.state.shots], [wa.state.us, wa.state.them, wa.state.shots], f);
    assert.deepStrictEqual(wb.series, wa.series, f + " series");
    assert.deepStrictEqual(wb.abbr, wa.abbr, f + " abbr");
  }
  const g = (home, away) => ({ Game: { HomeTeam: home, VisitingTeam: away } });
  const wil = { Id: "WIL", Name: "Williams" };
  assert.strictEqual(O.sideOf(g({ Id: "COR", Name: "SUNY Cortland" }, wil), persp), "HomeTeam");      // by its code
  assert.strictEqual(O.sideOf(g(wil, { Name: "CORTLAND" }), persp), "VisitingTeam");                  // any case
  assert.strictEqual(O.sideOf(g(wil, { Name: " Cortland " }), persp), "VisitingTeam");                // stray spaces
  assert.strictEqual(O.sideOf(g({ Name: "SUNY Cortland" }, wil), persp), null);                       // whole names only
  assert.strictEqual(O.sideOf(g({ Name: "SUNY Cortland" }, wil), { ...persp, aliases: ["suny cortland"] }), "HomeTeam");
  assert.strictEqual(O.side(g({ Name: "SUNY Cortland" }, wil), "cortland"), "HomeTeam");             // side() unchanged
  assert.strictEqual(O.sideOf(g({ Id: "COR", Name: "Cortland" }, { Id: "COR", Name: "Corning" }), persp), null);   // both: can't tell
  assert.strictEqual(O.sideOf(g({ Id: "", Name: "" }, wil), { id: "", name: "", short: null }), null);   // blanks match nothing
  assert.strictEqual(O.sideOf(g(wil, wil), null), null);
  assert.strictEqual(O.sideOf({}, persp), null);
  assert.strictEqual(O.sideOf(null, persp), null);
  console.log("ok sideOf");
}

// 9. setTeamColor (web/app.js): a team's colors as custom properties on an element; bad values put the theme's back.
// app.js is browser code, so the function is read out of it and run against a stand-in element.
{
  const src = require("fs").readFileSync("./web/app.js", "utf8");
  const m = /\nfunction setTeamColor\([\s\S]*?\n}\n/.exec(src);
  assert.ok(m, "setTeamColor not found in web/app.js");
  const setTeamColor = new Function(m[0] + "\nreturn setTeamColor;")();
  const props = {};
  const el = { style: { setProperty: (k, v) => { props[k] = v; }, removeProperty: (k) => { delete props[k]; } } };
  assert.deepStrictEqual(setTeamColor(el, { text: "#1F5C99", mark: "#1F5C99", soft: "#1F5C991a", on: "#FFFFFF" }),
    { "--team": "#1F5C99", "--team-mark": "#1F5C99", "--team-soft": "#1F5C991a", "--on-team": "#FFFFFF" });
  assert.deepStrictEqual(props, { "--team": "#1F5C99", "--team-mark": "#1F5C99", "--team-soft": "#1F5C991a", "--on-team": "#FFFFFF" });
  setTeamColor(el, { text: "red; background:url(x)", soft: null });      // not a color: the theme's value again
  assert.deepStrictEqual(props, { "--team-mark": "#1F5C99", "--on-team": "#FFFFFF" });
  setTeamColor(el, {});                                                   // nothing given: nothing changes
  assert.deepStrictEqual(props, { "--team-mark": "#1F5C99", "--on-team": "#FFFFFF" });
  assert.deepStrictEqual(setTeamColor(null, { text: "#000000" }), {});
  console.log("ok setTeamColor");
}
