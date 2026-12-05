-- Database step 5 (DRAFT, not run yet): script errors from phones, so the health check can tell the owner.
-- (Numbered 005 by agreement with the goal-alert work; if another 005 lands first, renumber this one.)
-- Run once in Supabase, after 001-003: SQL Editor -> New query -> paste all of this -> Run.
-- Then turn reports on: flags.json "error_reports": true (the build then gives phones the address and the
-- publishable key, as it does for scorer mode). Until both are done, phones send nothing.
--
-- What a phone sends (web/errors.js): the error's message with web addresses, email addresses and long
-- numbers already taken out; which of the app's own files and line; the app's version; the screen's name.
-- Nothing about the phone, its owner, its network address or the teams it follows is sent or stored.
--
-- What this does:
--   1. client_errors: one row per distinct error a day (message, file, line, version), with a count, so
--      a broken release on many phones is one row with a big count, not thousands of rows.
--   2. Phones can only add; nobody can read, change or delete through the app.
--   3. Limits, quietly (a phone is never shown an error about its error report): at most 200 new kinds
--      of error an hour from everyone together; at most 5,000 rows, the oldest removed to make room (so a
--      flood of junk can't shut real reports out for long); rows older than 30 days removed. No message
--      may hold a web address.
--   4. client_error_summary(since): the errors since a time, grouped by message, file and line (not by
--      version: the version changes with every publish, and one bug is one problem), with how many kinds
--      there were in all, for the health check (cloud/health.py). It returns only what phones sent,
--      which holds nothing personal, so anyone may call it, the same as reading the app's own code.
--
-- Anyone can add a report (the app is public, so the key is too): the health check treats reports as
-- untrusted. It shows at most 100 characters of a message, never as a link, at normal priority, and
-- says so when there are more kinds than usual.

-- 1. the table
create table public.client_errors (
  id        bigint generated always as identity primary key,
  message   text not null,
  source    text not null default '',
  line      integer not null default 0,
  col       integer not null default 0,
  version   text not null default '',
  screen    text not null default '',
  hits      integer not null default 1,
  first_at  timestamptz not null default now(),
  last_at   timestamptz not null default now(),
  constraint client_errors_sane check (
    length(message) between 1 and 200 and
    message !~* '(://|www\.)' and
    (source = '' or source ~ '^[A-Za-z0-9_-]{1,40}\.(js|html)$') and
    line between 0 and 1000000 and col between 0 and 100000 and
    version ~ '^[0-9a-f]{0,20}$' and
    screen ~ '^[a-z-]{0,20}$')
);
create index client_errors_same on public.client_errors (message, source, line, version, last_at);
alter table public.client_errors enable row level security;

-- 2. phones may add a report and nothing else
create policy "errors: anyone can report" on public.client_errors
  for insert to anon, authenticated with check (true);
revoke all on public.client_errors from anon, authenticated;
grant insert (message, source, line, col, version, screen) on public.client_errors to anon, authenticated;

-- 3. one row per error a day, and the limits
create function public.client_errors_fold() returns trigger
  language plpgsql security definer set search_path = ''
as $$
declare
  n bigint;
begin
  new.hits := 1;                                   -- a phone can't set these
  new.first_at := now();
  new.last_at := now();
  delete from public.client_errors where last_at < now() - interval '30 days';
  update public.client_errors set hits = least(hits + 1, 1000000), last_at = now()
   where message = new.message and source = new.source and line = new.line and version = new.version
     and first_at > now() - interval '1 day';
  if found then
    return null;                                   -- counted on the existing row; nothing new added
  end if;
  if (select count(*) from public.client_errors where first_at > now() - interval '1 hour') >= 200 then
    return null;                                   -- over the hour's limit: dropped without telling the phone
  end if;
  select count(*) into n from public.client_errors;
  if n >= 5000 then                                -- full: the oldest go, so new reports still get in
    delete from public.client_errors
     where id in (select id from public.client_errors order by last_at, id limit n - 4999);
  end if;
  return new;
end $$;
revoke all on function public.client_errors_fold() from public, anon, authenticated;
create trigger client_errors_fold before insert on public.client_errors
  for each row execute function public.client_errors_fold();

-- 4. what the health check reads
create function public.client_error_summary(since timestamptz)
  returns table (message text, source text, line integer, hits bigint, versions bigint, latest_version text,
                 last_at timestamptz, kinds bigint)
  language sql stable security definer set search_path = ''
as $$
  select e.message, e.source, e.line, sum(e.hits)::bigint, count(distinct e.version)::bigint,
         (array_agg(e.version order by e.last_at desc))[1], max(e.last_at),
         count(*) over ()                          -- kinds in all, before the limit below
    from public.client_errors e
   where e.last_at >= greatest(since, now() - interval '30 days')
   group by e.message, e.source, e.line
   order by sum(e.hits) desc
   limit 20
$$;
revoke all on function public.client_error_summary(timestamptz) from public;
grant execute on function public.client_error_summary(timestamptz) to anon, authenticated;

-- Check (from outside, with the publishable key), after running:
--   POST /rest/v1/client_errors {"message":"test","source":"app.js","line":1}   -> 201, twice: one row, hits 2
--   GET  /rest/v1/client_errors                                                 -> permission denied
--   POST /rest/v1/rpc/client_error_summary {"since":"2026-01-01T00:00:00Z"}     -> the test row
--   POST /rest/v1/client_errors {"message":"x","source":"https://evil/x.js"}    -> refused (check constraint)
--   POST /rest/v1/client_errors {"message":"see www.example.com"}               -> refused (check constraint)
--   POST /rest/v1/client_errors {"message":"test","source":"app.js","line":1,"version":"1234567890ab"}
--                                         -> 201, and the summary still shows one "test" row (hits 3)
-- Then remove the test row in the Table Editor.
