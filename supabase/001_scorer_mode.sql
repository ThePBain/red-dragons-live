-- Swingtide database, step 1: scorer mode (people at a game entering what happens).
-- Run once in Supabase: SQL Editor -> New query -> paste all of this -> Run.
-- Nothing here can be changed by the public: reading is open, writing needs an approved scorer.

-- 1. Scorers: who may enter events. Anyone signed in can ask; only you approve them
--    (Table Editor -> scorers -> tick "approved"). Requests are private to the person who made them.
create table public.scorers (
  user_id uuid primary key references auth.users (id) on delete cascade,
  display_name text not null check (char_length(display_name) between 1 and 40),
  approved boolean not null default false,
  created_at timestamptz not null default now()
);
alter table public.scorers enable row level security;

create policy "scorers: see your own request" on public.scorers
  for select to authenticated using (user_id = auth.uid());
create policy "scorers: ask to be a scorer" on public.scorers
  for insert to authenticated with check (user_id = auth.uid() and approved = false);

grant select on public.scorers to authenticated;
grant insert (user_id, display_name) on public.scorers to authenticated;   -- "approved" can't be set by anyone but you

-- Is the signed-in person an approved scorer? (Used by the rules below.)
create function public.is_approved_scorer() returns boolean
  language sql stable security definer set search_path = ''
as $$ select exists (select 1 from public.scorers where user_id = auth.uid() and approved) $$;
revoke all on function public.is_approved_scorer() from public, anon;
grant execute on function public.is_approved_scorer() to authenticated;

-- 2. Score events: what happened in a game, entered by hand. Mistakes are marked "removed",
--    never deleted, so there's always a record of who entered what.
create table public.score_events (
  id bigint generated always as identity primary key,
  sport text not null default 'whockey' check (char_length(sport) between 1 and 20),
  game_key text not null check (char_length(game_key) between 1 and 100),   -- e.g. 2026-12-04|Utica|Cortland (date|home|away)
  kind text not null check (kind in ('goal', 'penalty', 'goalie_pulled', 'goalie_back', 'period_end', 'shot')),
  team text not null check (team in ('home', 'away')),
  period smallint not null check (period between 1 and 10),
  clock_seconds smallint not null check (clock_seconds between 0 and 3600),    -- time elapsed in the period
  penalty_seconds smallint check (penalty_seconds in (120, 240, 300, 600)),
  player text check (char_length(player) <= 40),
  removed boolean not null default false,
  created_by uuid not null default auth.uid() references auth.users (id),
  created_at timestamptz not null default now()
);
create index score_events_by_game on public.score_events (game_key, created_at);
alter table public.score_events enable row level security;

create policy "events: everyone can read" on public.score_events
  for select to anon, authenticated using (true);
create policy "events: approved scorers add their own" on public.score_events
  for insert to authenticated with check (created_by = auth.uid() and public.is_approved_scorer());
create policy "events: approved scorers fix their own" on public.score_events
  for update to authenticated
  using (created_by = auth.uid() and public.is_approved_scorer())
  with check (created_by = auth.uid() and public.is_approved_scorer());

grant select on public.score_events to anon, authenticated;
grant insert (sport, game_key, kind, team, period, clock_seconds, penalty_seconds, player)
  on public.score_events to authenticated;
grant update (kind, team, period, clock_seconds, penalty_seconds, player, removed)
  on public.score_events to authenticated;

-- The nightly backup (GitHub, using the secret key) reads both tables. New tables aren't
-- auto-granted in this project, so say so explicitly.
grant select on public.scorers, public.score_events to service_role;

-- 3. Live updates: phones following a game get each new event within about a second.
alter publication supabase_realtime add table public.score_events;
