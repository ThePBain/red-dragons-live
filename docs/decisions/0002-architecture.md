# 0002. Evolve the static core one piece at a time

- **Status:** Proposed - development of round 1 started Dec 3, 2026 on this basis
- **Date:** 2026-12-03

## Context

Today the app is a Python pipeline (`update.py`, `export_site.py`, `ratings.py` and friends) that
builds static JSON files, plus a build-free front end in `web/`, served from GitHub Pages. That core
works: the model is tested out of sample (MODEL.md), though some headline results were partly
tuned on the same season and are being relabelled; the screens have tests, and people use it every
game day.

It also has known breaking points on the way to "every team" (the Dec 3, 2026 plan, sections 1.3 and
7.1): GitHub's scheduled runs have stopped firing reliably, goal alerts follow one game at a time,
the push table design doesn't scale, a Mac is still part of production, and a lot of code assumes
one team, one league, one sport.

The plan asked for three full architecture proposals and had them judged on three lenses:
engineering quality, how sustainable it is for one part-time developer, and product and business
sense.

1. **Evolve the static core.** Keep pre-built JSON on a CDN. Add a small backend only for what truly
   needs a server: live game state for alerts, and user-owned state (devices, follows, later passes).
   Port proven code with tests, don't rewrite it. Judged the best engineering.
2. **Platform backend.** A Postgres-centred platform with server rendering at the edge, a batch
   machine, a job queue and error tracking, all before launch. Judged strongest on identity and
   safety details, weakest on cost and risk.
3. **Prove it first (lean).** Change only what users need in season, add IDs at the export boundary,
   keep the front end build-free, and upgrade only when a measured trigger fires. Judged best for a
   solo developer and for the business.

## Decision

Evolve the static core with the **strangler pattern**: new parts grow around the old app and replace
it piece by piece, and the live app never breaks along the way.

- **Keep** the Python pipeline and the static JSON it produces. Slow-changing data (schedules,
  results, ratings, standings, projections) stays pre-built and served from a CDN.
- **Replace one piece at a time.** Each replacement is checked with a parity test (the new code gives
  the same answers as the old on saved data) and, for anything that sends alerts, runs in shadow mode
  (logging next to the old code, invisible to users) before it takes over.
- **Upgrade only on measured triggers,** listed in the Dec 3, 2026 plan (section 10.4). Examples:
  - the alert worker moves to one edge object per game only above 2,000 alert devices, or p95 alert
    delay over 60 s two weekends running, or more than 40 games followed at once;
  - data moves out of git into object storage only with a third competition, over 500 MB tracked, or
    repeated publish conflicts;
  - the front end gets a build step (Vite, TypeScript, Preact) only when path URLs or SEO are needed
    for a new competition, there are more than 15 scripts, global-name collisions cause two
    production bugs, or a second contributor joins, and only if the April demand gate (G1)
    passed. ES modules and `@ts-check` are scheduled for
    April regardless, since they need no build step.
- **Borrow the good parts of the platform proposal** that are cheap: a real identity crosswalk (stable
  IDs, scoped aliases, a queue for names that can't be matched), device secrets instead of anonymous
  sign-in, database tests, and AI tools working on staging data only.
- **No build-system change, framework or alert cutover between early January and Mar 28.** That is
  when the only working product is in use and the demand test runs.

## Consequences

- Users see small, steady improvements instead of a big switch-over, and there's always a working
  app to fall back to.
- Some old code (for example the merge logic in `update.py`, the separate standings code) lives
  alongside its replacement for a while. Each replacement has to name the old code it retires so the
  old code actually gets deleted.
- Parity tests and shadow runs add work to every port. That's the price of never breaking the live
  app.
- The trigger list has to be measured, not guessed: usage pings, alert latency logs and repo size
  checks are part of the work.
- An Apr 15, 2027 checkpoint can fall back to "platform-lite" (keep the clock, team registry, follows
  and worker; ES modules only; no Vite until 2028) without wasting anything built before it.

## Alternatives considered

- **Platform rebuild (proposal 2's core).** About 600-660 hours, roughly 20 hours a week all summer,
  ending in a big-bang cutover just before the season, with too many vendors for one person to run,
  and all of it built before anyone knows whether fans of other teams want the app. Its identity and
  safety ideas were kept; the rebuild wasn't.
- **Lean only (proposal 3 on its own).** Its sequencing is kept here: it was judged best for a solo
  developer and for the business. On its own, though, it leaves the known breaking points in place
  and doesn't make "nothing specific to one team, league or sport" something a check can enforce.
  Two of its specific moves were also rejected: moving the web address before the name is cleared
  (0001, 0004), and a real-money price test in February before the data terms and payment path are
  ready (0005).
- **Spend the whole offseason on the platform regardless of demand.** About 200+ hours of
  infrastructure for what may be a few hundred users. Instead the offseason is split into a must-do
  list and a list that runs only if the April demand gate passes.

## Revisit when

- Any upgrade trigger in the plan's section 10.4 fires: that piece upgrades, and gets its own record
  if it adds a vendor or changes the shape of the system.
- The Apr 15, 2027 checkpoint: if the live worker hasn't held parity, a data source blocks server
  polling, or summer hours are lower than planned, take the platform-lite fallback above.
- A second contributor joins, which changes the "one part-time developer" assumption behind the
  judging.
