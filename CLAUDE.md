# Notes for Claude

The project is a phone web app for following college hockey live (scores, win-chance charts, standings,
NCAA projections, goal alerts) for any team. It started as "Red Dragons Live" for SUNY Cortland women's
hockey and is being made general: nothing should be specific to one team, division, gender or sport, and
Cortland's family must keep working exactly as before. The name comes only from design/brand.json.

Explain changes in plain language and show me the diff before publishing. Don't make changes I
haven't asked for.

The CS50 submission is a separate private repo, ThePBain/red-dragons-live-cs50 (folder ~/rink-tracker-cs50),
frozen Dec 2, 2026 (due Dec 6). Don't change it unless I ask for a bug fix there.

Everything is one PUBLIC repo, ThePBain/red-dragons-live: code/data on `main` (~/rink-tracker), the
built site on `gh-pages` (~/rink-tracker/site, GitHub Pages). Anything committed is public.

## How things run
- Edits to web/*, ratings.py, export_site.py, feeds.py, cloud/*, sheets/ and data/ratings.json
  AUTO-PUBLISH within a minute (watch.py, LaunchAgent com.pbain.rink-publish). For anything bigger
  than a one-line change: copy the project (`cp -Rc ~/rink-tracker <scratch>/fix`), edit and run
  `python3 test.py` there, check each live file still matches `git show HEAD:<file>`, copy the files
  back together, then `python3 update.py --quick` (tests, publish, backup).
- `python3 test.py` must pass. `python3 update.py --dry-run` builds and checks without publishing;
  `--rollback [N]` and `--release` are for emergencies (RUNBOOK.md).
- update.py runs under /usr/bin/python3 (3.9) on the Mac: no syntax newer than 3.9.
- The goal alerts live in alerts/ (config.json there is untracked: it holds the alert channel; cloud copy: site/alerts).

## Rules
- Never put the ntfy topic or any key in a tracked file (config.json stays untracked).
- Don't work around sites that block automated reads (stats.ncaa.org, sunyacsports.com, PrestoSports
  bot checks such as Anna Maria and Mass Liberal Arts).
- A model change must beat the current model on past seasons by more than noise (MODEL.md); don't retry
  ideas listed there as rejected without a new reason.
- League rules (points, tiebreakers, tournament formats) come from sources, never assumptions.
- Pinch zoom is allowed (my decision, Dec 2, reversing the earlier block for accessibility); double-tap zoom stays off.
