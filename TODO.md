# To do

Worked through one at a time, in this order. Check off as each lands.

1. [x] **Back up the code**: now one PUBLIC repo, ThePBain/red-dragons-live (code on `main`, the site on
   `gh-pages`, goal alerts in `alerts/`). Secrets stay out (ntfy topic, Supabase key); the backup scans for them.
2. [x] **Cleanup**: remove the jersey-reading experiment (`players.py`, `tools/players*`, eval
   frames), old preview copies (`/Users/Shared/rink-preview`, scratch site), stale preview
   configs, empty folders; drop the unused `stats.js` from the site; hide the test-only
   `?today=`/`?feed=` params behind a flag; stop the timestamp from forcing phone reloads when
   nothing changed. (Keep the conda env `rink`.)
3. [x] **One test command** for both projects, and shared tests so the three feed readers
   (server.py, odds.js, tracker.py) agree on the same games.
4. [x] **Quick publish offline-safe and faster**: cache the schedule page and Hudl list instead
   of fetching on every publish.
5. [x] **Season updates in the cloud**: box scores + ratings + publish on GitHub Actions, so the
   site stays current with the Mac off (Mac only for video and tagging).
6. [x] **Sharper odds**: fit power play, shot-update, empty-net effects on ~160 games; add score
   effects, recent momentum, and the goalie in net; check calibration.
7. [x] **Model scorecard** on the site: grade each game's odds afterwards.
8. [x] **Standings and playoff odds**: simulate the rest of the season (SUNYAC, NCAA).
9. [x] **Followed-player alerts**: when the player set in the untracked alerts/config.json (`focus_player`)
   scores, assists or takes a penalty; postgame recap with that player's line.
10. [x] **Opponent scouting + team stats**: their top scorers, PP%, goalie, form; Cortland's
    PP/PK, shots by period, faceoffs, record by score state.
11. [ ] **Tag from iPad/phone**: the tagger on the site, saving tags to Supabase (chosen Dec 2) instead of the
    Mac. Tags stay off the public repo.
12. [x] **All-D3 live scoreboard**: the original bigger idea, from the crawler's 60+ schools.
13. [x] **Followed player off the published site**: alerts/tracker.py reads the number from the `FOCUS_PLAYER`
    repository secret, the alerts workflow passes it, and builds no longer publish `focus_player`. The
    workflow on main must be this one by the time the site without it is up, or the player alerts stop.
14. [ ] **Per-phone limit on push sign-ups before Web Push goes on**: run supabase/004_push_signup_limits.sql
    (docs/decisions/0006-push-signup-limits.md); until then the 5,000-address cap can be filled by fakes.
15. [ ] **Pick the published name** (doesn't block merging `next`): the public address keeps "Red Dragons Live"
    (design/brand.json targets.legacy) with the new look, and previews show the working name (targets.preview,
    not cleared for trademark use). To switch: one edit of targets.legacy, its four names set to the new name's
    and approved_by_owner true (RUNBOOK.md, "The app's name"). A half-done switch never publishes.
