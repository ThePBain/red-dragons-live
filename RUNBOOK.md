# Runbook

What runs where, and what to do when something looks wrong. Nothing here contains a secret value.

## What runs where

| Piece | Where | When |
|---|---|---|
| Season update (stats, ratings, NCAA projection, site) | GitHub Actions, repo `ThePBain/red-dragons-live`, workflow "Season update" | 6× a day |
| Same, from the Mac | LaunchAgent `com.pbain.rink-update` (`update.py`) | 6:38 AM and 11:45 PM |
| Publish after an edit | LaunchAgent `com.pbain.rink-publish` (`watch.py` → `update.py --quick`) | within a minute of a change |
| Goal alerts | same repo, workflow "Game alerts" (runs the copy published on `gh-pages`) | every 15 min and after each cloud publish; stays on through a game |
| Health check | same public repo, workflow "Health check" (`cloud/health.py`, published as `alerts/health.py`) | 8:15 AM Eastern daily |
| Scorer data backup | workflow "Supabase backup" (`tools/supabase_backup.py`) into `data/supabase/` | 4:07 AM Eastern daily |
| The site | GitHub Pages from the `gh-pages` branch: https://thepbain.github.io/red-dragons-live/ | rebuilt by any of the above |

## Keys and secrets (names only)

- `NTFY_TOPIC`: the family alert channel (goals, periods, finals). GitHub secret in `red-dragons-live`; locally
  only in `alerts/config.json` (never committed).
- `NTFY_OPS_TOPIC`: the private ops channel, for you only: publish failures, backup warnings, GitHub's schedule
  stopping, the daily health check. GitHub secret (used by "Health check"); on the Mac, `ntfy_ops_topic` in
  `alerts/config.json`. Until it's set, those messages go to the family channel as before. The backup refuses
  to commit either topic, and neither is copied into the published `alerts/` settings.
- `FOCUS_PLAYER`: the number of the one player the family channel calls out (goals, assists, line and
  penalties; alerts/README.md, "The followed player"). GitHub secret (used by "Game alerts"); on the Mac,
  `focus_player` in `alerts/config.json`. Unset: no player lines. Never in the repo, the site or the job's log.
- `SUPABASE_SECRET_KEY`: the database's admin key, used by the nightly Supabase backup and, only while the
  repository variable `WEB_PUSH` is "on", by "Game alerts" (to read the phones signed up for app alerts).
  GitHub secret only; it's never on the Mac or in the repo.
- `VAPID_PRIVATE_KEY`: the push key for goal alerts sent from the app (Web Push). GitHub secret only; "Game
  alerts" gets it only while the repository variable `WEB_PUSH` is "on". Its public half is `vapid_public_key` in `supabase.json`. Alerts from the app are
  **off** on this address (`flags.json`, `"web_push": false`): push addresses are tied to the web address,
  so ones made here would be lost at the move to the new one. Making a new pair turns off every phone's
  alerts (they'd have to tap "Turn on" again), so keep it.
- `PREVIEW_DEPLOY_KEY`: a deploy key that can write only to the preview's own repository (the unlisted preview
  of `next`, "Preview of next" workflow), with the repository variable `PREVIEW_REPO` naming that repository.
  GitHub secret only; until both are set the workflow builds the preview as a download and deploys nothing.
  Setup: ops/preview.md.
- Database rules live in `supabase/` as numbered SQL files, each run once, in order, in Supabase's SQL
  Editor (only you can; nothing here holds the database password). `supabase/002_hide_accounts_and_limit.sql` hides
  scorers' account ids from readers, limits entries to 30 a minute per account, and takes events off live
  updates until shared scoring is built. `supabase/003_push_subscriptions.sql` holds the phones that turned
  on goal alerts in the app: the app can add one, only the alert job can read or delete them, at most 5,000.
- Weekly copy outside GitHub: the Mac's update run bundles every branch (plus player tags, which GitHub never
  gets) into iCloud Drive, "Red Dragons Live backups", keeping 8 weeks. Restore: `git clone <file>.bundle`.
