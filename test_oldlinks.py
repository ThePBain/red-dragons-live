#!/usr/bin/env python3
"""Old links keep working (owner requirement R-4): every old address and every saved phone state opens what it
opened when fixtures/oldlinks/expected.json was recorded (R0b, from the one-league app as it was at c7be19e:
web/ is the same at 669712b).

Each case opens the app in headless Chrome (test_screens.py's frozen site, server and clock: the frozen game
day, no network) at an address, on a phone whose storage holds the case's keys (raw localStorage values, set
before any of the app's scripts run: st:v1:* as store.js keeps them, or the one-team app's rdl-* keys), and
records where it ended: the address, the tab, the first headings, what the phone follows and its perspective
team, the first section, whether the page is neutral, the look and theme it drew in (<html data-look>,
data-theme), the goal-alert switches it shows (each team's id and whether it's on) and the header's alert bell,
its st:v1:* and rdl-* storage after the visit, script errors (test_routes_screen.js, which also checks the game
screens) and any of test_screens' never-shown patterns. A case passes when all of that is what was recorded.

Alert sign-ups (R-4): a phone that turned goal alerts on keeps which teams it did (st:v1:alerts = {endpoint,
teams: [bare ids]}, web/alerts.js alertRecord()). The published site has no push key today (flags.json web_push
off), so those cases are walked twice: as the site is, and with the case option push=signed-up, a test double of
a build with web_push on (season.json gets a push block: a key that isn't a real one and a same-origin database
address that answers nothing) and of the phone that signed up (notifications allowed, its push address the
record's endpoint), so the alerts page draws its switches from the record.

CASES lists the addresses the app's router and store.js read (web/app.js route(), savedTab(), pickSub(),
pickHubSub(), todayTab(); web/store.js migrate() and importFromAddress(); web/sw.js's notification tap
"./#today"; web/look.js's rdl-look), the ones R-4 names and the rest found there.

PushRows: phones that turned goal alerts on are rows in Supabase's push_subscriptions named by team, in two
shapes: the team's id ('cortland', what the app saves since supabase/004) and its name ('Cortland', phones that
signed up before). What the alert code does with each (alerts/tracker.py build_teams, _team_filter,
pick_push_games; cloudwatch.todays_game) is recorded too, as data: no Chrome.

  python3 test_oldlinks.py            check (the Chrome cases skip, loudly, without Chrome; the gate's --strict
                                      counts a skip as a failure)
  python3 test_oldlinks.py --record   record what today's build does (only to pin a deliberate change: say
                                      which case and why in the round's notes)
"""
import datetime
import functools
import html
import json
import os
import re
import subprocess
import sys
import threading
import unittest
from urllib.parse import quote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_screens as T     # noqa: E402  (the frozen site, its server, headless Chrome)

EXPECTED = os.path.join(HERE, "fixtures", "oldlinks", "expected.json")
PAGE = "/oldlinks.html"
SEED_JS = "/oldlinks-seed.js"       # (a file, not inline: the page's CSP allows only its own scripts)
DAY = "2026-12-04"                  # the frozen day (fixtures/screens-site/frozen.json): the legacy team plays
LEGACY = "cortland"                 # the legacy team: <meta name="legacy-team">, season.json's team (checked below)
OLD = lambda tab="cortland", player="12": {"rdl-tab": tab, "rdl-player": player}      # a phone of the one-team app
F = lambda *ids: {"st:v1:follows": json.dumps(list(ids))}
ST = lambda **kv: {f"st:v1:{k.replace('__', ':')}": json.dumps(v) for k, v in kv.items()}
ENDPOINT = "https://push.example/x"          # a signed-up phone's push address (made up: never contacted)
ALERTS = lambda teams=("cortland", "williams"), check=False: ST(alerts=dict({"endpoint": ENDPOINT, "teams": list(teams)},
                                                                           **({"check": True} if check else {})))

