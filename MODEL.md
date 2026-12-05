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
| Pregame odds, 2025-26 (942 games) | `python3 tools/evaluate.py 2025-26` | 0.737 (no ratings: 1.007; last season only: 0.804). Was 0.743 before the Dec 2 fixes below |
| Pregame odds, 2024-25 (905 games) | `python3 tools/evaluate.py 2024-25` | 0.764 (no ratings: 1.013; last season only: 0.907). Was 0.778 |
| Pregame odds, 2026-27 so far (289 games) | `python3 tools/evaluate.py 2026-27` | 0.724 (no ratings: 1.000). Was 0.737 |
| Pregame ideas, every season | `python3 tools/try_ideas.py 2024-25 2025-26 2026-27` | see below (each idea runs in a fresh process) |
| Live odds, 2025-26 (23,697 moments, 782 games) | `node tools/evaluate_live.js 2025-26` | 0.463 (score and clock only: 0.464; better by 0.0011, 95% range 0.0002 to 0.0033) |
| Live odds, 2024-25 (20,265 moments, 667 games, never used for tuning) | `node tools/evaluate_live.js 2024-25` | 0.489 (score and clock only: 0.490; range -0.0013 to 0.0037) |
| Live odds, 2026-27 so far (8,103 moments, 267 games) | `node tools/evaluate_live.js 2026-27` | 0.469 (score and clock only: 0.473; range -0.0003 to 0.0089) |
| Published odds at puck drop (overtime included), all three seasons (1,716 games) | the same three runs | 0.635 vs league-average odds 0.887: better on every season, 95% ranges far from zero |
| NCAA field odds, 2025-26 from Dec 1 / Jan 5 / Feb 1 / Feb 22 (79 teams that played) | `python3 tools/evaluate_ncaa.py 2025-26` | Brier 0.062 / 0.066 / 0.046 / 0.040, mean 0.053 (today's NPI order: 0.111 / 0.111 / 0.091 / 0.071; everyone equal: 0.138); 10 / 9 / 11 / 11 of the real 13 among the 13 likeliest. Was 0.059 mean and 9-10 of 13 before the 39 missing games were added (Dec 4, 2026, below) |
| Season tables, rating uncertainty (`spread`) | `python3 tools/evaluate_season.py 2025-26` | spread 0 (ratings as fitted) still best for 1st place; its 80% points ranges held 82% (Dec 2 rerun) |
| Real track record (odds logged before games) | `python3 predlog.py` | started Dec 1, 2026 |

The live test (`tools/evaluate_live.js`) uses, for each game, the ratings, goalie table and
power-play table the app would have had that morning (`tools/live_pre.py`, from earlier games only),
and gives 95% ranges by resampling whole games (moments within one game aren't independent).
More → Model record shows the pooled pregame calibration of all three seasons as a chart.

## Bugs found by these tests (fixed Dec 2, 2026)
- **A team's first game.** The fit only knew teams that had already played this season, so a team's
  first game rated it exactly average instead of starting from last season. Fixed; in the first weeks
  the odds now beat "no ratings" on all three seasons (to Nov 7: 0.903 / 0.686 / 0.839 vs 0.975 /
  0.960 / 0.997), and October's predicted ties fell from 19% to 14%.
- **Mismatches.** The win / tie / loss chances counted at most 14 goals a team, so a lopsided game's
  chances added up to as little as 75%. Now they always add to 100%.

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
  pulled toward average. In the full live test (Dec 2) neither is distinguishable from noise: goalie
  -0.0001 / +0.0013 / -0.0011 on 2024-25 / 2025-26 / 2026-27; power-play strengths during power
  plays +0.0003 / -0.0008 / -0.0014, every 95% range crossing zero. Kept for now (they're small
  either way); worth re-testing at the end of this season.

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
conferences' tiebreakers as far as they're recorded (most only their first steps: each rule's note
says which), conference tournament formats, the NCAA Power Index formula and the committee's
bracket habits (checked against the 2024-2026 brackets). With 6,000 runs a 50% chance is good to
about ±0.6 points from simulation alone; the real uncertainty is larger (the ratings themselves are
estimates), so every chance is shown in whole percents, and a game's odds come with a likely range
while the ratings are still settling.

### Playoff details
- Conference tournament games already played decide their matchups; a team that lost a real
  single-elimination game is out, even if the simulated seeding differs from the real one.
- Games only NCAA.com lists, between two members after the conference's last regular-season game,
  are tournament games; anything after selection Sunday (three weeks before the last Sunday of March) is NCAA.
- NCHA **mini-games** (20 minutes, breaking a tied quarterfinal series) decide the series but aren't
  games: Lake Forest's official 2025-26 record (12-16) leaves out the mini-game it won.
- The SUNYAC table counts only games the schools label as conference games; it matches USCHO's
  2025-26 table exactly.

### Every team's chances from the same simulations (Dec 2026)
- Each simulated season records, for every team: in the NCAA field or not, automatic bid or not, its
  conference finish (AQ conferences only) and its wins in the games left. "What matters" for any team
  (data/matters/<id>.json) and the conference races (data/conferences/<conf>.json) are counted from
  those same 6,000 seasons, so they agree with the NCAA table. Counting is one pass per game over bit
  masks of the simulations (`ncaa.SimCounts`), about 1 second for all 79 teams. It draws no random
  numbers, so the build team's numbers are exactly what they were (test_league_pages.py checks this
  byte for byte against a file the earlier code wrote).
- Games in the next 3 days (`soon`) each carry `sure`: whether a home win and an away win move the team's
  NCAA or bye chance by more than simulation noise (the same 3.5-standard-error test the key games use),
  however small the move. A 2-point effect from 6,000 seasons can be real; `sure` says which ones are.
- Every finished game keeps the rates a build published before it (data/predlog.json `r`, logged with the
  first published odds), so any team's final has a puck-drop chance and a chart, not just the build team's.
- A team's "bye" chance is a top finish within its own conference's bye count (`ncaa.FORMATS`: 2 in
  six-team formats, 3 in five-team ones, none in four- and eight-team ones). Conferences with no
  recorded rules (LEC, MASCAC, WIAC, the Independent) get no bye chance, no finish table, no race and
  no bracket. Their table is listed by record, with no points (no unsourced 2-2-1-1 system).
- Every conference rule shown carries a label: sourced (with its recorded link), inferred or assumed
  (`ncaa.RULE_SOURCES`). The races run for the conferences D8 lists even where the format is only
  inferred (UCHC, CNE, MAC, NESCAC, NCHA: checked against 2026 releases whose links aren't recorded),
  and the labels say so. The SUNYAC race stays standings.py's own (10,000 runs, season.json `standings`).
- A published rule the code follows only in part says so in its note. Tiebreakers: MIAC uses the
  first 4 of its 10 steps, NCHA its 1st step and the win counts of its 2nd, UCHC head-to-head, league
  wins and regulation wins (its record against the top seeds and every later step left out), and MAC
  compares points where its rule compares won-loss records, so all four are *inferred*, with the rule
  linked. The SUNYAC tiebreaker is *assumed*: ECAC's first two steps and a coin flip.
  The NESCAC's 1.5 points for a tie after a shootout is *inferred* from one Wesleyan game recap.
- A rule may rest on several links (`sources`); the note says which supports what. SUNYAC's format:
  SUNY Canton's 2026-27 release gives the 6 teams, the byes and who hosts; the reseeding rests only on
  Cortland's 2026 tournament preview.
- NESCAC: the highest seed left after the quarterfinals hosts the semifinals and the final, and the
  final stays there even if that team loses its semifinal (the bracket's final host is
  `semifinal_site`).

### Data cleaning
- One game, once: copies from both schools and NCAA.com are merged (a day apart is the same game when
  one school lists Friday and the other Saturday); a box score converted from both schools counts once.
- Team names: box scores write schools many ways ("New England Col." is NEC, not UNE; "University of
  Dubuque"; "Concordia (Wis.)"). New spellings show up in the health check.
- Team codes in converted box scores come from the play-by-play itself ("power play for MIDDLEBU"),
  so every power play is credited.
- At the August 1 turnover, last season's box scores move to `data/boxscores-<season>.json`.
- Schools whose own sites can't be read automatically (PrestoSports sites, never read by agreement:
  `livehost.PRESTO_SCHOOLS`; sites that answer with a bot check): their games come from opponents' pages,
  NCAA.com's results and, for games still ahead between two such schools, NCAA.com's daily scoreboards,
  which list a day's games ahead of time (`ncaa.ncaa_upcoming`, data/ncaa-upcoming.json; only for those
  games, since a school we can read is the better source for its own). NCAA.com lists games only a week or
  two ahead, so on Dec 4, 2026 the MASCAC was missing 23 of its 45 regular-season games (every pair among
  Framingham State, MCLA, Salem State, Worcester State and Saint Joseph) and the CNE 6 of 56 (Curry,
  Endicott, Suffolk among themselves).
- Those gaps are counted, not guessed (`ncaa.schedule_gaps`): how many games each pair plays comes from the
  pairs where at least one school's page was read (the fewest any of them plays; "at least" when they
  differ), and a pair of two unreadable schools is short by the difference. The conference page, the
  team pages and the NCAA page's approximation line say how many are missing. A conference missing more
  than a fifth of its games (`ncaa.GAP_WITHHOLD` = 0.2) gets no automatic-bid chances (aq null, shown
  "–"): its table, and so its seeds, would rest on too few games, and the teams missing games would look
  worse than they are. Below that the chances are shown with the gap said beside them (the CNE's 6 of 56
  leave Curry, Endicott and Suffolk 4 games short each, so theirs are rougher).
