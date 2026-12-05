// node test_livefeed_light.js  — web/livefeed.js, the parts the Scores tab and the Tonight panels lean on:
// a "changes" listener (plays only when the small feed shows something new), the Scores rows' pace, and
// clockOf (the clock a row shows, from either size of feed). Fake clock, fake fetch; no network.
const assert = require("assert");
const LF = require("./web/livefeed.js");

const flush = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)); };
const T0 = Date.parse("2026-12-03T19:00:00Z");

function world() {
  const W = { t: T0, timers: [], seq: 0, calls: [], feeds: {} };
  W.setTimeout = (fn, ms) => { const id = ++W.seq; W.timers.push({ id, at: W.t + Math.max(0, ms || 0), fn }); return id; };
  W.clearTimeout = (id) => { W.timers = W.timers.filter((x) => x.id !== id); };
  W.now = () => W.t;
  W.document = { hidden: false, visibilityState: "visible", addEventListener() {} };
  W.fetch = (url) => {
    W.calls.push(url);
    const v = W.feeds[url.split("/")[3]];
    const f = /detail=full/.test(url) ? v.full : v.light;
    return Promise.resolve({ ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(f)) });
  };
  W.full = () => W.calls.filter((u) => /detail=full/.test(u)).length;
  W.light = () => W.calls.filter((u) => !/detail=full/.test(u)).length;
  W.advance = async (ms) => {
    const end = W.t + ms;
    await flush();
    for (;;) {
      W.timers.sort((a, b) => a.at - b.at || a.id - b.id);
      const next = W.timers[0];
      if (!next || next.at > end) break;
      W.timers.shift(); W.t = next.at; next.fn(); await flush();
    }
    W.t = end; await flush();
  };
  W.LF = LF.create({ fetch: W.fetch, setTimeout: W.setTimeout, clearTimeout: W.clearTimeout, now: W.now, document: W.document,
    console: { error: (e) => { throw e; } } });
  return W;
}
function rec() { const r = (s) => r.log.push(s); r.log = []; r.last = () => r.log[r.log.length - 1]; return r; }

// a Sidearm-shaped game (made-up teams): the full feed has Plays, the small one Game.LastPlays (newest first)
function game(o = {}) {
  const P = o.period || 1, n = o.plays == null ? 20 : o.plays;
  const plays = [];
  for (let i = 0; i < n; i++) plays.push({ Id: String(i), Period: P, ClockSeconds: 30 + i * 10, Type: "Shot", Narrative: "Shot by HOM A. Skater WIDE." });
  if (o.last) plays.push({ Id: "end", Period: P, ClockSeconds: 1200, Type: "Period", Narrative: o.last });
  const G = () => ({
    Date: "12/3/2026", StartTime: "3:00 PM", DateUTC: null, NcaaGameId: "", SidearmGameId: "",
    HasStarted: o.started !== false, IsComplete: !!o.complete, PeriodsRegulation: 3, Period: P,
    ClockSeconds: o.clock == null ? 600 : o.clock, Rules: { PeriodMinutes: 20, OTMinutes: 5, ClockDirection: o.dir || "Up" },
    HomeTeam: { Name: "Home College", Score: o.hs || 0 }, VisitingTeam: { Name: "Away University", Score: o.as || 0 },
  });
  const light = { Game: { ...G(), LastPlays: plays.slice().reverse().slice(0, 3) } };
  return { full: { Game: G(), Plays: plays }, light };
}

