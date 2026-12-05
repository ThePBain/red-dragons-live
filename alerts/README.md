# Goal alerts

Phone alerts for college hockey games: every goal (scorer, assists, time, power play etc.), the
end of each period with shots on goal, and the final, with the live win chance. Usually within
about 20-40 seconds of the scorer at the rink entering it, versus hours for the school site and
recaps.

Two ways they reach phones:

- **The ntfy channel** for the team in `config.json` (today, the family's channel). Unchanged by
  everything below; it keeps working while app alerts are off.
- **App alerts (Web Push)** for any team: a phone turns them on team by team on the app's Goal
  alerts page. Off until the owner switches them on (see "Switching app alerts on").

## How it works

Most schools run Sidearm live stats. During a game, the home team's scorer enters each event, and
Sidearm publishes it as a public feed: `https://sidearmstats.com/<school>/whockey/game.json`. The
tracker:

1. Reads the config team's schedule page (and, for app alerts, the published data/scoreboard.json:
   every league game yesterday, today and tomorrow, with its live feed).
2. From 20 minutes before each game, watches the **home** team's feed, checking a 4 KB summary every
   20 seconds and pulling the full play-by-play only when something changed.
3. Sends each alert once: to ntfy for the config team, and to the phones signed up for that team.

Playoff games without a known host get looked up on game day from Sidearm's all-schools game
list plus the known feeds in `config.json`.

## Phone setup (ntfy channel)

1. Install **ntfy** (App Store / Play Store).
2. Tap **+**, server `ntfy.sh`, topic: the `ntfy_topic` value in `config.json`.
3. Run `python3 tracker.py test` to check a notification arrives.

The topic name works like a password: anyone who knows it can read the alerts, so share it
only with people who should get them.

## Commands

```
python3 tracker.py schedule [--check]   # upcoming games and which feed each uses
python3 tracker.py test                 # test notification (ntfy, and app alerts for the config team's phones)
python3 tracker.py replay samples/cortland-potsdam-2026-02-25.json   # see alerts for a past game
python3 tracker.py watch oswego --dry-run   # follow one feed right now
python3 test_tracker.py                 # replay and logic tests (no network)
/usr/bin/python3 test_push.py           # app alerts end to end on this computer (needs `cryptography`)
PG_BIN=<postgres bin folder> python3 ../supabase/test_push_sql.py   # supabase/003 and 004 on a throwaway local database
```

## On GitHub Actions (`.github/workflows/alerts.yml`)

The tracker runs from the published site (branch `gh-pages`: `alerts/`, `odds.js`, `data/`). The
ntfy topic is the repository secret `NTFY_TOPIC`, never in the repo.

### A game day doesn't depend on GitHub's schedule

GitHub's schedule is unreliable (early December 2026 it started the 15-minute job a few times a day,
some days not at all). So on a game day the job keeps itself going:

- **The first run of the day** comes from whichever starts first: GitHub's schedule (every 15
  minutes), the season job's nudge after each of its runs (6:38 AM and five more times a day), the
  Mac (`cloudwatch.py`, from 90 minutes before a game) or the previous day's last run.
- **Each run covers as much of the day as it can** (`tracker.py cloud` with `TRACKER_CHAIN_FILE`,
  `cloud_day`): it follows every open game, waits between games, and stops when nothing is left
  today. A run lasts at most 5 h 40 min (GitHub's limit is 6 h).
- **When a run's time is up with a game still to follow** (one that's on, or one whose alerts start
  within 13 hours), it starts the next run itself (`plan_run` decides; job `chain` in the workflow).
  A game that wouldn't fit in what's left of a run gets a fresh run 10 minutes before its alerts
  start, so one run follows it from start to final whenever possible.
- **A waiting run keeps up with changes:** every 10 minutes it reads the schedule again (and, with app
  alerts on, the latest published scoreboard), so a game moved to an earlier time today is followed
  from its new start. While a run waits it holds the concurrency group, so the Mac and the schedule
  can't step in; this re-read is what covers a change.
- **Only one run at a time:** the workflow's concurrency group queues a new run behind the one going
  (never two following the same game), and the chain job starts one only if no other game-day alert
  run is already queued or running (`tracker.py chain-check`). Each run is named after its mode
  ("Game alerts (cloud)", "Game alerts (test)"); a test, dry or check run never starts the next one,
  so the chain, the season nudge and the Mac don't count it.
- **Nothing is sent twice:** the next run starts only after this one has saved its state (the alert
  engine for each game, and which alerts went out) to the Actions cache. A resumed game picks up
  where it stopped; goals scored during the hand-over (about a minute) are sent when the new run
  starts, late but not lost.

