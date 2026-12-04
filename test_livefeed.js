// node test_livefeed.js  — web/livefeed.js: one fetch per folder, a failed fetch keeps the last feed,
// pause while hidden, nothing after the final, doubleheaders told apart, stale copies ignored.
// Runs on a fake clock, a fake fetch and a fake document; no network.
const assert = require("assert");
const LF = require("./web/livefeed.js");

const flush = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)); };
const T0 = Date.parse("2026-12-03T19:00:00Z");   // 2 PM Eastern on game day

// a fake world: clock + timers, documents, and feeds served per folder (a feed object, an Error, or a status number)
function world() {
  const W = { t: T0, timers: [], seq: 0, calls: [], opts: [], feeds: {}, listeners: [] };
  W.setTimeout = (fn, ms) => { const id = ++W.seq; W.timers.push({ id, at: W.t + Math.max(0, ms || 0), fn }); return id; };
  W.clearTimeout = (id) => { W.timers = W.timers.filter((x) => x.id !== id); };
  W.now = () => W.t;
  W.document = {
    hidden: false, visibilityState: "visible",
    addEventListener: (type, fn) => { if (type === "visibilitychange") W.listeners.push(fn); },
  };
  W.hide = (h) => { W.document.hidden = h; W.document.visibilityState = h ? "hidden" : "visible"; W.listeners.forEach((f) => f()); };
  W.fetch = (url, o) => {
    W.calls.push(url); W.opts.push(o);
    if (W.gate) { const g = W.gate; W.gate = null; return g.then(() => W.fetch2(url)); }
    return W.fetch2(url);
  };
  W.fetch2 = (url) => {
    const folder = url.split("/")[3];
    let v = W.feeds[folder];
    if (v && v.both) v = /detail=full/.test(url) ? v.full : v.light;     // the folder serves both sizes, as Sidearm does
    if (v instanceof Error) return Promise.reject(v);
    if (typeof v === "number") return Promise.resolve({ ok: false, status: v, json: async () => ({}) });
    if (v === "hang") return new Promise(() => {});
    return Promise.resolve({ ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(v)) });
  };
  W.count = (folder) => W.calls.filter((u) => u.split("/")[3] === folder).length;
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
  W.errors = [];
  W.LF = LF.create({ fetch: W.fetch, setTimeout: W.setTimeout, clearTimeout: W.clearTimeout, now: W.now, document: W.document,
    console: { error: (e) => W.errors.push(e) } });
  return W;
}
// a listener that keeps everything it was told
function rec() { const r = (s) => r.log.push(s); r.log = []; r.last = () => r.log[r.log.length - 1]; return r; }

// a Sidearm-shaped feed (made-up teams and players)
function feed(o = {}) {
  const n = o.plays == null ? 20 : o.plays, P = o.period || 1;
  const plays = [];
  for (let i = 0; i < n; i++) plays.push({ Period: P, ClockSeconds: 30 + i * 10, Type: "Shot", Narrative: "Shot by HOM A. Skater WIDE." });
  if (o.last) plays.push({ Period: P, ClockSeconds: o.lastClock == null ? 1200 : o.lastClock, Type: o.lastType || "Period", Narrative: o.last });
  const f = {
    Game: {
      Date: o.date || "12/3/2026", StartTime: o.start === undefined ? "3:00 PM" : o.start, DateUTC: null,
      NcaaGameId: o.ncaa || "", SidearmGameId: "", HasStarted: o.started !== false, IsComplete: !!o.complete,
      PeriodsRegulation: 3, Period: P, ClockSeconds: o.clock == null ? 600 : o.clock,
      Rules: { PeriodMinutes: 20, OTMinutes: 5, ClockDirection: "Up" },
      HomeTeam: { Name: o.home || "Home College", Score: o.hs || 0 }, VisitingTeam: { Name: o.away || "Away University", Score: o.as || 0 },
    },
    Plays: plays,
  };
  if (o.light) { delete f.Plays; f.Game.LastPlays = plays.slice().reverse().slice(0, 3); }
  return f;
}
// one game, both sizes: the full feed for ?detail=full, the light one otherwise
const both = (o = {}) => ({ both: true, full: feed(o), light: feed({ ...o, light: true }) });
const kind = (s) => (s.feed ? ("Plays" in s.feed ? "full" : "light") : "none");