(async () => {
  // 1. a "changes" listener (a Tonight panel): no plays before puck drop, one full copy once it starts, then the
  //    small feed until it shows a goal (the full one fetched at once) or the plays are a minute old
  {
    const W = world();
    W.feeds.hill = game({ started: false, plays: 0 });
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03", start: "2026-12-03T20:00:00Z", full: "changes", every: 15000 });
    await W.advance(0);
    assert.strictEqual(W.full(), 0, "before puck drop: the small feed only");
    assert.strictEqual(W.light(), 1);
    assert.strictEqual(a.last().feed, null, "a listener wanting plays is never handed the small feed");
    await W.advance(50 * 60 * 1000);            // to 19:50, ten minutes before the start: still no plays
    assert.strictEqual(W.full(), 0, "before puck drop: no plays however long it waits");
    W.feeds.hill = game({ started: true, plays: 3, clock: 100 });
    await W.advance(30 * 1000);
    assert.ok(W.full() >= 1, "once it's on: a full copy");
    assert.ok(a.last().feed && a.last().feed.Plays, "the listener gets the plays");
    const f0 = W.full(), l0 = W.light();
    await W.advance(30 * 1000);                 // nothing new: the small feed every 15 s, no plays
    assert.strictEqual(W.full(), f0, "nothing changed: no full fetch");
    assert.strictEqual(W.light() - l0, 2, "the small feed every 15 s");
    W.feeds.hill = game({ started: true, plays: 4, clock: 160, hs: 1 });      // a goal
    const seen = a.log.length;
    await W.advance(15 * 1000);
    assert.strictEqual(W.full(), f0 + 1, "the small feed shows a goal: the full feed at once");
    const after = a.log.slice(seen).filter((s) => s.feed);
    assert.ok(after.length && after.every((s) => s.feed.Plays), "only full copies reach the listener");
    assert.strictEqual(a.last().feed.Game.HomeTeam.Score, 1, "the goal is there within one 15 s poll");
    const f1 = W.full();
    await W.advance(60 * 1000);
    assert.strictEqual(W.full(), f1 + 1, "no change for a minute: one full copy (shots, penalties)");
  }

  // 2. a strict listener (a game page) still gets the full feed on every fetch, as before
  {
    const W = world();
    W.feeds.hill = game({ started: true });
    const a = rec(), b = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03", full: "changes", every: 15000 });
    W.LF.subscribe("hill", b, { date: "2026-12-03", id: "page" });
    await W.advance(30 * 1000);
    assert.strictEqual(W.light(), 0, "a page wanting plays: every fetch is full");
    assert.ok(W.full() >= 3);
  }

  // 3. Scores rows: the small feed, every 15 s while a game is on (a goal shows within 15 s), 30 s between periods
  {
    const W = world();
    W.feeds.hill = game({ started: true });
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03", full: false, every: 15000 });
    await W.advance(0);
    await W.advance(60 * 1000);
    assert.strictEqual(W.full(), 0);
    assert.strictEqual(W.light(), 5, "every 15 s while live");
    W.feeds.hill = game({ started: true, last: "Period END." });
    await W.advance(15 * 1000);
    assert.strictEqual(a.last().phase, "intermission");
    const l = W.light();
    await W.advance(60 * 1000);
    assert.strictEqual(W.light() - l, 2, "every 30 s in an intermission");
    assert.ok(/[?&]t=\d+/.test(W.calls[W.calls.length - 1]), "still cache-busted");
  }

  // 5. a "changes" listener's game still ends when it goes quiet, as a strict one's does: tied after overtime
  //    (45 quiet minutes) and a feed that stops updating mid-game (90 minutes). The small and full copies it is
  //    fetched as don't count as changes, and once it's over nothing more is fetched.
  for (const [what, o, by] of [["tied after overtime", { period: 4, hs: 1, as: 1, last: "Period END." }, 50],
                               ["a feed that stops updating", { period: 2, clock: 600 }, 95]]) {
    const W = world();
    W.feeds.hill = game({ started: true, ...o });
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03", full: "changes", every: 15000 });
    await W.advance(by * 60 * 1000);
    assert.strictEqual(a.last().phase, "final", `${what}: over after it goes quiet`);
    const n = W.calls.length;
    await W.advance(30 * 60 * 1000);
    assert.strictEqual(W.calls.length, n, `${what}: no more fetches once it's over`);
  }

  // 6. a feed the scorer has opened but nothing has happened in (HasStarted, 1st period, 0-0, no plays, the clock at
  //    the period's start or unreadable: 6 of "8 live" at 6:25 PM one night) is not started: phase "pre", the copy
  //    handed out says HasStarted false (no clock, no "Live 1st · 20:00 left", no Watch), until a play, a score, the
  //    clock seen moving, or a clock off the period's start 10 minutes past the scheduled start
  {
    const idle = (o = {}) => {
      const x = game({ started: true, plays: 0, ...o, clock: o.clock === undefined ? 1200 : o.clock });
      if (o.clock === null || o.clock === "") for (const f of [x.full, x.light]) f.Game.ClockSeconds = o.clock;
      return x;
    };
    const start = "2026-12-03T20:00:00Z";            // T0 is 19:00: an hour before puck drop
    const watch = (W, full) => { const a = rec(); W.LF.subscribe("hill", a, { date: "2026-12-03", start, full, every: 15000 }); return a; };
    const pre = (s, what) => {
      assert.strictEqual(s.phase, "pre", what + ": phase");
      assert.strictEqual(s.feed && s.feed.Game.HasStarted, false, what + ": handed out as not started");
      assert.strictEqual(LF.clockOf(s.feed), null, what + ": no clock to show");
    };
    for (const [what, o] of [["clock at 20:00", {}], ["clock at 0:00", { clock: 0 }], ["clock unreadable", { clock: null }],
                             ["clock blank", { clock: "" }], ["clock counting down", { dir: "Down" }]]) {
      const W = world();
      W.feeds.hill = idle(o);
      const a = watch(W, false), b = watch(W, "changes");
      await W.advance(0);
      pre(a.last(), what);
      await W.advance(75 * 60 * 1000);               // to 20:15, a quarter hour past the start: the clock never moved
      pre(a.last(), what + " (past the start)");
      assert.strictEqual(W.full(), 0, what + ": no plays asked for before it starts");
      assert.strictEqual(b.last().feed, null, what + ": a panel still has nothing to weigh");
    }
    // a play or a score: on at once, whatever the time
    for (const [what, o] of [["a play", { plays: 1, clock: 1180 }], ["a score", { hs: 1, clock: 900 }]]) {
      const W = world();
      W.feeds.hill = idle();
      const a = watch(W, false);
      await W.advance(30 * 1000);
      pre(a.last(), what + " (before)");
      W.feeds.hill = idle(o);
      await W.advance(6 * 60 * 1000);                // (an hour out: the 5-minute pace)
      assert.strictEqual(a.last().phase, "live", what);
      assert.strictEqual(a.last().feed.Game.HasStarted, true, what);
    }
    {
      const W = world();
      W.feeds.hill = idle({ clock: 1150 });          // one copy off the period's start, an hour early: not yet
      const a = watch(W, false);
      await W.advance(0);
      pre(a.last(), "one early copy with the clock off its start");
      W.feeds.hill = idle({ clock: 1140 });          // the next copy: the clock is running
      await W.advance(6 * 60 * 1000);
      assert.strictEqual(a.last().phase, "live", "the clock seen moving");
      W.feeds.hill = idle({ clock: 1200 });          // and once on, it stays on (a header that jumps back)
      await W.advance(60 * 1000);
      assert.strictEqual(a.last().feed.Game.HasStarted, true, "begun once, begun for good");
    }
    {
      const W = world();
      W.t = Date.parse("2026-12-03T20:11:00Z");      // 11 minutes past the start, the clock off its start
      W.feeds.hill = idle({ clock: 900 });
      const a = watch(W, false);
      await W.advance(0);
      assert.strictEqual(a.last().phase, "live", "past the start + 10 minutes with the clock off its start");
    }
  }

  // 4. clockOf: the clock a row can show, from the header and the newest play
  {
    const C = (o) => LF.clockOf(game(o).light), Cf = (o) => LF.clockOf(game(o).full);
    assert.strictEqual(C({ started: false }), null, "not started: no clock");
    // the header counting up (as its rules say): 5:00 played, the last shot at 3:40
    assert.deepStrictEqual(C({ clock: 300, plays: 20 }), { period: 1, left: 900, ended: false });
    assert.deepStrictEqual(Cf({ clock: 300, plays: 20 }), { period: 1, left: 900, ended: false }, "same from the full feed");
    // 9:50 or 10:10 played, the last play at 3:40: about as close either way, so say no time rather than guess
    assert.deepStrictEqual(C({ clock: 590, plays: 20 }), { period: 1, left: null, ended: false });
    // halfway, either way reads the same
    assert.deepStrictEqual(C({ clock: 600, plays: 58 }), { period: 1, left: 600, ended: false });
    // a header counting down though its rules say up (Williams, Dec 1): 8:00 left, the last play at 11:20
    assert.deepStrictEqual(C({ clock: 480, plays: 70, dir: "Up" }), { period: 1, left: 480, ended: false });
    // the period's end as the newest play: "End", whatever the header says (Utica's sat at 0)
    assert.deepStrictEqual(C({ clock: 0, period: 2, last: "Period END." }), { period: 2, left: 0, ended: true });
    // nothing played yet in this period: only its start can be read
    assert.deepStrictEqual(C({ clock: 0, plays: 0, period: 3 }), { period: 3, left: 1200, ended: false });
    assert.deepStrictEqual(C({ clock: 700, plays: 0, period: 3 }), { period: 3, left: null, ended: false });
    // a header 9:40 ahead of the newest play (it can only be counting up): not trusted
    assert.deepStrictEqual(C({ clock: 1100, plays: 50 }), { period: 1, left: null, ended: false });
  }

  console.log("livefeed light ok");
})().catch((e) => { console.error(e); process.exit(1); });