- Public on purpose: `supabase.json` (the database URL and its publishable key, which can only do what the
  database's rules allow) and `focus.json` (which team the app follows).
- The repo is public, so the Mac's backup adds only files already in the repo and new generated data
  (`data/`, `sheets/`, clock maps), and scans what it's about to commit for the alert topic and key-shaped
  text first. If it finds one it commits nothing, and after 3 tries sends a "backup stopped" alert.
  Player tags (`games/<id>/shifts-*.json`) never go up.

## When something's wrong

**No goal alerts during a game**
1. GitHub → `red-dragons-live` → Actions → "Game alerts": is a run in progress?
2. If not, start one: "Run workflow" (mode `cloud`). Restarting mid-game is safe: the record of alerts already sent is saved even when a run is cancelled, so the new run won't repeat them.
3. Test the channel: "Run workflow" with mode `test` sends a test alert to the family ntfy channel.
   (This job never sends Web Push: it has no push keys on purpose.)

**The site hasn't updated**
1. The health check messages you if the site is 30+ hours old.
2. On the Mac: `python3 ~/rink-tracker/update.py --quick` rebuilds and publishes now (tests run first; a failing test blocks the publish and says why).
3. If it says "another update is running", wait a minute (only one update runs at a time).
4. A Mac publish that didn't go out (offline, a failing test, or the cloud published newer ratings
   while the Mac was building) is tried again by the watcher the next minute. The Mac never puts
   older ratings over the cloud's. After 3 failed tries in a row your phone gets a "can't publish" alert.
5. The Mac backs up `main` to GitHub *before* it publishes: if the backup can't go up (a code conflict,
   a secret found), it doesn't publish either, so the site never runs code GitHub doesn't have.
6. After merging a branch by hand you don't need to push first any more: update.py brings in the
   cloud's commits with a merge (not a rebase) whenever a merge is waiting to go up.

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
  "Score disagreements", "Double counts" and "Team names" flag schedule pages that stopped reading,
  games with no score, sources disagreeing on a score (the best-supported score is used), the same
  game counted twice, and new name spellings. Any one of these warns; settle a game in
  `data/manual.json` and it stops warning. New spellings go in `ratings.ALIASES`.
- "Exhibitions left out" lists games another source has but a school calls an exhibition (left out
  of everything). "Box scores keeping up" warns when last week's results mostly have no box score (the
  crawl has stopped). "Teams in the ratings" lists programs outside the NCAA's D3 list that play D3
  teams, and warns about any team with no D3 games (D1-only games are left out of the fit).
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
    {"date": "2026-11-14", "home": "Utica", "away": "Elmira", "remove": true},
    {"date": "2026-11-06", "home": "Worcester St", "away": "Framingham St", "sh": 41, "sa": 18}
  ]}
  ```
  `gh`/`ga` = home/away goals (a shootout game is a tie plus `"so": true, "so_winner": "home"`). No score =
  a scheduled game. `sh`/`sa` = home/away shots on goal, for games whose box score only a site we don't
  read has (PrestoSports schools): copy them from the box score in a browser; alone they keep the
  sources' score. Same game = the same two teams within a day. Delete an entry once a source has it right.
- **Points with a "\*" (provisional):** in a conference that plays a shootout after a tie, a tied game
  whose shootout winner no source gives yet has its shootout points split between the two teams for
  now, and their points show a "\*" ("provisional") with a note under the table. It clears by itself
  once the schools' schedule notes name the winner and are read again. To settle one now, add the
  game to `data/manual.json` with the tie and its winner, e.g.
  `{"date": "2027-01-16", "home": "Suffolk", "away": "Roger Williams", "gh": 2, "ga": 2, "so": true, "so_winner": "home"}`
  (`"so_winner"` is `"home"` or `"away"`).
- Names NCAA.com uses for programs that aren't NCAA-eligible go in `ncaa.KNOWN_OUTSIDE` (e.g. "WestConn").

**Health messages**
- "Cloud minutes": the repo is public, so GitHub Actions minutes are free; the check warns only if
  season runs start taking 15+ minutes.
- If the alert channel (ntfy) itself can't be reached, the daily health job fails instead of
  messaging, and GitHub emails you about the failed run.
- "The season update job failed N times": a cloud step (stats, ratings, publish) failed; the job is now
  marked failed when any step does, even if the site still went out. Actions tab has the log.
- "GitHub Pages is serving an older site": the publish went up but Pages hasn't deployed it for 30+
  minutes. Actions → "pages build and deployment" shows why; re-running it usually fixes it.

**Phone shows an old version**
- Close the app completely and reopen it. If it still looks old, pull down from the top to refresh.

**The app's name: the public address keeps "Red Dragons Live" until you switch it**
- `design/brand.json` has two builds of the name. `targets.legacy` is what every publish (Mac and cloud)
  puts on the public address: the site's current names, exactly as `"legacy"` spells them ("Red Dragons
  Live", "Red Dragons" on the home screen), with the new look. `targets.preview` is the working name,
  which previews show (`export_site.py --web-only`, the screen tests). So merging `next` doesn't stop
  publishing and doesn't change the name the family sees.
- To switch the public address to a new name, make one edit to `targets.legacy` in `design/brand.json`:
  set its `name`, `short_name`, `apple_title` and `wordmark` to the new name's (`targets.preview` has the
  working name's) and `approved_by_owner` to `true`. The next publish carries the new name.
- A publish refuses, and says why, when:
  - the name isn't the site's current one and isn't approved (`approved_by_owner` must be `true`) or
    cleared (a professional trademark clearance: `status` starting with "cleared");
  - a switch is half done: some of the four names still old and some new, approved or not.
- `python3 brand.py` prints the name a publish would use, whether a publish is allowed, and the name
  previews build with.

**Moving the app to a new address (decision 0004)**
- When the new address is live, set `targets.legacy.moved_to` in `design/brand.json` to it (the full
  `https://` address) and publish the old site. Its pages then say "This app has a new address" with a
  link that carries the phone's teams, player picks and appearance (`#import=<code>`, see
  docs/data-contracts.md section 8), so the new address opens with them already followed. Anything but
  a plain `https://` address stops the build.
