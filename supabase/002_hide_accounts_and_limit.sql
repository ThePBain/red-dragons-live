-- Swingtide database, step 2: hide who entered each event, and limit how fast anyone can add them.
-- Run once in Supabase, after 001: SQL Editor -> New query -> paste all of this -> Run.
-- Safe to run on the live project: nothing in the app reads these tables yet, and the nightly backup
-- (GitHub, secret key) never copies created_by.

-- 1. Account IDs: anyone could read created_by (the scorer's account id) on every event. Readers now get
--    every column but that one. Scorers' own rules still use it (row rules aren't limited by these grants).
revoke select on public.score_events from anon, authenticated;
grant select (id, sport, game_key, kind, team, period, clock_seconds, penalty_seconds, player, removed, created_at)
  on public.score_events to anon, authenticated;

-- Live updates send whole rows, and Supabase doesn't document that they respect per-column grants, so the
-- table is off live updates until shared scoring (phase 2) is built. Phase 2 should send each new event
-- without created_by (a trigger that broadcasts the public columns), then re-test that no one else can
-- read an account id.
alter publication supabase_realtime drop table public.score_events;

-- 2. Rate limit: at most 30 new events a minute per account (a real game is a few a minute), so a
--    stolen or misbehaving account can't flood a game.
create function public.score_events_rate_limit() returns trigger
  language plpgsql security definer set search_path = ''
as $$
begin
  if (select count(*) from public.score_events
      where created_by = auth.uid() and created_at > now() - interval '1 minute') >= 30 then
    raise exception 'too many entries in a minute; wait a moment' using errcode = 'P0001';
  end if;
  return new;
end $$;
revoke all on function public.score_events_rate_limit() from public, anon, authenticated;
create trigger score_events_rate_limit before insert on public.score_events
  for each row execute function public.score_events_rate_limit();

-- Check (run as the anon role in the SQL editor, or from outside with the publishable key):
--   select created_by from public.score_events limit 1;   -> permission denied
--   select id, game_key from public.score_events limit 1; -> works
