# Live college hockey, for any team

A phone web app for following college hockey live: scores, live win-chance charts, standings, NCAA
tournament projections and goal alerts, for whichever teams you follow. It began as "Red Dragons Live"
for SUNY Cortland women's hockey (NCAA Division III) and is being made general, so nothing should be
specific to one team, division, gender or sport. The app's name lives only in `design/brand.json`: the
public address keeps "Red Dragons Live" until the owner switches it (one edit, RUNBOOK.md), and previews
show the working name, which isn't cleared yet (docs/decisions/0001-name.md). Coverage today is NCAA D3 women's hockey,
built from the official live-stats feeds and box scores that schools already publish, plus a tool for
tracking one player's ice time and puck possession from the game video.

- **The app:** https://thepbain.github.io/red-dragons-live/
- How the odds work and what's been tested: MODEL.md. What runs where, and fixes: RUNBOOK.md.

## Requirements

- **Python 3.9 or newer** (tested on 3.9.6 and 3.14.7). Standard library only; Pillow is needed
  only to redraw the app icons (`tools/make_icons.py`).
- **Node.js 18 or newer** (tested on 26.4) for the JavaScript tests.
- **An internet connection** for building the site and fetching the published copy (`tools/setup.py`): the
  build reads schedules and box scores from school athletics sites and NCAA.com, then keeps a copy in
  `data/cache/`. The tests need none: they run with the network blocked, on saved copies.
- Only for the video tools: macOS (Apple Vision text recognition) and `ffmpeg`.

Nothing needs configuring to run the tests or the app. The live system keeps its secrets in
GitHub's secret settings (names only: `NTFY_TOPIC` for alerts, `NTFY_OPS_TOPIC` for system messages,
`SUPABASE_SECRET_KEY` for the scorer data backup, `VAPID_PRIVATE_KEY` for app alerts later); see RUNBOOK.md.

## Running it

A fresh copy: `python3 tools/setup.py` checks the tools, fetches the published site into `site/` and
runs every test (strict).

```
python3 test.py                  # every test: odds model, ratings, feed readers, standings,
                                 # NCAA projection, the built site, app screens, goal alerts.
                                 # Offline, on saved copies (about 5 minutes).
cd site && python3 -m http.server 8000
```

Then open http://localhost:8000/ (a phone-width window looks best).

- **See a live game without waiting for one:** http://localhost:8000/?demo=2026-12-01 replays the
  Dec 1 game at Williams through the live tracker at 30x speed (`&speed=60` for faster).
- `python3 update.py --dry-run` rebuilds the whole site from the data in a scratch copy and lists what
  would change; it publishes nothing. `python3 update.py --quick` rebuilds and publishes.
- `python3 tools/evaluate.py 2025-26` is the accuracy test of the pregame odds: every game of a past
  season predicted only from games before it.
- The video tagger: `python3 server.py`, then http://localhost:4600 (`report.html` shows the saved tagging).

## Using the app

Five tabs along the bottom:

- **My teams:** the teams you follow (tap Edit teams, or Follow on any team's page). For Cortland: its
  next game with its win/tie/loss odds, or the live tracker while a game is on (score, clock, power
  plays, shots, odds updated after every play, and a chart you can hold a finger on to see earlier
  odds), where it stands, other D3 games tonight that matter to it, and what's next. Any other team:
  its game today (live score), next game and last result. A phone that used the old Cortland-only app
  already follows Cortland.
- **Scores:** every D3 game today, live first; each opens its game page. On Cortland's game days its
  live tracker is on top for anyone who follows Cortland or its opponent, follows no one yet, or came
  from a goal alert.
- **Standings:** the NCAA tournament projection, the SUNYAC race (10,000 simulated seasons) and
  bracket, and "what matters": which results would change Cortland's chances most.
- **Teams:** every D3 women's team and player; tap a team for its page (schedule and results, players,
  team stats, standings; Cortland's adds per-game player lines and replays), and follow it there.
- **More:** how the odds have done so far this season, team ratings, and how the odds work. More >
  Settings: the appearance (same as the phone, light or dark), the teams you follow, and a link that
  brings those teams to another phone or browser (`#import=…`, docs/data-contracts.md section 8).
- **When the app moves to its new address** (decision 0004): `targets.legacy.moved_to` in
  `design/brand.json` makes the old address's pages say so, with a link that brings each phone's teams
  along (RUNBOOK.md, "Moving the app to a new address").

Goal alerts reach phones through ntfy (`alerts/`), with the live odds in each alert.

## How it fits together

### Red Dragons Live (phone site)

Everything is one public repo, ThePBain/red-dragons-live: code and data on `main`, the built site on
`gh-pages` (GitHub Pages; checked out in `site/`). Tests: `python3 test.py`
(publishing runs the quick ones first and refuses to publish if they fail).
- **Live**: on game day the page reads Sidearm's public live-stats feed directly (it allows
  cross-site requests), so it follows the game by itself anywhere, Mac on or off: score,
  clock, power plays, pulled goalies, shots, win/tie/loss odds, next-goal swings, chart, log.