# name -> (address after the page, storage before the visit, the routes script's own options)
CASES = {
    # ---- addresses R-4 names
    "#t/<id> other team": ("#t/williams", {}, {}),
    "#t/<id> legacy team": ("#t/cortland", {}, {}),
    "#t/<id> followed": ("#t/williams", F("williams"), {}),
    "#t/<id>/players": ("#t/williams/players", {}, {}),
    "#t/<id>/<jersey> (old player link)": ("#t/williams/5", {}, {}),
    "#t/<id>/team (old section name)": ("#t/cortland/team", {}, {}),
    "#g/<id> legacy team's final": ("#g/2026-11-14-plattsburgh-cortland", {}, {}),
    "#g/<id> two other teams": ("#g/2026-12-04-williams-plattsburgh", {}, {}),
    "#g/<id> followed": ("#g/2026-11-14-plattsburgh-cortland", F("cortland"), {}),
    "#g-<date> final": ("#g-2026-12-01", {}, {}),
    "#g-<date> final, legacy phone": ("#g-2026-12-01", OLD(), {}),
    "#g-<date> today": ("#g-2026-12-04", {}, {}),
    "#live/<id> legacy team's game today": ("#live/{live:cortland}", {}, {"board": "/testboard.json?date=" + DAY}),
    "#live/<id> two other teams today": ("#live/{live:williams}", {}, {"board": "/testboard.json?date=" + DAY}),
    "#live/<id> unknown": ("#live/123456", {}, {"board": "/testboard.json?date=" + DAY}),
    "#today new phone": ("#today", {}, {}),
    "#today follows legacy team": ("#today", F("cortland"), {}),
    "#today follows today's opponent": ("#today", F("utica"), {}),
    "#today follows another team": ("#today", F("williams"), {}),
    "#today legacy phone": ("#today", OLD(), {}),
    "#import= new phone": ("#import=1;f=williams,plattsburgh", {}, {}),
    "#import= follows legacy team": ("#import=1;f=williams,plattsburgh", F("cortland"), {}),
    "#import= with player and theme": ("#import=1;f=cortland;p=cortland:2026-27:12;t=dark", {}, {}),
    "#import= escaped": ("#import=1%3Bf%3Dwilliams%2Cmiddlebury", {}, {}),
    "#import= cut off in an escape": ("#import=1%3Bf%3Dwilliams%2", {}, {}),
    "#import= unknown team": ("#import=1;f=no-such-team,williams", {}, {}),
    "#cortland": ("#cortland", {}, {}),
    "#cortland legacy phone": ("#cortland", OLD(), {}),
    "#cortland/players": ("#cortland/players", {}, {}),
    "#cortland/schedule": ("#cortland/schedule", {}, {}),
    "#cortland/team": ("#cortland/team", {}, {}),
    "#cortland/<jersey>": ("#cortland/12", {}, {}),
    "#standings/sunyac": ("#standings/sunyac", {}, {}),
    "#standings/sunyac follows another team": ("#standings/sunyac", F("williams"), {}),
    "#standings/ncaa": ("#standings/ncaa", {}, {}),
    "#standings/conf": ("#standings/conf", {}, {}),
    "#standings/conf follows legacy team": ("#standings/conf", F("cortland"), {}),
    "#standings/matters": ("#standings/matters", {}, {}),
    "#standings/matters follows legacy team": ("#standings/matters", F("cortland"), {}),
    "#standings legacy phone": ("#standings", OLD(), {}),
    "bare id: other team": ("#williams", {}, {}),
    "bare id: other team, followed": ("#williams", F("williams"), {}),
    "bare id: unknown": ("#no-such-team", {}, {}),
    # ---- more addresses the router reads
    "bare address new phone": ("", {}, {}),
    "#home": ("#home", {}, {}),
    "#scores": ("#scores", {}, {}),
    "#teams": ("#teams", {}, {}),
    "#more": ("#more", {}, {}),
    "#more/ratings": ("#more/ratings", {}, {}),
    "#more/no-such-section": ("#more/nope", {}, {}),
    "#score (scorer mode)": ("#score", {}, {}),
    "#alerts": ("#alerts", {}, {}),
    "#standings/<unknown>": ("#standings/nope", {}, {}),
    "#t/<unknown id>": ("#t/no-such-team", {}, {}),
    # ---- storage states (st:v1:*, store.js's keys)
    "st:v1 follows one": ("", F("williams"), {}),
    "st:v1 follows several": ("", F("williams", "cortland", "middlebury"), {}),
    "st:v1 follows + persp": ("", dict(F("williams", "cortland"), **ST(persp="cortland")), {}),
    "st:v1 persp without follows": ("", ST(persp="williams"), {}),
    "st:v1 tab today": ("", ST(tab="today"), {}),
    "st:v1 tab today, follows legacy team": ("", dict(F("cortland"), **ST(tab="today")), {}),
    "st:v1 tab = legacy team": ("", dict(F("cortland"), **ST(tab="cortland")), {}),
    "st:v1 tab standings": ("", ST(tab="standings"), {}),
    "st:v1 tab unknown": ("", ST(tab="nope"), {}),
    "st:v1 sub standings ncaa": ("#standings", ST(sub__standings="ncaa"), {}),
    "st:v1 sub standings matters, follows legacy": ("#standings", dict(F("cortland"), **ST(sub__standings="matters")), {}),
    "st:v1 sub <team> team (old name)": ("#t/williams", ST(sub__williams="team"), {}),
    "st:v1 player picked": ("#t/cortland/players", dict(F("cortland"), **ST(**{"player__cortland__2026-27": "12"})), {}),
    "st:v1 legacy player waiting": ("#t/cortland/players", dict(OLD(player="12"), **ST(**{"legacy__player": "12"})), {}),
    "st:v1 corrupt values": ("", {"st:v1:follows": "[not json", "st:v1:tab": "{", "st:v1:persp": "nope"}, {}),
    # ---- the one-team app's rdl-* keys
    "rdl-* tab legacy team + player": ("", OLD(), {}),
    "rdl-* tab today": ("", OLD(tab="today"), {}),
    "rdl-* tab standings": ("", OLD(tab="standings"), {}),
    "rdl-* tab unknown": ("", {"rdl-tab": "no-such-tab"}, {}),
    "rdl-* sub and tip": ("#cortland", {"rdl-tab": "cortland", "rdl-sub-cortland": "players", "rdl-tip-refresh": "1"}, {}),
    "rdl-* player only": ("#t/cortland/players", {"rdl-player": "12"}, {}),
    "rdl-* already moved, then rolled back": ("", dict(OLD(tab="standings", player="7"),
                                                       **{"st:v1:migrated": json.dumps({"tab": "cortland", "player": "12", "legacy": True, "team": "cortland"}),
                                                          "st:v1:follows": json.dumps(["cortland"])}), {}),
    "rdl-look old only (not a legacy phone)": ("", {"rdl-look": "old"}, {}),
    "rdl-look tide only (not a legacy phone)": ("", {"rdl-look": "tide"}, {}),
    "rdl-* with st:v1 follows already": ("", dict(OLD(), **F("williams")), {}),
    "?look=old": ("", {}, {"look": "old"}),
    # ---- goal-alert sign-ups (st:v1:alerts, web/alerts.js alertRecord(); see the top)
    "st:v1 alerts at #alerts (site as it is)": ("#alerts", ALERTS(), {}),
    "st:v1 alerts at the bare address (site as it is)": ("", ALERTS(), {}),
    "st:v1 alerts at #alerts (push on, signed-up phone)": ("#alerts", ALERTS(), {"push": "signed-up"}),
    "st:v1 alerts at #alerts, to check (push on, signed-up phone)": ("#alerts", ALERTS(check=True), {"push": "signed-up"}),
    "st:v1 alerts + follows at #alerts (push on, signed-up phone)": ("#alerts", dict(ALERTS(), **F("middlebury", "cortland")),
                                                                      {"push": "signed-up"}),
    "st:v1 alerts at the bare address (push on, signed-up phone)": ("", ALERTS(), {"push": "signed-up"}),
    "st:v1 alerts with an id the database can't take (push on)": ("#alerts", ALERTS(teams=["cortland", "Williams", "d3w:cortland"]),
                                                                  {"push": "signed-up"}),
}