- A program with no season (`ncaa.NOT_PLAYING`: Anna Maria College closed after its spring 2026 semester)
  takes no place in that season's tables, tournaments or races. Before Dec 4, 2026 its 0-0 record seeded
  it above every MASCAC team with a loss and no wins, and it could win the automatic bid in simulations.

## The NCAA at-large miss was missing games (Dec 4, 2026)

The 2025-26 backtest picked Middlebury instead of Williams for the last at-large place. The selection
logic wasn't the cause: after the automatic bids it takes at-large teams purely by NPI, shootouts
counting as ties, as the 2025-26 manual says. The frozen game file (data/ncaa-fixtures/2025-26.json)
lacked 39 games that the schools' own pages show, among them Colby's 2-1 overtime win at Middlebury on
Mar. 7, the Middlebury-Williams series and several conference finals. They are in
fixtures/ncaa/2025-26-added.json, and `ncaa.past_games` adds them for the backtest and `ncaa.check`.

- With every game, the NPI at selection time picks all 6 real at-large teams, but only just: Williams
  59.41, Middlebury 59.37, UW-Eau Claire 59.34. The NCAA page's "Checked" line is worked out from
  `ncaa.check()` at each build, so it can't drift from this again.
- Today's crawl of the 2025-26 school pages (`python3 ncaa.py --check 2025-26 --crawl`) has 37 games
  fewer than the two files together: sites that block automated reads, which NCAA.com's scoreboard
  fills only during the current season. From it, UW-Eau Claire takes Williams' place.
