# 0004. The address moves in April by default; app alerts stay off on the old address

- **Status:** Accepted Dec 3, 2026 for Web Push off on the current address; the April move date is Proposed
- **Date:** 2026-12-03

## Context

The app lives at `https://thepbain.github.io/red-dragons-live/`. It will move to its own domain on
Cloudflare (0003), under the new name (0001).

Browsers tie three things to an origin (the scheme plus domain of a site): the home-screen install,
stored data, and **Web Push subscriptions**. None of them follow the app to a new address. Everyone
who installed the app or turned on alerts at the old address has to do it again at the new one. So:

- the move should happen **once**, and only under a name that won't have to change again;
- every push subscription made at the old address is one that will be lost at the move.

Web Push is built on the `next` branch and its keys exist, but almost nobody is subscribed yet. Goal
alerts reach people today through a shared ntfy channel, sent by the legacy alert job
(`alerts.yml`).

The calendar matters too. There are no D3 women's games anywhere Dec 14-29, 2026 (checked in
`data/schedules/2026-27.json`), which makes that a quiet window for a move. The next quiet window is
after the national final in late March.

## Decision

- **The address moves Apr 1-14, 2027 by default.** (Proposed, not yet approved.) The Dec 14-29
  window is used only if a written opinion clearing the name (0001) is in hand by Dec 13, 2026.
  That choice gets recorded on Dec 13.
- **Web Push stays off for the public on thepbain.github.io.** (Accepted Dec 3, 2026.) `flags.json`
  has `"web_push": false` for the legacy build, so the app at the old address never offers alerts or
  creates a subscription. Turning it on there would sign people up for something that breaks at the
  move.
- **The legacy alert job has no push keys.** `alerts.yml` gets only the ntfy channel, never the
  VAPID or Supabase keys, so it can't send Web Push even by mistake. That also keeps one sender per
  channel: the legacy job sends ntfy, and the new worker (0003) will send Web Push, so nobody gets an
  alert twice.
- **People on the ntfy channel today keep it** until Web Push works for them at the new address and
  has run cleanly for one weekend. Only then is the ntfy channel retired, with notice. System
  messages (publish failures, health checks) move off that channel to a separate private one.
- **The old address stays up as a doorway, for good.** It keeps its manifest `id`, `start_url` and
  `scope` so existing installs keep working; only the visible name changes. It shows a move banner
  with a one-tap handoff to the new address. Its service worker is never redirected, and the
  `red-dragons-live` repo is not renamed (GitHub doesn't redirect project Pages after a rename).

## Consequences

- Early users move once, in a quiet window, under a name that has been checked.
- The January growth push and the demand test run on the old address without app alerts. Alerts
  there stay on ntfy. That's a real cost: Web Push is the better alert path, and it waits.
- If the April move happens, the Jan-Mar demand test only counts if a team-neutral name was on the
  old address the whole time. Choosing that interim name is a separate decision.
- Two builds exist for a while (the legacy one for the old address, the new one for the new
  address). Feature flags in `flags.json` say what each one has on.
- Before either move: test the custom-domain and service-worker behavior in a throwaway repo, and on
  real iPhone and Android phones.

## Alternatives considered

- **Move in December regardless of the name.** Uses the quiet window, but a negative trademark
  opinion afterwards would force a second move and a second reinstall on the earliest users.
- **Turn Web Push on at the old address now.** Alerts would improve sooner, but every subscription
  would be lost at the move, and people would have to set alerts up twice. It would also mean two
  senders during the season.
- **Retire ntfy as soon as Web Push exists.** Risks the people who rely on alerts most losing them if
  Web Push has a bad first weekend, especially on iPhone, where it needs a home-screen install.
- **Redirect the old address to the new one.** A redirect can't carry the install, the stored data or
  the subscriptions, and redirecting a service worker can break installed apps. A doorway with a
  banner is safer.

## Revisit when

- Dec 13, 2026: record whether a written name opinion arrived. With it, the move may use Dec 14-29;
  without it, April stands.
- Apr 1, 2027: the go/no-go gates. Confirm the name is cleared (0001) before the move starts; a move
  under an uncleared name needs its own record that accepts the risk of a second move.
- Web Push has worked at the new address for one clean weekend: schedule the ntfy sunset.
