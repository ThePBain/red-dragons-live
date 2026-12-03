# 0003. Hosting and scheduling: Cloudflare, a small worker, Supabase, a dead-man monitor

- **Status:** Proposed - the about-$5/month budget was approved Dec 3, 2026; vendor choices await approval
- **Date:** 2026-12-03

## Context

Everything runs on GitHub today (RUNBOOK.md): the site is on GitHub Pages, and GitHub Actions runs
the season update, the goal alerts (every 15 minutes), the health check and the database backup on
schedules. A Mac runs the same jobs as a backup and publishes after edits.

Three problems:

- **GitHub's scheduled runs have stopped firing reliably.** Goal alerts that depend on a schedule
  that doesn't fire are worse than no alerts, and the Mac backup only works while the Mac is awake.
- **GitHub Pages isn't allowed for what's coming.** Its terms say Pages is not for "commercial
  software as a service" (https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits),
  and the Actions terms discourage using it as a serverless backend. Any paid feature (0005) has to
  live somewhere else first.
- **Alerts follow one game in a 6-hour job.** Following every game someone follows needs something
  that is always on during games.

User data (scorer data, push subscriptions, and later follows and passes) is already in a Supabase
database, with a nightly backup.

## Decision

- **Leave GitHub Pages before charging anything.** The new address (0004) is served from
  **Cloudflare** static hosting. The old address stays on GitHub Pages as a doorway (0004), which is
  free and not commercial.
- **The clock moves to a Cloudflare Cron Worker** (free plan, up to 5 schedules). It starts the
  existing GitHub workflows (season update, alerts, health check, Supabase backup) on the game
  calendar, using a token scoped to just that, and checks that each run actually started. This comes
  first, because it doesn't touch the live site.
- **Live alerts run on one small always-on worker on Fly.io** (about $4 a month at 512 MB). It
  follows every game someone follows, writes each alert to an outbox once so nothing is sent twice,
  and reports a heartbeat. It runs in shadow mode (0002) until it has matched the old alert job; the
  old job stays as the break-glass path through Mar 28, 2027.
- **Supabase stays** for user data, on the free plan. A second free project for staging is planned. Pro
  ($25 a month) only once paid entitlements are stored there or the database passes 400 MB.
- **A dead-man monitor on healthchecks.io** (free tier): the clock and the worker check in on a
  schedule, and if they stop, healthchecks.io sends the alert. It is a different company from
  everything it watches, so it still works when they fail.
- **Budget: about $5 a month from mid-December** (the Fly.io worker about $4, a domain about $1;
  Cloudflare and healthchecks.io on free tiers). The budget was approved Dec 3, 2026; the vendors
  named in this record still await approval. One-time legal fees are separate.
- No other vendor without a decision record.

## Consequences

- Goal alerts stop depending on GitHub's scheduler and on the Mac. The Mac's jobs are retired after
  two clean weekends on the new clock, and only once the cloud backup exists.
- Four vendors to run (GitHub, Cloudflare, Fly.io, Supabase) plus the monitor. Each needs its keys
  in GitHub secrets or the password manager, named in RUNBOOK.md, never in the repo.
- Cloudflare's cron has no uptime promise either. That's why the dead-man monitor and the run-started
  checks are part of the decision, not extras.
- The old address keeps working on GitHub Pages indefinitely, so it never has to be shut off.
- Costs grow with use. The plan estimates about $7-40 a month at 10k monthly users and $35-150 at
  100k. Cost guards stay on: diff-only storage writes, relays off by default, sampled logs, usage
  notifications, and Supabase's spend cap.

## Alternatives considered

- **Stay on GitHub Pages and Actions.** Free, but the scheduler is already unreliable, Pages can't
  host anything paid, and Actions isn't meant to be a live backend.
- **Keep the Mac as the reliable clock.** It only works while the Mac is awake and online, and it
  makes one laptop part of production.
- **Netlify or Vercel for hosting.** Netlify runs about $120+ a month at 100k users because several
  deploys a day use up credits; Vercel's free plan is non-commercial only and Pro is about $60 before
  any pollers.
- **Cloudflare Durable Objects (one small program per game) for alerts right away.** A better fit at
  scale, but a bigger port. It's the planned upgrade if the worker's trigger fires (0002).
- **Supabase anonymous sign-in for every alert device.** Ties free users to the auth system and its
  monthly-user count. A hashed device secret is simpler and keeps free users anonymous.

## Revisit when

- Cloudflare Worker requests pass 100k a day, or Durable Objects or Queues are needed: move to
  Workers Paid ($5 a month).
- More than 2,000 alert devices, p95 alert delay over 60 s two weekends in a row, or more than 40
  games followed at once: port the worker to Durable Objects (with parity and shadow runs).
- Paid entitlements are stored in Supabase, or the database passes 400 MB: move to Supabase Pro.
