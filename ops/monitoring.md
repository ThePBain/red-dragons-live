# Monitoring: what's checked, where, and who gets told

All of it goes to the private ops ntfy channel (the `NTFY_OPS_TOPIC` secret on GitHub, `ntfy_ops_topic`
in `alerts/config.json` on the Mac). Until that exists, the family's goal-alert channel gets it instead.
Goal alerts themselves are a separate channel and a separate job (alerts.yml); nothing here sends to them.

## The health check (cloud/health.py)

One set of rules, run several ways, so a late or skipped GitHub schedule can't silence it:

| Where | When | What |
|---|---|---|
| The Mac (watch.py, every minute) | a full check every hour; every minute of the game-day note's window until it's sent | everything below, reading the live site as phones do |
| GitHub, health.yml, daily | once a day, 8:15 AM Eastern (often hours late) | everything below |
| GitHub, health.yml, game-day looks | every 20 minutes, 10 AM to 10:45 PM Eastern | only the game-day note; ends in seconds when there's no game or it isn't due |
| GitHub, beside each goal-alert run's tracker (alerts.yml, once its note job is added) | game days | only the game-day note |

What counts as a problem: the site not rebuilt in 30 hours; a build that found less than it should
(data/health.json: schedules, results, box scores, missing scores, team names...); the alert or season
job failing twice in a day; GitHub not starting a scheduled job (on the Mac, cloudwatch.py tells about
the alert and season jobs, the health check about the daily health job); GitHub Pages stuck on an older
site; the site on hold; script errors on phones (once error reports are set up, below).

**Noise rules.** A problem is told the first time it's seen. While it stays the same (numbers like "31
hours" or "refit 4 days ago" changing don't make it new), it's repeated only as a weekly reminder ("still
needs a look", with the date it started). A new problem goes out at once, with any old ones listed
under it. A fixed problem is forgotten, so if it comes back it's new again. The Mac sends weekly
reminders; GitHub sends one only if the Mac hasn't for 8 days.

**One message, not two.** Each checker reads the channel's last 12 hours first, and then, just before
sending, waits a moment and reads it again: the Mac up to 10 seconds, GitHub 20 to 40 seconds. If the
other one sent the same thing meanwhile, it doesn't. The Mac's wait always ends before GitHub's starts,
so when both aim at the same minute, the Mac's message goes out and GitHub's doesn't.

**Problems you know about and can't fix.** Put a line in `ops/known-problems.txt` on the main branch
(on the Mac, or on github.com from a phone: Add file, Create new file). Any part of the problem's
words is enough, and it's never told again while the line is there:

```
# one per line; any part of the problem's words, any case
Beloit at Lake Forest
until 2027-01-31: D3 scoreboard
```

With "until" in front, it's quiet only through that date. Take a line out and the problem is told again
the next time it's seen.

**If a message doesn't go out.** If the channel doesn't answer, or doesn't take a message, nothing counts
as told: the Mac tries again in 10 minutes (not every minute), and GitHub's daily run fails, so GitHub
emails you.

**The game-day note.** For the build team's game, one note between 90 and 60 minutes before puck drop:
"Game day: <team> vs <opponent> at 4:00 PM" (live stats feed found, win chances ready, alerts on), or
"..., not ready" with what's missing. "Alerts on" means a goal-alert run's tracker has been running for
over a minute, so it is waiting for the game or following one. A run that is only queued, or whose
tracker stopped, doesn't count. If GitHub can't be asked, the note says so and never says "alerts on".
If something isn't ready at 90 minutes, the check waits for the planned hour (60 minutes) in case the
next build or alert run fixes it. A note sent later than 60 minutes says so. It is never sent after puck
drop: if no check ran before the game, the note says "no check before puck drop" and what it sees now.
The morning check lists what isn't ready yet as an ordinary problem.

Beside a goal-alert run, the note's job looks once a minute while that run's tracker runs, and stops
within about a minute of the tracker stopping, so it never keeps a finished alert run open (which would
hold back the next one). If the tracker stops inside the note's window, it says what's true right away.

Where it remembers what it told: `data/cache/health-state.json` on the Mac (not committed), and the
`health-state` cache between GitHub's daily runs. The game-day looks keep no memory of their own; the
channel's history is enough.

## Script errors on phones (off until set up)

`web/errors.js` reports uncaught script errors and unhandled promise failures: the message (with web
addresses, email addresses and long numbers taken out), which of the app's files and line, the app's
version and the screen's name. Nothing about the phone or the person. At most 5 a page and 20 a day per
phone. The database folds repeats into one row with a count, refuses any message with a web address,
takes at most 200 new kinds an hour, and keeps at most 5,000 rows, removing the oldest to make room.

To turn it on:
1. Run `supabase/005_client_errors.sql` in Supabase (SQL Editor, New query, paste, Run), then its checks.
2. Set `"error_reports": true` in flags.json and publish. The build then puts the database address and
   the publishable key in season.json as `errors`, the same public values scorer mode uses.

The health check then reads the last day's errors (`client_error_summary`) and tells you about each new
one like any other problem. One bug is one problem, whichever versions it was seen in. Anyone could send
a made-up report, so the check treats them with care. It shows at most 100 characters of a message, with
no web or email addresses, and with dots shown so no app turns them into links. It lists at most 3. When
there are more kinds than that, it says how many and that they may be made up. News made only of phone
reports comes at normal priority, not high.

## Other watchers

- cloudwatch.py (the Mac, every minute): starts the goal-alert job on a game day if GitHub hasn't, and
  tells you once when GitHub's schedule has stopped.
- update.py (the Mac): tells you after 3 failed publishes or backups in a row, or a weekly copy overdue.
- GitHub emails the owner about failed runs, including a health run that couldn't reach ntfy.
