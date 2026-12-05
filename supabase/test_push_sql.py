#!/usr/bin/env python3
"""supabase/003 and 004 (app alerts' table, sign-up limits and functions) on a throwaway local PostgreSQL.

    PG_BIN=/path/to/postgresql/bin python3 supabase/test_push_sql.py

It makes a new database in a temporary folder (nothing else is touched, no network), sets it up the way
Supabase does (the roles anon, authenticated and service_role, which get every new table unless it's revoked),
runs 003, then 004 twice, and acts as the app (anon, with the network address in request.headers as Supabase's
API passes it), the alert job (service_role) and a stranger. Needs PostgreSQL 14 or later: PG_BIN, else pg_ctl
on the PATH. Without one it says so and exits 0 (skipped); SQL_004=<file> tests another copy of 004.
`--where` prints the PostgreSQL it would use and exits 1 if there's none (the gate runs it only when there is).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SQL_003 = os.path.join(HERE, "003_push_subscriptions.sql")
SQL_004 = os.environ.get("SQL_004") or os.path.join(HERE, "004_push_signup_limits.sql")

# what Supabase does for every project: the API's roles, and every new table and function open to them unless the
# migration takes it back (so this catches a table 004 forgets to close)
SUPABASE_LIKE = """
create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls;
grant usage on schema public to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;
"""


def pg_bin():
    d = os.environ.get("PG_BIN")
    if d and os.path.exists(os.path.join(d, "pg_ctl")):
        return d
    exe = shutil.which("pg_ctl")
    if exe:
        return os.path.dirname(exe)
    for d in ("/opt/homebrew/bin", "/usr/local/bin", "/Applications/Postgres.app/Contents/Versions/latest/bin"):
        if os.path.exists(os.path.join(d, "pg_ctl")) and os.path.exists(os.path.join(d, "psql")):
            return d
    return None


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def endpoint(name):
    return f"https://fcm.googleapis.com/fcm/send/{name}"


P256 = "B" + "x" * 86          # sizes the table accepts (60-120 and 16-40 characters)
AUTH = "phone-secret-0001"


class PushSQL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = pg_bin()
        if not cls.bin:
            raise unittest.SkipTest("no PostgreSQL here (set PG_BIN to its bin folder)")
        cls.tmp = tempfile.mkdtemp(prefix="pushsql-")
        data, cls.sock = os.path.join(cls.tmp, "data"), os.path.join(cls.tmp, "s")
        os.mkdir(cls.sock)
        with socket.socket() as s:          # a free port number (the socket file is named after it)
            s.bind(("127.0.0.1", 0))
            cls.port = str(s.getsockname()[1])
        run = lambda *a: subprocess.run(a, capture_output=True, text=True, check=True)
        run(os.path.join(cls.bin, "initdb"), "-D", data, "-U", "postgres", "--auth=trust", "-E", "UTF8", "--no-locale")
        run(os.path.join(cls.bin, "pg_ctl"), "-D", data, "-l", os.path.join(cls.tmp, "log"), "-w", "start",
            "-o", f"-k {cls.sock} -c listen_addresses='' -p {cls.port}")
        try:
            cls.sql(SUPABASE_LIKE)
            cls.sql(read(SQL_003))
            # a phone that signed up under 003 (one row per phone, the team's name)
            cls.sql(f"insert into public.push_subscriptions (endpoint, p256dh, auth) values ('{endpoint('early')}', '{P256}', '{AUTH}')")
            cls.first = cls.sql(read(SQL_004))
            cls.again = cls.sql(read(SQL_004))
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        subprocess.run([os.path.join(cls.bin, "pg_ctl"), "-D", os.path.join(cls.tmp, "data"), "-m", "immediate", "stop"],
                       capture_output=True)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def sql(cls, text, role=None, headers=None, check=True):
        """Run SQL as the database owner, or as `role` (as Supabase's API does: one transaction, set local role,
        the request's headers in request.headers). Returns (ok, output, error)."""
        pre = "begin;\n"
        if headers is not None:
            pre += "set local request.headers = '%s';\n" % (headers if isinstance(headers, str) else json.dumps(headers)).replace("'", "''")
        if role:
            pre += f"set local role {role};\n"
        body = text if not role and headers is None else pre + text.rstrip().rstrip(";") + ";\ncommit;\n"
        r = subprocess.run([os.path.join(cls.bin, "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-h", cls.sock,
                            "-p", cls.port, "-U", "postgres", "-d", "postgres"],
                           input=body, capture_output=True, text=True)
        if check and r.returncode and not role and headers is None:
            raise RuntimeError(r.stderr)
        return r.returncode == 0, r.stdout.strip(), r.stderr.strip()

    def add(self, name, team, ip, auth=AUTH, headers=None):
        return self.sql(f"insert into public.push_subscriptions (endpoint, p256dh, auth, team) "
                        f"values ('{endpoint(name)}', '{P256}', '{auth}', '{team}')",
                        role="anon", headers=headers if headers is not None else {"cf-connecting-ip": ip})

    def rows(self, name):
        return self.sql(f"select team from public.push_subscriptions where endpoint = '{endpoint(name)}' order by team")[1].split()

    # -- the migration --------------------------------------------------------------------------------------
    def test_it_runs_twice(self):
        self.assertTrue(self.first[0] and self.again[0], (self.first, self.again))

    def test_old_rows_get_the_team_id_and_the_key_is_phone_and_team(self):
        self.assertEqual(self.rows("early"), ["cortland"])
        key = self.sql("select pg_get_constraintdef(oid) from pg_constraint where conname = 'push_subscriptions_pkey'")[1]
        self.assertEqual(key, "PRIMARY KEY (endpoint, team)")
        self.assertEqual(self.sql("select count(*) from pg_trigger where tgname = 'push_subscriptions_cap'")[1], "0")

    # -- sign-ups -----------------------------------------------------------------------------------------
    def test_five_new_phones_an_hour_from_one_network(self):
        for i in range(5):
            self.assertTrue(self.add(f"fam{i}", "williams", "198.51.100.1")[0], i)
        ok, _, err = self.add("fam5", "williams", "198.51.100.1")
        self.assertFalse(ok)
        self.assertIn("too many sign-ups from this network; try again in an hour", err)
        self.assertTrue(self.add("fam0", "utica", "198.51.100.1")[0])             # another team: not a new phone
        self.assertTrue(self.add("fam5", "williams", "198.51.100.2")[0])          # another network
        self.assertFalse(self.add("fam6", "williams", "", headers={"x-forwarded-for": "198.51.100.1, 10.0.0.1",
                                                                     "cf-connecting-ip": "198.51.100.1"})[0])

    def test_twelve_teams_a_phone(self):
        for i in range(12):
            self.assertTrue(self.add("many", f"team-{i:02d}", "198.51.100.20")[0], i)
        ok, _, err = self.add("many", "team-12", "198.51.100.20")
        self.assertFalse(ok)
        self.assertIn("alerts are on for 12 teams on this phone already", err)

    def test_only_team_ids(self):
        for bad in ("Cortland", "a", "-x", "x" * 61, "keene st"):
            self.assertFalse(self.add("ids", bad, "198.51.100.30")[0], bad)
        self.assertTrue(self.add("ids", "keene-st", "198.51.100.30")[0])
        ok, _, err = self.add("ids", "keene-st", "198.51.100.30")                  # the same team twice
        self.assertFalse(ok)
        self.assertIn("duplicate key", err)                                         # the API's 409: fine for the app

    def test_only_real_push_services(self):
        ok, _, _ = self.sql(f"insert into public.push_subscriptions (endpoint, p256dh, auth, team) "
                            f"values ('https://evil.example/x', '{P256}', '{AUTH}', 'utica')",
                            role="anon", headers={"cf-connecting-ip": "198.51.100.40"})
        self.assertFalse(ok)

    def test_an_empty_header_setting_is_no_address_not_an_error(self):
        # a pooled connection reused after a request can be left with request.headers = ''
        ok, _, err = self.add("pooled", "utica", "", headers="")
        self.assertTrue(ok, err)
        self.assertTrue(self.add("noheaders", "utica", "", headers={})[0])

    def test_everyone_together_500_an_hour(self):
        self.sql("insert into public.push_signup_log (who) select 'filler' from generate_series(1, 500)")
        try:
            ok, _, err = self.add("busy", "utica", "198.51.100.50")
            self.assertFalse(ok)
            self.assertIn("alerts are busy; try again in an hour", err)
        finally:
            self.sql("delete from public.push_signup_log where who = 'filler'")

    # -- turning off, and asking which teams ------------------------------------------------------------------
    def test_only_the_phone_can_turn_its_alerts_off(self):
        for t in ("williams", "utica", "norwich"):
            self.assertTrue(self.add("off", t, "198.51.100.60")[0])
        call = lambda auth, team: self.sql(
            f"select public.push_unsubscribe('{endpoint('off')}', '{auth}', {team})", role="anon")
        self.assertTrue(call("someone-elses-secret", "null")[0])
        self.assertEqual(self.rows("off"), ["norwich", "utica", "williams"])        # a wrong secret deletes nothing
        self.assertTrue(call(AUTH, "'utica'")[0])
        self.assertEqual(self.rows("off"), ["norwich", "williams"])
        self.assertTrue(call(AUTH, "null")[0])
        self.assertEqual(self.rows("off"), [])

    def test_only_the_phone_can_ask_its_teams(self):
        for t in ("williams", "cortland"):
            self.assertTrue(self.add("mine", t, "198.51.100.70")[0])
        ask = lambda auth: json.loads(self.sql(f"select public.push_my_teams('{endpoint('mine')}', '{auth}')", role="anon")[1])
        self.assertEqual(ask(AUTH), ["cortland", "williams"])
        self.assertEqual(ask("someone-elses-secret"), [])

    # -- who can read what -----------------------------------------------------------------------------------
    def test_the_app_can_read_nothing_private(self):
        for q in ("select * from public.push_subscriptions", "select * from public.push_team_counts()",
                  "select public.client_ip()", "select * from public.push_signup_log", "select * from public.push_signup_salt",
                  "delete from public.push_subscriptions", "update public.push_subscriptions set team = 'x'"):
            for role in ("anon", "authenticated"):
                ok, _, err = self.sql(q, role=role)
                self.assertFalse(ok, (role, q))
                self.assertIn("permission denied", err, (role, q))

    def test_the_app_sees_which_teams_have_phones_and_nothing_else(self):
        self.assertTrue(self.add("listed", "plymouth-st", "198.51.100.80")[0])
        ok, out, _ = self.sql("select * from public.push_teams()", role="anon")
        self.assertTrue(ok)
        self.assertIn("plymouth-st", out.split())
        self.assertNotIn("fcm.googleapis.com", out)

    def test_the_alert_job_reads_counts_and_forgets_gone_phones(self):
        self.assertTrue(self.add("job", "middlebury", "198.51.100.90")[0])
        ok, out, _ = self.sql("select phones from public.push_team_counts() where team = 'middlebury'", role="service_role")
        self.assertEqual((ok, out), (True, "1"))
        self.assertTrue(self.sql(f"delete from public.push_subscriptions where endpoint = '{endpoint('job')}'", role="service_role")[0])
        self.assertEqual(self.rows("job"), [])


if __name__ == "__main__":
    if sys.argv[1:] == ["--where"]:          # for the gate (test.py): is there a PostgreSQL to run on? exit 0 if so
        print(pg_bin() or "no PostgreSQL here")
        sys.exit(0 if pg_bin() else 1)
    if not pg_bin():
        print("skipped: no PostgreSQL here (set PG_BIN to its bin folder)")
        sys.exit(0)
    unittest.main(verbosity=2)
