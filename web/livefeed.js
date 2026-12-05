// Live feeds, shared: every screen that shows a game in progress asks this one object (window.LiveFeed)
// for it, so a school's Sidearm feed is fetched once however many cards, rows and pages show its game.
// A classic script; node tests require() it (test_livefeed.js).
//
//   const off = LiveFeed.subscribe(folder, (s) => draw(s), { date, start, id, full, every, match, tz, feedId });
//   off();                                   // stop listening (the last listener on a folder stops its polling)
//
// What a listener gets (a fresh object each time; never mutate the feed):
//   folder, id      the folder and this game's key (opts.id, or folder|date|start|feedId)
//   feed            the last good copy of THIS game's feed, or null. A failed fetch never blanks it.
//   phase           "pre" | "live" | "intermission" | "final" | null (nothing known yet)
//   status          "loading" (no answer yet) | "ok" | "waiting" (the folder's feed holds another game) | "error"
//   error           null, or { message, since, count } while fetches fail (status "error"; feed is kept)
//   fetchedAt       ms when `feed` arrived; checkedAt: ms of the last answer or failure
//   nextAt          ms of the next fetch; null when stopped (final, page hidden, no listeners)
//   paused          true while the page is hidden
// Listeners are called once soon after subscribing (from the cache if there is one), then after every
// fetch until the game is final. A listener that throws doesn't stop the others.
//
// Options (all optional):
//   date      "YYYY-MM-DD", the game's local date: a feed for another date isn't this game
//   start     ISO UTC puck drop (start_utc): sets the pre-game pace, and tells a doubleheader's games apart
//   doubleheader  true when the caller's data has two games in this folder on this date: only then must the
//             feed's start time agree with `start` (a feed with a wrong start time would hide a lone game)
//   tz        IANA zone of the rink, to read the feed's local start time (else configure({tz}), else a guess:
//             a feed start 3.5 to 6.5 hours behind UTC counts; see startOk)
//   feedId    the feed's NcaaGameId / SidearmGameId when known: decides on its own when both sides have one
//   match     (feed) => bool, the caller's own check (team names); every listener's check must pass
//   id        the caller's game key (a game record id); listeners with the same id share one game state
//   full      false for the small feed without plays (a scoreboard row). If any listener wants plays, the
//             folder's one fetch gets them, and everyone shares it. A listener wanting plays is never handed a
//             copy without them: until a full copy comes (fetched at once) it gets its game's last full copy,
//             or feed null with status "loading".
//             "changes": plays, but only when they say something new (a panel weighing tonight's games): the
//             folder polls the small feed, and fetches the full one at once when the small one shows a
//             change (score, period, started, over), else at most once a minute (shots and penalties).
//             Before puck drop it asks for no plays at all. Its listener is handed full copies only, as above.
//   every     ms, the slowest this listener needs news (a scoreboard row: 15000). A game is fetched at its
//             natural pace (below), but no faster than the quickest-wanting of its listeners: max(pace, the
//             least `every` among them, a listener without one counting as 0). The folder fetches when its
//             soonest game is due.
//
// Pace (natural, before any listener's `every`): 10 s while play is on; 30 s in an intermission (or when nothing has changed for 5 minutes);
// before puck drop 30 s from 20 minutes out, 5 minutes before that (60 s when the start isn't known);
// nothing after the final. Paused while the page is hidden; on return, overdue folders fetch at once.
//
// Doubleheaders: Sidearm's feed holds only the school's current game. Each game is matched by date, start
// time (or feed id), so game 2's listeners wait while game 1 is on, and game 1 ends ("moved on") when
// the folder's feed has shown a fresh game (not started, or fewer plays, or a later date) for 90 s.
// Stale copies: every request carries a cache-busting t= parameter and cache: "no-store"; a copy with
// fewer plays or an earlier period than the one we have is ignored unless it persists 90 s (then it's
// a correction by the scorer).
(function (root) {
  "use strict";
  const SEC = 1000, MIN = 60 * SEC;
  const PACE = { live: 10 * SEC, intermission: 30 * SEC, stalled: 30 * SEC, soon: 30 * SEC, idle: 60 * SEC,
    far: 5 * MIN, error: 30 * SEC };
  const HOLD = 90 * SEC;            // a backwards copy or a different game must persist this long to count
  const FULL_EVERY = MIN;           // a "changes" listener's plays: at least this fresh while the game is on
  const TIMEOUT = 15 * SEC;         // a request that hangs this long counts as failed
  const PERIOD_END = /period end|end of (?:the )?(?:\w+ )*period/i;

  const feedDate = (f) => {
    const [m, d, y] = ((f && f.Game && f.Game.Date) || "").split("/").map(Number);
    return y ? `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}` : "";
  };
  // newest play first: Plays is oldest-first (full feed); Game.LastPlays is newest-first (both feeds)
  const lastPlay = (f) => {
    const p = f.Plays, lp = f.Game && f.Game.LastPlays;
    if (p && p.length) return p[p.length - 1];
    return lp && lp.length ? lp[0] : null;
  };
  const nPlays = (f) => (f.Plays ? f.Plays.length : -1);
  const scores = (f) => [+((f.Game.HomeTeam || {}).Score) || 0, +((f.Game.VisitingTeam || {}).Score) || 0];
  const sig = (f) => { const G = f.Game; return [nPlays(f), G.Period, G.ClockSeconds, scores(f).join("-"), !!G.HasStarted, !!G.IsComplete].join("|"); };
  // what a "changes" listener needs fresh plays for: the score, the period, the start and the end
  const turn = (f) => { const G = f.Game; return [scores(f).join("-"), G.Period, !!G.HasStarted, !!G.IsComplete].join("|"); };

  // The feed's local puck drop in minutes after midnight ("3:00 PM", or DateUTC, which is local time marked Z)
  function feedStartMin(f) {
    const G = f.Game || {};
    const m = /(\d{1,2}):(\d{2})\s*([AP])\.?M/i.exec(G.StartTime || "");
    const u = /T(\d{2}):(\d{2})/.exec(G.DateUTC || "");
    const v = m ? ((+m[1] % 12) + (/p/i.test(m[3]) ? 12 : 0)) * 60 + +m[2] : u ? +u[1] * 60 + +u[2] : null;
    return v === 0 ? null : v;            // midnight is a placeholder, not a start time
  }
  function zoneMin(iso, tz) {
    try {
      const parts = new Intl.DateTimeFormat("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit", hourCycle: "h23" })
        .formatToParts(new Date(iso));
      const v = (t) => +(parts.find((p) => p.type === t) || {}).value;
      const h = v("hour"), mi = v("minute");
      return Number.isFinite(h) && Number.isFinite(mi) ? (h % 24) * 60 + mi : null;
    } catch (e) { return null; }
  }
  // Does the feed's start agree with this game's? With the rink's zone: within 60 minutes. Without it: the
  // feed's local time must sit 3.5 to 6.5 hours behind UTC (the zones the registry's rinks are in), which
  // still tells apart two games 2.5+ hours apart in most cases. Unknown on either side: no objection.
  function startOk(f, start, tz) {
    const fm = feedStartMin(f), t = start ? Date.parse(start) : NaN;
    if (fm == null || !Number.isFinite(t)) return true;
    if (tz) {
      const zm = zoneMin(start, tz);
      if (zm != null) { const d = Math.abs(zm - fm); return Math.min(d, 1440 - d) <= 60; }
    }
    const u = new Date(t), um = u.getUTCHours() * 60 + u.getUTCMinutes();
    const behind = (((um - fm) % 1440) + 1440) % 1440;
    return behind >= 210 && behind <= 390;
  }
  function feedIdOf(f) {
    const G = f.Game || {};
    return String(G.NcaaGameId || G.SidearmGameId || "");
  }

  // A feed that says it has started but shows nothing played: HasStarted, the 1st period, no score, no play, and
  // the clock at the period's start or unreadable (schools' feeds flip HasStarted when the scorer opens the game,
  // often an hour before puck drop). Returns that clock (a number, or null when unreadable) for such a feed,
  // undefined for any other. A clock off the period's start counts too: it is the moving-clock case (see begun).
  function idleClock(f) {
    const G = f && f.Game;
    if (!G || !G.HasStarted || G.IsComplete || (+G.Period || 1) > 1) return undefined;
    const [h, a] = scores(f);
    if (h || a || nPlays(f) > 0 || (G.LastPlays && G.LastPlays.length)) return undefined;
    const c = G.ClockSeconds == null || G.ClockSeconds === "" ? NaN : +G.ClockSeconds;
    return Number.isFinite(c) && c >= 0 ? c : null;
  }
  // Has this game really begun? A play or a score, the clock seen moving between two copies, or a clock off the
  // period's start once it is 10 minutes past the scheduled start (or the start isn't known). Remembered per game
  // (g.begun), so a game that has begun never reads as not started again.
  function begun(g, f, t) {
    if (g.begun) return true;
    const c = idleClock(f);
    if (c === undefined) return (g.begun = !!(f.Game && f.Game.HasStarted));
    const R = f.Game.Rules || {}, plen = (+R.PeriodMinutes || 20) * 60;
    const off = c != null && c !== 0 && c !== plen, was = g.idleClock;
    g.idleClock = c;
    const st = g.start ? Date.parse(g.start) : NaN;
    if (off && ((was != null && was !== c) || !Number.isFinite(st) || t >= st + 10 * MIN)) g.begun = true;
    return g.begun;
  }
  // the copy a listener is handed: as the school sent it, except a game that hasn't begun says so
  const asSeen = (f, on) => (on || !f.Game.HasStarted ? f : { ...f, Game: { ...f.Game, HasStarted: false } });

  // Where a feed's game stands. Sidearm's IsComplete is unreliable (often false on finished games), so the
  // end also shows as: a period end at or past regulation with the scores apart, a shootout's end, a
  // sudden-death goal in overtime, or (light feeds, no plays) the clock at the end of a period.
  function phaseOf(f, quietFor) {
    const G = f && f.Game;
    if (!G) return null;
    if (!G.HasStarted) return "pre";
    if (G.IsComplete) return "final";
    const reg = +G.PeriodsRegulation || 3, P = +G.Period || 1, [h, a] = scores(f), apart = h !== a;
    const last = lastPlay(f);
    let ended = null;
    if (last) {
      ended = PERIOD_END.test(last.Narrative || "");
      const lp = +last.Period || P;
      if (!ended && lp > reg && apart && last.Type === "Goal" && !/shootout/i.test(last.Narrative || "")) return "final";
    } else if (G.Rules && G.ClockSeconds != null) {
      const R = G.Rules, len = (P > reg ? +R.OTMinutes || 5 : +R.PeriodMinutes || 20) * 60;
      ended = /up/i.test(R.ClockDirection || "") ? +G.ClockSeconds >= len : /down/i.test(R.ClockDirection || "") ? +G.ClockSeconds <= 0 : null;
    }
    if (ended) {
      if (P >= reg && apart) return "final";
      if (P >= reg + 2) return "final";                      // the shootout is over
      if (P >= reg && quietFor >= 45 * MIN) return "final";  // tied, and nothing for 45 minutes: no more hockey
      return "intermission";
    }
    if (quietFor >= 90 * MIN) return "final";                // an abandoned feed: stop asking
    return "live";
  }

  // Where a feed's clock stands, from its header and its newest play (either size of feed):
  // {period, left, ended}, or null before the start. left: seconds to play in the period, or null when the
  // header can't be trusted (headers count up on some feeds and down on others, whatever their rules say,
  // and some sit at 0 between periods); ended: the period is over (the newest play is its end).
  // Plays always count up, so the newest play in the period shows which way the header counts.
  function clockOf(f) {
    const G = f && f.Game;
    if (!G || !G.HasStarted) return null;
    const reg = +G.PeriodsRegulation || 3, P = +G.Period || 1, R = G.Rules || {};
    const plen = (P > reg ? +R.OTMinutes || 5 : +R.PeriodMinutes || 20) * 60;
    const last = lastPlay(f), lp = last ? +last.Period || P : null;
    if (last && lp === P && PERIOD_END.test(last.Narrative || "")) return { period: P, left: 0, ended: true };
    const c = G.ClockSeconds == null || G.ClockSeconds === "" ? NaN : +G.ClockSeconds;
    const out = { period: P, left: null, ended: false };
    if (!Number.isFinite(c) || c < 0 || c > plen) return out;
    const at = last && lp === P && last.ClockSeconds != null && +last.ClockSeconds >= 0 ? +last.ClockSeconds : null;
    if (at == null) {                       // nothing played in this period yet: only its start can be read
      if (c === 0 || c === plen) out.left = plen;
      return out;
    }
    const up = c >= at - 5 ? Math.abs(c - at) : Infinity, down = plen - c >= at - 5 ? Math.abs(plen - c - at) : Infinity;
    // can't tell which way it counts (unless both ways read the same: halfway through)
    if (c * 2 !== plen && (up === down || (Math.abs(up - down) < 60 && !(up === Infinity || down === Infinity)))) return out;
    const played = c * 2 === plen ? c : up < down ? c : plen - c;
    if (played - at > 300) return out;      // far ahead of the plays: a header gone wrong
    out.left = Math.max(0, plen - played);
    return out;
  }

  function create(env) {
    env = env || {};
    const doFetch = env.fetch || ((u, o) => root.fetch(u, o));
    const setT = env.setTimeout || ((f, ms) => setTimeout(f, ms)), clearT = env.clearTimeout || ((t) => clearTimeout(t));
    const now = env.now || (() => Date.now());
    const doc = env.document !== undefined ? env.document : (typeof document !== "undefined" ? document : null);
    const log = env.console || (typeof console !== "undefined" ? console : { error() {} });
    const cfg = {
      url: (folder, full) => `https://sidearmstats.com/${folder}/whockey/game.json${full ? "?detail=full" : ""}`,
      bust: true, tz: null,
    };
    const folders = new Map();     // folder -> { subs:Set, games:Map, raw, rawFull, lastTry, timer, inflight, nextAt }
    const hidden = () => !!(doc && (doc.hidden || doc.visibilityState === "hidden"));
    let paused = hidden();

    function folderOf(name) {
      let F = folders.get(name);
      if (!F) folders.set(name, (F = { name, subs: new Set(), games: new Map(), raw: null, rawFull: false, rawAt: 0, lastTry: 0, timer: null, inflight: null, nextAt: null }));
      return F;
    }
    const keyOf = (folder, o) => o.id || [folder, o.date || "", o.start || "", o.feedId || ""].join("|");
    const wantsFull = (g) => [...g.subs].some((s) => s.full);
    const strictFull = (g) => [...g.subs].some((s) => s.full === true);      // plays on every fetch
    // a final game whose copy came from the small feed, now with a listener wanting plays: one full fetch
    const needsFull = (g) => !!(g.feed && !g.feedFull && !g.fullTried && wantsFull(g));
    const active = (F) => [...F.games.values()].filter((g) => g.subs.size && (g.phase !== "final" || needsFull(g)));
    // should the folder's next fetch be the full feed, for this game? Always for a listener wanting plays every
    // time; for "changes" listeners once the game is on and the small feed shows something the last full copy
    // doesn't (or that copy is a minute old); for a final game, once (needsFull)
    function fullDue(g, t) {
      if (!wantsFull(g)) return false;
      if (strictFull(g)) return true;
      if (g.phase === "final") return needsFull(g);
      const f = g.feed;
      if (!f || !f.Game.HasStarted) return false;
      if (!g.fullFeed) return true;
      return turn(f) !== turn(g.fullFeed) || t - (g.fullAt || 0) >= FULL_EVERY;
    }

    // what one listener is told (s: the listener; none for peek). A listener wanting plays never gets a light copy.
    function snapshot(F, g, s) {
      let feed = g.feed, status = g.status, fetchedAt = g.fetchedAt, phase = g.phase;
      if (s && s.full && feed && !g.feedFull) {
        feed = g.fullFeed; fetchedAt = g.fullAt;
        if (!feed) { status = g.status === "error" ? "error" : g.phase === "final" && g.fullTried ? "waiting" : "loading"; if (g.phase !== "final") phase = null; }
      }
      return { folder: F.name, id: g.key, feed, phase, status, error: g.error ? { ...g.error } : null,
        fetchedAt, checkedAt: g.checkedAt, nextAt: g.phase === "final" || paused ? null : F.nextAt, paused };
    }
    function notify(F, g) {
      for (const s of [...g.subs]) {
        if (!s.live) continue;
        try { s.cb(snapshot(F, g, s)); } catch (e) { try { log.error(e); } catch (e2) { /* nothing */ } }
      }
    }

    function matches(g, f) {
      if (!f || !f.Game) return false;
      const fid = feedIdOf(f);
      if (g.feedId && fid) return String(g.feedId) === fid;
      if (g.date && feedDate(f) !== g.date) return false;
      if (g.doubleheader && !startOk(f, g.start, g.tz || cfg.tz)) return false;
      for (const s of g.subs) if (s.match) { try { if (!s.match(f)) return false; } catch (e) { return false; } }
      return true;
    }

    // one copy of the folder's feed, applied to one game (full: the copy has the plays). A light copy isn't
    // applied to a game a listener wants plays for: it keeps its last full copy (or "loading"), and the
    // folder's next fetch, full, goes out at once (see schedule). Returns false when not applied.
    function apply(g, f, t, full) {
      if (!full && strictFull(g)) return false;
      if (!matches(g, f)) {
        g.status = "waiting";
        // the folder has moved on to a fresh game: this one is over (doubleheader game 1). A copy of this same
        // game that stopped matching (its start time edited) has as many plays or more, so it doesn't count.
        const mine = g.feed, fd = feedDate(f);
        const fresh = mine && mine.Game.HasStarted && (!g.date || fd >= g.date) && (!f.Game.HasStarted ||
          (g.date && fd > g.date) || (nPlays(f) >= 0 && nPlays(f) < nPlays(mine)) || (+f.Game.Period || 0) < (+mine.Game.Period || 0));
        if (!fresh) g.otherSince = null;
        else if (t - (g.otherSince = g.otherSince || t) >= HOLD) { g.phase = "final"; g.status = "ok"; }
        if (!g.feed) g.phase = "pre";
        return true;
      }
      g.otherSince = null;
      const prev = g.feed;
      const older = prev && ((nPlays(f) >= 0 && nPlays(prev) >= 0 && nPlays(f) < nPlays(prev)) || (+f.Game.Period || 0) < (+prev.Game.Period || 0) ||
        (prev.Game.HasStarted && !f.Game.HasStarted));
      if (older) {
        g.olderSince = g.olderSince || t;
        if (t - g.olderSince < HOLD) { g.status = "ok"; return true; }   // keep what we have
      }
      g.olderSince = null;
      // has anything changed? Measured against the last copy of the same size ("changes" listeners get both),
      // so a quiet game still reads as quiet and its quiet-time endings (phaseOf) still come
      const s = sig(f), k = full ? "sig" : "sigLight";
      if (s !== g[k]) { g[k] = s; g.changedAt = t; }
      f = asSeen(f, begun(g, f, t));          // opened by the scorer, nothing played yet: still before the start
      g.feed = f; g.fetchedAt = t; g.status = "ok"; g.feedFull = !!full;
      if (full) { g.fullFeed = f; g.fullAt = t; }
      g.phase = phaseOf(f, t - g.changedAt);
      return true;
    }

    // the game's natural pace, then no faster than its listeners need (the least `every`; none counts as 0)
    function paceOf(g, t) {
      let floor = Infinity;
      for (const s of g.subs) floor = Math.min(floor, s.every);
      return Math.max(naturalPace(g, t), floor === Infinity ? 0 : floor);
    }
    function naturalPace(g, t) {
      if (g.phase === "final") return needsFull(g) ? 0 : Infinity;
      let p;
      if (g.phase === "live") p = t - (g.changedAt || t) >= 5 * MIN ? PACE.stalled : PACE.live;
      else if (g.phase === "intermission") p = PACE.intermission;
      else {
        // before puck drop: slow until 20 minutes out (waking then), quick from there; 3 hours past the
        // start with no sign of the game, slow again
        const st = g.start ? Date.parse(g.start) : NaN;
        p = !Number.isFinite(st) ? PACE.idle : st - t > 20 * MIN ? Math.min(PACE.far, st - 20 * MIN - t + SEC)
          : t - st > 3 * 60 * MIN && !g.feed ? PACE.far : PACE.soon;
      }
      return g.status === "error" ? Math.min(p, PACE.error) : p;
    }

    function schedule(F) {
      if (F.timer) { clearT(F.timer); F.timer = null; }
      F.nextAt = null;
      if (paused || F.inflight) return;
      const games = active(F);
      if (!games.length) return;
      const t = now();
      const wantFull = games.some((g) => fullDue(g, t));
      let due = F.lastTry ? F.lastTry + Math.min(...games.map((g) => paceOf(g, t))) : t;
      // someone needs the plays and the last try was the small feed: now (a failed full try keeps the pace)
      if (wantFull && F.lastTry && !F.lastTryFull) due = t;
      if (games.some((g) => g.status === "loading" && !(F.raw && F.rawAt > t - PACE.live))) due = t;  // a new game, nothing recent
      F.nextAt = Math.max(t, due);
      F.timer = setT(() => { F.timer = null; poll(F); }, F.nextAt - t);
    }

    function poll(F) {
      if (F.inflight) return F.inflight;
      if (paused || !active(F).length) { schedule(F); return Promise.resolve(); }
      const t0 = now();
      const full = active(F).some((g) => fullDue(g, t0));
      F.lastTry = t0; F.lastTryFull = full;
      let url = cfg.url(F.name, full);
      if (cfg.bust) url += (url.indexOf("?") >= 0 ? "&" : "?") + "t=" + t0;
      let timer = null;
      const timeout = new Promise((_, no) => { timer = setT(() => no(new Error("timed out")), TIMEOUT); });
      const req = Promise.resolve().then(() => doFetch(url, { cache: "no-store" })).then((r) => {
        if (!r || (r.ok === false)) throw new Error("HTTP " + (r && r.status));
        return r.json();
      }).then((f) => { if (!f || !f.Game) throw new Error("no game in the feed"); return f; });
      let told = [];                  // the games this answer is for (one that turns final is told once more)
      F.inflight = Promise.race([req, timeout]).then((f) => {
        const t = now();
        F.raw = f; F.rawFull = full; F.rawAt = t;
        for (const g of active(F)) {
          if (!apply(g, f, t, full)) continue;         // a light copy for a game wanting plays: wait for the full one
          g.checkedAt = t; g.error = null; told.push(g);
        }
      }, (e) => {
        const t = now();
        for (const g of (told = active(F))) {
          g.checkedAt = t;
          g.error = { message: String((e && e.message) || e), since: g.error ? g.error.since : t, count: g.error ? g.error.count + 1 : 1 };
          g.status = "error";
        }
      }).then(() => {
        clearT(timer);
        F.inflight = null;
        if (full) for (const g of told) if (g.phase === "final" && !g.feedFull) g.fullTried = true;   // asked once: enough
        schedule(F);
        for (const g of told) notify(F, g);
      });
      return F.inflight;
    }

    function subscribe(folder, cb, opts) {
      if (!folder || typeof cb !== "function") return () => {};
      opts = opts || {};
      const F = folderOf(String(folder));
      const key = keyOf(F.name, opts);
      let g = F.games.get(key);
      if (!g) {
        g = { key, date: opts.date || null, start: opts.start || null, feedId: opts.feedId || null, tz: opts.tz || null,
          doubleheader: !!opts.doubleheader, subs: new Set(), feed: null, phase: null, status: "loading", error: null,
          fetchedAt: null, checkedAt: null, sig: null, sigLight: null, changedAt: null, olderSince: null, otherSince: null,
          feedFull: false, fullFeed: null, fullAt: null, fullTried: false };
        F.games.set(key, g);
      }
      const every = +opts.every;
      const s = { cb, match: typeof opts.match === "function" ? opts.match : null, full: opts.full === "changes" ? "changes" : opts.full !== false,
        every: Number.isFinite(every) && every > 0 ? every : 0, live: true };
      g.subs.add(s); F.subs.add(s);
      // a copy fetched moments ago for another game in this folder: use it now rather than wait
      // (a light copy only if nobody on this game wants plays: apply() says so)
      if (g.status === "loading" && F.raw && now() - F.rawAt < PACE.live && apply(g, F.raw, F.rawAt, F.rawFull)) g.checkedAt = F.rawAt;
      if (!F.inflight) schedule(F);
      Promise.resolve().then(() => {
        if (!s.live) return;
        try { cb(snapshot(F, g, s)); } catch (e) { try { log.error(e); } catch (e2) { /* nothing */ } }
      });
      return function unsubscribe() {
        if (!s.live) return;
        s.live = false;
        g.subs.delete(s); F.subs.delete(s);
        if (!F.inflight) schedule(F);       // the last listener gone: the timer stops (the cache stays)
      };
    }

    // the current state, without waiting (null if nobody has asked for this game yet)
    function peek(folder, opts) {
      const F = folders.get(String(folder));
      const g = F && F.games.get(keyOf(F.name, opts || {}));
      return g ? snapshot(F, g) : null;
    }
    // fetch now (pull to refresh); resolves when listeners have been told
    function refresh(folder) {
      const list = folder ? [folders.get(String(folder))].filter(Boolean) : [...folders.values()];
      return Promise.all(list.map((F) => {
        if (F.inflight) return F.inflight;
        if (F.timer) { clearT(F.timer); F.timer = null; }
        return poll(F);
      })).then(() => undefined);
    }
    function configure(o) {
      o = o || {};
      if (typeof o.url === "function") cfg.url = o.url;
      if (o.bust !== undefined) cfg.bust = !!o.bust;
      if (o.tz !== undefined) cfg.tz = o.tz || null;
      return api;
    }
    function onVisibility() {
      const h = hidden();
      if (h === paused) return;
      paused = h;
      for (const F of folders.values()) {
        if (paused) { if (F.timer) { clearT(F.timer); F.timer = null; } F.nextAt = null; } else schedule(F);
      }
    }
    if (doc && typeof doc.addEventListener === "function") doc.addEventListener("visibilitychange", onVisibility);

    const api = { subscribe, peek, refresh, configure, create, phaseOf: (f) => phaseOf(f, 0), feedDate, startOk, clockOf,
      PACE, isPaused: () => paused, _folders: folders };
    return api;
  }

  const LiveFeed = create();
  if (typeof module !== "undefined" && module.exports) module.exports = LiveFeed;
  else root.LiveFeed = LiveFeed;
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this);