# before every other script: the phone's storage (once a visit) and, with push=signed-up, the push test doubles
# (see the top); then, once test_routes_screen.js has written its result (and the alerts page, if that's where it
# is, has drawn its switches), the st:v1 and rdl-* keys as the visit left them, the look and theme, the alert
# switches and the bell
PUSH_KEY = "BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"   # not a real key
SEED = r"""(() => {
  const q = new URLSearchParams(location.search);
  try { if (!sessionStorage.getItem("ol-seeded")) { sessionStorage.setItem("ol-seeded", "1");
    const s = JSON.parse(q.get("ls") || "{}"); for (const k of Object.keys(s)) localStorage.setItem(k, s[k]); } } catch (e) {}
  if (q.get("push") === "signed-up") {
    const real = window.fetch.bind(window);
    window.fetch = async (url, o) => {
      const r = await real(url, o);
      if (!String(url).startsWith("data/season.json")) return r;
      const s = await r.json();
      s.push = { url: location.origin + "/no-database", key: "not-a-key", vapid_public_key: "%PUSH_KEY%" };
      return new Response(JSON.stringify(s), { status: 200, headers: { "Content-Type": "application/json" } });
    };
    let endpoint = "";
    try { endpoint = (JSON.parse(localStorage.getItem("st:v1:alerts") || "null") || {}).endpoint || ""; } catch (e) {}
    const sub = { endpoint, toJSON: () => ({ endpoint, keys: { p256dh: "not-a-key", auth: "not-a-secret" } }),
                  unsubscribe: async () => true };
    const reg = { pushManager: { getSubscription: async () => sub, subscribe: async () => sub } };
    try { Object.defineProperty(Notification, "permission", { get: () => "granted" }); } catch (e) {}
    try { Object.defineProperty(navigator.serviceWorker, "ready", { get: () => Promise.resolve(reg) }); } catch (e) {}
  }
  let tries = 0;
  const dump = () => {
    if (!document.getElementById("routeresult")) return setTimeout(dump, 50);
    const panel = document.getElementById("alertsp");
    if (panel && !document.getElementById("alertstatus") && tries++ < 60) return setTimeout(dump, 50);
    const o = {};
    try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k.indexOf("st:v1:") === 0 || k.indexOf("rdl-") === 0) o[k] = localStorage.getItem(k); } } catch (e) {}
    const root = document.documentElement, bell = document.getElementById("bellbtn");
    const pre = document.createElement("pre");
    pre.id = "lsresult";
    pre.textContent = JSON.stringify({ storage: o, look: root.dataset.look || null, theme: root.dataset.theme || null,
      alerts: [...document.querySelectorAll("#alertsp [data-alert]")].map((b) => [b.dataset.alert, b.dataset.on === "1"]),
      alertstatus: panel && document.getElementById("alertstatus") ? document.getElementById("alertstatus").textContent : null,
      bell: bell ? !bell.hidden : null });
    document.body.appendChild(pre);
  };
  window.addEventListener("load", () => setTimeout(dump, 0));
})();
""".replace("%PUSH_KEY%", PUSH_KEY)