### What can still go wrong

| Failure | What happens |
| --- | --- |
| GitHub's schedule doesn't fire all day | The season job's nudge or the Mac starts the first run; from then on runs start each other. If none of the three starts a run, no alerts that day (the health check reports the silent schedule). |
| GitHub refuses to start the chained run | The hand-over tries up to 3 times, 20 seconds apart, and checks the run list before each try, so a start that GitHub reported as failed but queued isn't started twice. If all 3 fail (an outage), the chain job fails and the schedule, the next season nudge or the Mac starts a run; the game resumes from its saved state. The Mac checks every 5 minutes during a game window. |
| A run crashes | It writes no hand-over, so it doesn't start another (no loop of failing runs). The schedule or the Mac starts the next one. |
| A run ends within 10 minutes of starting | It never starts another (a guard against a loop of short runs). |
| The Actions cache can't be read or saved | The next run starts without state: a game in progress gets one "Live: ..." catch-up alert instead of replayed goals; a game that already ended gets its final again. |
| Two runs started at once (the Mac and the schedule) | The concurrency group runs them one after the other; the second finds the games done or resumes them. |
| The workflow is updated before the published tracker | The old tracker ignores `TRACKER_CHAIN_FILE`, does its old one-game pass and writes no hand-over, so the chain starts nothing until the site is published; the schedule, the nudge and the Mac carry on as before. |
| The `cryptography` install fails | App alerts are skipped for that run (logged); the ntfy channel is untouched. |
| The followed game's feed never appears | After 40 minutes the ntfy channel gets one "No live stats yet" note (never app alerts). |
| A game's time changes after a run started | The run re-reads the schedule every 10 minutes, so it follows the new time; if the game won't fit in what's left of the run, it hands over to a fresh run 10 minutes before the game's alerts start. Alerts start 20 minutes before the game, so only a change made less than about 10 minutes before the new start can cost the game's first minutes. |
| A test, dry or check run is waiting when a run hands over | It doesn't count as the next run, so the hand-over starts a real one; the concurrency group runs them one after the other. |
| Supabase (the app-alert database) is down | ntfy alerts carry on untouched. App alerts: if the run never read the phone list, that alert isn't pushed (logged) and the next alert tries again; if a later re-read fails, the run keeps sending to the last list it read and tries the database again a minute later. Which teams have phones is kept from the last good read too; the Mac counts every game while it can't read the list. Sign-ups and turning alerts off in the app show the error and change nothing. |

