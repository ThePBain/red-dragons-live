# Decision records

Short notes on why a big decision was made, so nobody (including future me) has to guess or
re-argue it. Engineers call these ADRs: architecture decision records. Each one says what was
decided, what it costs, what else was considered, and what would make us look at it again.

The background for the first five is the Dec 3, 2026 plan (a planning document kept outside the
repo). That plan calls the product "Swingtide"; read that as the current working name in 0001.

## When to write one

- Choosing or dropping a vendor or paid service (no new vendor without a record).
- Anything that is hard to undo: the product name, the web address, where user data lives, what is
  free and what is paid, which data sources the app uses and on what terms.
- Changing the shape of the system: build tools, frameworks, how the site is published, how alerts
  are sent.

Small, easy-to-reverse choices don't need one. Put those in the commit message.

## How they change

Records are history: don't rewrite an old decision. To change one, write a new record that says
"Supersedes 00NN", and edit only the old record's **Status** line to "Superseded by 00MM". Fixing a
typo or a broken link is fine.

Status is one of: **Proposed** (written down, not final), **Accepted**, **Superseded by 00NN**, or
**Rejected**. A status can carry a short note saying which part was approved and when, so a record
never claims more approval than it has.

## Template

Copy this into `00NN-short-name.md` with the next free number.

```markdown
# 00NN. Title in plain words

- **Status:** Proposed
- **Date:** YYYY-MM-DD

## Context

What's going on, and why a decision is needed now. Facts, with sources where they matter.

## Decision

What we will do. Specific enough that someone could check whether it's being followed.

## Consequences

What gets easier, what gets harder, what it costs, and what we now have to do.

## Alternatives considered

Each option we didn't pick, and the reason in a sentence or two.

## Revisit when

The measurable signal or date that should reopen this decision.
```

## Index

| # | Decision | Status | Date |
|---|---|---|---|
| [0001](0001-name.md) | Working name "Tidesway", not yet cleared | Proposed (working name) | 2026-12-03 |
| [0002](0002-architecture.md) | Evolve the static core one piece at a time (strangler pattern) | Proposed - development of round 1 started Dec 3, 2026 on this basis | 2026-12-03 |
| [0003](0003-hosting-and-scheduling.md) | Hosting and scheduling: Cloudflare, a small worker, Supabase, a dead-man monitor | Proposed - the about-$5/month budget was approved Dec 3, 2026; vendor choices await approval | 2026-12-03 |
| [0004](0004-address-move-and-app-alerts.md) | The address moves in April by default; app alerts stay off on the old address | Accepted Dec 3, 2026 for Web Push off on the current address; the April move date is Proposed | 2026-12-03 |
| [0005](0005-free-core-and-data-rights.md) | A free core forever, and paid features only within the data sources' terms | Proposed | 2026-12-03 |
| [0006](0006-push-signup-limits.md) | Limit push sign-ups per network address before Web Push goes on | Proposed (SQL drafted, not run) | 2026-12-04 |
