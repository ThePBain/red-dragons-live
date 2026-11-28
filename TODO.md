# Red Dragons Live — to do

Worked through one at a time, in this order. Check off as each lands.

1. [x] **Back up the code**: `~/rink-tracker` and `~/cortland-tracker` in private GitHub repos
   (the public repo stays the site only). Secrets stay out (ntfy topic).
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
9. [x] **Kate alerts**: when she scores, assists or takes a penalty; postgame recap with her line.
10. [x] **Opponent scouting + team stats**: their top scorers, PP%, goalie, form; Cortland's
    PP/PK, shots by period, faceoffs, record by score state.
11. [ ] **Tag from iPad/phone** (waiting on you: it needs somewhere the site can save to, which means a GitHub access token in the browser or a small hosted database; I didn't create either without asking): the tagger on the site, saving tags without the Mac.
12. [x] **All-D3 live scoreboard**: the original bigger idea, from the crawler's 60+ schools.