class Handler(T._Quiet):
    """test_screens' server, plus the walk's page and its seeding script."""
    def do_GET(self):
        path = urlparse(self.path).path
        if path == PAGE:
            with open(os.path.join(T.SITE, "index.html")) as f:
                page = T.with_clock(f.read())
            tags = f'<script src="{SEED_JS}"></script><script src="test_routes_screen.js"></script>'
            body, kind = T.inject(page, T.FIRST_SCRIPT, tags).encode(), "text/html"
        elif path == SEED_JS:
            body, kind = SEED.encode(), "text/javascript"
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def live_ids():
    """{team: the frozen day's scoreboard id of its game} (test_screens.test_board's ids, which /testboard.json serves)."""
    out = {}
    for g in json.loads(T.test_board(DAY))["games"]:
        for t in (g["home_id"], g["away_id"]):
            out.setdefault(t, str(g["id"]))
    return out


def address(hashpart):
    ids = live_ids()
    return re.sub(r"\{live:([a-z-]+)\}", lambda m: ids[m.group(1)], hashpart)


def url_of(port, case):
    hashpart, storage, opts = CASES[case]
    q = "&".join(f"{k}={quote(v, safe='')}" for k, v in [("ls", json.dumps(storage, sort_keys=True))] + sorted(opts.items()))
    return f"http://localhost:{port}{PAGE}?{q}{address(hashpart)}"


