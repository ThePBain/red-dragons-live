-- Database step 4 (DRAFT, not run yet): limit push sign-ups per network address instead of one shared cap.
-- Why: docs/decisions/0006-push-signup-limits.md. Run it before Web Push is switched on (flags.json web_push),
-- after 001-003: SQL Editor -> New query -> paste all of this -> Run.
--
-- Before running, check which request header carries the phone's real address on this project (see the
-- decision record): send a test insert with a made-up "x-forwarded-for" header and confirm, with
--   select current_setting('request.headers', true)::json;
-- from inside a test function, that "cf-connecting-ip" holds the real address and that the made-up value
-- isn't what client_ip() below returns. If cf-connecting-ip isn't there, don't run this as written.
--
-- What it does:
--   1. client_ip(): the caller's address, from cf-connecting-ip (set by Supabase's edge), else the first
--      x-forwarded-for value (Supabase's documented way, which a caller can fake: a hint, not proof).
--   2. A short log of sign-ups: a salted hash of the address (never the address itself) and the time,
--      kept 24 hours. No one but the database itself can read it.
--   3. Before each new push address: at most 5 sign-ups an hour from one network address (a phone that
--      turns alerts off and on, a family on one Wi-Fi), at most 500 an hour from everyone together (a flood
--      from many addresses). Sign-ups with no address (no header) share one bucket, so they're limited too.
--   4. The old 5,000-address cap goes: a flood of fakes could have filled it and locked out real phones.
--      A much higher backstop (100,000) stays so a slow flood still can't grow the table without end.

-- 1. the caller's network address, or null
create function public.client_ip() returns text
  language sql stable security definer set search_path = ''
as $$
  select nullif(trim(coalesce(
    current_setting('request.headers', true)::json->>'cf-connecting-ip',
    split_part(current_setting('request.headers', true)::json->>'x-forwarded-for', ',', 1))), '')
$$;
revoke all on function public.client_ip() from public, anon, authenticated;

-- 2. the salt for hashing addresses: made once, never leaves the database (pgcrypto, which Supabase keeps in
--    the extensions schema)
create table public.push_signup_salt (salt text not null);
insert into public.push_signup_salt values (encode(extensions.gen_random_bytes(32), 'hex'));
alter table public.push_signup_salt enable row level security;
revoke all on public.push_signup_salt from anon, authenticated;

create table public.push_signup_log (
  who text not null,                       -- sha256 of salt + address, hex
  at  timestamptz not null default now()
);
create index push_signup_log_who_at on public.push_signup_log (who, at);
alter table public.push_signup_log enable row level security;
revoke all on public.push_signup_log from anon, authenticated;

-- 3. the limits, before each new push address
create function public.push_signup_limit() returns trigger
  language plpgsql security definer set search_path = ''
as $$
declare
  ip text := public.client_ip();
  caller text;
begin
  delete from public.push_signup_log where at < now() - interval '24 hours';
  if (select count(*) from public.push_signup_log where at > now() - interval '1 hour') >= 500 then
    raise exception 'alerts are busy; try again in an hour' using errcode = 'P0001';
  end if;
  caller := encode(extensions.digest((select salt from public.push_signup_salt limit 1) || coalesce(ip, 'unknown'), 'sha256'), 'hex');
  if (select count(*) from public.push_signup_log where who = caller and at > now() - interval '1 hour') >= 5 then
    raise exception 'too many sign-ups from this network; try again in an hour' using errcode = 'P0001';
  end if;
  if (select count(*) from public.push_subscriptions) >= 100000 then
    raise exception 'alerts are full for now' using errcode = 'P0001';
  end if;
  insert into public.push_signup_log (who) values (caller);
  return new;
end $$;
revoke all on function public.push_signup_limit() from public, anon, authenticated;
create trigger push_signup_limit before insert on public.push_subscriptions
  for each row execute function public.push_signup_limit();

-- 4. the old shared cap (003) goes
drop trigger push_subscriptions_cap on public.push_subscriptions;
drop function public.push_subscriptions_cap();

-- Check (from outside, with the publishable key), after running:
--   six sign-ups in a row from one connection      -> the sixth is refused ("too many sign-ups ...")
--   select * from public.push_signup_log;           -> permission denied
--   select * from public.push_signup_salt;          -> permission denied
--   a sign-up from a second network right after     -> accepted
