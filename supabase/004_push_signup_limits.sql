-- Database step 4: goal alerts for any team, and limits on sign-ups. Run it before app alerts are switched on
-- (alerts/README.md, "Switching app alerts on"), after 001-003: SQL Editor -> New query -> paste all of this -> Run.
-- It's one transaction (nothing changes unless all of it works) and safe to run twice.
-- Why the limits: docs/decisions/0006-push-signup-limits.md.
--
-- FIRST, check which request header carries the phone's real network address on this project. In the SQL
-- Editor, run this on its own (it only reads):
--     create or replace function public.push_header_check() returns json language sql stable as
--       $f$ select current_setting('request.headers', true)::json $f$;
--     grant execute on function public.push_header_check() to anon;
-- then, from a terminal (the app's public key from supabase.json, two made-up addresses):
--     curl -s -X POST https://smhjhbckbfynuugoykkt.supabase.co/rest/v1/rpc/push_header_check \
--       -H "apikey: <publishable_key from supabase.json>" -H "Content-Type: application/json" \
--       -H "x-forwarded-for: 203.0.113.9" -H "cf-connecting-ip: 203.0.113.10" -d '{}'
-- In the answer, "cf-connecting-ip" must be your real address, not 203.0.113.10; otherwise client_ip() below
-- could be fooled, so stop and don't run this as written. Then remove the check:
--     drop function public.push_header_check();
--
-- What it does:
--   1. One row per phone and team (it was one row per phone, always the build team), so a phone turns alerts on
--      team by team. Rows saved before this get the team's id, what the app saves now ('Cortland' -> 'cortland').
--   2. push_unsubscribe(): a phone turns alerts off for one team (or all), proving it's that phone with its own
--      secret (auth), which only the phone and the database know. Nobody can delete anyone else's rows.
--      push_my_teams(): which teams a phone has alerts on for, asked the same way (only the phone can), so a phone
--      whose app storage was cleared shows the right switches.
--   3. Limits on new phones, instead of 003's single 5,000 cap (a flood of fakes could fill it and lock out
--      real phones): at most 5 new phones an hour from one network address (a family on one Wi-Fi), 500 an
--      hour from everyone together, 12 teams per phone, and a backstop of 100,000 phones. Adding a team to a
--      phone that's already signed up isn't a new phone. The address is kept only as a salted hash, for 24
--      hours, in a table no one outside the database can read.
--   4. Two small functions for the alerts: push_team_counts() (phones per team: the alert job only, with the
--      secret key) and push_teams() (only which teams have any phones: the app's public key, for the Mac's
--      backup check).

begin;

-- 1. one row per phone and team -----------------------------------------------------------------------------
update public.push_subscriptions
   set team = trim(both '-' from lower(regexp_replace(team, '[^A-Za-z0-9]+', '-', 'g')))
 where team !~ '^[a-z0-9][a-z0-9-]*$';
alter table public.push_subscriptions alter column team drop default;
alter table public.push_subscriptions drop constraint if exists push_team_sane;
alter table public.push_subscriptions drop constraint if exists push_team_id;
alter table public.push_subscriptions add constraint push_team_id check (team ~ '^[a-z0-9][a-z0-9-]{1,59}$');
do $$
begin
  if not exists (select 1 from pg_constraint
                 where conrelid = 'public.push_subscriptions'::regclass and conname = 'push_subscriptions_pkey'
                   and array_length(conkey, 1) = 2) then
    alter table public.push_subscriptions drop constraint if exists push_subscriptions_pkey;
    alter table public.push_subscriptions add constraint push_subscriptions_pkey primary key (endpoint, team);
  end if;
