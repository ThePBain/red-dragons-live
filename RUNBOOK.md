# Red Dragons Live: runbook

What runs where, and what to do when something looks wrong. Nothing here contains a secret value.

## What runs where

| Piece | Where | When |
|---|---|---|
| Season update (stats, ratings, NCAA projection, site) | GitHub Actions, private repo `ThePBain/rink-tracker`, workflow "Season update" | 6× a day |
| Same, from the Mac | LaunchAgent `com.pbain.rink-update` (`update.py`) | 6:38 AM and 11:45 PM |
| Publish after an edit | LaunchAgent `com.pbain.rink-publish` (`watch.py` → `update.py --quick`) | within a minute of a change |
| Goal alerts | GitHub Actions, public repo `ThePBain/red-dragons-live`, workflow "Game alerts" | every 15 min; stays on through a game |
| Health check | same public repo, workflow "Health check" (`alerts/health.py`) | 8:15 AM Eastern daily |
| The site | GitHub Pages: https://thepbain.github.io/red-dragons-live/ | rebuilt by any of the above |

## Keys and secrets (names only)

- `NTFY_TOPIC`: the alert channel. GitHub secret in `red-dragons-live`; locally only in `~/cortland-tracker/config.json` (never committed).
- `SITE_DEPLOY_KEY`: lets the private repo's cloud job publish the site. Secret in `rink-tracker`, deploy key on `red-dragons-live`.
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

**The live clock or score looks wrong**
- The app reads the home team's official live stats. Scorers fix mistakes; the app ignores a lower score unless it lasts 90 seconds.
- "clock stopped / clock running" under the score says whether the app thinks play is on.
- "No new plays for X min" means the scorer is behind; odds are as of the last play.

**A team's numbers look off**
- Check `site/data/health.json` (or the health message): "Every team's results" and "Team names" flag schedule pages that stopped reading and new name spellings. New spellings go in `ratings.ALIASES`.

**Phone shows an old version**
- Close the app completely and reopen it. If it still looks old, pull down from the top to refresh.

## Routine checks
- `python3 test.py`: everything (math, feeds, screens, alerts). `python3 test.py --quick` runs before every publish.
- `python3 tools/evaluate.py 2025-26`: the honest accuracy test of the pregame odds.
- `node tools/evaluate_live.js 2025-26`: the same for the live odds.
- February: `python3 tools/npi_check.py official.txt` once the NCAA publishes its NPI table.

## Needs you
- Ice-time accuracy: tag two full games in the Mac tagger (`python3 server.py`, then open http://localhost:4600) so the "~5 min" estimate can be checked against real ice time.