Manual runs: Actions -> Game alerts -> Run workflow, and pick the mode from the list: `cloud` (a normal
game-day run), `test` (send a test alert), `dry` (log instead of sending; never starts another run),
`check` (odds on the config team's latest feed). The mode is a fixed list so that a run can't be
started under a misspelled mode; anything else (from `gh workflow run -f mode=...`) stops at once.

**Where a tap goes:** an ntfy alert opens the app on its Today screen, and app alerts give the same
address as their contact to the push services. The address is the `RDL_SITE_URL` setting if one is
given, else the site's own `CNAME` (a custom domain), else the repository's GitHub Pages address (on
GitHub), else `design/brand.json`'s (where the app moved to, else its current address; on the Mac).
No address in the code.

## App alerts for any team (Web Push)

Phones turn alerts on per team on the app's Goal alerts page (`web/alerts.js`). Each phone's push
address is saved in Supabase, one row per phone and team (`supabase/003` and `004`); nobody can read
the addresses back except the alert job. The phone keeps a note of which teams it turned on; if that
note is lost (app storage cleared), the page asks the database which teams this phone has
(`push_my_teams`, answered only for the phone's own secret) rather than guessing. The config team is
the league id from data/teams.json (`keene-st` for Keene State), the same id the app saves. Only a
name that fits exactly one team there counts; otherwise the run uses the name's slug and says so in
its log (set `team_id` in `config.json` to the app's id if that slug isn't it). If the database
can't say which teams a phone has when a team is turned on, the page asks again after saving, and
if it still can't, marks its note to be checked on the next visit, so it never takes one team for
the whole list.

- **Which games:** every game in data/scoreboard.json of a team with at least one phone signed up
  (the database's `push_team_counts`), with a live feed, not over yet; at most 24 at once, most
  phones first. The config team's game comes from the main follower (ntfy plus its phones); its
  opponent's phones get their own alerts.
- **Each team's side:** a game followed for the visiting team says "Castleton goal!" for its goals
  and shows its win chance. A phone signed up for both teams of a game gets one side's alerts, not
  both.
- **Never twice:** each game keeps a list of what it has pushed, saved with the run's state.
- **Addresses that are gone** (the push service answers 404 or 410: the phone turned alerts off or
  removed the app) are deleted, for every team, the first time an alert finds them.
- **Only real push services** (Apple, Google, Mozilla, Microsoft) are ever contacted; the database
  refuses other addresses too.
- **What they carry:** the score, scorer, time and win chance. Never the followed player's lines
  (those stay on ntfy), and the job's public log never shows them either.

Messages are encrypted and signed in `tracker.py` itself (RFC 8291 and RFC 8292), with the
`cryptography` library the workflow installs (one pinned version, checked by hash). `test_push.py`
checks the encryption against the RFC's own example and runs a whole game on this computer: a fake
push service that decrypts what it gets, a fake database, and a replayed feed.

### Switching app alerts on (owner steps)

They stay off until all of these are done:

1. **The push key.** One was made on Dec 3, 2026: `supabase.json` has its public half and the
   `VAPID_PRIVATE_KEY` repository secret holds the private half. Keep it unless it may have leaked.
   To make a new one (this turns off every phone that already signed up):
   `cd ~/rink-tracker-next && /usr/bin/python3 tools/make_push_key.py --new | gh secret set VAPID_PRIVATE_KEY -R ThePBain/red-dragons-live`
   The private half goes straight from the pipe into the secret; it's never shown or saved.
2. **The two secrets** the job reads: `VAPID_PRIVATE_KEY` (above) and `SUPABASE_SECRET_KEY` (already
   set for the nightly backup). Check with `gh secret list -R ThePBain/red-dragons-live`. The
   database's address isn't a secret and isn't in the workflow: the job uses the one the published
   app signs phones up at (the build copies the `url` in `supabase.json` into the published season
   data), so moving the database means editing `supabase.json` only.
3. **The database step:** run `supabase/004_push_signup_limits.sql` in Supabase (SQL Editor -> New
   query -> paste -> Run), after the header check its first lines describe.
4. **The job's switch:** `gh variable set WEB_PUSH --body on -R ThePBain/red-dragons-live`
   (until then the job never gets the push secrets).
5. **The app's switch:** `"web_push": true` in `flags.json` for the build that should offer them
   (decision 0004 keeps it off at the old address), then publish.

To switch them off again: `gh variable set WEB_PUSH --body off -R ThePBain/red-dragons-live`.

## The followed player (ntfy only)

The ntfy channel can call out one player: her goals and assists in the title, her line at period
ends and finals, her penalties. Her number comes from the `FOCUS_PLAYER` repository secret in the
cloud (`gh secret set FOCUS_PLAYER -R ThePBain/red-dragons-live`, then type the number), or
`focus_player` in `config.json` on the Mac. Unset: no player lines. It never goes into app alerts or
the job's log. (Until the build stops publishing it, which waits on the `FOCUS_PLAYER` secret being
set, a build still copies `focus_player` from the Mac's `config.json` into the published
`alerts/config.json`.)

GitHub hides every secret's value wherever it appears in a public run log, so with a short number like
`10` any "10" in the log shows as `***` (for example a game clock of `10:30` reads `***:30`). That only
affects reading the logs; the alerts themselves are unchanged.

## Feed quirks it handles

- The feed's "game complete" flag is unreliable; the final comes from the end-of-period entry,
  an overtime goal, the end of a shootout, or the feed going quiet in the 3rd or later.
- Each feed only holds a school's latest game and can hold test data, so the tracker checks
  the date and teams before trusting it.
- Two scoring systems word things differently ("Period END." vs "End of period.").
- Shootout attempts are logged as goals but don't count; a shootout game is a tie with a
  shootout winner.
- Goals taken off the board after review send a "Score correction" alert.

## Stat sheets and the Mac

On the Mac, while watching a game the tracker also saves the full feed to
`feeds/<date>-<opponent>.json` (every refresh, then every 5 minutes for an hour after the final,
since scorers fix assists late), and then starts `update.py`, which publishes the game to the site.
Saving can't break alerts: any error is logged and skipped. The cloud job doesn't keep sheets (the
daily update reads box scores instead).

The Mac's own tracker loop (`tracker.py run`, LaunchAgent `com.pbain.cortland-tracker`) has been off
since 2026-11-28, because a sleeping Mac missed games; the Mac's job now is starting the cloud job
when GitHub doesn't (`cloudwatch.py`).
