# Data contracts for the any-team app

- **Status:** Draft, written Dec 3, 2026 (step C0). Sections 5-7 updated for P5a-c (Dec 3): the build writes
  data/matters and data/conferences, and league.json's tournament descriptor.
- **Who this is for:** anyone writing a pipeline step that produces these files, or an app screen that reads them.
- **Samples:** small, real-shaped JSON under `fixtures/site/`. It uses the same paths as the published
  site, so a test can treat `fixtures/site` as the site root.

The app today follows one team (focus.json). Its data is keyed by the pipeline's canonical team
names ("Cortland", "Buffalo State", "Jwu") and written from that team's side ("us"/"them"). The
general app needs data that any team's fan can read: every team has a stable id, and every game
is stored from the home team's side. This file defines those shapes. Per 0002 (strangler
pattern), existing files and fields stay as they are, so old clients keep working. New data goes
in new files or in new fields.

Each section says:

- **Produced by:** the step that writes the data. **(planned)** means no code writes it yet.
- **Read by:** the screens that will use it.
- **Today:** where the same information lives now, if it exists anywhere.

## Conventions

- **Team id:** lowercase ASCII, words joined by `-`. It is the slug `teams.slug()` makes from the
  pipeline's canonical name: `cortland`, `buffalo-state`, `st-john-fisher`, `king-s`,
  `connecticut-col`. **Ids are frozen:** each one equals the team's slug as of Dec 3, 2026, and it
  stays the same even if the display name or canonical name changes later. Ids appear in URLs,
  stored follows, push subscriptions and file names. Changing one would break all of those.
- **Team references:** every new file refers to teams by id, never by display or canonical name.
  The old files (season.json, the old fields in the team files, scoreboard.json) still use
  canonical names.
- **Dates:** `date` is the local calendar date of the game, `YYYY-MM-DD`, as the schedule pages
  print it (Eastern for nearly every team). Times are ISO 8601 UTC with a `Z` (`start_utc`).
  Build stamps (`updated`) use the format the pipeline already writes: local time,
  `YYYY-MM-DDTHH:MM`.
- **Season:** `"2026-27"`, the format `ratings.SEASON` uses (the season turns over on Aug 1).
- **Unknown values are `null`.** Fields are never left out to mean "unknown". The only exception
  is a field marked *optional*.
- **Probabilities** are 0-1 numbers rounded to 3 or 4 places. **Rates** are goals or shots per 60
  minutes.
- **Player names in fixtures are placeholders** ("A. SKATER", "GOALIEA"). The jersey numbers and
  stat lines come from the published team files. The repo is public, so fixtures don't copy player
  names.

## 1. Team registry: `registry/<league>/teams.json`, league `d3-womens-hockey`

- **Produced by (planned):** a registry step built from `ncaa.CONFERENCES` and `ncaa.CONF`
  (membership), `teams.DISPLAY` (names), data/d3-sites.json (`site`), `ratings.ALIASES` plus the
  team names that box-score feeds use (`aliases`), and focus.json (the focus team's `short` and
  `nickname`). Fixed at the start of the season and reviewed by hand. It is not rebuilt every night.
- **Read by:** every screen. app.js uses it to turn ids into names, for search, and for the follow
  picker. It replaces the `display` map in `site/data/teams.json`.
- **Today:** spread across ncaa.py, teams.py, ratings.py and focus.json.
- **Sample:** fixtures/site/registry/d3-womens-hockey/teams.json. Where the registry is published
  on the site is still open (see Open questions).

Top level: `{"league": "d3-womens-hockey", "sport": "whockey", "season": "2026-27", "teams": [...]}`.
`sport` is the Sidearm sport code that feed URLs use. One entry per team:

| field | type | meaning | example |
|---|---|---|---|
| `id` | string | frozen team id (see Conventions) | `"plattsburgh"` |
| `canon` | string | *transition field*: the pipeline's canonical name, which is today's key in ratings.json and season.json. Drop it once the pipeline keys by id. | `"Plattsburgh"` |
| `name` | string | display name: `teams.DISPLAY` when listed there, otherwise the canonical name | `"Plattsburgh"`, `"Johnson & Wales"` |
| `short` | string or null | 2-4 letter code. The focus team's comes from focus.json. Other teams' come from the code their box-score feeds use most often; feeds don't always agree (Utica appears as UTC 8 times, UTI once, UTU once) | `"PLA"` |
| `nickname` | string or null | team nickname. Only the focus team's is recorded today (focus.json); the rest are `null` until someone fills them in from a source | `"Red Dragons"` |
| `conference` | string | conference code, a key of `ncaa.CONFERENCES` (2025-26 regional alignment) | `"SUNYAC"` |
| `site` | string or null | athletics website (data/d3-sites.json) | `"https://gocardinalsports.com"` |
| `live_host` | string or null | the team's folder on Sidearm live stats, the `<folder>` in `https://sidearmstats.com/<folder>/whockey/game.json`, used for its home games. `null` until recorded. Today only the alert tracker's private settings hold one, for the focus team | `null` |
| `color` | string or null | `#rrggbb` team color. **Always `null` unless a source is recorded.** Don't guess colors from logos | `null` |
| `aliases` | string[] | names schedules, feeds and scoreboards use for this team, in `ids.norm` form (lower case, punctuation and "and"/"&" dropped). `ids.id_of` matches them exactly, never by prefix. They include SUNY-prefixed, official and former names and NCAA.com's bracketed states (`ids.EXTRA_ALIASES`: "SUNY Oswego", "Buffalo State University", "Utica College", "Castleton University", "Trinity (CT)"). No alias names two teams | `["plattsburgh", "plattsburgh st", "plattsburgh state", "suny plattsburgh"]` |

## 2. Neutral game record

A game is stored once, from the home team's side, and the same record appears in every file that
lists the game. It replaces the focus-team view in season.json `games[]` (`opponent`, `venue`,
`us`/`them`) for new screens.

- **Produced by (planned):** the export step. It joins `ncaa.season_games()` (every D3 game,
  played and remaining) with the focus team's schedule (`export_site.schedule()`: start time,
  feed folder) and with the pregame rates.
- **Read by:** the team page (hub.js), My teams and Scores (today.js), the game page (game.js).
- **Today:** season.json `games[]` for the focus team only; scoreboard.json for today's games.

