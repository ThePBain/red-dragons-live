// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
// Clock mapping and shift stats. Pure functions: used by the page and by test_stats.js (node).
(function (root) {
  "use strict";
  const REG = 1200;

  // ---- clock map: video seconds <-> game time ----
  function makeClock(samples, otLen) {
    otLen = otLen || 300;
    const len = (p) => (p <= 3 ? REG : otLen);
    const start = (p) => (p <= 3 ? (p - 1) * REG : 3 * REG + (p - 4) * otLen);
    const byPeriod = {};
    for (const [t, p, r] of samples) (byPeriod[p] = byPeriod[p] || []).push([t, r]);
    const times = samples.map((s) => s[0]);

    function idx(t) { // last sample index with time <= t
      let lo = 0, hi = times.length - 1, k = -1;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (times[m] <= t) { k = m; lo = m + 1; } else hi = m - 1; }
      return k;
    }
    // Remaining clock at video time t, assuming it ran at 1x toward the next sample.
    function state(t) {
      const k = idx(t);
      if (k < 0) return samples.length ? { p: samples[0][1], r: samples[0][2], live: false } : null;
      const [ts, p, r] = samples[k];
      const nx = samples[k + 1];
      let rem = r, live = t - ts <= 30;
      if (nx && nx[1] === p && nx[2] < r) rem = Math.max(nx[2], r - (t - ts));
      if (!nx || nx[1] !== p) live = live && rem > 0;
      return { p, r: rem, live };
    }
    return {
      len, start,
      periods: Object.keys(byPeriod).map(Number).sort((a, b) => a - b),
      periodSpan(p) { const rows = byPeriod[p]; return rows ? [rows[0][0], rows[rows.length - 1][0]] : null; },
      // absolute game seconds (0 at opening faceoff, 1200 at end of P1 ...). Holds during stoppages/intermission.
      abs(t) { const s = state(t); return s ? start(s.p) + len(s.p) - s.r : 0; },
      gameTime(t) { const s = state(t); return s && { period: s.p, remaining: s.r, elapsed: len(s.p) - s.r, live: s.live }; },
      // video second when the clock reached `elapsed` (feed style) in `period`
      videoTime(period, elapsed) {
        const rows = byPeriod[period];
        if (!rows) return null;
        const target = len(period) - elapsed;
        for (let k = 0; k < rows.length; k++) {
          const [t, r] = rows[k];
          if (r <= target) {
            if (!k) return t;
            const [t0, r0] = rows[k - 1];
            return Math.min(t, t0 + (r0 - target)); // goals stop the clock: run forward from the earlier sample
          }
        }
        return rows[rows.length - 1][0];
      },
    };
  }

  // ---- formatting ----
  const mmss = (s) => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const hms = (s) => { s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600); return `${h}:${String(Math.floor(s % 3600 / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };
  const periodName = (p) => (p <= 3 ? ["1st", "2nd", "3rd"][p - 1] : p === 4 ? "OT" : `${p - 3}OT`);

  function overlap(a0, a1, b0, b1) { return Math.max(0, Math.min(a1, b1) - Math.max(a0, b0)); }

  // Power-play windows in absolute game seconds, from the feed's start/end markers.
  function ppWindows(events, clock) {
    const out = { us: [], them: [] }, open = { us: [], them: [] };
    for (const e of events) {
      if (e.type !== "PP") continue;
      const a = clock.start(e.period) + e.elapsed;
      if (e.edge === "start") open[e.team].push(a);
      else if (open[e.team].length) out[e.team].push([open[e.team].shift(), a]);
    }
    for (const k of ["us", "them"]) for (const a of open[k]) out[k].push([a, a + 120]);
    return out;
  }

  // shifts: [[onVideoSec, offVideoSec|null], ...]; now: playhead, closes an open shift for display.
  function computeStats(shifts, feed, clock, player, now) {
    const closed = shifts.map(([on, off]) => [on, off == null ? Math.max(on, now ?? on) : off]).filter(([on, off]) => off > on);
    const rows = closed.map(([on, off]) => {
      const a0 = clock.abs(on), a1 = clock.abs(off);
      return { on, off, a0, a1, toi: Math.max(0, a1 - a0), period: clock.gameTime(on)?.period };
    });
    const st = {
      shifts: rows.length, toi: 0, byPeriod: {}, ev: 0, pp: 0, pk: 0,
      avg: 0, longest: 0, rows,
      sf: 0, sa: 0, cf: 0, ca: 0, gf: 0, ga: 0, plusMinus: 0, events: [], checks: [],
    };
    for (const r of rows) {
      st.toi += r.toi;
      st.longest = Math.max(st.longest, r.toi);
      // split by period using absolute time
      for (const p of clock.periods) {
        const s = clock.start(p), e = s + clock.len(p), o = overlap(r.a0, r.a1, s, e);
        if (o) st.byPeriod[p] = (st.byPeriod[p] || 0) + o;
      }
    }
    st.avg = rows.length ? st.toi / rows.length : 0;
    if (!feed) { st.ev = st.toi; return st; }

    const pp = ppWindows(feed.events, clock);
    for (const r of rows) {
      const ppo = pp.us.reduce((n, [a, b]) => n + overlap(r.a0, r.a1, a, b), 0);
      const pko = pp.them.reduce((n, [a, b]) => n + overlap(r.a0, r.a1, a, b), 0);
      st.pp += ppo; st.pk += pko; st.ev += Math.max(0, r.toi - ppo - pko);
    }
    const onAt = (vt) => closed.some(([a, b]) => vt >= a && vt <= b);
    const taggedThrough = Math.max(-Infinity, ...shifts.filter((s) => s[1] != null).map((s) => s[1]));
    for (const e of feed.events) {
      if (e.type !== "Shot" && e.type !== "Goal") continue;
      const vt = clock.videoTime(e.period, e.elapsed);
      if (vt == null) continue;
      const on = onAt(vt);
      // only check goals in the part of the game you've tagged through so far
      if (e.type === "Goal" && e.onIce && vt <= taggedThrough + 5) {
        const feedSays = e.onIce.includes(String(player));
        if (feedSays !== on) st.checks.push({ vt, e, feedSays, tagged: on });
      }
      if (!on) continue;
      const mine = e.team === "us";
      const onGoal = e.type === "Goal" || e.result === "saved";
      if (mine) { st.cf++; if (onGoal) st.sf++; } else { st.ca++; if (onGoal) st.sa++; }
      if (e.type === "Goal") {
        if (mine) st.gf++; else st.ga++;
        // +/-: even-strength and short-handed goals count; power-play goals don't
        if (mine && e.strength !== "POWER-PLAY") st.plusMinus++;
        if (!mine && e.strength !== "POWER-PLAY") st.plusMinus--;
      }
      st.events.push({ vt, e });
    }
    return st;
  }

  // ---- possession ----
  // touches: [[startVideoSec, endVideoSec, outcome|null], ...]; outcome is one of OUTCOMES.
  const OUTCOMES = ["pass", "shot", "lost", "dump"];
  const SHOT_WINDOW = [-1.5, 4];   // a feed shot by her this soon after a touch ends = that touch's shot

  function computePossession(touches, shifts, feed, clock, player) {
    const myShots = !feed ? [] : feed.events
      .filter((e) => e.type === "Shot" || e.type === "Goal")
      .filter((e) => e.team === "us" && e.num === String(player))
      .map((e) => ({ e, vt: clock.videoTime(e.period, e.elapsed) }))
      .filter((s) => s.vt != null);
    const inShift = (a, b) => shifts.some(([on, off]) => a >= on - 1 && b <= (off == null ? Infinity : off) + 1);
    const ps = {
      count: 0, time: 0, avg: 0, longest: 0, byPeriod: {}, byOutcome: { pass: 0, shot: 0, lost: 0, dump: 0, none: 0 },
      rows: [], outside: [], shotsNoTouch: [],
    };
    const used = new Set();
    touches.forEach(([a, b, outcome], i) => {
      const len = Math.max(0, b - a);
      let out = outcome || null, auto = false;
      if (!out) {
        const k = myShots.findIndex((s, j) => !used.has(j) && s.vt - b >= SHOT_WINDOW[0] && s.vt - b <= SHOT_WINDOW[1]);
        if (k >= 0) { out = "shot"; auto = true; used.add(k); }
      } else if (out === "shot") {
        const k = myShots.findIndex((s, j) => !used.has(j) && s.vt - b >= SHOT_WINDOW[0] - 2 && s.vt - b <= SHOT_WINDOW[1] + 2);
        if (k >= 0) used.add(k);
      }
      const p = clock.gameTime(a)?.period;
      ps.count++; ps.time += len; ps.longest = Math.max(ps.longest, len);
      if (p) ps.byPeriod[p] = (ps.byPeriod[p] || 0) + len;
      ps.byOutcome[out || "none"]++;
      ps.rows.push({ i, a, b, len, outcome: out, auto, period: p });
      if (shifts.length && !inShift(a, b)) ps.outside.push(i);
    });
    ps.avg = ps.count ? ps.time / ps.count : 0;
    // only flag shots inside closed tagged shifts, i.e. stretches you've already gone through
    const inClosed = (t) => shifts.some(([on, off]) => off != null && t >= on && t <= off);
    ps.shotsNoTouch = myShots.filter((s, j) => !used.has(j) && inClosed(s.vt));
    return ps;
  }

  // ---- faceoffs from the clock ----
  // Lines are set at every faceoff, and the clock tells us exactly when those are: it sits still
  // during a stoppage, then starts running at the drop. Returns
  // [{vt, period, remaining, stopStart}] with vt = the video second the clock started again.
  const MIN_STOPPAGE = 4;     // seconds the clock must sit still to count as a stoppage
  function faceoffs(samples) {
    const out = [];
    let run = null;           // {t0, t1, p, r}; t0 counts from the previous reading, so a
    let prevT = null;         // stoppage full of dropped replay frames still counts as long
    for (const [t, p, r] of samples) {
      if (run && p === run.p && r === run.r) { run.t1 = t; prevT = t; continue; }
      if (run && p === run.p && r < run.r && run.t1 - run.t0 >= MIN_STOPPAGE) {
        out.push({ vt: run.t1 + Math.min(1, t - run.t1), period: p, remaining: run.r, stopStart: run.t0 });
      }
      // across a gap in readings, only the time the clock can't account for was stopped time
      let t0 = t;
      if (prevT != null && run && p === run.p && t - prevT > 2) t0 = t - Math.max(0, (t - prevT) - (run.r - r));
      run = { t0, t1: t, p, r };
      prevT = t;
    }
    return out;
  }

  // Shifts drafted from "is she on for this faceoff?" answers. A shift starts during the
  // stoppage (no clock runs then, so the exact moment doesn't change TOI) and ends at the
  // next stoppage, or after a typical shift length if play kept going (she likely changed on
  // the fly: flagged so you check that end).
  const TYPICAL_SHIFT = 50;   // seconds of game clock
  function draftShifts(fos, answers, clock) {
    const drafts = [];
    fos.forEach((f, i) => {
      if (answers[f.vt] !== true) return;
      const next = fos[i + 1];
      const startAbs = clock.abs(f.vt);
      let end = next && next.period === f.period ? next.stopStart : null;
      let capped = false;
      if (end == null || clock.abs(end) - startAbs > TYPICAL_SHIFT) {
        // run forward to where the clock reaches start + TYPICAL_SHIFT
        const target = clock.len(f.period) - (f.remaining - TYPICAL_SHIFT);
        const vt = clock.videoTime(f.period, Math.min(target, clock.len(f.period)));
        if (vt != null && (end == null || vt < end)) { end = vt; capped = true; }
      }
      if (end != null && end > f.vt) drafts.push({ on: Math.max(f.stopStart, f.vt - 6), off: end, capped, faceoff: f.vt });
    });
    // merge back-to-back drafts (on for consecutive faceoffs with no change in between)
    const merged = [];
    for (const d of drafts) {
      const last = merged[merged.length - 1];
      if (last && !last.capped && d.on <= last.off + 1) { last.off = d.off; last.capped = d.capped; }
      else merged.push({ ...d });
    }
    return merged;
  }

  const api = { makeClock, computeStats, computePossession, faceoffs, draftShifts, OUTCOMES, ppWindows, mmss, hms, periodName };
  if (typeof module !== "undefined") module.exports = api; else root.RinkStats = api;
})(this);