- Anyone can do the same by hand: More > Settings has the appearance choice (same as the phone, light or
  dark), the teams followed, a link that brings those teams to another phone or browser ("On another
  phone": copy or share it), and the way to goal alerts. Opening such a link twice changes nothing.

## Routine checks
- `python3 test.py`: everything (lint, math, feeds, site data, screens, alerts, publishing). Before every
  publish `test.py --quick --strict` runs, where a skipped test or a missing suite also blocks the publish.
  The gate runs offline: every suite has the network blocked (`testenv/`), and the screens run on a frozen
  copy of the site's data (`fixtures/screens-site/`) with the clock fixed at the moment it was taken, so a
  school's site being down, the season ending or a team's winter break can't fail or skip a test.
  - `python3 test.py --today 2027-02-25`: the same as if it were that day (proves no test depends on the date).
  - `python3 test.py --online`: also runs the optional checks of today's real data, with the network on.
    Their result is shown, never counted.
  - `RDL_TEST_SITE=site python3 test_screens.py`: the screens on today's real built site (not part of the gate).
  - A screen test that times out: `RDL_CHROME_LOG=/tmp/chrome.log python3 test_screens.py` writes how long each
    page took in Chrome (a render normally takes 1-3 s, up to about 13 s on a very busy Mac; one that hangs is
    stopped after 25 s and run once more; a page Chrome still never gives is asked for once more, then the
    test fails with "Chrome gave no page", never as a page missing its content).
  - New data the screens should cover (a new field in the site's files): after a full build on a game day,
    `python3 test_screens.py --freeze` takes a new frozen copy; then run `python3 test_screens.py`: nothing
    may skip, and `test_tools.py` checks the copy holds a game on its own day.
- `python3 test_publish.py`: publishing, retries, rollback and hold, syncing after a merge, and what the
  backup adds, all against a fake GitHub in a temp folder (never the real repo).
- Every publish logs the odds that moved 10+ points (`update.log`, "change:" lines); big moves with no new games usually mean a bug.
- `python3 tools/evaluate.py 2025-26`: the honest accuracy test of the pregame odds.
- `node tools/evaluate_live.js 2025-26`: the same for the live odds (run `python3 tools/live_pre.py 2025-26` first),
  with each piece's effect, 95% ranges, and the published puck-drop odds.
- `python3 tools/evaluate_ncaa.py 2025-26`: the NCAA field odds from four dates, against the real field.
  These write data/evaluation-*, live-evaluation-* and ncaa-evaluation-*.json, which feed More → Model record.
- `MODEL.md`: how the odds work, every setting's test, and the ideas already tried and rejected.
- February: `python3 tools/npi_check.py official.txt` once the NCAA publishes its NPI table.

## Game nights
- The alert job logs how often the feed's clock updated ("header clock: ... seconds between
  changes") at each final: GitHub → `red-dragons-live` → Actions → the game's "Game alerts" run. If
  the median is over 25 s, the app's clock estimate between updates should be revisited.
- No live stats, or they stopped: on the game's live card (My teams, or Scores on game day) tap "Score
  this game yourself" (or "Live stats stopped? Score it yourself"), or go to `#score`. Tap goals, shots
  on goal, penalties, pulled goalies and period ends; a goal or penalty opens an editor for the scoreboard's time and the player. The live card
  then runs from your entries ("Your scoring"); if the game has a feed, the scoring page can switch
  back to the official stats. Entries stay on that phone only (localStorage) for now; entries more
  than 6 hours old aren't shown as live (a practice run won't take over game day: clear it anyway).

## Needs you
- Ice-time accuracy: tag two full games in the Mac tagger (`python3 server.py`, then open http://localhost:4600) so the "~5 min" estimate can be checked against real ice time.
