# Monitoring: what's checked, where, and who gets told

All of it goes to the private ops ntfy channel (the `NTFY_OPS_TOPIC` secret on GitHub, `ntfy_ops_topic`
in `alerts/config.json` on the Mac). Until that exists, the family's goal-alert channel gets it instead.
Goal alerts themselves are a separate channel and a separate job (alerts.yml); nothing here sends to them.

## The health check (cloud/health.py)

One set of rules, run several ways, so a late or skipped GitHub schedule can't silence it:

| Where | When | What |
|---|---|---|
| The Mac (watch.py, every minute) | a full check every hour; every minute of the game-day note's window until it's sent, and after a "not ready" note until puck drop | everything below, reading the live site as phones do |
| GitHub, health.yml, daily | once a day, 8:15 AM Eastern (often hours late) | everything below; on a game day it also starts a game-day look if none is waiting |
| GitHub, health.yml, game-day looks | scheduled every 20 minutes, 7:05 AM to 10:45 PM Eastern (8:05 AM to 11:45 PM in summer time), or started by the daily check or the look before | only the game-day note and its follow-up. One look waits for the note's window (up to 340 minutes, then it starts the next look); every other look ends in seconds |
| GitHub, beside each goal-alert run's tracker (alerts.yml, its game-day-note job) | game days, for as long as the run's tracker runs | only the game-day note and its follow-up |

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
so when both aim at the same minute, the Mac's message goes out and GitHub's doesn't. For the game-day
note GitHub also comes 2 minutes after the Mac (88 and 58 minutes before puck drop instead of 90 and
60), so when the Mac is on, its note is already in the channel by the time GitHub looks.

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
emails you. A game-day look or note job that's waiting tries again a minute later (half a minute beside
the tracker), for as long as the note is due, so one failure at the moment the window opens doesn't lose
the note.

**The game-day note.** For the build team's game, one note between 90 and 60 minutes before puck drop:
"Game day: <team> vs <opponent> at 4:00 PM" (live stats feed found, win chances ready, alerts on), or
"..., not ready" with what's missing. "Alerts on" means a goal-alert run's tracker has been running for
over a minute, so it is waiting for the game or following one. A run that is only queued, or whose
tracker stopped, doesn't count. If GitHub can't be asked, the note says so, never says "alerts on", and its title ends "alerts not
confirmed" instead of coming as the quiet all-ready note.
If something isn't ready at 90 minutes, the check waits for the planned hour (60 minutes) in case the
next build or alert run fixes it. A note sent later than 60 minutes says so. After a "not ready" or
"alerts not confirmed" note, the checkers keep looking until puck drop, and once everything is ready one
of them sends "Game day: ...: ready now" (normal priority), so you know you can stop worrying. Whichever
sees it first sends it; the other sees it in the channel. If it isn't all ready by puck drop, nothing
more is sent and the earlier note stands. It is never sent after puck
drop: if no check ran before the game, the note says "no check before puck drop" and what it sees now.
The morning check lists what isn't ready yet as an ordinary problem. (GitHub's times are 2 minutes
later: 88 and 58 minutes before, see "One message, not two".)

**Why GitHub's looks wait.** GitHub's schedule is often hours late and sometimes skips runs, so a look
that happened to land inside the 30-minute window would be luck. Instead, on a game day, the first look
GitHub does start (or the daily check, which starts one) stays, up to 340 minutes, and sends the note on
time. If its time runs out first (a 7 AM look for a 9 PM game), or the note said something wasn't ready
and puck drop is still ahead, it starts the next look itself before it ends, and that one carries on. So
one health.yml run of any kind on a game day, at any hour before the note, is enough. The looks every 20
minutes are only more chances to start that one: a look that finds an earlier one still running or queued
(its run is named "Game-day look") ends in seconds, as does one on a day with no game. A look started by
the one before it isn't stopped by that one still finishing.

The goal-alert runs give a second path that needs no luck at all: on game days each alert run starts the
next (alerts.yml), and each one's game-day-note job waits beside its tracker for as long as the tracker
runs (`--wait 340`, the tracker's own limit), checking every 30 seconds, and stops within 30 seconds of the
tracker stopping, so it never holds the next alert run back. Waiting costs nothing on a public repository;
on a private one it would use Actions minutes.

How a waiting run goes on, by where the note stands (the table at "waiting for the note" in
cloud/health.py):

| Where the note stands | A look (health.yml) | Beside the tracker (alerts.yml) |
|---|---|---|
| window not open yet | checks every 10 minutes (or right at the window) | every 30 s (15 s while the tracker starts) |
| in the window, something not ready, planned hour not come | every 30 s | every 30 s |
| "not ready" note out, "ready now" may still be due | every 60 s | every 30 s |
| the channel or a check failed | again in 60 s | every 30 s |
| note (and any follow-up) out, puck drop passed, or no game | ends | ends |
| its own time up with the note still due | starts the next look, then ends | ends (the next alert run carries on) |
| (beside the tracker) the tracker stopped | | says the note at once if it's due, then ends |

**Names with any character.** Messages go to ntfy as JSON, so a team or opponent named with a curly
apostrophe or an accent arrives as written. When a checker looks for the other's note it compares
letters and digits only, so a title some sender or reader mangled still counts as sent.

Beside a goal-alert run, the note's job looks every 30 seconds while that run's tracker runs (every 15
while it's starting up), for at most 45 minutes, and stops within 30 seconds of the tracker stopping, so
it never keeps a finished alert run open (which would hold back the next one or keep the Mac from
starting one). If the tracker stops inside the note's window, it says what's true right away.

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
