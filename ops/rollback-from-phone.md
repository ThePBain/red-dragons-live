# Rolling the site back from a phone

For when a publish broke the app and the Mac is off or far away. Everything here works in a phone's web
browser on github.com, signed in as the repository's owner. If a page looks cut off, use the browser's
"Request Desktop Website" option.

GitHub's website has no button to undo one commit on a branch (its Revert button exists only for merged
pull requests). So there are two ways to roll back: the "Roll back the site" job, which does exactly what
`python3 update.py --rollback ID` does on the Mac, or, if that job fails, pointing GitHub Pages at an
older copy by hand. Both need GitHub Actions to be working (see "If GitHub Actions is down" below).

## Way 1: the "Roll back the site" job (use this one)

1. Open https://github.com/ThePBain/red-dragons-live/actions/workflows/rollback.yml
2. Tap **Run workflow**. Leave "Publish id" empty and tap the green **Run workflow**.
3. Wait about a minute, open the new run, tap the **rollback** job, then the **Roll back** step. It lists
   the recent publishes, newest first: a number, an id (like `3f9c2ab`), the time, and what changed.
   Number 0 is what's live now.
4. Pick the newest one from before the problem started, and note its **id**. Use the id, not the number:
   if a publish lands while you're doing this, the numbers shift by one, but the id still means the
   same publish.
5. Tap **Run workflow** again, type that id in "Publish id", and run it.
6. When the run shows a green check, the old site is back on GitHub. GitHub Pages takes another one to
   three minutes to show it. Open the site and pull down to refresh to check.

What it did: put the old site's files up as a new publish (nothing is deleted, so you can go forward
again), and added a `HOLD` file to the main branch. While `HOLD` is there, neither the cloud job nor the
Mac publishes, so the fix isn't overwritten. The goal-alert job runs from the published copy, so it runs
the rolled-back alert code too.

If the run fails with "push failed", a cloud update published at that same moment. Run it again with
the same id. If it says the id "isn't one of the last 30 publishes", list them again and copy it once more.

## Way 2: if the job fails

Use this only when Way 1's run starts but fails for some other reason (for example, a bug in the
rollback itself). GitHub Pages deploys through GitHub Actions too, so this way also needs Actions working.

1. **Stop publishing first.** Open https://github.com/ThePBain/red-dragons-live, make sure the branch
   menu says `main`, tap **Add file** then **Create new file**. Name it `HOLD`. In the file, write one line
   saying why ("held from my phone: scores page broken"). Tap **Commit changes**, choose "Commit directly
   to the main branch", and commit.
2. **Find the last good publish.** Switch the branch menu to `gh-pages`, then tap the commit count (the
   clock icon, "N commits"). Each entry is one publish, newest first. Tap the newest one from before the
   problem started.
3. **Make a branch from it.** On that commit's page tap **Browse files**. Open the branch menu (it shows
   the commit's short id), type `rollback` in the box, and tap **Create branch rollback from ...**.
4. **Point the site at it.** Open **Settings**, then **Pages**. Under "Build and deployment", set the
   branch to `rollback` and the folder to `/ (root)`, and tap **Save**. GitHub starts a "pages build and
   deployment" run (under Actions); when it's green, the old site is live.

The goal-alert job still runs from `gh-pages`, not from the `rollback` branch, so this way doesn't
change the alert code.

To undo Way 2 once the fix is published: Settings, then Pages, set the branch back to `gh-pages` and
save. Then delete the `rollback` branch (the branch menu, **View all branches**, the trash icon), and
end the hold as below.

## If GitHub Actions is down

Every change to the live site goes through GitHub Actions, including GitHub Pages' own deploys (the
"pages build and deployment" run). While Actions is down, nothing can change the live site: not a
broken publish, and not a rollback either. What's live stays live, and phones keep the copy they have.

1. Put the hold in anyway (Way 2, step 1: it's an ordinary file change and doesn't need Actions), so
   that when Actions comes back, the cloud job and the Mac don't publish over it.
2. Check https://www.githubstatus.com for when Actions is back.
3. When it is, run Way 1.

The goal-alert runs are GitHub Actions jobs too, so they stop during an outage as well.

## Ending the hold (after the fix is in)

- From a phone: open the `HOLD` file on the `main` branch, tap the **...** menu, then **Delete file**,
  and commit directly to `main`. The next cloud update publishes normally. To publish right away, run
  https://github.com/ThePBain/red-dragons-live/actions/workflows/season.yml with **Run workflow**.
- On the Mac: `python3 update.py --release` (ends the hold and publishes).

While the site is on hold, the health check reminds you once a week that nothing is publishing.

## Rehearsal

`python3 test_update_rollback.py` runs these steps against a fake GitHub on the Mac: the rollback and
release from the command line, the same rollback from the cloud job's layout, and a hold added and then
deleted on the website, and a rollback by id with a publish landing in between. Rolling back the real
site once, on a quiet day, is still worth doing: run Way 1 with the id of number 1, check the site,
then delete `HOLD` and run the season update.