end $$;
create index if not exists push_subscriptions_team on public.push_subscriptions (team);
-- (003's grants stay: the app may insert endpoint, p256dh, auth, team; only the alert job reads or deletes)

-- 2. turning alerts off, from the phone ---------------------------------------------------------------------
create or replace function public.push_unsubscribe(p_endpoint text, p_auth text, p_team text default null)
  returns void language sql volatile security definer set search_path = ''
as $$
  delete from public.push_subscriptions
   where endpoint = p_endpoint and auth = p_auth and (p_team is null or team = p_team)
$$;
revoke all on function public.push_unsubscribe(text, text, text) from public, anon, authenticated;
grant execute on function public.push_unsubscribe(text, text, text) to anon, authenticated;

create or replace function public.push_my_teams(p_endpoint text, p_auth text)
  returns jsonb language sql stable security definer set search_path = ''
as $$
  select coalesce(jsonb_agg(s.team order by s.team), '[]'::jsonb)
    from public.push_subscriptions s
   where s.endpoint = p_endpoint and s.auth = p_auth
$$;
revoke all on function public.push_my_teams(text, text) from public, anon, authenticated;
grant execute on function public.push_my_teams(text, text) to anon, authenticated;

-- 3. limits on new phones -----------------------------------------------------------------------------------
-- the caller's network address, or null: cf-connecting-ip (set by Supabase's edge; checked above), else the
-- first x-forwarded-for value (Supabase's documented way, which a caller can fake: a hint, not proof). A session
-- whose header setting is empty (a pooled connection reused after a request) has no address, never an error.
create or replace function public.client_ip() returns text
  language sql stable security definer set search_path = ''
as $$
  select nullif(trim(coalesce(
    nullif(current_setting('request.headers', true), '')::json->>'cf-connecting-ip',
    split_part(nullif(current_setting('request.headers', true), '')::json->>'x-forwarded-for', ',', 1))), '')
$$;
revoke all on function public.client_ip() from public, anon, authenticated;

-- the salt for hashing addresses: made once here, never leaves the database (built-in functions only)
create table if not exists public.push_signup_salt (salt text not null);
insert into public.push_signup_salt (salt)
  select encode(sha256(convert_to(gen_random_uuid()::text || gen_random_uuid()::text || clock_timestamp()::text, 'UTF8')), 'hex')
   where not exists (select 1 from public.push_signup_salt);
alter table public.push_signup_salt enable row level security;
revoke all on public.push_signup_salt from anon, authenticated;

create table if not exists public.push_signup_log (
  who text not null,                       -- sha256 of salt + address, hex
  at  timestamptz not null default now()
);
create index if not exists push_signup_log_who_at on public.push_signup_log (who, at);
create index if not exists push_signup_log_at on public.push_signup_log (at);
alter table public.push_signup_log enable row level security;
revoke all on public.push_signup_log from anon, authenticated;

create or replace function public.push_signup_limit() returns trigger
  language plpgsql security definer set search_path = ''
as $$
declare
  caller text;
  teams int;
begin
  select count(*) into teams from public.push_subscriptions where endpoint = new.endpoint;
  if teams >= 12 then
    raise exception 'alerts are on for 12 teams on this phone already' using errcode = 'P0001';
  end if;
  if teams > 0 then
    return new;                            -- another team on a phone that's signed up: not a new phone
  end if;
  delete from public.push_signup_log where at < now() - interval '24 hours';
  if (select count(*) from public.push_signup_log where at > now() - interval '1 hour') >= 500 then
    raise exception 'alerts are busy; try again in an hour' using errcode = 'P0001';
  end if;
  caller := encode(sha256(convert_to((select salt from public.push_signup_salt limit 1)
                                     || coalesce(public.client_ip(), 'unknown'), 'UTF8')), 'hex');
  if (select count(*) from public.push_signup_log where who = caller and at > now() - interval '1 hour') >= 5 then
    raise exception 'too many sign-ups from this network; try again in an hour' using errcode = 'P0001';
  end if;
  if (select count(distinct endpoint) from public.push_subscriptions) >= 100000 then
    raise exception 'alerts are full for now' using errcode = 'P0001';
  end if;
  insert into public.push_signup_log (who) values (caller);
  return new;
end $$;
revoke all on function public.push_signup_limit() from public, anon, authenticated;
drop trigger if exists push_signup_limit on public.push_subscriptions;
create trigger push_signup_limit before insert on public.push_subscriptions
  for each row execute function public.push_signup_limit();

-- 003's shared cap goes (the limits above replace it)
drop trigger if exists push_subscriptions_cap on public.push_subscriptions;
drop function if exists public.push_subscriptions_cap();

-- 4. what the alerts read -----------------------------------------------------------------------------------
create or replace function public.push_team_counts() returns table (team text, phones bigint)
  language sql stable security invoker set search_path = ''
as $$ select s.team, count(*) from public.push_subscriptions s group by s.team $$;
revoke all on function public.push_team_counts() from public, anon, authenticated;
grant execute on function public.push_team_counts() to service_role;

create or replace function public.push_teams() returns table (team text)
  language sql stable security definer set search_path = ''
as $$ select distinct s.team from public.push_subscriptions s $$;
revoke all on function public.push_teams() from public, anon, authenticated;
grant execute on function public.push_teams() to anon, authenticated, service_role;

commit;

-- Check (from outside, with the publishable key), after running:
--   select * from public.push_subscriptions                  -> permission denied
--   rpc push_team_counts                                     -> permission denied (the alert job's only)
--   rpc push_teams                                           -> a list of team ids, nothing else
--   the same phone, two teams                                -> two rows; the same team twice -> 409 (fine)
--   six new phones in a row from one connection              -> the sixth is refused ("too many sign-ups ...")
--   rpc push_unsubscribe with a wrong auth                   -> deletes nothing
--   rpc push_my_teams with a wrong auth                      -> []
--   select * from public.push_signup_log / push_signup_salt  -> permission denied
--
-- supabase/test_push_sql.py runs all of this on a throwaway local database and checks each line above.
--
-- To undo the limits: drop trigger push_signup_limit on public.push_subscriptions;
--   drop function public.push_signup_limit(); then re-run 003's cap section.
