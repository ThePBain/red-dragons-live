-- Swingtide database, step 3: goal alerts from the app itself (Web Push), replacing ntfy over time.
-- Run once in Supabase, after 001 and 002: SQL Editor -> New query -> paste all of this -> Run.
--
-- A phone that taps "Turn on goal alerts" saves its push address here. Nobody can read the addresses
-- back except the alert job (GitHub, secret key), which sends each alert to every address and deletes
-- the ones the phone's push service says are gone. The nightly backup never copies this table (the
-- repo is public).

create table public.push_subscriptions (
  endpoint   text primary key,
  p256dh     text not null,
  auth       text not null,
  team       text not null default 'Cortland',
  created_at timestamptz not null default now(),
  -- only real push services (Apple, Google, Mozilla, Microsoft), sane sizes
  constraint push_endpoint_real check (
    length(endpoint) < 1000 and
    endpoint ~ '^https://(web\.push\.apple\.com|fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|[a-z0-9.-]+\.notify\.windows\.com)/'),
  constraint push_keys_sane check (length(p256dh) between 60 and 120 and length(auth) between 16 and 40),
  constraint push_team_sane check (length(team) between 2 and 60)
);
alter table public.push_subscriptions enable row level security;

-- anyone (the app, signed in or not) may add an address; no one may read, change or delete through the app
create policy "push: anyone can subscribe" on public.push_subscriptions
  for insert to anon, authenticated with check (true);
revoke all on public.push_subscriptions from anon, authenticated;
grant insert (endpoint, p256dh, auth, team) on public.push_subscriptions to anon, authenticated;
-- the alert job (secret key)
grant select, delete on public.push_subscriptions to service_role;

-- a flood of fake addresses would slow every alert: at most 5,000 phones
create function public.push_subscriptions_cap() returns trigger
  language plpgsql security definer set search_path = ''
as $$
begin
  if (select count(*) from public.push_subscriptions) >= 5000 then
    raise exception 'alerts are full for now' using errcode = 'P0001';
  end if;
  return new;
end $$;
revoke all on function public.push_subscriptions_cap() from public, anon, authenticated;
create trigger push_subscriptions_cap before insert on public.push_subscriptions
  for each row execute function public.push_subscriptions_cap();

-- Check (from outside, with the publishable key):
--   select * from public.push_subscriptions;        -> permission denied
--   insert with an endpoint not on a push service   -> refused (push_endpoint_real)