- **The app** (`web/app.html`; `web/app.js` holds the shared helpers, pages and tabs; each tab's
  screens have their own file: `web/today.js` (My teams and Scores), `web/game.js`, `web/scoremode.js`,
  `web/hub.js` (every team's page, #t/<id>), `web/teams.js` (search and follow), `web/standings.js`,
  `web/more.js`). Plain scripts, no build step. Every live feed comes through `web/livefeed.js`
  (one fetch per school's folder however many screens show its game; tests `node test_livefeed.js`).
- **Odds model** (`web/odds.js`, tests `node test_odds.js`): Poisson goals from team ratings;
  in-game updates from shots on goal (Bayesian), power plays / 5-on-3, late pulled goalies,
  3-on-3 OT then tie (playoffs: OT until a goal). Finished games are replayed from their
  real play-by-play.
- **Ratings** (`ratings.py`): every box score of Cortland's opponents and their opponents,
  Poisson attack/defence on goals and shots, blended by what predicted best in a
  backtest (each game predicted from earlier games only). `data/ratings.json`.
- **Stat sheets for every game** (`boxscore.py`): box score pages converted into the live
  feed's format, checked against a saved live feed. `sheets/`.
- **Update** (`update.py`): sheets, ratings, clock-sync new home replays, export
  (`export_site.py`), push. Runs at 6:38 AM and 11:45 PM (LaunchAgent `com.pbain.rink-update`).
- Test a game day without a game: `site/index.html?today=2026-12-01&feed=sim.json`.
- **Cloud season updates** (`.github/workflows/season.yml`):
  box scores, ratings, rebuild, publish to `gh-pages`, new data committed back to `main`. 6:38 AM, 1:45, 2:45, 5:15, 6:15 PM, 11:45 PM ET. The Mac
  (`update.py`) pulls that data first, does replays and tags, and only refreshes stats itself if the
  cloud's ratings are 2+ days old. On game days the cloud publishes `alerts/next-game.json` ~1-3 h
  before puck drop and then starts an alerts pass, so a late GitHub schedule can't miss a game.
- **On the site since 2026-11-28 (to-do items 6-12)**: fitted in-game settings (`tools/calibrate.js`
  on every converted box score in `data/pbp/`, kept only where both halves of the games agree);
  ratings that pick their own pull-toward-average by backtest; model scorecard (each game graded
  on the odds published before it, logged in `data/predictions.json`, or rebuilt from earlier
  games only); opponent scouting + Cortland team stats (`scouting.py`); SUNYAC race (`standings.py`,
  10,000-run simulation, verified points rules); D3 scoreboard (`scoreboard.py`, every D3
  women's game with live stats today, scores live from each feed); followed-player alerts (that player's goals and
  assists called out, their penalties, season line on finals) in the alert tracker.
- **Auto-publish**: `watch.py` runs every minute (LaunchAgent `com.pbain.rink-publish`); if the
  app code, tags, sheets, ratings or the alert tracker changed and have sat for 15 s, it runs
  `update.py --quick` (rebuild + push). The site stamps `version.json` and script URLs; open pages
  check every 2 minutes and on return to the tab, and reload themselves. Edit to phone: ~1 minute.
- **Goal alerts** run on GitHub Actions in the same repo (`.github/workflows/alerts.yml`, running the
  copy of `alerts/tracker.py` that the build publishes to `gh-pages`). Alerts
  carry the live win odds, the followed player's line, and open this site. The update runs at
  6:38 AM and 11:45 PM so a same-night game is on the site before morning.

### The video tracker, piece by piece

1. **Feed stats** (done): `feed_stats.py`. G, A, shots/attempts, +/-, blocks, faceoffs,
   PIM and an event timeline for one player, from the Sidearm live feed. Works live or on a
   saved `game.json`.
   `python3 feed_stats.py cortland --number 7` (or a path to a saved feed).
2. **Stream + clock sync** (done): `hudl.py` lists home-game replays on Hudl and resolves
   their 270p–1080p streams; `clocksync.py` reads the on-screen clock once per second with
   Apple Vision OCR and builds `games/<id>/clockmap.json`, mapping video time ↔ game time.
   `python3 hudl.py list` → `python3 clocksync.py 4840978 --check`
   (about 4 min per game, mostly the download. `--check` grabs 1080p frames at each feed goal.)
   On the Buffalo State game all 5 goals landed within ~2 s. Quirks it handles: the period
   label lags (it read "2nd" 2½ min into the 3rd), intermission shows "2nd 15:00",
   the archive drops a few seconds here and there, and junk readings during replays.
   Tests: `python3 test_clocksync.py`.
3. **Shift tagger** (done): `python3 server.py`, then open http://localhost:4600. Plays the
   Hudl replay in the page (no download); press **S** when she steps on and off. Live:
   TOI (game-clock time, so stoppages don't count) by period and by even strength/PP/PK,
   shift count/avg/longest, and while she's on: goals, +/-, shots on goal and attempts for
   and against. Flags any goal where the official on-ice list disagrees with your tags.
   Saves to `games/<id>/shifts-<number>.json` (and the browser, as backup).
   Keys: Space, S, Z undo, ←/→ 5 s (Shift = 1 s), J/L 30 s, N/P skip to next/previous
   period, 1–4 speed. Tests: `node test_stats.js`.
4. **Possession tagger** (done, same page): hold **F** while she has the puck (a tap =
   one-touch play), then label how it ended: **Q** pass, **W** shot, **E** lost it, **R**
   dump/clear. A touch right before one of her shots on the official sheet labels itself
   "shot". Shows possession time and touches (total, per period, per shift), avg/longest
   touch and how touches ended. Flags touches outside her shifts, and her official shots
   with no touch tagged. For a fast second pass: **O** plays only her tagged shifts, and
   **[ ]** jump between shifts. Saved in the same `shifts-<number>.json`.
5. **Game report** (done): http://localhost:4600/report.html (or "Report →" in the tagger).
   Season tiles (official G/A/SOG/+/- plus tagged TOI, shifts, possession, on-ice attempt
   share), ice-time and possession charts per game, a game log, and per game: a shift
   chart (her shifts, puck touches, goals for/against by period), official line, ice time
   split, on-ice stats, possession breakdown, how many tag-vs-sheet warnings remain, and a
   one-paragraph text recap with a Copy button. Uses the same `web/stats.js` math as the
   tagger, so the numbers always match.
6. **Lineup review** (done, in the tagger): press **V**. The clock map shows exactly when
   every faceoff happens (the clock sits still, then restarts at the drop: 57 of the 58
   logged faceoffs found on Buffalo State, the miss predates the replay). Review jumps to
   each one, plays the lineup setting up and pauses; answer **Y**/**N** (is she on?).
   Faceoffs she took are answered from the official sheet. After 3 answers per centre it
   learns her line ("#16 took the draw; she was on for 5 of 5 of #16's faceoffs") and
   suggests; **Enter** accepts. Sheet hints show when she shot / was on for a goal before
   the next whistle. **D** drafts shifts from the answers: each starts in the stoppage
   and ends at the next whistle or after ~50 s of clock (those ends are marked ⚠ "end?"
   because she probably changed on the fly; nudging the end clears the mark). Changes on
   the fly that start mid-play still need watching; the goal warnings catch some.

   *Automatic number reading was tried and dropped* (code removed 2026-11-28; it's in the
   git history; conda env `rink` with EasyOCR kept): player detection and team-by-jersey-colour
   worked, but on Cortland's white home jerseys only ~20% of players show a legible number in a
   frame and EasyOCR read 3 of 14 correctly.

Why tag 3 and 4 by hand first: a single wide broadcast camera at D3 resolution makes
jersey numbers a few pixels tall and players overlap in every board battle. Fully
automatic per-player tracking is what NHL does with chips in jerseys and many cameras.
One person tapping a key for one player is close to 100% accurate and costs no more than
watching the game. Piece 6 then cuts down the tapping.

### Notes

- Stat sheets: the Sidearm live feed only holds a school's latest game. The goal-alert
  tracker (`alerts/`) now saves every game's full feed to
  `alerts/feeds/<date>-<opponent>.json` while it watches, and keeps re-saving it
  for an hour after the final (scorers fix assists late). `feeds.py` finds a broadcast's
  sheet there by date; a hand-saved `games/<broadcast id>.feed.json` wins if present. Away
  games (no Cortland replay) still show in the report with her official line.
  Games before 2026-11-28 other than Buffalo State have no saved sheet.
- Away games stream on the home school's service, which isn't covered yet.


### Pointing the app at another team (groundwork)

`focus.json` names the team the app is about. The data side reads it through `focus.py`:
ratings crawl, NCAA projection ("what matters"), team pages, scouting, pregame odds and the live
feed matching. To follow another team: edit `focus.json`, set the alert tracker's `config.json`
(schedule URL, home feed folder, focus player), and rebuild. Still written for Cortland:
- the app's wording (the `web/` scripts: "Cortland wins", page titles, tiles), about 60 places;
- the conference race (`standings.py`: SUNYAC members and rules);
- game replays (`hudl.py`: Cortland's Hudl site, `hudl_site` in focus.json is ready for it).