def outcome(dom):
    """What a visit ended on (see the top), from the page's DOM."""
    m = re.search(r'<pre id="routeresult">(.*?)</pre>', dom, re.S)
    s = re.search(r'<pre id="lsresult">(.*?)</pre>', dom, re.S)
    if not (m and s):
        return None
    r = json.loads(html.unescape(m.group(1)))
    d = json.loads(html.unescape(s.group(1)))
    return {"hash": r["hash"], "tab": r["tab"], "h2": r["h2"][:4], "follows": r["follows"], "persp": r["persp"],
            "first": r["first"], "neutral": r["neutral"], "errors": r["errors"],
            "storage": d["storage"], "look": d["look"], "theme": d["theme"], "alerts": d["alerts"],
            "alertstatus": d["alertstatus"], "bell": d["bell"],
            "never": [n for n in T.NEVER if re.search(n, dom.split('<pre id="routeresult">')[0])]}


class Server:
    def __enter__(self):
        self.httpd = T.TestServer(("127.0.0.1", 0), functools.partial(Handler, directory=T.SITE))
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()

    def visit(self, case):
        url = url_of(self.port, case)
        for _ in range(2):
            r = subprocess.run([T.CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                                "--virtual-time-budget=8000", "--window-size=390,844", "--dump-dom", url],
                               capture_output=True, text=True, timeout=60)
            got = outcome(r.stdout)
            if got is not None:
                return got
        raise AssertionError(f"{case}: {url}: the visit didn't finish (exit {r.returncode}): {r.stderr.strip()[-300:]}")


def walk():
    with Server() as s:
        return {case: dict(s.visit(case), address=address(CASES[case][0]), storage_before=CASES[case][1]) for case in CASES}


# ---------------------------------------------------------------- push rows (no Chrome)
def push_rows():
    """What the alert code does with a push row's team in each shape, today (see the top)."""
    sys.path.insert(0, os.path.join(HERE, "alerts"))
    import cloudwatch
    import tracker
    saved_log, saved_env = tracker.log, os.environ.get("RDL_TEAMS")
    tracker.log = lambda *a, **k: None
    os.environ["RDL_TEAMS"] = os.path.join(T.FROZEN, "data", "teams.json")
    try:
        with open(os.path.join(HERE, "alerts", "config.example.json")) as f:
            example = json.load(f)
        out = {"build_teams(config.example.json)": tracker.build_teams(example),
               "build_teams(team_id cortland)": tracker.build_teams(dict(example, team_id="cortland")),
               "team_filter(config.example.json)": tracker._team_filter(tracker.build_teams(example)),
               "team_id_of('Cortland')": tracker.team_id_of("Cortland"),
               "team_id_of('cortland')": tracker.team_id_of("cortland")}
        start = datetime.datetime(2026, 12, 5, 19, 0, tzinfo=datetime.timezone.utc)
        board = {"date": "2026-12-05", "games": [
            {"id": 1, "start": start.isoformat().replace("+00:00", "Z"), "home": "Cortland", "away": "Utica",
             "home_id": "cortland", "away_id": "utica", "folder": "cortland"},
            {"id": 2, "start": start.isoformat().replace("+00:00", "Z"), "home": "Williams", "away": "Middlebury",
             "home_id": "williams", "away_id": "middlebury", "folder": "williams"}]}
        now = start - datetime.timedelta(minutes=5)
        for shape in ("cortland", "Cortland"):
            picks = tracker.pick_push_games(board, {shape: 3, "williams": 1}, now, now + datetime.timedelta(hours=1))
            out[f"pick_push_games counts {{{shape!r}: 3}}"] = sorted(p["key"] for p in picks)
            picks = tracker.pick_push_games(board, {shape: 3}, now, now + datetime.timedelta(hours=1), build=["cortland"])
            out[f"pick_push_games counts {{{shape!r}: 3}}, config team cortland"] = sorted(p["key"] for p in picks)
            g = cloudwatch.todays_game(None, now, board, teams=[shape])
            out[f"cloudwatch.todays_game teams [{shape!r}]"] = g and g.get("team")
        return out
    finally:
        tracker.log = saved_log
        if saved_env is None:
            os.environ.pop("RDL_TEAMS", None)
        else:
            os.environ["RDL_TEAMS"] = saved_env


def load():
    with open(EXPECTED) as f:
        return json.load(f)


class PushRows(unittest.TestCase):
    def test_both_row_shapes_are_treated_as_recorded(self):
        self.assertEqual(push_rows(), load()["push_rows"])

    def test_the_legacy_team_is_the_build_teams(self):
        with open(os.path.join(T.FROZEN, "data", "season.json")) as f:
            self.assertEqual(re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()).strip("-"), LEGACY)


