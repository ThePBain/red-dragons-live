# Red Dragons Live: notes for Claude

CS50 final project (Harvard College, Fall 2026). Submission due Sun Dec 6, 11:59 PM ET; staff check-in
by Thu Dec 10. The course allows AI on the final project, but "the essence of the work must still be
your own" and I must be able to explain every part of it. So:

- Explain every change in plain language and show me the diff before it's published. Don't make
  changes I haven't asked for.
- Add each AI-assisted change to AI-LOG.md: what I asked, what you did, what I kept, changed or rejected.
- Code freeze from Dec 6 through the check-in: real bug fixes only, each one explained to me first.
- When I ask how something works, explain it; don't rewrite it.

## How things run
- Edits to web/*, ratings.py, export_site.py, feeds.py, cloud/*, sheets/ and data/ratings.json
  AUTO-PUBLISH within a minute (watch.py, LaunchAgent com.pbain.rink-publish). For anything bigger
  than a one-line change: copy the project (`cp -Rc ~/rink-tracker <scratch>/fix`), edit and run
  `python3 test.py` there, check each live file still matches `git show HEAD:<file>`, copy the files
  back together, then `python3 update.py --quick` (tests, publish, backup).
- `python3 test.py` must pass. `python3 update.py --dry-run` builds and checks without publishing;
  `--rollback [N]` and `--release` are for emergencies (RUNBOOK.md).
- update.py runs under /usr/bin/python3 (3.9) on the Mac: no syntax newer than 3.9.
- The goal alerts live in ~/cortland-tracker (cloud copy: site/alerts).
- `python3 tools/make_submission.py` builds the CS50 zip (must stay under 15 MB).

## Rules
- Never put the ntfy topic or any key in a tracked file (config.json stays untracked).
- Don't work around sites that block automated reads (stats.ncaa.org, sunyacsports.com, PrestoSports
  bot checks such as Anna Maria and Mass Liberal Arts).
- A model change must beat the current model on past seasons by more than noise (MODEL.md); don't retry
  ideas listed there as rejected without a new reason.
- League rules (points, tiebreakers, tournament formats) come from sources, never assumptions.
- Pinch zoom stays blocked in the app (my decision, Dec 2).
