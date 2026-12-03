# 0005. A free core forever, and paid features only within the data sources' terms

- **Status:** Proposed
- **Date:** 2026-12-03

## Context

The app is free today, and it may one day sell an optional season pass to cover its costs. Three
things limit what could ever be sold:

- **Trust.** Families react badly when something free becomes paid. Ads are the top complaint about
  a well-known college-hockey app.
- **Data terms.** Live stats come from schools' Sidearm sites, whose terms say the content is "for
  your personal, noncommercial use" and bar copying or storing it beyond that without written
  permission (https://sidearmsports.com/terms-of-service). NCAA.com lists "statistics, updated
  scores" as content not for commercial use (https://www.ncaa.com/tos). Scores and stats are facts,
  but the terms are a contract, and once anything is sold the whole site is a commercial service.
- **Betting.** Live win chances on college games sit close to sports betting. NCAA athletes and staff
  may not bet on NCAA sports, some states ban college player props, and payment processors restrict
  prize forecasting. The app has to read as stats for fans, never as a betting tool.

None of this is legal advice. It is the line the app holds until a lawyer has looked at it.

## Decision

**Free forever, for everyone:**

- live scores, game pages, win chances and the swing chart;
- following any number of teams and players in the app;
- standings, conference races, tournament races, ratings, and What matters (viewing);
- team alerts for up to **3 teams**;
- alerts for **1 followed player** (goals and points);
- quiet hours, player pages, Keep score, past seasons, offline use, dark mode, every accessibility
  setting, and every league as it's added.

Nothing that is free today ever becomes paid. Any free preview of a paid feature is labelled with its
end date before it starts.

**Paid, if it ever happens, leads with what the app itself computes:** race alerts, What matters
alerts, close-game alerts, team-level biggest swings, season history, and family sharing. Those are
the app's own derived work, not a relay of a vendor's feed. Relay-style perks are paid only with
written permission or legal review (below).

**Relay-style perks** (alerts for more than one player, unlimited team alerts) are paid only with
written permission from the data source, or after a lawyer's review of its terms says it's
acceptable. Otherwise they stay free and capped (a `relay_perks` feature flag, off by default).

**Never:**

- ads, for anyone;
- betting language ("odds" in UI text, lines, spreads, picks, locks, edges), betting formats (no
  player-level probabilities, no alerts triggered by a swing in win chance), sportsbook links,
  affiliates, prizes, or data sales to betting firms;
- working around a bot check or a blocked site (CLAUDE.md already says this).

**Respect the sources:**

- phones read the live feed directly for the game they're watching; a server relay can be built but
  stays switched off until a source agrees;
- the server polls only games someone follows, politely, with an honest user agent;
- copy no school text, photos, logos, video or page layouts; credit and link the source;
- NCAA.com is used only while nothing is sold, and comes out of the production pipeline before the
  first sale;
- ask the data provider in writing, with real usage numbers, before anything relies on its data for
  a paid feature, and keep the replies on file.

**League rules** (points, tiebreakers, tournament formats) come only from cited sources, never from
assumptions. Each rule in data carries its source.

**Before any paid launch:** an NCAA compliance check (booster and extra-benefit rules), a legal
review of the terms above, and published Terms, Privacy, refund and support pages. No free or
discounted passes, payments or revenue share to athletes or their families beyond the public offer.

## Consequences

- The free promise can be published as-is, and the paid tier competes on things nobody else
  computes rather than on access to the same feed.
- Revenue is slower and smaller. Some obvious paid features (more player alerts) may never be
  sellable, and coverage for teams that only NCAA.com fills in drops to slower sources before the
  first sale, which the app shows honestly as lower coverage.
- The first paid season will likely just pay back the one-time legal costs rather than make a
  profit.
- A banned-word and banned-feature check belongs in the tests so betting language can't slip in.
- If the data provider objects in writing, paid features that depend on its data stay off until
  there's a license. If it never replies (by Aug 31, 2027), only the app's own computed perks are
  paid, and only after a lawyer's review.

## Alternatives considered

- **Ads.** At D3 audience sizes they'd need 50k-100k impressions a month to matter, and they cost
  trust. Rejected.
- **Charge for alerts in general.** The clearest thing to sell, but it would take away something
  people get free now, and it's a relay of the feed's data.
- **A real-money price test in February 2027.** Rejected for now: no written reply on data terms,
  scraped data still public in the repo, and the payment path not hardened. A no-money test
  (labelled free preview plus a plain reservation form) is the default instead.
- **Ticket affiliates or sportsbook sponsors.** Ticket commissions can't add up at D3 prices, and
  sportsbooks are ruled out entirely. A flat-fee local sponsor or a tip link stays possible later.

## Revisit when

- The data provider replies in writing (or objects), or Aug 31, 2027 passes with no reply.
- A lawyer reviews the data terms or the compliance office answers.
- Before switching paid on: every gate in the Dec 3, 2026 plan's section 8.5 must pass, including a
  cleared name (0001) and a host that allows commercial use (0003).