class Cases(unittest.TestCase):
    def test_every_case_is_recorded(self):
        self.assertEqual(sorted(load()["cases"]), sorted(CASES))

    def test_the_addresses_r4_names_are_walked(self):
        addresses = [address(h) for h, _, _ in CASES.values()]
        for pat in (r"^#t/", r"^#g/", r"^#live/", r"^#g-\d{4}-\d\d-\d\d$", r"^#today$", r"^#import=", r"^#cortland$",
                    r"^#standings/sunyac$", r"^#standings/ncaa$", r"^#standings/conf$", r"^#williams$"):
            self.assertTrue(any(re.search(pat, a) for a in addresses), pat)
        kinds = [k for _, st, _ in CASES.values() for k in st]
        for k in ("st:v1:follows", "st:v1:persp", "st:v1:player:cortland:2026-27", "st:v1:sub:standings", "st:v1:alerts",
                  "rdl-tab", "rdl-player", "rdl-look"):
            self.assertIn(k, kinds)

    def test_the_look_and_alert_cases_pin_something(self):
        # recorded values that make these cases say something (a vacuous case passes whatever the app does)
        got = load()["cases"]
        self.assertIsNone(got["rdl-look old only (not a legacy phone)"]["look"])      # the old look: no data-look
        self.assertIsNone(got["?look=old"]["look"])
        self.assertEqual(got["?look=old"]["storage"].get("rdl-look"), "old")
        self.assertEqual(got["rdl-look tide only (not a legacy phone)"]["look"], "tide")
        self.assertEqual(got["bare address new phone"]["look"], "tide")
        on = got["st:v1 alerts at #alerts (push on, signed-up phone)"]["alerts"]
        self.assertEqual(sorted(t for t, is_on in on if is_on), ["cortland", "williams"])
        self.assertEqual(sorted(t for t, is_on in got["st:v1 alerts at #alerts, to check (push on, signed-up phone)"]["alerts"]
                                if is_on), ["cortland", "williams"])
        self.assertTrue(got["st:v1 alerts at the bare address (push on, signed-up phone)"]["bell"])
        for case in ("st:v1 alerts at #alerts (site as it is)", "st:v1 alerts at the bare address (site as it is)"):
            self.assertEqual(json.loads(got[case]["storage"]["st:v1:alerts"])["teams"], ["cortland", "williams"], case)


@unittest.skipUnless(T.CHROME and T.CLOCK is not None, "headless Chrome or test_screens' frozen site isn't available")
class OldLinks(unittest.TestCase):
    def test_every_old_link_and_phone_opens_what_it_did(self):
        want = load()["cases"]
        got = walk()
        problems = []
        for case in CASES:
            a, b = want[case], got[case]
            diff = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
            if diff:
                problems.append(f"{case} ({b['address'] or 'bare address'}): " +
                                "; ".join(f"{k}: was {a.get(k)!r}, now {b.get(k)!r}" for k in diff))
        self.assertEqual(problems, [], "\n".join(problems))

    def test_no_old_link_errors(self):
        # (recorded clean: a case that errors would have been recorded with its error, and that's never right)
        bad = {c: (o["errors"], o["never"]) for c, o in load()["cases"].items() if o["errors"] or o["never"]}
        self.assertEqual(bad, {})


def record():
    doc = {"about": "test_oldlinks.py: where each old address and saved phone state lands, recorded from the build "
                    "of this commit (see the top of test_oldlinks.py)",
           "recorded_from": git_head(), "day": DAY, "cases": walk(), "push_rows": push_rows()}
    os.makedirs(os.path.dirname(EXPECTED), exist_ok=True)
    with open(EXPECTED, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    bad = [c for c, o in doc["cases"].items() if o["errors"] or o["never"]]
    print(f"recorded {len(doc['cases'])} cases and {len(doc['push_rows'])} push-row answers in {EXPECTED}"
          + (f"; WITH ERRORS: {bad}" if bad else ""))


def git_head():
    r = subprocess.run(["git", "-C", HERE, "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or "?"


if __name__ == "__main__":
    if "--record" in sys.argv:
        if not T.CHROME:
            sys.exit("test_oldlinks: no headless Chrome here: can't record")
        record()
        sys.exit(0)
    unittest.main(verbosity=1)