| field | type | meaning | example |
|---|---|---|---|
| `id` | string | `{date}-{home}-{away}`, using team ids. A second game between the same two teams on the same date gets `-2`. The first game never has a suffix. Which game of a doubleheader is first: by start time when both are known, else by the order the home school's schedule page lists them (`home_row` from `ncaa.season_games`), else the order the sources give. So a start time going missing or changing doesn't swap the two ids. **An id changes only if the source corrects which team is home (or the game's date, or drops one game of a doubleheader)** | `"2026-12-04-utica-cortland"`, doubleheader: `"2027-01-09-manhattanville-cortland-2"` (illustrative) |
| `date` | string | local game date | `"2026-12-04"` |
| `start_utc` | string or null | puck drop, UTC. `null` when the time is TBA or not recorded (from the schools' schedule pages, JSON-LD; the focus team's own schedule fills its games) | `"2026-12-04T21:00:00Z"` |
| `home` | string | home team id. On neutral ice, the team the schedule lists as home | `"utica"` |
| `away` | string | away team id | `"cortland"` |
| `neutral` | bool | played at a neutral site (no home ice in the model: hf 0.5) | `false` |
| `playoff` | bool | conference or NCAA tournament game, where overtime runs until a goal (`ncaa.postseason`) | `false` |
| `folder` | string or null | the Sidearm live-stats folder that will carry the game (usually the home team's `live_host`) | `null` |
| `pre` | object or null | pregame expected goals and shots per 60, home side's view: `{home, away, homeShots, awayShots}`. For a game still to play, the current rates. For a finished game, season.json's `preThen` for the focus team's games; for any other finished game, the rates the builds logged before it started (`predlog.logged_rates`, `pre_source` "published"); `null` if none were recorded | `{"home": 1.513, "away": 2.879, "homeShots": 20.93, "awayShots": 35.12}` |
| `pre_source` | string or null | *additive.* Where `pre` comes from: `"published"`, rates that went out before the game (a finished game whose season.json `preThenSource` says it was published before the game, or a game still to play: today's rates); `"rebuilt"`, a finished game's rates worked out afterwards from the games before it (`preThenSource` "rebuilt from ..."), which were never shown before puck drop. `null` exactly when `pre` is `null`. A screen that calls a pick "called before the game" uses only `"published"` | `"published"` |
| `final` | object or null | final score `{home, away}` (goals after overtime; a shootout doesn't add a goal). `null` until the game is final | `{"home": 4, "away": 3}` |

Mapping from today's focus-team record: when the focus team is home, `home = us` and `away = them`
(likewise for the shot fields), and the reverse when it is away. scoreboard.json's `pre` already
uses the home team's view, as `us`/`them`.

## 3. Additions to `site/data/teams/<id>.json`

- **Produced by (planned):** `teams.build()` (called by `export_site.build()`).
- **Read by:** the team page and its player picker (hub.js), My teams' team cards (today.js), and app.js
  (the build team's game ids).
- **Old fields stay:** `team`, `name`, `slug` (always equal to the id), `conf`, `record`,
  `conf_record`, `results[]`, `upcoming[]`, `npi`, `npi_rank`, `teams`, `rating`, `ncaa`,
  `conference[]`, `stats`, `vs_cortland[]`. They keep their current meaning (canonical names in
  `opp` and `conference[].team`) until no published client reads them.
- **Samples:** cortland.json, plattsburgh.json, utica.json and elmira.json under
  fixtures/site/data/teams/. Each one is the real published file, trimmed, with placeholder player
  names and the new fields added (`lines` from the real Dec 4 box scores, kept for the sample's players;
  its `games` indices are null for games the trimmed `games[]` leaves out).

| field | type | meaning |
|---|---|---|
| `games` | game record[] | every regular-season and playoff game this team plays this season, played and remaining, sorted by `date`, as neutral game records (section 2). Exhibitions are left out, as they are in `results[]` today |
| `roster` | object[] | one row per player seen in this season's box scores, after `teams.merge_players()`: `{num: string, name: string, pos: "skater" or "goalie", gp: int}`. Box scores only separate skaters from goalies, so `pos` has no finer positions. Rows follow the order of `stats.skaters` and then `stats.goalies`. `(num, name)` is unique: a goalie a box score also lists as a skater is one row, the goalie's, with the larger `gp`. Names have no leading "." (some box scores write ". Jane Doe") |

| `lines` | object or null | *additive.* Every player's line in each of the team's box scores, for **every** team (not only the build team; season.json `lines` stays for the build team's own player card). `null` without a box score. From `teams.season_players()`; the shape is kept small so a full season of 30 games stays within 8 KB a team (test_league_pages.py `PlayerLines`; Dec 4: at most 255 bytes per box score, 177 on average). See below |
| `box_scores` | `{have, games, listed, unlisted}` | *additive.* How much of the season the team's `stats`, `roster` and `lines` come from (`teams.box_coverage`), counted the way they are. `have`: every box score of the team's (stats `gp`, the length of `lines.games`). `games`: the finished games we know it played, its `results[]` plus box-scored games not among them (against a team outside the league), so `have` ≤ `games` and a page can say "from 2 of 6 games". `listed`: how many of its `results[]` have a box score. `unlisted`: the box-scored games that aren't in `results[]`, `[{date, id, name}]` (`id` a league team's id, else null; `name` the opponent as shown) | `{"have": 2, "games": 6, "listed": 2, "unlisted": []}` |
| `live_stats` | bool or null | *additive.* Whether the team's home games can be followed live (`teams.live_status()`; a game's live stats come from its home team). `true`: its school runs Sidearm live stats with a folder in data/live-folders.json. `false`: its site was checked and has none, or turns automated reads away (status "none"): its games have no live play-by-play here, only the final score from the schedule pages (14 of 83 teams on Dec 4, Hiram, Curry, Endicott and Worcester St among them). `null`: not known yet (never checked, or the last check failed): screens say nothing rather than guess. Also in the teams.json index | `true` |
| `full` (on `stats.skaters[]`, `stats.goalies[]`, `stats.top[]` and `roster[]` rows) | string | *additive, optional.* The player's full name from the school's roster page (`rosters.py`, saved in data/rosters.json; `teams.add_full_names`), where the page can be read and exactly one roster player matches: the same number and the same initial and last name, or the only roster player with that initial and last name. Missing: the row keeps the box score's name (often an initial and last name), which is what screens show then. `name` never changes, so it stays the key a box score matches | `"Jane Doe"` |
| `schedule_gap` | object or null | *additive.* The team's conference games missing from the schedules read here (`ncaa.disclose_gaps`): `{missing, text}`, `missing` the number of games and `text` a plain sentence for the team page. `null`: none missing | `{"missing": 2, "text": "..."}` |
| `not_playing` | object or null | *additive.* The team has no games this season, and why (`ncaa.NOT_PLAYING`): `{text, source}`, `source` a link. `null` for every team that plays | `null` |

The fixtures' `games[]` lists only games among the four sample teams. A real file lists every game.

**`lines`:**

```
"lines": {
  "games":   [3, 4, null, 6],                       // one per box score, in date order: its index in games[]
                                                    // (null: a game not in games[], e.g. against a team outside the league)
  "skaters": {"28": "1 2 6 5,1 0 8 1,,0 0 4 0",      // per box score above: "goals assists shots +/-"
              "44": "0,0 1 2 -1"},                  // "0": played, every number 0; "": didn't play;
                                                    // empty lines at the end are dropped
  "goalies": {"30": "28 2,31 1,,24 3"}              // "saves goals-against"
}
```

- A key is the `num` (without one, the `name`) of a `stats.skaters` / `stats.goalies` row. Players are
  merged exactly as the season totals are (`merge_players`): each row's lines are carried through the merge,
  so a player has one non-empty line per game played (`gp`) and her lines add up to her `g`, `a`, `sog`
  (goalies: `saves`, `ga`).
- Read a line with `split(",")`, then `split(" ")` into numbers. Box scores give +/- as written ("+1" is 1).
- The game a line belongs to is `games[lines.games[i]]` (its `id`, date, opponent and score); a game page link
  uses that id.

**Scouting for any matchup:** every team's file already has its scouting card in `stats`: `gp`, `record`,
`gf`/`ga` and `sf`/`sa` a game, `pp`/`pk` (`{goals or against, opp, pct}`), `last5[]` (`{date, opp, gf, ga,
home}`, `opp` a canonical name), `top[]` (5 scorers `{num, name, gp, g, a, sog}`), `goalies[]`
(`{num, name, gp, saves, ga, sv}`), the same fields season.json `scouting[<opponent>]` has for the build
team's next opponents (`scouting.team_stats`). So the card for any game is the opponent's file's `stats`,
with `box_scores` for how many games it covers.

## 4. `site/data/league.json`

The data shared by the whole league, which today sits inside season.json even though it isn't
about one team.

- **Produced by (planned):** `export_site.build()`. It comes from data/ratings.json (`model`,
  `teams`), `export_site.goalie_factors()`, `export_site.pp_factors()`, and ncaa.py for the
  tournament.
- **Read by:** the live tracker and game page (app.js `livePre`, game.js: goalie and power-play
  adjustments), the ratings screens (more.js, teams.js), Standings (the tournament).
- **Today:** season.json `ratings`, `goalies` and `pp`. The model coefficients are only in
  data/ratings.json, which isn't published.
- **Sample:** fixtures/site/data/league.json.

| field | type | meaning | example |
|---|---|---|---|
| `league`, `season`, `updated` | string | which league and season, and the build stamp | `"d3-womens-hockey"`, `"2026-27"` |
| `model.goals` | `{base, home}` | goal model intercept and home-ice term (log scale): ratings.json `model.goals[0..1]` | `{"base": 0.7118, "home": 0.0592}` |
| `model.shots` | `{base, home}` | the same for the shot model | `{"base": 3.2958, "home": 0.023}` |
| `model.shooting_pct` | number | league shooting %, which turns expected shots into goals | `0.0843` |
| `model.blend_goal_weight` | number | weight of the goal model in the goal/shot blend (`ratings.blended`) | `0.5` |
| `model.home_goal_factor` | number | home-ice multiplier on goals, for display | `1.061` |
| `model.ot_minutes` | int | regular-season overtime length; after it, a tie (`teams.odds`) | `5` |
| `model.playoff_ot_until_goal` | bool | playoff overtime runs until a goal | `true` |
| `ratings.updated`, `ratings.games`, `ratings.prior_scale` | | as in season.json `ratings` | |
| `ratings.teams.<id>` | object | today's per-team rating fields (`attack`, `defence`, `gf60`, `ga60`, `gp`, `record`, `goals`, `sd`) plus **new** `coef: {goals: [att, def], shots: [att, def]}`, the team's coefficients from ratings.json `model`. With `coef` the app can compute pregame rates for any matchup (`ratings.expect` / `ratings.blended`) | see sample |
| `goalies.<id>` | `{LASTNAME: number}` | multiplier on goals allowed with that goalie in net (`goalie_factors`; only goalies at least 1% from 1.0 are listed) | `{"GOALIEA": 1.019}` |
| `pp.<id>` | `[pp, pk]` | power-play and penalty-kill multipliers on the power-play goal rate (`pp_factors`) | `[1.053, 0.883]` |
| `tournament` | tournament descriptor | the NCAA tournament (section 7) | |

## 5. `site/data/matters/<id>.json`

"What matters" for one team: which results would change its NCAA chances most. There is one file
per team (every team in `ncaa.TEAMS`: 79 in 2025-26, 83 from 2026-27 with Hiram, Roger Williams,
Saint Joseph (Conn.) and Western Connecticut State), so any team someone follows can have the panel.

- **Produced by:** `export_site.build()` → `ncaa.build(per_team=True)` (the same 6,000 simulations
  as the NCAA table; `ncaa.SimCounts.matters` per team, key `"bye"`) → `teams.matters_page()` →
  `teams.write_league_pages()`. Written with the old `updated` kept when nothing else changed.
- **Read by:** My teams / Scores ("Tonight around D3": `soon[]`), Standings (`#matters`).
- **Today:** season.json `ncaa.what_matters` stays for the build team, unchanged (canonical names,
  `top2`, untrimmed `soon[]`). This file is the general version.
- **Sample:** fixtures/site/data/matters/cortland.json and utica.json, the real Dec 3 values,
  keeping only games among the sample teams.
- **Size:** 3-5 KB each (Dec 3: 1.8-4.7 KB, median 3.0 KB, 236 KB for all; the busiest day of 2025-26,
  Jan 9, 5.6 KB). check_site budget: 8 KB each (at most 8 own games keep a busy February page under
  it; test_league_pages.py checks Jan 9 and a made-up worst case), 400 KB for the folder.

| field | type | meaning |
|---|---|---|
| `team` | string | team id |
| `season`, `updated` | string | |
| `sims` | int | simulated seasons everything is counted from (6000) |
| `conference` | string | the team's conference code |
| `byes` | int or null | first-round byes in its conference tournament (`ncaa.FORMATS`: 2, 3 or 0). `null`: no rules recorded for the conference (LEC, MASCAC, WIAC, Independent) |
| `playoff_teams` | int or null | teams in its conference tournament; `null` as above |
| `days` | int | how many days ahead the key games look (21) |
| `games_left` | int | regular-season games the team has left |
| `base` | `{field, bye, aq}` | before any result: chance of making the NCAA field; of a bye (a top-`byes` conference finish; `null` when `byes` is 0 or null); of the conference's automatic bid (from the NCAA table; 0 outside the AQ conferences) |
| `by_finish[]` | `{seed, chance, field, aq}` | chance of each conference finish (1 = first) and the NCAA field / automatic-bid chance given it. Finishes under 1% are left out. **Empty** for conferences whose standings aren't simulated (no rules) |
| `by_wins[]` | `{wins, chance, field}` | the same by wins in the games left |
| `games[]` | object | key games in the next `days` days, biggest `swing` first: `{date, home, away, conf, own, swing, if: [{result, chance, field, bye}]}`. `result` is a team id or `"tie"`; `field`/`bye` are the chances given that result (`bye` null as in `base`). `swing` is the gap between the home-win and away-win results, counted only when it's beyond simulation noise (own games always). **Trimmed:** the team's own key games (the 8 soonest; 2025-26 never had more) plus the 4 biggest swings elsewhere |
| `soon[]` | object | games in the next 3 days, by date: the `games[]` shape plus `neutral`, `clear` (the effect is beyond noise, or it's the team's own game) and `sure` (a home win and an away win move the team's NCAA or bye chance apart by more than simulation noise, the 3.5-standard-error test, however small the move: a small real effect, not noise). Non-own results are pulled toward `base` in proportion to how rare they are. **Trimmed:** the team's own games plus other games up to 5 in all, clear ones first, then by swing. Rows rounded to 3 places |

Changed from the C0 draft: `top2` became `bye`, counted with each conference's own bye count
(SUNYAC/UCHC 2, MIAC/CNE 3, others none) instead of always "top 2"; added `sims`, `conference`,
`byes`, `playoff_teams` and `base.aq`.

## 6. `site/data/conferences/<conf>.json`

`<conf>` is the conference code in lowercase: `cne`, `independent`, `lec`, `mac`, `mascac`, `miac`,
`ncha`, `nescac`, `sunyac`, `uchc`, `wiac` (every key of `ncaa.CONFERENCES`, also teams.json
`conferences`).

- **Produced by:** `teams.conference_page()`, written by `teams.write_league_pages()` in
  `export_site.build()`. Members from `ncaa.CONFERENCES`; rules from `ncaa.conference_rules()`
  (values from `CONF_RULES`, `TIEBREAKS`, `FORMATS`; status and link from `ncaa.RULE_SOURCES`);
  table from `teams.conf_table()`; race from `ncaa.race()` over the projection's simulations.
- **Read by:** Standings (standings.js), the team page's conference table (hub.js).
- **Today:** the `conference[]` table in each team file; season.json `standings` (the SUNYAC race,
  standings.py; its `rules`, `tiebreak_note` included, are in section 9) and `ncaa.conference_rules`
  (free text from `CONF_RULES[c]["verified"]`, a developer's summary of where each rule comes from
  that the app doesn't show; it says which rules rest on a source whose link isn't recorded and which
  published rules are followed only in part, as the statuses below do).
- **Samples:** sunyac.json (points inferred, tiebreak assumed; its race is season.json's), uchc.json
  (mostly inferred, with a race), miac.json (all sourced but the tiebreak, inferred; with a race) and
  lec.json (no rules) under fixtures/site/data/conferences/.
- **Size:** 1-6 KB each (Dec 3); check_site budget 12 KB each, 100 KB for the folder.

| field | type | meaning | example |
|---|---|---|---|
| `id` | string | lowercase code; also the file name | `"uchc"` |
| `code` | string | code as written in `ncaa.CONFERENCES` and the registry's `conference` | `"UCHC"` |
| `season`, `updated` | string | | |
| `members` | string[] | team ids of this season's members (a team with no season this year is left out, see `not_playing`) | `["albertus-magnus", ...]` |
| `not_playing` | object[] | *additive.* Members with no season this year, and why: `[{id, text, source}]` (`ncaa.NOT_PLAYING`; `source` a link). Empty for most conferences | `[{"id": "anna-maria", "text": "Anna Maria College closed ...", "source": "https://..."}]` |
| `automatic_bid` | bool | the champion gets an NCAA automatic bid (the `automatic_bid` rule says where from) | `true` |
| `labels` | string[] | **never empty.** How sure the rules are, for the page header: `["rules not recorded"]` (WIAC, Independent: no rules of theirs are recorded here, which doesn't mean they publish none); `["points not recorded", "format inferred"]` (LEC, MASCAC: automatic-bid conferences from 2026-27, whose tournament format is worked out from their 2026 tournaments but whose points system isn't recorded); otherwise `"<rule> <status>"` for each of points / shootout points / tiebreak / format that isn't sourced (`["points inferred", "shootout points inferred", "tiebreak assumed"]`), or `["rules sourced"]` | `["format inferred"]` |
| `rules[]` | rule[] | the rules standings and simulations use, each with where it comes from (below) | |
| `table_order` | `"points"` or `"record"` | how `table` is ordered: the conference's points and tiebreakers, or (no rules) most wins then fewest losses, which is **not** an official standing | `"points"` |
| `table[]` | `{id, pts, rec, so_unknown?}` | standings from finished conference games, in order. `rec` is `W-L-T`. `pts` is `null` for conferences without points rules (no made-up points system); a whole number is an int. Where a conference plays a shootout after a tied overtime, the winner comes from the schedule pages' result notes ("SOW", "JWU wins shootout, 2-1", "(L 1-2 SO)") or data/manual.json `so_winner`. **`so_unknown`** (*additive*, only on rows that need it): how many of the team's shootouts have no known winner yet; their points are split evenly (1.5 each under 3-2-1) until one is known, so `pts` can end in .5 and is **provisional**: show it marked (standings.js: "9.5*" with a footnote), never as the sourced total. A NESCAC tie (1.5 each, its recorded rule) has no `so_unknown`. Empty for the Independent | `{"id": "nazareth", "pts": 12, "rec": "4-0-0"}`, `{"id": "jwu", "pts": 9.5, "rec": "3-0-1", "so_unknown": 1}` |
| `tournament` | tournament descriptor or null | the conference tournament (section 7); `null` without rules | |
| `bracket` | bracket template or null | the tournament's games by seed (below); `null` without rules | |
| `race_source` | `"simulated"`, `"standings"` or null | where the race is: `"simulated"`, in `race` (from the NCAA projection's simulations); `"standings"`, season.json `standings` (the conference standings.py simulates on its own, SUNYAC: `race` is null here); null: no race (no rules) | `"simulated"` |
| `race` | object or null | `{sims, teams: [{id, proj_points, places, first, bye, playoffs, title}]}`, by projected points: average final points; `places[k]` the chance of finishing k+1-th (one per member); chances of first place, a bye (`null` when the format has none), a tournament spot, and the title (= the automatic bid) | see miac.json |

Races are simulated for MIAC, NCHA, MAC, NESCAC, UCHC and CNE (decision D8), even where the format
is only *inferred*; the labels say so. The SUNYAC race stays standings.py's (race_source
`"standings"`); its page is labelled "tiebreak assumed". LEC, MASCAC, WIAC and Independent get a
table only.

### Rule entries

Each entry: `{rule, value, text, status, source, source_url, sources, note}`. The same shape is used
in league.json `tournament.rules`. `text` and `note` are plain words for the page: no file, function or
table names (check_site rejects anything matching `\.py\b`, a snake_case word, or `RULES`).

| field | type | meaning |
|---|---|---|
| `rule` | string | one of the names below |
| `value` | any | the value the code uses |
| `text` | string | the rule in a plain sentence, for display ("3 points for a regulation win, 2 for an overtime or shootout win, 1 for an overtime or shootout loss") |
| `status` | `"sourced"`, `"inferred"` or `"assumed"` | **sourced:** a published rule or announcement says what `text` says, and `source` links to it; the code follows all of it. **inferred:** worked out from published data, such as points that add up in a standings table; checked against a source whose link isn't recorded; or a published rule the code follows only in part or in its own way (the link is kept as the basis, and the note says which steps are used and which are left out: the MIAC, NCHA, MAC and UCHC tiebreakers). **assumed:** nothing found; the code's best guess (it may link what it was borrowed from) |
| `source` | string or null | the link it comes from. Always a URL for `sourced` (the code refuses otherwise, and test_league_pages.py / check_site.py check it). Only links already recorded in the code are used (ncaa.py `RULES["sources"]`, `standings.RULES["sources"]`, looked up by name). An `inferred` rule may carry the link of what it was worked out from (SUNYAC points: USCHO's table) |
| `source_url` | string or null | the same as `source` (the C0 name, kept so either reads) |
| `sources` | string[] | every link the rule rests on, `source` first; `[]` when there's none. Several when different links back different parts (the note says which supports what: SUNYAC's format, SUNY Canton's release and Cortland's preview) |
| `note` | string or null | anything the status alone doesn't say: which season the source covers, known gaps |

Rule names:

- `points`: `{reg_win, ot_win, ot_loss, tie}`, standings points, from `CONF_RULES[c]["points"]`.
  `tie` is `null` when every tie goes to a shootout (the code then counts 1.5).
- `shootout_points`: bool. A shootout after a tied overtime gives a winner and points
  (`CONF_RULES[c]["shootout"]`).
- `tiebreak`: string[], the order from `TIEBREAKS[c]` or `DEFAULT_TIEBREAK`. The codes come from
  `ncaa.conference_table`:
  - `h2h`: head-to-head points among the tied teams.
  - `h2h_reg`, `h2h_regot`, `h2h_wins`: head-to-head regulation, regulation plus overtime, and all
    wins.
  - `reg`, `regot`, `wins`: those wins in all conference games.
  - `vs_order`: points against the other teams, from the top of the table down.
  - `gd_tied`: goal differential among the tied teams.
- `format`: the tournament format code (`CONF_RULES[c]["format"]`): `six_byes2_reseed`,
  `five_byes3`, `four`, `eight_one_site` or `eight_series`.
- `playoff_teams`, `byes`: ints. They describe the same format in numbers, with its status.
- `order`: only for conferences without points rules: `"record"`, *assumed* (how the table is listed).
  LEC and MASCAC also get `format`, `playoff_teams` and `byes`, *inferred* from their 2026 tournaments
  (`ncaa.AQ_FORMATS`: LEC `six_byes2_reseed` from littleeast.com, MASCAC `five_byes3` from Rivier's 2026
  preview); the simulations play those tournaments for the automatic bid, seeded by record.
- `automatic_bid`: bool, *sourced* for every conference, from the season's field rules
  (`ncaa.field_rules`): for 2026-27 the NCAA's Coaches Connect minutes of Sept. 16, 2026 (9 automatic
  bids, the Little East and MASCAC new, and 4 at-large); for 2025-26 the championship manual (7 and 6).
  Its note says the 2026-27 manual isn't out.

The statuses as recorded (`ncaa.RULE_SOURCES`, from CONF_RULES "verified", TIEBREAKS and RULES):

| conference | points | shootout points | tiebreak | format (teams, byes) |
|---|---|---|---|---|
| SUNYAC | inferred (USCHO table) | inferred (USCHO table; Cortland and Oswego reports) | **assumed** (ECAC's first two steps, then a coin flip) | sourced (SUNY Canton release; reseeding: Cortland preview) |
| UCHC | inferred (fit to 2025-26) | inferred | inferred (2020-21 rules in part: head-to-head, league wins, regulation wins; the record against the top seeds and every later step left out) | inferred (2026 releases, no link) |
| CNE | sourced (standings legend) | sourced | **assumed** | inferred (2026 bracket, no link) |
| MIAC | sourced (policy book) | sourced | inferred (policy book in part: first 4 of 10 steps) | sourced |
| MAC | sourced (standings legend) | sourced | inferred (points where the MAC compares won-loss records; 4th step left out) | inferred (2026 release, no link) |
| NESCAC | **assumed** (no women's legend) | inferred (1.5 each: one Wesleyan recap) | **assumed** | inferred (2026 releases, no link) |
| NCHA | sourced (standings legend) | sourced | inferred (criteria in part: step 1 and the win counts of step 2) | inferred (2026 releases, no link) |
| LEC | none | | | inferred (2026 tournament: 6 teams, 2 byes, reseeded) |
| MASCAC | none | | | inferred (Rivier's 2026 preview: 5 teams, 3 byes) |
| WIAC, Independent | none: "rules not recorded" | | | |

A link added to `RULES["sources"]` (and the entry in `RULE_SOURCES` switched to it) is what turns
an inferred rule into a sourced one.

### Bracket template

`{format, teams, byes, reseed, rounds: [{round, name, host, series, games: [{id, slots: [slot, slot]}]}]}`
from `ncaa.bracket_template()`, matching `ncaa.conference_tournament()`:

- `name`: `"first round"`, `"quarterfinals"`, `"semifinals"` or `"final"`.
- `host`: `"higher_seed"` (the higher seed of each game hosts), `"highest_seed_left"` (the highest
  seed still in hosts every game of the round: NESCAC semifinals) or `"semifinal_site"` (the final is
  where the semifinals were, even when that host lost its semifinal: the NESCAC final, as
  `conference_tournament` plays it and as the NESCAC's 2026 releases described it).
- `series`: true for NCHA quarterfinals (two games at the higher seed, then a mini-game if level).
- A slot is `{"seed": n}`, `{"winner": "<game id>"}`, or after reseeding (`six_byes2_reseed`)
  `{"lowest_seed_of": ["q1", "q2"]}` (the lowest-seeded winner: the larger seed number) /
  `{"highest_seed_of": [...]}`.

Example (`six_byes2_reseed`): round 1 `q1` 3 v 6, `q2` 4 v 5; round 2 `s1` 1 v lowest seed of q1/q2,
`s2` 2 v highest seed of q1/q2; round 3 `f` winner s1 v winner s2.

## 7. Tournament descriptor

The same shape for the NCAA tournament (`tournament` in `site/data/league.json`) and for conference tournaments
(`conferences/<conf>.json` `tournament`).

| field | type | meaning | NCAA example | SUNYAC example |
|---|---|---|---|---|
| `kind` | `"ncaa"` or `"conference"` | | `"ncaa"` | `"conference"` |
| `year` | int | calendar year the tournament is played (spring) | `2027` | `2027` |
| `field_size` | int | teams in it | `13` | `6` |
| `byes` | int | teams that skip the first round (`ncaa.NCAA_BYES`; `ncaa.FORMATS`) | `3` | `2` |
| `host` | string | a team id, when one team hosts the final rounds (`ncaa.FINALS_HOST`); `"higher_seed"` when the higher seed hosts each game; `"highest_seed_left"` when the highest seed left after the quarterfinals hosts the semifinals and the final (NESCAC) | `"plattsburgh"` (semifinals and final; earlier rounds at the higher-ranked team) | `"higher_seed"` |
| `format` | string | *optional, conference only*: the `format` code above | | `"six_byes2_reseed"` |
| `automatic_bids`, `at_large` | int | *optional, NCAA only*: the season's field rules (`ncaa.field_rules`, also `ncaa.AQ_CONFERENCES`, `ncaa.AT_LARGE`): 9 and 4 for 2026-27, 7 and 6 for 2025-26 | `9`, `4` | |
| `selection_day` | string | *optional, NCAA only*: the Sunday the field is announced (`ncaa.selection_day`) | `"2027-03-07"` | |
| `rules[]` | rule[] | *NCAA only*: where field size, byes, host and selection day come from (entry shape of section 6). Conference descriptors use the conference's own `rules[]` | see sample | |

NCAA provenance:

- Field of 13, 9 automatic bids and 4 at-large: *sourced* (NCAA Coaches Connect minutes, Sept. 16, 2026;
  2025-26: the manual, 7 and 6).
- 3 byes: *inferred*. The 2026 bracket had them, and the manual's wording isn't quoted in the code.
- Plattsburgh as host: *sourced* (USCHO, 2024 site selection).
- Selection day: *inferred*, three weeks before the last Sunday of March as in 2024-2026.

## 8. Browser Store API: `window.Store`

All new per-user state in the browser goes through one small object, so key names, versioning and
the move from the old `rdl-*` keys happen in one place.

- **Produced by:** web/store.js, loaded in `<head>` right after look.js (Round 2).
- **Read by:** every screen.
- **Before it:** separate `localStorage` calls in app.js, hub.js, teams.js, look.js and scorer.js.

```
Store.get(key, fallback)   -> value stored under "st:v1:" + key (JSON-parsed), or fallback
Store.set(key, value)      -> stores JSON.stringify(value); returns true, or false if storage failed
Store.remove(key)
Store.migrate()            -> one pass of the rdl-* copy below; runs at load, safe to run again
Store.adoptLegacy(team)    -> a legacy visitor with no follows yet follows `team` (app.js calls it once
                              season.json has loaded, with the build's own team)
Store.player(team, season) / Store.setPlayer(team, season, num)
Store.persistent           -> false when storage doesn't keep anything (the app then skips tips)
Store.theme()              -> "light" or "dark" when one was chosen, else null: nothing chosen, or "system"
                              chosen (both mean the phone's own setting)
Store.setTheme(t)          -> stores "light", "dark", or "system" for anything else (look.js applies it)
Store.exportCode()         -> this phone's teams, player picks and appearance as a handoff code (below)
Store.parseCode(code)      -> {follows, players: [{team, season, num}], theme}, or null if it isn't a code
                              (not version 1, not a string, or over 2,000 characters)
Store.importCode(code)     -> brings a code in once: {added, asked, players, theme}, or null (not a code,
                              or brought in before). added: the team ids newly followed, in the code's
                              order; asked: how many teams the code named (after the 30-team cap);
                              players: how many player picks it set; theme: the appearance it set, or null
                              when it set none (the code had none, or this phone had already chosen one)
Store.imported             -> what the page's own #import=<code> brought in as it loaded (importCode's
                              answer), or null
```

store.js is the source of truth; this section describes it.

None of these ever throws. In private browsing, or when storage is full or blocked, `get` returns
the fallback and `set` returns `false`. The stored keys all start with `st:v1:` (a future change of
format means `st:v2:` plus a migration).

| key (after `st:v1:`) | value | meaning |
|---|---|---|
| `follows` | string[] | the team ids the user follows, in the order they chose; the first is their main team. Only ids (lower case letters, digits and hyphens) are kept: anything else is dropped on read and write |
| `persp` | string or null | the team id whose side the app takes ("win chance" for this team, us/them wording). `null` means neutral (home/away). If not set, it defaults to `follows[0]` if there is one, otherwise `null` |
| `onboarded` | `true` | the user finished or skipped the first-run team picker |
| `player:<team>:<season>` | string | the jersey number chosen on that team's player screen that season, e.g. `player:cortland:2026-27` = `"28"` |
| `tab` | string | last bottom tab: `"home"` (My teams), `"scores"`, `"standings"`, `"teams"` or `"more"`. A value copied from the old app (`"today"`, or its team tab) opens My teams or Scores |
| `sub:<tab>` | string | last sub-view inside that tab |
| `tip:<k>` | `true` | the one-time tip `k` has been seen (e.g. `tip:refresh`) |
| `theme` | string | the appearance chosen under More > Settings: `"light"`, `"dark"` or `"system"` (follow the phone). Not set: the phone's own setting |
| `imported` | string[] | the handoff codes already brought in (the last 20), so opening the same link again changes nothing |

**The handoff code (`#import=<code>`).** A link to the app whose address ends in `#import=<code>`
brings this phone's teams to another copy of the app: the old address's move note links to the new
address with it (decision 0004), and it moves your teams to another phone. The code is plain text,
URL-encoded in the address:

```
1;f=<id>,<id>;p=<team>:<season>:<num>,...;t=<light|dark>
```

`1` is the format version. `f`: the teams followed, in order (the first is the main team): at most 30, so a
code naming more brings the first 30 and leaves the rest out.
`p`: the player picked on each team's pages, per season. `t`: the appearance, left out for the phone's
own setting. Anything that isn't a team id, a season (`2026-27`), a jersey number (1-3 digits) or a
known appearance is dropped when the code is written and when it's read. Bringing a code in: teams
already followed stay first, in their order, and new ones go after them; a player already picked and
an appearance already chosen (including "system", the phone's own setting, once picked) stay; the same
code twice changes nothing (`imported`). A team id that isn't in the league's team list (a cut-off or
mistyped link) is followed by store.js and unfollowed again by app.js once teams.json has loaded
(`dropUnknownImports`), and the note says so. The address is read with `decodeURIComponent`; a link cut
off in the middle of a `%`-escape ("…%2") drops the broken escape and keeps what came before it, so a
link shortened by a message app still brings the teams it got as far as.

**Migration from the old keys.** The migration copies and never deletes, and a `migrated` marker
makes it run once. The `rdl-*` keys stay where they are, so a rollback to the old app still reads
them. Rollback safety: on every load, if `rdl-tab` or `rdl-player` differs from the value copied last
time (the old app wrote it during a rollback), it is copied again. `rdl-look` alone doesn't make a
legacy visitor (look.js owns it).

| old key (localStorage) | new key | value |
|---|---|---|
| `rdl-tab` | `tab` | the same string |
| `rdl-sub-<tab>` | `sub:<tab>` | the same string |
| `rdl-tip-<k>` | `tip:<k>` | `"1"` becomes `true` |
| `rdl-player` | `legacy:player`, then `player:<team>:<season>` | the same number, parked until season.json says which season it is; `Store.player()` moves it for the current season only |
| any `rdl-*` key but `rdl-look` (a **legacy visitor**) and no `follows` yet | `follows` | `[<the build's team>]` via `adoptLegacy` |

Keys the Store never touches, which stay raw (read and written directly, as today):

- `rdl-tried-v`, `rdl-tried-boot`, `rdl-from-today` and `rdl-focus-search` (sessionStorage, set by app.js:
  the new-version reload guard; the one reload when part of the app didn't load; the old `#today` address
  was opened today, so Scores shows the build team's game card; the search-focus hand-off);
- `rdl-version` (not storage at all: the `<meta name="rdl-version">` tag stamped by export_site.py);
- every `rdl-score-*` key, including `rdl-score-src-*` (scorer entries and the score-source
  preference per game: scorer.js, scoremode.js).

## 9. Files that exist today (unchanged, for reference)

- `site/data/season.json`: written by `export_site.build()`. It holds the focus team's games (its
  own view), players, ratings, goalies, pp, the NCAA projection (`ncaa`), the SUNYAC race
  (`standings`), the track record and the build's health inputs. app.js loads it first.
  - `standings.rules` (standings.py `RULES`) is the SUNYAC race's rules as the Standings page shows
    them, under "Rules used, and where they come from" below the playoff bracket: `points` and
    `format` (plain sentences), `tiebreak_assumed` (the order the race uses: head-to-head points among
    the tied teams, then wins, then a coin flip), `tiebreak_note` and `sources` (`[label, url]` pairs,
    shown as links). `tiebreak_note` is plain words read by fans, shown right after the assumed order:
    why the order is assumed (the SUNYAC publishes no tiebreaker we could find, so it borrows the
    first two steps of the ECAC's published order), the evidence that this isn't the whole rule
    (2025-26: Oswego and Cortland level on points, head-to-head and wins, and Oswego seeded 2nd), and
    what schools' game reports say about shootouts breaking seeding ties. When it's missing the page
    says the conference's tiebreaker isn't published anywhere we could find. The rule labels on the
    conference page (section 6) say the same in short: SUNYAC "tiebreak assumed".
- `site/data/teams.json` and `site/data/players.json`: `teams.build()`. The index (`team`, `slug`,
  `conf`, `record`, `npi`, `npi_rank`, `field`, `live_stats` (true, false or null, as in section 3),
  `short`: the registry's abbreviation, one per team and no two the same (teams.short_names stops the
  build on a duplicate)) plus `conferences`, `display` and `conference_names` ({code: full name}, each
  from the conference's own site or the article that links it: teams.CONFERENCE_NAMES); the search list
  (players.json) `[name, num, slug]`, `name` the player's full name where the team's roster page gave one
  (section 3, `full`), else the box score's.
- `site/data/teams/<id>.json`: `teams.build()`; see section 3.
- `site/data/scoreboard.json`: `scoreboard.build()`. Today's games, plus yesterday's and tomorrow's:
  `{date, games, listing, prev: {date, games, listing}, next: {date, games, listing}}`.
  - The games come from two sources, joined: every game between two league teams on the schools'
    schedules (the season's game records, so a game is listed whether or not its school runs live
    stats), and Sidearm's list of games with live stats, which adds each game's live-stats folder and
    exact start, and games against teams outside the league.
  - The join (`scoreboard.merge`) makes each game one entry with one id. A listed game with both teams
    in the league is their game record that day (a doubleheader's by the nearer start). When Sidearm
    spells one team its own way (only one is named), it's the named team's record at the same rink
    (the same live-stats folder) or starting within 30 minutes of the listing, which then names the
    other team too, so the game isn't shown twice. A record no listing matched is still a game
    (`listed` false, the schedule's folder); a listing no record matched is a game against a team
    outside the league (`rec` null).
  - `listing`: false when Sidearm's list didn't load for that day (the games are then the schedule's alone).
  - `prev` is yesterday (its finals, for the morning after); `next` is tomorrow (today's list once the
    clock passes midnight, before the next build). `prev`'s games have no `pre` (file size).
  - Each game: `{id, start, time, home, away, home_team, away_team, home_id, away_id, home_name, away_name, site, neutral,
    folder, link, listed, rec, final, playoff, pre?}`. `id` is Sidearm's game id (the game record's id
    for a game only the schedule has); `start` is the UTC start. `home`/`away` are as listed, and
    `home_team`/`away_team` the canonical names; `home_id`/`away_id` are registry ids (null: a team
    outside the league); `home_name`/`away_name` the names to show (the registry's for a league team,
    else Sidearm's). `site` is set for a neutral site as Sidearm lists it, and `neutral` is true
    for any neutral-site game. `listed`: on Sidearm's list of games with live stats. `rec`: its game
    record's id (section 2), or null for a game against a team outside the league. `final`:
    `{home, away}` goals from the schedule once the result is in (this game's home and away), else
    null. `pre`: the pregame expected goals and shots, the home team's view (`us` = home), on today's and
    tomorrow's games that are on Sidearm's list (`listed`) between two rated teams, finished ones included
    (a final card can still say what was expected); a game only the schedule has, and every `prev` game, has none.
  - today.js reads it (the Scores tab and the Tonight panels).
- `site/data/games/<date>-<opponent>.json`: compact stat sheets for the focus team's played games
  (`export_site.compact`).

## 10. `site/data/leagues.json` (the league index)

What the app will load first (DESIGN 3.3, 12.2, 12.6): the brand strings, feature switches and service settings it
needs, the legacy contract, and every league the site has with the folder its data is in. Added in R1; the app
doesn't read it yet (R4 switches boot to it). Small: about 2 KB.

- **Produced by:** `export_site.write_index(out_dir)`, the last data step of every full build
  (`export_site.build`, after the legacy league's data), and again by update.py after the leagues `RDL_LEAGUES` names
  have built (`build_leagues`). Compact JSON, sorted keys, rewritten only when its content changes.
- **Read by (planned, R4):** the app's boot (leagues.js), alerts.js / errors.js (`app.push`, `app.errors`), every
  gated section (`app.features`, section 12), the alert job (`app.features`, alerts/tracker.py).
- **Not in the legacy league's golden manifest:** it indexes every league (tools/golden.py `INDEX_FILES`).

| field | type | meaning | example |
|---|---|---|---|
| `app.brand` | object | the published target's `name`, `short_name`, `apple_title`, `wordmark`, `description`, `independence` (brand.load(publish=True), design/brand.json) | `{"name": "Red Dragons Live", ...}` |
| `app.features` | object | every feature, flags.json's value or the default (section 12) | `{"alert.goal": true, ...}` |
| `app.push` | object or null | `{url, key, vapid_public_key}` for app alerts; `null` unless flags.json `web_push` (and supabase.json has a VAPID key), as season.json `push` | `null` |
| `app.errors` | object or null | `{url, key}` for web/errors.js; `null` unless flags.json `error_reports` | `null` |
| `app.usage` | object | `{"counts": bool}`: anonymous usage counting (R-6), flags.json `usage_counts`, off by default | `{"counts": false}` |
| `app.data_versions` | object | `{<league id>: 12 hex}`: a hash of that league's files in the built site (names and bytes; not health.json, not the index, and for the legacy league not the other leagues' folders). It changes exactly when that league's data does, so a league's files can load with `?v=<it>` and building one league changes no other league's URLs | `{"d3-womens-hockey": "1d7535890b48"}` |
| `legacy` | object | the one-team app's league and team, which every old address and phone resolves through (DESIGN 12.2): from focus.json's team through the legacy league's registry. The team has no privileges | `{"league": "d3-womens-hockey", "team": "cortland", "today_team": "cortland"}` |
| `leagues[]` | array | the legacy league first, then each other league that has finished a build (its health.json has `last_good`), in registry order. A league whose latest build failed stays, with its last good `season` and `updated` | |
| `leagues[].id`, `.code`, `.name`, `.gender`, `.level`, `.sport` | string | from registry/<league>/league.json | `"d3-womens-hockey"`, `"w3"`, `"Division III women's"`, `"women"`, `"D3"`, `"whockey"` |
| `leagues[].short` | string | the chip label: league.json `short` (the legacy league's is "D3 women's", added in the R1 review fixes) | `"D3 women's"` |
| `leagues[].root` | string | the league's folder in the site, with a slash: `"data/"` for the legacy league, `"data/<league>/"` otherwise | `"data/"` |
| `leagues[].season`, `.updated` | string | the legacy league's from season.json (`season`, `updated`); another's from its last good build (health.json) | `"2026-27"`, `"2026-12-04T11:05"` |
| `leagues[].live_params` | object or null | the league's live-model settings for odds.js (league.json `live_params`); `null` means odds.js's own built-in settings (the legacy league's model, and only its: build_league.py won't build another league without them, and check_site fails a leagues.json that lists one with null) | `null` |

The `<meta name="legacy-team" content="<id>">` in index.html (export_site.publish_web, every build including previews)
carries `legacy.team` for store.js before any data has loaded.

## 11. `site/data/today.json` (today's games, every league)

Slim rows for the first screen (DESIGN 12.6), keys short because a busy Saturday has 100+ rows. Added in R1; the app
doesn't read it yet.

- **Produced by:** `export_site.write_index`, with leagues.json, from each listed league's built `scoreboard.json`:
  its block (the top day, `next` or `prev`) whose `date` is today (Eastern, when written). A league with no such
  block has no rows. Rewritten only when something other than `built` changes.
- **Not in the legacy league's golden manifest** (tools/golden.py `INDEX_FILES`).

Top level: `{"date": "2026-12-04", "built": "2026-12-04T12:00:00-05:00", "rows": [...], "c": {...}}`.

| row field | type | meaning | example |
|---|---|---|---|
| `l` | string | league id (legacy league rows too) | `"d3-womens-hockey"` |
| `id` | string | the scoreboard row's game id (team ids qualified outside the legacy league, where every row's is `"<date>-<code>--..."`: its game record's, else `"<date>-<home id>-<away id>"`, and a game against a team outside the league `ids.outside_record_id`'s `"<date>-<code>--x-<team slug>-<opponent slug>"`; the legacy league's listed-only rows keep Sidearm's number, written as a string: `"900023"`) | `"2026-12-04-st-john-fisher-canton"` |
| `h`, `a` | string or null | home and away team ids: bare in the legacy league, `<code>--<slug>` elsewhere; null for a team outside the league | `"st-john-fisher"` |
| `hn`, `an` | string | the names to show (scoreboard `home_name`/`away_name`) | `"St. John Fisher"` |
| `hs`, `as` | string or null | short codes from the league's registry | `"SJF"` |
| `f` | string or null | the live-stats folder that carries the game | `"sjfc"` |
| `sp` | string | Sidearm sport code of the league's feeds | `"whockey"` |
| `st` | string or null | puck drop, UTC | `"2026-12-04T18:00:00Z"` |
| `pre` | object or null | pregame expected goals and shots per 60, home side's view, as scoreboard.json `pre` (`{us, them, usShots, themShots}`, `us` = home); null once final or unknown. **Rates, not probabilities**: the app turns them into win chances with odds.js, as today | `{"us": 2.044, "them": 4.646, "usShots": 20.83, "themShots": 53.86}` |

`c`: `{<team id>: "#rrggbb"}`, the registry `color` of each team in `rows` that has one (none recorded yet, so `{}`).
R4 may widen each entry to the per-theme colours it derives (UI-SPEC 4.4).

## 12. Features (entitlements, DESIGN 12.7)

The named features that could one day be limited (owner requirement R-9; no payments now). One check, written twice:
`features.allowed(name, ctx)` (features.py: the build and the alert job) and `Features.allowed(name, ctx)`
(web/features.js: the app); test_features.py proves the names, defaults and answers match.

- **Switches:** flags.json `features` (separate from the ops switches there). A build fills in every name and
  publishes them as leagues.json `app.features`; a name that isn't a feature, or a value of the wrong shape, stops
  the build. The app and the alert job read only the published block.
- **Value:** `true` / `false`, or `{"on": bool, "leagues": {<league id>: bool}, "teams": {<team id>: bool}}`: the
  team's own setting wins, then its league's, then `on`; a missing `on`, or a name the block leaves out, is the
  default. `ctx` is `{league, team}` (either may be missing).
- **Defaults:** every feature on (today's public behaviour).

| name | covers | wired (R1) |
|---|---|---|
| `alert.goal` | goal alerts, and the score-update/correction alerts | tracker.py `process` |
| `alert.period` | end-of-period alerts | tracker.py `process` |
| `alert.final` | final-score alerts | tracker.py `process` |
| `alert.start` | the game-under-way alert on joining a game already going, and the missing-feed warning | tracker.py `process`, `follow_game` |
| `alert.player` | alerts about the followed player (private: the owner's ntfy channel only) | tracker.py `focus_plays`, `enrich` |
| `odds.live` | the live win chance on game screens and the board | R4 |
| `odds.in_alerts` | the win-chance line in alerts | tracker.py `enrich` |
| `stats.whatmatters` | What matters | R4 |
| `stats.players` | player stats (a team's Players screen) | R4 |

In the alert job a kind that's off isn't sent, and the game's state moves on exactly as if it had been (so turning
a kind back on mid-game never replays old alerts). A game or pick that names no league is the legacy league's; an
app-alert pick that names one is checked against that league's switches.

`lint.py` (`feature_problems`) checks both halves: every alert kind tracker.py `_process` sends has a feature in
`KIND_FEATURE` and is filtered through it, and every web/*.js line that shows a gated section (a win chance worked
out with `O.prob(`, What matters, player stats) has a `Features.allowed("<name>"` call on it or in the 15 lines before.
The screens call it from R4 on, so the UI half is a ratchet: each file keeps at most the ungated sections it had on
Jan 2 2027 (`FEATURE_UNGATED`), to be none by the end of R4.

## 13. `site/data/<league>/health.json` (each other league's build)

Written by build_league.py (DESIGN 12.5) for every league but the legacy one (whose health is data/health.json). A
job file: published, never loaded by phones, not part of the site version or the league's data version.

| field | meaning |
|---|---|
| `league`, `ok`, `built` | the league, whether this build finished and was swapped in, when it ran |
| `last_good`, `season`, `updated`, `v` | from the last build that finished: when, its season, its data stamp (unchanged while `v` is), its data version. A failed build keeps them |
| `steps` | `{crawl, fit, pbp, export}`: `"ok"` or why not; a build stopped mid-step (SIGTERM, Ctrl-C) keeps the ones that had finished |
| `sections` | the export's sections (`export_site.LEAGUE_SECTIONS`): `"ok"` or `"skipped: ..."` |
| `error` | null, or what made the build incomplete |
| `note` | (returned and printed only, not in the file) a stop that arrived after the swap had finished: the build counts as done |
| `repo_data` | after a failure: what happened to the league's tracked data (normally "left as it was": the build only ever wrote its staging copy; after a swap that stopped part-way, what was put back) |

## 14. `site/data/<league>/ncaa.json` (each other league's NCAA projection)

The season's NCAA projection of a league other than the legacy one (whose projection is season.json `ncaa`):
`ncaa.build(R, per_team=True)` less its per-team parts (`matters` go to `data/<league>/matters/<id>.json`, `races`
into the conference pages), plus `updated`. Written by `export_site.write_league` (section "ncaa"); build_league.py's
completeness check requires it (`EXPECTED_SITE`). Compact JSON, sorted keys, `updated` kept when nothing else changed.

| field | meaning |
|---|---|
| `table` | each team's NPI now and projected, and its chances: field, automatic bid, at-large, bye, each round (season.json `ncaa.table`'s rows) |
| `bracket` | the most likely bracket: `seeds`, `first_round`, `quarters`, `aq`, `at_large`, `path`, `first_out`, `finals_site` (null when this season's finals venue is not recorded) |
| `rules` | the NCAA page's rule texts (`field`, `npi`, `bracket`, `approximations`, `checks`, `sources`) for this season: a never-carry sentence (the finals venue) only in its own season |
| `schedule_gaps` | per conference, the games its teams' schedules are missing (as season.json `ncaa.schedule_gaps`) |
| `conference_champions`, `conference_rules` | each automatic-bid conference's likeliest champions; where each conference's rules come from |
| `sims`, `games_played`, `games_left`, `updated` | the simulation count, the games behind it, when it was built |

No `what_matters`: that is the build team's (league.json `build_team`, D3 women's only, DESIGN 12.2).

Teams by id (DESIGN 12.3, `export_site.ncaa_with_ids`): `table[]` and `bracket.seeds[]` rows keep `team` (the
canonical name) and add `id`; `bracket.first_round[]` rows add `home_id`/`away_id`, `bracket.quarters[]` rows `host_id`
(null when the host is a game's winner). Everything that only lists or keys teams holds ids: `bracket.aq`
(`{conf: id}`), `bracket.at_large` and `bracket.first_out` (`[id]`), `bracket.path` (`{id: {...}}`),
`conference_champions` (`{conf: {id: chance}}`) and `schedule_gaps[conf].teams` (`{id: {...}}`). The legacy league's
season.json `ncaa` keeps its names. Likewise each other league's team files add `opp_id` (the opponent's id, null for a
team outside the league) to `results[]`, `upcoming[]` and `stats.last5[]` rows.

## Open questions

1. Where the registry is published: as `site/registry/...`, or folded into `site/data/teams.json`?
   The fixture keeps the path the brief gave, under `fixtures/site/`.
2. `canon` in the registry is an addition to the brief. It is needed while ratings.json and the
   ncaa.py output are keyed by canonical name.
3. The game record has no `conf`, `ot` or `so`. Standings points and the "OT" label need them, and
   for now they are only in `results[]`. Add them as `conf: bool` and `final.ot` / `final.so`?
4. Should a legacy visitor also get `onboarded = true`, so the people who already use the app skip
   the picker? The brief doesn't say. This doc leaves it unset.
5. `rdl-look` (the new-look preview switch in look.js) isn't in the brief's migrate list or its
   raw list. This doc treats it as raw.
6. Nicknames, `live_host` and colors need a recorded source per team before they can be filled in.
