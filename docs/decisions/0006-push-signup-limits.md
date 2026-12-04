# 0006. Limit push sign-ups per network address before Web Push goes on

- **Status:** Proposed (the SQL is drafted in `supabase/004_push_signup_limits.sql`, not run)
- **Date:** 2026-12-04

## Context

Goal alerts from the app itself (Web Push, decision 0004) save each phone's push address in Supabase
(`supabase/003_push_subscriptions.sql`). Anyone with the app's public key may add an address; no one can
read them back. To stop a flood of fake addresses from slowing every alert, 003 refuses new addresses
once the table holds 5,000.

That cap is shared by everyone. A script could add 5,000 fake addresses (they only have to look like a
real push service's) and every real phone after that would be told alerts are full. Web Push is off
today (`flags.json` `web_push`), so nothing is exposed yet, but this has to change before it goes on.

The app has no accounts, so there is no per-user identity to limit by. A phone's push address and keys
are made by the phone and are free to make, so they can't be the limit either. What the database does
see on each request is the caller's network address, in the request headers:

- Supabase documents reading it with
  `split_part(current_setting('request.headers', true)::json->>'x-forwarded-for', ',', 1)` and uses it
  to rate-limit writes by address ("Securing your API",
  https://supabase.com/docs/guides/api/securing-your-api).
- A caller can put their own value first in `x-forwarded-for`. A Supabase user reported this, and that
  `cf-connecting-ip` held the real address (https://github.com/orgs/supabase/discussions/34647, April
  2025, unanswered). So `x-forwarded-for` alone is a hint, not proof. Which header to trust has to be
  checked on our own project before the SQL is run.

## Decision

Before `web_push` is turned on, the owner runs `supabase/004_push_signup_limits.sql`, which:

- reads the caller's address from `cf-connecting-ip`, else the first `x-forwarded-for` value, after
  checking on our project that a faked header doesn't win;
- allows at most 5 new push addresses an hour from one network address, and 500 an hour from everyone
  together;
- keeps only a salted hash of the address and the time, for 24 hours, in a table no one outside the
  database can read (the repo and its backups never see addresses);
- replaces the 5,000 total cap with a 100,000 backstop, so a slow flood still can't grow the table
  without end but can't lock real phones out the way the low cap could.

## Consequences

- A flood now needs many network addresses and many hours, and the most it can do in an hour is 500
  fake addresses, which the alert job can drop when push services say they're gone.
- A family or a dorm sharing one Wi-Fi can sign up 5 phones an hour. If that turns out to be too few, the
  number is one edit.
- The database briefly holds a hash of each signing-up phone's network address. It isn't the address,
  it's deleted after a day, and the salt never leaves the database.
- The owner has to run the SQL by hand (Supabase SQL Editor) and do the header check first. TODO.md
  item 14 tracks it.

## Alternatives considered

- **Keep the 5,000 cap:** anyone could fill it and turn alerts off for everyone.
- **A sign-in before alerts:** a real identity to limit by, but it puts an account between a fan and a
  goal alert, which the free core (0005) avoids.
- **A small worker in front of Supabase (0003) that checks a captcha or the address:** stronger, and
  the planned worker could do it later; not worth building just for this before Web Push has any users.
- **PostgREST's pre-request hook (`pgrst.db_pre_request`) for every write:** what Supabase's guide shows,
  but it applies to every table's writes; a trigger on this one table is smaller and easier to undo.

## Revisit when

- Web Push is about to be switched on (run the SQL then).
- Real sign-ups hit the per-address limit (look at refused sign-ups in the Supabase logs).
- The worker from 0003 exists: move the check there and drop the header reading.
