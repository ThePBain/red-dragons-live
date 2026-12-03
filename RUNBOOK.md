# Red Dragons Live: runbook

What runs where, and what to do when something looks wrong. Nothing here contains a secret value.

## What runs where

| Piece | Where | When |
|---|---|---|
| Season update (stats, ratings, NCAA projection, site) | GitHub Actions, repo `ThePBain/red-dragons-live`, workflow "Season update" | 6× a day |
| Same, from the Mac | LaunchAgent `com.pbain.rink-update` (`update.py`) | 6:38 AM and 11:45 PM |
| Publish after an edit | LaunchAgent `com.pbain.rink-publish` (`watch.py` → `update.py --quick`) | within a minute of a change |
| Goal alerts | same repo, workflow "Game alerts" (runs the copy published on `gh-pages`) | every 15 min and after each cloud publish; stays on through a game |
| Health check | same public repo, workflow "Health check" (`alerts/health.py`) | 8:15 AM Eastern daily |
| The site | GitHub Pages from the `gh-pages` branch: https://thepbain.github.io/red-dragons-live/ | rebuilt by any of the above |

## Keys and secrets (names only)

- `NTFY_TOPIC`: the alert channel. GitHub secret in `red-dragons-live`; locally only in `alerts/config.json` (never committed).
- Nothing else is secret. `focus.json` (which team the app follows) is public on purpose.

## When something's wrong

**No goal alerts during a game**
1. GitHub → `red-dragons-live` → Actions → "Game alerts": is a run in progress?
2. If not, start one: "Run workflow" (mode `cloud`). Restarting mid-game is safe: the record of alerts already sent is saved even when a run is cancelled, so the new run won't repeat them.
3. Test the channel: "Run workflow" with mode `test` sends a test alert.

**The site hasn't updated**
1. The health check messages you if the site is 30+ hours old.
2. On the Mac: `python3 ~/rink-tracker/update.py --quick` rebuilds and publishes now (tests run first; a failing test blocks the publish and says why).
3. If it says "another update is running", wait a minute (only one update runs at a time).
4. A Mac publish that didn't go out (offline, a failing test, or the cloud published newer ratings
   while the Mac was building) is tried again by the watcher the next minute. The Mac never puts
   older ratings over the cloud's.

**A publish broke something (the app looks wrong after an update)**
1. `python3 ~/rink-tracker/update.py --rollback` lists the recent publishes; `--rollback 1` puts the
   site back one publish (2 = two back, ...). History is kept, nothing is deleted.
2. A rollback also puts the site **on hold** (a `HOLD` file on `main`), so neither the Mac
   nor the cloud job publishes over it.
3. Fix the code, check it with `python3 update.py --dry-run` (builds a copy, checks it, lists the
   odds that would move; publishes nothing), then `python3 update.py --release` and publish.

**The live clock or score looks wrong**
- The app reads the home team's official live stats. Scorers fix mistakes; the app ignores a lower score unless it lasts 90 seconds.
- "clock stopped / clock running" under the score says whether the app thinks play is on.
- "No new plays for X min" means the scorer is behind; odds are as of the last play.

**A team's numbers look off**
- Check `site/data/health.json` (or the health message): "Every team's games", "Missing scores",
  "Score disagreements" and "Team names" flag schedule pages that stopped reading, games with no
  score, two sources disagreeing on a score (the home school's is used), and new name spellings.
  New spellings go in `ratings.ALIASES`.
- Anna Maria (Dec 2026): its site moved and shows a maintenance page, and no opponent lists them, so
  they have no results. Listed in `ncaa.KNOWN_NO_GAMES`; take it out once their page is back.
- Mass Liberal Arts (Dec 2, 2026): moved to PrestoSports (`athletics.mcla.edu/sports/wice/...`), which
  answers automated reads with an empty bot check (not worked around). That empty answer had already
  replaced the cached copy of their schedule, so their games come only from opponents and NCAA.com.
  Since then: every schedule that reads is saved in `data/schedules/<season>.json` and used when a page
  stops reading (the health check names those teams), and an empty answer never replaces a cached page.
- **Fixing a result yourself:** `data/manual.json` beats every source (ratings, standings, NCAA
  projection, team pages). The health check lists what's in use and anything it couldn't understand.
  ```json
  {"games": [
    {"date": "2026-11-21", "home": "MCLA", "away": "Salem St", "gh": 1, "ga": 2, "note": "from the box score"},
    {"date": "2026-12-05", "home": "Cortland", "away": "Utica", "gh": 3, "ga": 2, "ot": true},
    {"date": "2026-12-12", "home": "Anna Maria", "away": "Curry"},
    {"date": "2026-11-14", "home": "Utica", "away": "Elmira", "remove": true}
  ]}
  ```
  `gh`/`ga` = home/away goals (a shootout game is a tie plus `"so": true, "so_winner": "home"`). No score =
  a scheduled game. Same game = the same two teams within a day. Delete an entry once a source has it right.
- Names NCAA.com uses for programs that aren't NCAA-eligible go in `ncaa.KNOWN_OUTSIDE` (e.g. "WestConn").

**Health messages**
- "Cloud minutes": the repo is public, so GitHub Actions minutes are free; the check warns only if
  season runs start taking 15+ minutes.
- If the alert channel (ntfy) itself can't be reached, the daily health job fails instead of
  messaging, and GitHub emails you about the failed run.

**Phone shows an old version**
- Close the app completely and reopen it. If it still looks old, pull down from the top to refresh.

## Routine checks
- `python3 test.py`: everything (lint, math, feeds, site data, screens, alerts). `python3 test.py --quick` runs before every publish.
- Every publish logs the odds that moved 10+ points (`update.log`, "change:" lines); big moves with no new games usually mean a bug.
- `python3 tools/evaluate.py 2025-26`: the honest accuracy test of the pregame odds.
- `node tools/evaluate_live.js 2025-26`: the same for the live odds.
- `MODEL.md`: how the odds work, every setting's test, and the ideas already tried and rejected.
- February: `python3 tools/npi_check.py official.txt` once the NCAA publishes its NPI table.

## Game nights
- The alert job logs how often the feed's clock updated ("header clock: ... seconds between
  changes") at each final: GitHub → `red-dragons-live` → Actions → the game's "Game alerts" run. If
  the median is over 25 s, the app's clock estimate between updates should be revisited.
- No live stats, or they stopped: Today → "Score this game yourself" (or "Live stats stopped? Score
  it yourself"), or go to `#score`. Tap goals, shots on goal, penalties, pulled goalies and period
  ends; a goal or penalty opens an editor for the scoreboard's time and the player. The Today card
  then runs from your entries ("Your scoring"); if the game has a feed, the scoring page can switch
  back to the official stats. Entries stay on that phone only (localStorage) for now; entries more
  than 6 hours old aren't shown as live (a practice run won't take over game day: clear it anyway).

## Needs you
- Ice-time accuracy: tag two full games in the Mac tagger (`python3 server.py`, then open http://localhost:4600) so the "~5 min" estimate can be checked against real ice time.