(async () => {
  // 0. the module's shape: node gets the default instance; create() makes independent ones
  for (const k of ["subscribe", "peek", "refresh", "configure", "create", "phaseOf", "feedDate"]) assert.strictEqual(typeof LF[k], "function", k);
  assert.strictEqual(LF.feedDate(feed()), "2026-12-03");

  // 1. one fetch per folder, however many listeners (same game, other game key, light rows), cache-busted
  {
    const W = world();
    W.feeds.hill = feed({ started: true });
    W.feeds.vale = feed({ started: true });
    const a = rec(), b = rec(), c = rec(), d = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03", id: "g1" });
    W.LF.subscribe("hill", b, { date: "2026-12-03", id: "g1" });        // a second card for the same game
    W.LF.subscribe("hill", c, { date: "2026-12-03", full: false });     // a scoreboard row (own key, light)
    assert.strictEqual(W.calls.length, 0, "listeners in the same moment share one fetch, started just after");
    let open; W.gate = new Promise((r) => { open = r; });
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 1);
    const e = rec();
    W.LF.subscribe("hill", e, { date: "2026-12-03", id: "g1" });       // joins while the fetch is on its way
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 1, "a listener joining while a fetch is on its way doesn't start another");
    open(); await W.advance(0);
    assert.ok(e.last().feed, "and gets that fetch's answer");
    assert.strictEqual(W.count("hill"), 1);
    assert.ok(/detail=full/.test(W.calls[0]), "a listener wanting plays makes the one fetch a full one");
    assert.ok(/[?&]t=\d+/.test(W.calls[0]), "cache-busting parameter");
    assert.strictEqual(W.opts[0].cache, "no-store");
    for (const r of [a, b, c]) { assert.ok(r.last().feed, "every listener gets the shared feed"); assert.strictEqual(r.last().phase, "live"); assert.strictEqual(r.last().status, "ok"); }
    assert.strictEqual(a.last().nextAt, T0 + 10000, "live: next fetch in 10 s");
    W.LF.subscribe("hill", d, { date: "2026-12-03", id: "g1" });       // a late joiner: served from the cache
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 1);
    assert.ok(d.last().feed && d.last().status === "ok");
    await W.advance(10000);
    assert.strictEqual(W.count("hill"), 2, "one fetch per 10 s while live");
    assert.notStrictEqual(W.calls[0], W.calls[1], "each request has its own cache-buster");
    W.LF.subscribe("vale", rec(), { date: "2026-12-03", full: false });
    await W.advance(0);
    assert.strictEqual(W.count("vale"), 1, "another folder has its own fetch");
    assert.ok(!/detail=full/.test(W.calls[W.calls.length - 1]), "only scoreboard rows: the small feed");
    const v = rec();
    W.LF.subscribe("vale", v, { date: "2026-12-03", id: "vale-game" });   // a game page opens: it needs the plays now
    await W.advance(0);
    assert.strictEqual(W.count("vale"), 2);
    assert.ok(/detail=full/.test(W.calls[W.calls.length - 1]));
    assert.ok(v.last().feed.Plays, "the full feed reaches the page");
    assert.strictEqual(W.count("hill"), 2);
  }

  // 2. a failed fetch keeps the last feed and reports the error; success clears it
  {
    const W = world();
    W.feeds.hill = feed({ started: true, hs: 1 });
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03" });
    await W.advance(0);
    const good = a.last().feed;
    assert.strictEqual(good.Game.HomeTeam.Score, 1);
    W.feeds.hill = new Error("offline");
    await W.advance(10000);
    let s = a.last();
    assert.strictEqual(s.status, "error");
    assert.strictEqual(s.feed, good, "the view keeps the last good feed");
    assert.strictEqual(s.phase, "live");
    assert.deepStrictEqual([s.error.count, s.error.since], [1, T0 + 10000]);
    assert.strictEqual(s.fetchedAt, T0, "fetchedAt is still when the good copy arrived");
    W.feeds.hill = 503;                                                 // a server error is a failure too
    await W.advance(10000);
    s = a.last();
    assert.deepStrictEqual([s.status, s.error.count, s.error.since, s.feed], ["error", 2, T0 + 10000, good]);
    W.feeds.hill = "not json";                                          // no Game in it
    await W.advance(10000);
    assert.strictEqual(a.last().status, "error");
    assert.strictEqual(a.last().feed, good);
    W.feeds.hill = feed({ started: true, hs: 2, plays: 25 });
    await W.advance(10000);
    s = a.last();
    assert.deepStrictEqual([s.status, s.error, s.feed.Game.HomeTeam.Score], ["ok", null, 2]);
    // a hung request counts as failed after 15 s, and polling carries on
    W.feeds.hill = "hang";
    await W.advance(10000 + 15000);
    assert.strictEqual(a.last().status, "error");
    assert.strictEqual(a.last().feed.Game.HomeTeam.Score, 2);
    W.feeds.hill = feed({ started: true, hs: 3, plays: 30 });          // (the retry that's out now hangs too)
    await W.advance(15000);
    assert.strictEqual(a.last().feed.Game.HomeTeam.Score, 3, "the next try after a timeout goes out at once");
    // a listener that throws doesn't stop the others
    const b = rec();
    W.LF.subscribe("hill", () => { throw new Error("bad card"); }, { date: "2026-12-03" });
    W.LF.subscribe("hill", b, { date: "2026-12-03" });
    await W.advance(10000);
    assert.ok(b.log.length >= 2 && b.last().feed);
    assert.ok(W.errors.length >= 1, "the throw is logged");
  }

  // 3. paused while the page is hidden, resumed (at once, when overdue) on return
  {
    const W = world();
    W.feeds.hill = feed({ started: true });
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03" });
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 1);
    W.hide(true);
    assert.strictEqual(W.LF.isPaused(), true);
    assert.strictEqual(W.LF.peek("hill", { date: "2026-12-03" }).nextAt, null);
    await W.advance(5 * 60000);
    assert.strictEqual(W.count("hill"), 1, "no fetches while hidden");
    W.LF.subscribe("hill", rec(), { date: "2026-12-03", id: "other" });   // subscribing while hidden doesn't fetch either
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 1);
    W.hide(false);
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 2, "back on screen: fetch now");
    assert.strictEqual(a.last().paused, false);
    await W.advance(10000);
    assert.strictEqual(W.count("hill"), 3, "and the 10 s pace again");
    // a page that starts hidden waits for the first show
    const W2 = world();
    W2.hide(true);
    W2.LF = LF.create({ fetch: W2.fetch, setTimeout: W2.setTimeout, clearTimeout: W2.clearTimeout, now: W2.now, document: W2.document });
    W2.feeds.hill = feed();
    W2.LF.subscribe("hill", rec(), {});
    await W2.advance(60000);
    assert.strictEqual(W2.count("hill"), 0);
    W2.hide(false);
    await W2.advance(0);
    assert.strictEqual(W2.count("hill"), 1);
  }

  // 4. pace by phase, and nothing after the final
  {
    const W = world();
    W.feeds.hill = feed({ period: 1, last: "End of period." });       // first intermission
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03" });
    await W.advance(0);
    assert.strictEqual(a.last().phase, "intermission");
    await W.advance(20000);
    assert.strictEqual(W.count("hill"), 1, "intermission: slower than 10 s");
    await W.advance(10000);
    assert.strictEqual(W.count("hill"), 2, "intermission: every 30 s");
    W.feeds.hill = feed({ period: 3, hs: 2, as: 1, last: "Period END." });   // regulation over, scores apart: final
    await W.advance(30000);
    assert.strictEqual(a.last().phase, "final");
    assert.strictEqual(a.last().nextAt, null);
    const n = W.count("hill"), told = a.log.length;
    await W.advance(60 * 60000);
    assert.strictEqual(W.count("hill"), n, "no fetches after the final");
    assert.strictEqual(a.log.length, told, "and no more calls");
    assert.strictEqual(W.timers.length, 0, "no timers left");
    const late = rec();                                                 // a new listener gets the final at once, no fetch
    W.LF.subscribe("hill", late, { date: "2026-12-03" });
    await W.advance(0);
    assert.strictEqual(late.last().phase, "final");
    assert.strictEqual(W.count("hill"), n);

    // the phase rules on their own
    const ph = (o) => LF.phaseOf(feed(o));
    assert.strictEqual(ph({ started: false }), "pre");
    assert.strictEqual(ph({ complete: true }), "final");
    assert.strictEqual(ph({ period: 2 }), "live");
    assert.strictEqual(ph({ period: 3, hs: 1, as: 1, last: "End of period." }), "intermission", "tied after regulation: overtime next");
    assert.strictEqual(ph({ period: 4, hs: 2, as: 1, lastType: "Goal", lastClock: 200, last: "GOAL by HOM A. Skater (OVERTIME)" }), "final", "sudden death");
    assert.strictEqual(ph({ period: 5, hs: 3, as: 3, last: "End of period." }), "final", "the shootout is over");
    assert.strictEqual(ph({ period: 5, hs: 4, as: 3, lastType: "Goal", lastClock: -1, last: "Shootout attempt by HOM A. Skater MADE" }), "live", "a shootout goal isn't the end");
    assert.strictEqual(ph({ light: true, plays: 0, period: 2, clock: 1200 }), "intermission", "light feed: the clock at the period's end");
    assert.strictEqual(ph({ light: true, plays: 0, period: 3, clock: 1200, hs: 2, as: 0 }), "final");
    assert.strictEqual(ph({ light: true, plays: 0, period: 2, clock: 300 }), "live");

    // before puck drop: 5 minutes while far off, 30 s from 20 minutes out
    const W2 = world();
    W2.feeds.hill = feed({ started: false });
    const b = rec();
    W2.LF.subscribe("hill", b, { date: "2026-12-03", start: "2026-12-03T21:00:00Z" });   // 2 hours away
    await W2.advance(0);
    assert.strictEqual(b.last().phase, "pre");
    await W2.advance(4 * 60000);
    assert.strictEqual(W2.count("hill"), 1);
    await W2.advance(60000);
    assert.strictEqual(W2.count("hill"), 2, "every 5 minutes when far off");
    W2.t = Date.parse("2026-12-03T20:45:00Z"); await W2.advance(0);
    const m = W2.count("hill");
    await W2.advance(30000);
    assert.strictEqual(W2.count("hill"), m + 1, "every 30 s near puck drop");
  }

  // 5. doubleheaders: two games, one folder; each game only takes its own copy of the feed
  for (const tz of [undefined, "America/New_York"]) {
    const W = world();
    const G1 = { date: "2026-12-03", start: "2026-12-03T17:00:00Z", doubleheader: true, tz };   // 12 PM Eastern
    const G2 = { date: "2026-12-03", start: "2026-12-03T20:00:00Z", doubleheader: true, tz };   // 3 PM Eastern
    W.feeds.hill = feed({ start: "12:00 PM", period: 2, hs: 1, plays: 40 });
    const a = rec(), b = rec();
    W.LF.subscribe("hill", a, G1);
    W.LF.subscribe("hill", b, G2);
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 1, "one fetch for both games");
    assert.deepStrictEqual([a.last().status, a.last().phase, a.last().feed.Game.StartTime], ["ok", "live", "12:00 PM"]);
    assert.deepStrictEqual([b.last().status, b.last().phase, b.last().feed], ["waiting", "pre", null], "game 2 doesn't show game 1's score");
    assert.notStrictEqual(a.last().id, b.last().id);
    // game 1 ends without a clean final (tied after overtime); the folder then shows game 2 before puck drop
    W.feeds.hill = feed({ start: "12:00 PM", period: 4, hs: 2, as: 2, plays: 60, last: "End of period.", lastClock: 300 });
    await W.advance(10000);
    assert.strictEqual(a.last().phase, "intermission");
    const g1final = a.last().feed;
    W.feeds.hill = feed({ start: "3:00 PM", started: false, plays: 0 });
    await W.advance(30000);
    assert.strictEqual(a.last().feed, g1final, "game 1 keeps its own last copy");
    assert.strictEqual(a.last().status, "waiting");
    assert.deepStrictEqual([b.last().status, b.last().phase, b.last().feed.Game.StartTime], ["ok", "pre", "3:00 PM"]);
    await W.advance(90000);
    assert.strictEqual(a.last().phase, "final", "the folder moved on to game 2: game 1 is over");
    const told = a.log.length;
    W.feeds.hill = feed({ start: "3:00 PM", period: 1, as: 1, plays: 5 });
    await W.advance(5 * 60000);                                        // (game 2's pre-game pace: an hour out)
    assert.strictEqual(b.last().phase, "live");
    assert.strictEqual(b.last().feed.Game.VisitingTeam.Score, 1);
    assert.strictEqual(a.log.length, told, "game 1 hears nothing more");
    assert.strictEqual(a.last().feed.Game.HomeTeam.Score, 2);
  }
  // ...and a feed id settles it when both sides have one
  {
    const W = world();
    W.feeds.hill = feed({ ncaa: "501" });
    const a = rec(), b = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03", feedId: "501" });
    W.LF.subscribe("hill", b, { date: "2026-12-03", feedId: "502" });
    await W.advance(0);
    assert.deepStrictEqual([a.last().status, b.last().status], ["ok", "waiting"]);
  }
  // a lone game (not a doubleheader) shows even when the feed's start time is wrong; another date never does
  {
    const W = world();
    W.feeds.hill = feed({ start: "7:00 AM" });
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03", start: "2026-12-03T20:00:00Z" });
    await W.advance(0);
    assert.strictEqual(a.last().status, "ok");
    W.feeds.vale = feed({ date: "12/2/2026" });                         // yesterday's game still in the feed
    const b = rec();
    W.LF.subscribe("vale", b, { date: "2026-12-03" });
    await W.advance(0);
    assert.deepStrictEqual([b.last().status, b.last().feed, b.last().phase], ["waiting", null, "pre"]);
    // the caller's own check (team names) must pass too
    W.feeds.dale = feed();
    const c = rec();
    W.LF.subscribe("dale", c, { date: "2026-12-03", match: (f) => /Somewhere Else/.test(f.Game.HomeTeam.Name) });
    await W.advance(0);
    assert.strictEqual(c.last().status, "waiting");
  }

  // 6. a stale cached copy (fewer plays) is ignored, unless it persists 90 s (a correction)
  {
    const W = world();
    W.feeds.hill = feed({ period: 2, plays: 50, hs: 2 });
    const a = rec();
    W.LF.subscribe("hill", a, { date: "2026-12-03" });
    await W.advance(0);
    W.feeds.hill = feed({ period: 2, plays: 40, hs: 1 });
    await W.advance(10000);
    assert.strictEqual(a.last().feed.Game.HomeTeam.Score, 2, "the older copy doesn't roll the score back");
    assert.strictEqual(a.last().status, "ok");
    await W.advance(80000);
    assert.strictEqual(a.last().feed.Game.HomeTeam.Score, 2);
    await W.advance(10000);
    assert.strictEqual(a.last().feed.Game.HomeTeam.Score, 1, "a copy that persists 90 s is the scorer's correction");
    W.feeds.hill = feed({ period: 1, plays: 60 });                     // an earlier period counts as older too
    await W.advance(10000);
    assert.strictEqual(a.last().feed.Game.Period, 2);
  }

  // 7. unsubscribing: the last listener gone stops the polling; the cache stays for the next one
  {
    const W = world();
    W.feeds.hill = feed({ hs: 4 });
    const a = rec(), b = rec();
    const offA = W.LF.subscribe("hill", a, { date: "2026-12-03" });
    const offB = W.LF.subscribe("hill", b, { date: "2026-12-03" });
    await W.advance(0);
    assert.deepStrictEqual(a.log.map((x) => x.status), ["loading", "ok"], "told once at once, then after the fetch");
    offA();
    await W.advance(10000);
    assert.strictEqual(W.count("hill"), 2, "one listener left: still polling");
    assert.strictEqual(a.log.length, 2, "an unsubscribed listener hears nothing");
    offB(); offB();                                                     // twice is harmless
    await W.advance(5 * 60000);
    assert.strictEqual(W.count("hill"), 2, "nobody listening: no fetches");
    assert.strictEqual(W.timers.length, 0);
    assert.strictEqual(W.LF.peek("hill", { date: "2026-12-03" }).feed.Game.HomeTeam.Score, 4, "peek still has the last feed");
    const c = rec();
    W.LF.subscribe("hill", c, { date: "2026-12-03" });
    await W.advance(0);
    assert.ok(c.log[0].feed, "a new listener sees the cached feed at once");
    // refresh() fetches now and resolves after listeners are told
    const n = W.count("hill");
    await W.LF.refresh("hill");
    assert.strictEqual(W.count("hill"), n + 1);
    // configure(): the app's own feed address (a local preview's ?feed=) and no cache-buster
    W.LF.configure({ url: (folder, full) => `http://localhost/feeds/${folder}.json`, bust: false });
    await W.LF.refresh();
    assert.strictEqual(W.calls[W.calls.length - 1], "http://localhost/feeds/hill.json");
  }

  // 8. a listener's pace floor (`every`): the game's pace is max(natural pace, least `every` among its listeners)
  {
    const W = world();
    W.feeds.hill = both({ period: 2 });                                // live: natural pace 10 s
    const row = rec(), panel = rec(), page = rec();
    const offRow = W.LF.subscribe("hill", row, { date: "2026-12-03", id: "g|row", full: false, every: 60000 });
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 1, "the first fetch still goes out at once");
    assert.strictEqual(row.last().nextAt, T0 + 60000, "a row alone: every 60 s, not 10 s");
    await W.advance(50000);
    assert.strictEqual(W.count("hill"), 1);
    await W.advance(10000);
    assert.strictEqual(W.count("hill"), 2, "the row's 60 s");
    const offPanel = W.LF.subscribe("hill", panel, { date: "2026-12-03", id: "g|around", full: false, every: 30000 });
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 2, "a new game with a fresh copy: served from it");
    assert.ok(panel.last().feed);
    assert.strictEqual(panel.last().nextAt, T0 + 90000, "the folder goes at its quickest game's pace");
    await W.advance(30000);
    assert.strictEqual(W.count("hill"), 3);
    const offPage = W.LF.subscribe("hill", page, { date: "2026-12-03", id: "g" });   // a game page: no floor
    await W.advance(0);
    assert.strictEqual(W.count("hill"), 4, "a page wanting plays: a full fetch at once");
    assert.ok(/detail=full/.test(W.calls[3]));
    await W.advance(10000);
    assert.strictEqual(W.count("hill"), 5, "and the natural 10 s while it's open");
    offPage();
    await W.advance(10000);
    assert.strictEqual(W.count("hill"), 5, "the page gone: back to the panel's 30 s");
    await W.advance(20000);
    assert.strictEqual(W.count("hill"), 6);
    offPanel();
    await W.advance(30000);
    assert.strictEqual(W.count("hill"), 6, "only the row left: 60 s");
    await W.advance(30000);
    assert.strictEqual(W.count("hill"), 7);
    // a floor below the natural pace changes nothing (intermission: 30 s)
    W.feeds.hill = both({ period: 2, last: "End of period." });
    const quick = rec();
    W.LF.subscribe("hill", quick, { date: "2026-12-03", id: "g|q", full: false, every: 5000 });
    await W.advance(0);
    offRow();
    const n = W.count("hill");
    await W.advance(60000);
    assert.strictEqual(quick.last().phase, "intermission");
    assert.ok(W.count("hill") - n <= 2, "no faster than the natural pace");
    // listeners on the SAME game: the least `every` wins, and one without `every` counts as 0
    const W2 = world();
    W2.feeds.hill = both({ period: 2 });
    W2.LF.subscribe("hill", rec(), { date: "2026-12-03", id: "g", full: false, every: 60000 });
    W2.LF.subscribe("hill", rec(), { date: "2026-12-03", id: "g", full: false, every: 30000 });
    await W2.advance(30000);
    assert.strictEqual(W2.count("hill"), 2, "30 s: the least floor among the game's listeners");
    W2.LF.subscribe("hill", rec(), { date: "2026-12-03", id: "g", full: false });
    await W2.advance(10000);
    assert.strictEqual(W2.count("hill"), 3, "a listener without `every`: the natural 10 s");
    // a final still stops everything, floor or not
    W2.feeds.hill = both({ period: 3, hs: 2, as: 1, last: "Period END." });
    await W2.advance(10000);
    const m = W2.count("hill");
    await W2.advance(10 * 60000);
    assert.strictEqual(W2.count("hill"), m);
  }

  // 9. a listener wanting plays is never handed the light copy
  {
    // the repro: a row's light fetch moments ago, then a game page opens
    const W = world();
    W.feeds.vale = both({ period: 2 });
    W.LF.subscribe("vale", rec(), { date: "2026-12-03", id: "row", full: false });
    await W.advance(3000);
    const page = rec();
    W.LF.subscribe("vale", page, { date: "2026-12-03", id: "page" });
    await W.advance(0);
    assert.strictEqual(W.count("vale"), 2, "the full fetch goes out at once");
    assert.ok(/detail=full/.test(W.calls[1]));
    await W.advance(30000);
    assert.deepStrictEqual([...new Set(page.log.map(kind))], ["none", "full"], "the page sees nothing, then the full feed");
    assert.strictEqual(page.log[0].status, "loading");

    // a page that opens while the row's light fetch is on its way
    const W2 = world();
    W2.feeds.vale = both({ period: 2 });
    const row2 = rec(), page2 = rec();
    W2.LF.subscribe("vale", row2, { date: "2026-12-03", id: "row", full: false });
    let open; W2.gate = new Promise((r) => { open = r; });
    await W2.advance(0);
    W2.LF.subscribe("vale", page2, { date: "2026-12-03", id: "page" });
    await W2.advance(0);
    assert.strictEqual(W2.count("vale"), 1);
    open(); await W2.advance(0);
    assert.ok(row2.log.some((x) => kind(x) === "light"), "the row takes the light answer");
    assert.strictEqual(W2.count("vale"), 2, "then the full fetch at once");
    assert.ok(/detail=full/.test(W2.calls[1]));
    assert.ok(!page2.log.some((x) => kind(x) === "light"), "the page never sees it");
    assert.strictEqual(kind(page2.last()), "full");

    // a row and a page sharing one game key: the row's light copy is not handed to the page
    const W3 = world();
    W3.feeds.vale = both({ period: 2 });
    const row3 = rec(), page3 = rec();
    W3.LF.subscribe("vale", row3, { date: "2026-12-03", id: "g", full: false });
    await W3.advance(5000);
    W3.feeds.vale = new Error("offline");
    W3.LF.subscribe("vale", page3, { date: "2026-12-03", id: "g" });
    await W3.advance(0);
    assert.strictEqual(W3.count("vale"), 2, "the full try goes out at once");
    assert.deepStrictEqual([kind(page3.log[0]), page3.log[0].status], ["none", "loading"]);
    assert.ok(!page3.log.some((x) => kind(x) === "light"));
    assert.strictEqual(kind(row3.last()), "light", "the row keeps its copy");
    await W3.advance(9000);
    assert.strictEqual(W3.count("vale"), 2, "a failed full try doesn't retry in a tight loop");
    W3.feeds.vale = both({ period: 2, hs: 1 });
    await W3.advance(1000);
    assert.strictEqual(W3.count("vale"), 3);
    assert.strictEqual(kind(page3.last()), "full");
    assert.strictEqual(kind(row3.last()), "full", "the shared full copy reaches the row too");

    // a game the rows saw end (light final), then a page opens on it: one full fetch, then quiet
    const W4 = world();
    W4.feeds.vale = both({ period: 3, hs: 2, as: 1, last: "Period END." });
    W4.LF.subscribe("vale", rec(), { date: "2026-12-03", id: "g", full: false });
    await W4.advance(0);
    const page4 = rec();
    W4.LF.subscribe("vale", page4, { date: "2026-12-03", id: "g" });
    await W4.advance(60 * 60000);
    assert.strictEqual(W4.count("vale"), 2, "one full fetch for the finished game, no more");
    assert.deepStrictEqual([kind(page4.last()), page4.last().phase], ["full", "final"]);
    assert.ok(!page4.log.some((x) => kind(x) === "light"));
  }

  console.log("livefeed ok");
})().catch((e) => { console.error(e); process.exit(1); });
