# Cortland hockey tracker

Phone alerts for SUNY Cortland women's hockey: every goal (scorer, assists, time, power play
etc.), the end of each period with shots on goal, and the final. Usually within about 20-40
seconds of the scorer at the rink entering it, versus hours for the school site and recaps.

## How it works

Every school on Cortland's schedule runs Sidearm live stats. During a game, the home team's
scorer enters each event, and Sidearm publishes it as a public feed:
`https://sidearmstats.com/<school>/whockey/game.json`. The tracker:

1. Reads Cortland's schedule page every 6 hours.
2. From 20 minutes before each game, watches the **home** team's feed (Cortland's for home
   games, e.g. `oswego` or `plattsburgh` for road games), checking a 4 KB summary every
   20 seconds and pulling the full play-by-play only when something changed.
3. Pushes alerts to ntfy, which sends them to your phone.

Playoff games without a known host get looked up on game day from Sidearm's all-schools game
list plus the known SUNYAC feeds.

## Phone setup

1. Install **ntfy** (App Store / Play Store).
2. Tap **+**, server `ntfy.sh`, topic: the `ntfy_topic` value in `config.json`.
3. Run `python3 tracker.py test` to check a notification arrives.

The topic name works like a password: anyone who knows it can read the alerts, so share it
only with people who should get them (her family, for example).

## Commands

```
python3 tracker.py schedule [--check]   # upcoming games and which feed each uses
python3 tracker.py test                 # test notification
python3 tracker.py replay samples/cortland-potsdam-2026-02-25.json   # see alerts for a past game
python3 tracker.py watch oswego --dry-run   # follow one feed right now
python3 test_tracker.py                 # replay tests on real feeds in samples/
```

## Running in the background

`~/Library/LaunchAgents/com.pbain.cortland-tracker.plist` keeps `tracker.py run` alive and
holds `caffeinate -s` so the Mac doesn't sleep on the charger. During games it also holds
`caffeinate -i`, so a game gets followed on battery too. **Closing the lid still sleeps the
Mac**, and alerts stop until it wakes; it picks back up with a "Live: ..." catch-up alert.

```
launchctl bootout gui/$(id -u)/com.pbain.cortland-tracker        # stop
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.pbain.cortland-tracker.plist   # start
tail -f tracker.log                                               # what it's doing
```

## Feed quirks it handles

- The feed's "game complete" flag is unreliable; the final comes from the end-of-period entry,
  an overtime goal, the end of a shootout, or the feed going quiet in the 3rd or later.
- Each feed only holds a school's latest game and can hold test data, so the tracker checks
  the date and teams before trusting it.
- Two scoring systems word things differently ("Period END." vs "End of period.").
- Shootout attempts are logged as goals but don't count; a shootout game is a tie with a
  shootout winner.
- Goals taken off the board after review send a "Score correction" alert.

## Stat sheets for the rink tracker

While watching a game the tracker also saves the full feed to `feeds/<date>-<opponent>.json`
(every refresh, then every 5 minutes for an hour after the final, since scorers fix assists
late). `~/rink-tracker` reads these for per-player stats. Saving can't break
alerts: any error is logged and skipped. Tested in `test_tracker.py` (Archive).

## Runs on GitHub Actions now (since 2026-11-28)

The Mac LaunchAgent is off (`~/Library/LaunchAgents/com.pbain.cortland-tracker.plist.disabled`),
because a sleeping or offline Mac missed games. The same `tracker.py` runs in the
ThePBain/red-dragons-live repo (`.github/workflows/alerts.yml`): every 15 minutes a job runs
`tracker.py cloud`, which exits unless a game's window opens within 25 minutes; then it follows the
game to the final (state carried between runs by the Actions cache). The ntfy topic is the
repository secret NTFY_TOPIC, never in the repo. This folder stays the source: `~/rink-tracker`'s
update copies `tracker.py` and config (minus the topic) into the repo on each run.
Manual runs: Actions -> Game alerts -> Run workflow, mode `test` (send a test alert), `dry`, `check`.

## Red Dragons Live

Alerts now carry the live win odds (same model as the site, via `~/rink-tracker/tools/live_odds.js`),
the followed player's line on period ends and finals (`focus_player` in config.json, default 10),
and open https://thepbain.github.io/red-dragons-live/ when tapped (the official live stats are a
button). After each final's sheet-saving hour, it starts `~/rink-tracker/update.py`, which
publishes the game to the site.
