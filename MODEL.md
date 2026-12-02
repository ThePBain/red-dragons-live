# How the odds work, and what's been tested

The plain-language version of the model behind Red Dragons Live: what it does, each setting and
the test behind it, and the ideas that were tried and **rejected** (so they aren't tried again
without a new reason). For the app's own short version, see More → How it works.

## The rule for changing anything

Every change is tested **out of sample**: each game is predicted only from games played before it,
with the settings frozen, and scored against the real result (log loss; lower is better). A setting
is chosen on one season and must also help on the other seasons, by more than noise (about 0.002 in
log loss), or it isn't kept. Small samples (this season, a few hundred games) count, but a gain only
there isn't enough. Three seasons can be tested: 2024-25, 2025-26 and this one (two looked good
for "spreading the odds out" until the third said no).

| Test | Command | Current result |
|---|---|---|
| Pregame odds, 2025-26 (942 games) | `python3 tools/evaluate.py 2025-26` | 0.743 (no ratings: 1.007; last season only: 0.804). Was 0.747 before the Dec 1 team-name fixes |
| Pregame odds, 2024-25 (905 games) | `python3 tools/evaluate.py 2024-25` | 0.778 (no ratings: 1.013; last season only: 0.907) |
| Pregame ideas, every season | `python3 tools/try_ideas.py 2024-25 2025-26 2026-27` | see below (each idea runs in a fresh process) |
| Live odds, 2025-26 (23,697 moments) | `node tools/evaluate_live.js 2025-26` | 0.455 (score and clock only: 0.457) |
| Live odds, 2024-25 (20,265 moments, never used for tuning) | `node tools/evaluate_live.js 2024-25` | 0.499 (score and clock only: 0.501) |
| Live odds, 2026-27 so far (7,953 moments) | `node tools/evaluate_live.js 2026-27` | 0.469 (score and clock only: 0.473) |
| Real track record (odds logged before games) | `python3 predlog.py` | started Dec 1, 2026 |

## Pregame odds (ratings.py)

- **Ratings.** Every D3 women's team gets an attack and a defence rating, fitted to every game's
  goals (Poisson regression, home ice included). The same is done for shots on goal, and the two
  are averaged half and half (`blend_goal_weight` 0.5): shots are steadier evidence early in a season.
- **Last season as the starting point.** Each team starts where last season's results left it
  (`prior_scale` 1.0) and moves as games come in; a team with few games is held closer to that
  (`few_games` 4, `prior_sd` 0.5). Tested: last-season-plus-this-season beat this-season-only on
  both test seasons.
- **Score-only games.** Games NCAA.com lists but no box score has (schools whose sites block
  automated reads) count in the goal ratings; the shot ratings skip them.
- **Odds from expected goals.** Each team's expected goals become win / tie / loss chances
  (independent Poisson scores), then 5 minutes of 3-on-3 overtime (regular season) or sudden death
  (playoffs).
- **Goalie in net and power plays** (live and at puck drop): a goalie's save % against her team's,
  pulled hard toward average, at half strength; each team's power-play and penalty-kill rates,
  pulled toward average. Both improved the odds on two seasons.

## Live odds (web/odds.js)

From the official live stats feed: the score, the clock, power plays (5-on-3s too), pulled goalies,
shots so far (they nudge each team's scoring rate, `shotWeight` 0.6), and the time left. The rest
of the game is simulated as goals at each team's current rate; settings in `DEFAULTS` were fitted
on 156 games and kept only where they helped both halves of those games.

### How the live state is read (details that were bugs once)
- **The header clock** counts up at some schools and down at others (Williams counts down). The
  direction is decided only when a play makes it clear (the readings must differ by a minute or
  more), and the header is only trusted within 5 minutes of the last play; otherwise the plays decide.
- **Penalties** each run down on their own between plays, so a 5-on-3 becomes a 5-on-4, not even
  strength. A power play still running at the end of regulation carries into overtime. When a feed
  says a penalty is a major (5 minutes) or a double minor (4), the power play lasts that long.
- **Pulled goalie**: back in net once her team is no longer behind (feeds log the return late).
- **Overtime** is 5 minutes in the regular season and 20 in the playoffs; in the regular season
  anything after it is the shootout (the game stays a tie).

## Season and tournament chances (standings.py, ncaa.py)

The rest of the season is played out 6,000 times (SUNYAC table: 10,000) from the ratings, with the
real tiebreakers, conference tournament formats, the NCAA Power Index formula and the committee's
bracket habits (checked against the 2024-2026 brackets). With 6,000 runs a 50% chance is good to
about ±0.6 points, so those chances are shown in whole points; game odds are calculated exactly and
show tenths.

### Playoff details
- Conference tournament games already played decide their matchups; a team that lost a real
  single-elimination game is out, even if the simulated seeding differs from the real one.
- Games only NCAA.com lists, between two members after the conference's last regular-season game,
  are tournament games; anything after selection Sunday (three weeks before the last Sunday of March) is NCAA.
- NCHA **mini-games** (20 minutes, breaking a tied quarterfinal series) decide the series but aren't
  games: Lake Forest's official 2025-26 record (12-16) leaves out the mini-game it won.
- The SUNYAC table counts only games the schools label as conference games; it matches the official
  2025-26 points exactly.

### Data cleaning
- One game, once: copies from both schools and NCAA.com are merged (a day apart is the same game when
  one school lists Friday and the other Saturday); a box score converted from both schools counts once.
- Team names: box scores write schools many ways ("New England Col." is NEC, not UNE; "University of
  Dubuque"; "Concordia (Wis.)"). New spellings show up in the health check.
- Team codes in converted box scores come from the play-by-play itself ("power play for MIDDLEBU"),
  so every power play is credited.
- At the August 1 turnover, last season's box scores move to `data/boxscores-<season>.json`.

## Tried and rejected

(Dec 2026 note: the first runs of `tools/try_ideas.py` reused last season's ratings between ideas
inside a worker process, which mixed ideas together. Fixed, and every row below from Dec 2026 is
from the clean rerun on all three seasons.)

| Idea | Result | When |
|---|---|---|
| Rating uncertainty in season simulations | didn't predict final standings better (5 dates last season) | Nov 2026 |
| Separate tie rate by conference | no gain out of sample | Nov 2026 |
| Roster turnover (shrink last season by returning scoring) | no gain | Nov 2026 |
| Refitting live tie / pace settings | the two seasons disagreed | Nov 2026 |
| Late-game lead / trail scoring refit | the two seasons disagreed | Nov 2026 |
| Home ice by rink | too few games per rink | Nov 2026 |
| Recency weighting (older games count less; 45 / 90 / 180-day half-lives) | at most 0.001 better on any season; 45 days worse on 2024-25 | Dec 2026 |
| Blowout cap (a margin over 3 / 4 / 5 goals counts as that) | the seasons disagree (cap 5: 2024-25 0.002 better, the other two worse); cap 3 worse everywhere | Dec 2026 |
| Spreading the pregame odds out (rating differences x 1.08 to 1.4) | better on 2025-26 and 2026-27, worse on 2024-25 at every strength; pulling them in (x 0.92) is worse on all three, so x 1 stands | Dec 2026 |
| Pulled-goalie rates as measured (puller 2.9x, other team 3.5x normal) | better on 2025-26, worse on 2026-27; kept 2.5x / 2x | Dec 2026 |

## Open

- **Ice-time estimate** ("~5 min" error): needs two fully tagged games to check.
- **NPI**: compare with the official table in February (`tools/npi_check.py`).
