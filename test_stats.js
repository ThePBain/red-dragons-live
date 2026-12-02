// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
// node test_stats.js  — checks the page's clock + stats math against the real Buffalo State data.
const assert = require("assert");
const { execSync } = require("child_process");
const S = require("./web/stats.js");
const cm = require("./games/4840978/clockmap.json");
const feed = JSON.parse(execSync(`python3 -c "import json,server;print(json.dumps(server.feed_events(json.load(open('games/4840978.feed.json')))))"`, { cwd: __dirname }));
const clock = S.makeClock(cm.samples, cm.ot_len);

// 1. JS clock agrees with the Python one on the goals (0:32:19, 0:33:47, 1:07:51, 1:10:43, 2:10:51)
const goals = feed.events.filter((e) => e.type === "Goal");
assert.deepStrictEqual(goals.map((g) => S.hms(clock.videoTime(g.period, g.elapsed))),
  ["0:32:19", "0:33:47", "1:07:51", "1:10:43", "2:10:51"]);

// 2. abs/gameTime round trip
const t = clock.videoTime(2, 529);
assert.strictEqual(clock.gameTime(t).period, 2);
assert.ok(Math.abs(clock.gameTime(t).elapsed - 529) <= 1);
assert.ok(Math.abs(clock.abs(t) - (1200 + 529)) <= 1);

// 3. a shift covering goal 2 for a player the feed lists on ice -> no check flag, +1
const g2 = clock.videoTime(1, 909);
let st = S.computeStats([[g2 - 30, g2 + 5]], feed, clock, "28", g2 + 5);
assert.strictEqual(st.gf, 1);
assert.strictEqual(st.plusMinus, 1);
assert.ok(st.toi > 0 && st.toi <= 35, st.toi);
// later goals (#28 on ice for 3 more) are past what has been tagged, so not flagged yet
assert.deepStrictEqual(st.checks, []);

// 4. PP goal doesn't count for +/-, and TOI during our PP lands in pp
const g3 = clock.videoTime(2, 424);
st = S.computeStats([[g3 - 20, g3 + 2]], feed, clock, "27", g3 + 2);
assert.strictEqual(st.gf, 1);
assert.strictEqual(st.plusMinus, 0);
assert.ok(st.pp > 0 && st.ev === 0, JSON.stringify([st.pp, st.ev]));

// 5. shift through intermission counts no extra time
const [, p1end] = clock.periodSpan(1), [p2start] = clock.periodSpan(2);
st = S.computeStats([[p1end - 10, p2start + 10]], feed, clock, "10", 0);
assert.ok(st.toi < 60, st.toi);
// 6. possession: #10's one shot attempt (P3 10:41 left) auto-labels the touch before it
const shot = clock.videoTime(3, 1200 - 641);
const shifts10 = [[shot - 40, shot + 20]];
let ps = S.computePossession([[shot - 3, shot - 1, null], [shot - 20, shot - 18, "pass"], [shot + 60, shot + 61, null]], shifts10, feed, clock, "10");
assert.strictEqual(ps.count, 3);
assert.strictEqual(ps.byOutcome.shot, 1);
assert.ok(ps.rows[0].auto);
assert.strictEqual(ps.byOutcome.pass, 1);
assert.deepStrictEqual(ps.outside, [2]);            // touch after her shift ended
assert.strictEqual(ps.shotsNoTouch.length, 0);
assert.ok(Math.abs(ps.time - 5) < 1e-9);
// no touch before the shot -> flagged
ps = S.computePossession([], shifts10, feed, clock, "10");
assert.strictEqual(ps.shotsNoTouch.length, 1);
// 7. faceoffs from the clock: every logged faceoff the replay covers is found (opening one predates it)
const fos = S.faceoffs(cm.samples);
const logged = require("./games/4840978.feed.json").Plays.filter((p) => p.Type === "Faceoff");
const missed = logged.filter((p) => !fos.some((f) => f.period === p.Period && Math.abs(f.remaining - (1200 - p.ClockSeconds)) <= 3));
assert.deepStrictEqual(missed.map((p) => `${p.Period}:${p.ClockSeconds}`), ["1:0"]);
assert.ok(fos.length <= logged.length + 8, fos.length);
// 8. drafts: "on" for one faceoff -> one shift starting in that stoppage, ending at the next
//    stoppage or after a typical shift (flagged); consecutive "on" with no gap -> merged
const i = fos.findIndex((f) => f.period === 2);
const ans = { [fos[i].vt]: true };
let d = S.draftShifts(fos, ans, clock);
assert.strictEqual(d.length, 1);
assert.ok(d[0].on <= fos[i].vt && d[0].on >= fos[i].stopStart);
assert.ok(clock.abs(d[0].off) - clock.abs(fos[i].vt) <= 52);  // typical shift cap (50 s) + slack
ans[fos[i + 1].vt] = true;
d = S.draftShifts(fos, ans, clock);
assert.ok(d.length === 1 || d.length === 2);
console.log("ok");