- In the backtest, Williams' field chance at the Feb. 22 cut goes from 0.23 to 0.49, and the 13
  likeliest teams at Feb. 1 and Feb. 22 hold 11 of the real field instead of 10.

### Rating uncertainty in the NCAA simulations (`ncaa_spread`): kept at 0

`ratings.SETTINGS["ncaa_spread"]` (falling back to the season tables' "spread") moves each simulated
season's team strengths away from the fitted ratings by that many standard errors. Backtest on 2025-26,
four cut dates, 3,000 simulations each (Dec 4, 2026):

| Games | Spread | Mean Brier | Mean log loss | Williams' chance at Dec 1 | Saint Benedict's at Dec 1 |
|---|---|---|---|---|---|
| frozen file | 0 | 0.0587 | 0.200 | 0.085 | 0.013 |
| frozen file | 0.5 / 1 / 1.5 / 2 | 0.0583 / 0.0586 / 0.0587 / 0.0593 | 0.195 to 0.197 | up to 0.142 | up to 0.035 |
| all games | 0 | 0.0534 | 0.188 | 0.060 | 0.011 |
| all games | 0.5 / 1 / 1.5 / 2 | 0.0538 / 0.0536 / 0.0541 / 0.0541 | 0.188 / 0.184 / 0.184 / 0.182 | up to 0.138 | up to 0.047 |

The tool's own rerun (`--spread 1`, 1,000 simulations) agrees: Brier 0.0536 against 0.0534 at 0, log
loss 0.185 against 0.187. Decision: **0 stands**. Adding the missing games helped far more than any
spread; the spread made Brier flat or slightly worse and log loss slightly better, on one season
only, which the rule above doesn't accept. 2024-25 can't be tested this way yet: its field was 12 teams
with 8 automatic bids. Re-test when a second season of complete games is in.

## Tried and rejected

(Dec 2026 note: the first runs of `tools/try_ideas.py` reused last season's ratings between ideas
inside a worker process, which mixed ideas together. Fixed, and every row below from Dec 2026 is
from the clean rerun on all three seasons.)

| Idea | Result | When |
|---|---|---|
| Rating uncertainty in season simulations | didn't predict final standings better (5 dates last season) | Nov 2026 |
| Rating uncertainty in the NCAA simulations (`ncaa_spread` 0.5 to 2) | Brier flat or worse, log loss slightly better, one season only (table above) | Dec 2026 |
| Separate tie rate by conference | no gain out of sample | Nov 2026 |
| Roster turnover (shrink last season by returning scoring) | no gain | Nov 2026 |
| Refitting live tie / pace settings | the two seasons disagreed | Nov 2026 |
| Late-game lead / trail scoring refit | the two seasons disagreed | Nov 2026 |
| Home ice by rink | too few games per rink | Nov 2026 |
| Recency weighting (older games count less; 45 / 90 / 180-day half-lives) | at most 0.001 better on any season; 45 days worse on 2024-25 | Dec 2026 |
| Blowout cap (a margin over 3 / 4 / 5 goals counts as that) | the seasons disagree (cap 5: 2024-25 0.002 better, the other two worse); cap 3 worse everywhere | Dec 2026 |
| Spreading the pregame odds out (rating differences x 1.08 to 1.4) | better on 2025-26 and 2026-27, worse on 2024-25 at every strength; pulling them in (x 0.92) is worse on all three, so x 1 stands | Dec 2026 |
| Pulled-goalie rates as measured (puller 2.9x, other team 3.5x normal) | better on 2025-26, worse on 2026-27; kept 2.5x / 2x | Dec 2026 |
| Pregame recalibration, odds^a (a 0.9 to 1.3) | a 1.05-1.1 better on 2025-26 and 2026-27, worse on 2024-25 | Dec 2026 |
| Trimming underdogs (10-20% underdogs won 11%, not 15%, on all three seasons): move part of the underdog's win chance to the favourite, for all underdogs, under 30% or 10-25% | every form is worse on 2024-25, where 20-30% underdogs won more than predicted | Dec 2026 |
| A team's first game from last season's ratings alone | after the first-game fix, gains under 0.002 on two of three seasons | Dec 2026 |
| Live recalibration, odds^1.1 | better on all three seasons but by 0.0003 / 0.0022 / 0.0013, above noise on one only. A candidate: re-test at season's end | Dec 2026 |

## Open

- **Ice-time estimate** ("~5 min" error): needs two fully tagged games to check.
- **NPI**: compare with the official table in February (`tools/npi_check.py`).
