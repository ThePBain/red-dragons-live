#!/usr/bin/env python3
"""Screen tests: open every page of the built site in headless Chrome and check it really renders
(the other tests check the math, not the screens).  python3 test_screens.py

Serves site/ on a local port, loads each page with Chrome's --dump-dom after the scripts have run,
and looks for what must be on it. Skips (passes, with a note) when Chrome isn't installed.

Hermetic and timeless (the gate runs this before every publish): the pages are the app's files built
now from web/ (export_site.publish_web) with a frozen copy of the site's data (fixtures/screens-site/data,
taken on a game day), and every page's clock, and this test's own, reads the moment that copy was taken
(fixtures/screens-site/frozen.json). So the season ending, a team's winter break or tonight's game being
over can never make a test skip or change its answer, and Chrome can't reach the network either
(testenv/chrome). Tests that need a game in some state find it in the frozen data.
  RDL_TEST_SITE=<dir>              serves another built site as it is (its own data, the real clock):
                                   RDL_TEST_SITE=site python3 test_screens.py checks today's real data on screen
  python3 test_screens.py --freeze  takes a new frozen copy from site/data, the clock set to now (do it on a
                                   game day, right after a full build, then run the suite: nothing may skip)

A few test-only pages (scortest/pushtest/oldtab/storemigrate/storefresh.html) are the real index.html with one test script
injected at a marker. If the marker isn't in the page (a renamed script, a reworded tag), building the
page fails loudly (TestPages, which needs no Chrome) instead of quietly testing a page with no test in it."""
import functools
import html
import http.server
import os
import re
import shutil
import socketserver
import subprocess
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FROZEN = os.path.join(HERE, "fixtures", "screens-site")       # data/ and frozen.json {"clock": ISO time}


def freeze(src=os.path.join(HERE, "site", "data"), clock=None):
    """A new frozen copy of the site's data for these tests, its clock now (or clock, an ISO time)."""
    import datetime
    import json
    clock = clock or datetime.datetime.now().astimezone().isoformat(timespec="minutes")
    with open(os.path.join(src, "season.json")) as f:
        built = json.load(f).get("updated")
    shutil.rmtree(os.path.join(FROZEN, "data"), ignore_errors=True)
    shutil.copytree(src, os.path.join(FROZEN, "data"), ignore=shutil.ignore_patterns(".*", "health.json"))
    with open(os.path.join(FROZEN, "frozen.json"), "w") as f:
        json.dump({"clock": clock, "data_built": built,
                   "note": "test_screens.py's frozen site: its pages and the tests read this moment as now "
                           "(python3 test_screens.py --freeze takes a new copy)"}, f, indent=1)
        f.write("\n")


def _frozen_site():
    """(a folder with the app built now from web/ and the frozen data, the frozen moment in epoch seconds).
    The folder goes when the tests end."""
    import atexit
    import datetime
    import json
    import sys
    import tempfile
    import warnings
    with open(os.path.join(FROZEN, "frozen.json")) as f:
        clock = datetime.datetime.fromisoformat(json.load(f)["clock"]).timestamp()
    sys.path.insert(0, HERE)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import export_site
    root = tempfile.mkdtemp(prefix="screens-site-")
    atexit.register(shutil.rmtree, root, True)
    export_site.publish_web(root)
    os.symlink(os.path.join(FROZEN, "data"), os.path.join(root, "data"))
    export_site.stamp(root)
    return root, clock


if os.environ.get("RDL_TEST_SITE"):
    SITE, CLOCK = os.path.abspath(os.environ["RDL_TEST_SITE"]), None
elif "--freeze" in __import__("sys").argv:
    SITE, CLOCK = os.path.join(HERE, "site"), None
else:
    SITE, CLOCK = _frozen_site()

# the script every page served here runs first: Date reads the frozen moment, and runs on from there
CLOCK_SCRIPT = ("" if CLOCK is None else
                "<script>(()=>{const R=Date,F=%d,S=R.now();function D(...a){if(!new.target)return new R(D.now()).toString();"
                "return a.length?new R(...a):new R(D.now())}D.prototype=R.prototype;D.now=()=>F+(R.now()-S);D.UTC=R.UTC;"
                "D.parse=R.parse;self.Date=D})()</script>" % round(CLOCK * 1000))


def with_clock(page):
    """A page as it's served here: the clock script first thing in <head> (none on another site)."""
    return page.replace("<head>", "<head>" + CLOCK_SCRIPT, 1) if CLOCK_SCRIPT else page


CHROMES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome") or "",
           shutil.which("chromium") or "", shutil.which("chromium-browser") or ""]
REAL_CHROME = next((c for c in CHROMES if c and os.path.exists(c)), None)
# every Chrome these tests start goes through testenv/chrome, which gives it no network (only this computer)
CHROME = os.path.join(HERE, "testenv", "chrome") if REAL_CHROME else None
if REAL_CHROME:
    os.environ["RDL_REAL_CHROME"] = REAL_CHROME

def _ncaa_cards(site=SITE):
    """How many game boxes the NCAA bracket draws, from the projection itself: its first-round games, its
    quarterfinals, two semifinals, the final and the champion (13 for a 13-team field with 3 byes)."""
    import json
    try:
        with open(os.path.join(site, "data", "season.json")) as f:
            B = json.load(f)["ncaa"]["bracket"]
        return len(B["first_round"]) + len(B["quarters"]) + 2 + 1 + 1
    except (OSError, KeyError, TypeError, ValueError):
        return 13


# page -> things that must appear in the rendered page (regexes). A plain "#..." page is a phone that has
# never opened the app (follows nobody: neutral). "routes.html?f=<ids>#..." is the same page on a phone that
# follows those teams (test_routes_screen.js seeds them before the app starts).
PAGES = {
    # first open, following nobody: Scores, with the invitation to follow a team, and the tabs
    "#scores": [r'data-tab="scores" class="on"', r'id="followprompt"', r'id="d3"',
                r'data-tab="home"[^>]*>(?:(?!</a>).)*My teams</a>', r'<span id="ctx">D3 </span>'],
    # following the build's team: My teams has its live card, where it stands and what's next; the header says whose it is
    "routes.html?f=cortland#home": [r'id="live"[^>]*>.*?(Cortland|CORTLAND)', r'id="snapshot"', r'id="upnext"',
                                    r'<span id="ctx">Cortland · D3 </span>', r'data-tab="home" class="on"'],
    "#t/cortland/players": [r'id="player"', r"#\d+ ", r'id="roster"'],
    "#t/cortland/schedule": [r"<h2>Schedule</h2>", r'class="game', r'id="live"', r'href="#g/\d{4}-\d\d-\d\d-'],
    "#t/cortland/stats": [r"Cortland team stats"],
    # following nobody, What matters by address asks which team (never one team's page by default)
    "#standings/matters": [r'id="mattersprompt"', r"data-picker"],
    "routes.html?f=cortland#standings/matters": [r"What matters for Cortland"],
    # brackets: every game box drawn (SUNYAC 2 + 2 + 1 + champion; NCAA 5 + 4 + 2 + 1 + champion), joined by lines
    "routes.html?f=cortland#standings/sunyac": [
        r"SUNYAC race", r"Playoff bracket", r'(?:class="bk-card[^"]*".*?){6}', r'<path d="M',
        # the perspective team's row and bracket slot: its color plus a star, never color alone
        # (is-perspective; any other followed team is the neutral is-followed)
        r'<tr class="is-perspective"><td>(?:(?!</td>).)*<span class="star" aria-hidden="true">★</span><span class="sr"> \(followed team\)</span>',
        r'class="bk-slot[^"]*\bis-perspective"',
        # the bracket's star comes after the name
        r'class="bk-name">(?:(?!</b>).)*</span><span class="star"'],
    "#standings/ncaa": [r"NCAA tournament", r"Projected bracket", r'(?:class="bk-card[^"]*".*?){%d}' % _ncaa_cards(), r'<path d="M'],
    "#more/record": [r"Tested on past seasons", r'class="relchart"', r"How the win chances have done"],
    # the model's record and the ratings from the perspective team's side (more.js): the build team's games graded
    # one by one; another team gets the league-wide record, saying so; the ratings lead with its own line
    "routes.html?f=cortland#more/record": [r"Cortland · \d+ games?", r"said Cortland \d+%"],
    "routes.html?f=williams#more/record": [r"How the win chances have done", r"Williams's own games aren't graded here yet"],
    "routes.html?f=williams#more/ratings": [r"Williams's net goals per 60, \d+(?:st|nd|rd|th) of \d+ teams",
                                            r'<tr class="is-perspective"><td>(?:(?!</td>).)*>Williams</a>'],
    "#teams": [r'class="trow"', r'data-follow="williams"[^>]*aria-pressed="false"'],
    # another team's page: one Follow button (no floating chip on a team page), its schedule
    "#t/williams": [r"<h2>Williams</h2>", r"<h2>Schedule</h2>", r'id="hubhead".*?data-follow="williams"[^>]*aria-pressed="false"',
                    r'href="#g/'],
    # its own row in tables is the neutral is-page-team, never the perspective team's color
    "#t/williams/race": [r"NESCAC table", r'<tr class="is-page-team"><td>Williams', r"<th scope=\"col\">Pts</th>"],
    "#more/how": [r"How the win chances work", r"scoring rate"],
    # Standings: following nobody, the NCAA picture; following a team, its conference's table (the build team's
    # conference keeps its race and bracket); any conference by address, with how sure its points are
    "#standings": [r'nav class="seg[^"]*"[^>]*>.*?href="#standings/conf"[^>]*>Conferences</a>', r"NCAA tournament"],
    # (any perspective team has What matters too; its first visit opens on its conference)
    "routes.html?f=williams#standings": [r"NESCAC table", r'<tr class="is-perspective"><td>Williams', r'class="on" aria-current="page">NESCAC</a>',
                                         r'href="#standings/matters"[^>]*>What matters</a>', r"NESCAC rules"],
    "#standings/conf": [r'<nav class="confs"', r"Pick a conference to see its table"],
    "#standings/lec": [r"LEC table", r"This conference's points system isn't recorded here, so the table shows W-L-T only"],
    "routes.html?f=cortland#more/ratings": [r"Team ratings", r'<tr class="is-perspective"><td>(?:(?!</td>).)*class="star"'],
    "#score": [r'id="scorer"', r"Shot on goal", r"Your entries"],
}
NEVER = [r"Couldn't load", r"TypeError", r"undefined</", r">NaN<", r"NaN%",
         r'<tr class="us"', r'bk-slot[^"]* us\b']   # the old catch-all class: now is-followed / is-perspective / is-selected


# where test scripts go in the page: before the earliest script in <head> (look.js; anything that loads
# right after it, like a storage migration, then sees what the test seeded), or at the end of <body>
FIRST_SCRIPT = '<script src="look.js'          # no closing quote: the built page has look.js?v=<hash>
END_OF_BODY = "</body>"

# test-only page -> (where its script goes, the script). Never part of the site.
TEST_PAGES = {
    "/scortest.html": (END_OF_BODY, "test_scorer_screen.js"),   # scorer mode: taps through a game
    "/pushtest.html": (FIRST_SCRIPT, "test_push_screen.js"),    # goal alerts: a stand-in push key
    "/oldtab.html": (FIRST_SCRIPT, "test_oldtab_screen.js"),    # a saved tab that no longer exists
    "/storemigrate.html": (FIRST_SCRIPT, "test_store_screen.js"),   # a phone that used the one-team app
    "/storefresh.html": (FIRST_SCRIPT, "test_store_screen.js"),     # a phone that never opened the app
    "/routes.html": (FIRST_SCRIPT, "test_routes_screen.js"),        # any page, with errors caught and follows seeded
}
TEST_SCRIPTS = {js for _, js in TEST_PAGES.values()}


def inject(page, marker, tag):
    """page with tag put just before the first marker; raises if the marker isn't there."""
    if marker not in page:
        raise ValueError(f"test injection: {marker!r} isn't in the page, so {tag!r} would never run")
    return page.replace(marker, tag + marker, 1)


def page_with_test(path, site=None):
    """The body of a test-only page (path like "/pushtest.html"): the built index.html plus its script."""
    marker, js = TEST_PAGES[path]
    with open(os.path.join(site or SITE, "index.html")) as f:
        return inject(f.read(), marker, f'<script src="{js}"></script>')


def live_feed(date, home=None, away=None):
    """A saved game's feed (fixtures/pbp) as if it were live in the 2nd period on date (YYYY-MM-DD): what a
    local preview reads with ?today=<date>&feed=testfeed.json. Its teams are the build team's next opponent's,
    unless home and away name two others (their names in the feed's header; the plays stay as they were)."""
    import json
    with open(os.path.join(HERE, "fixtures", "pbp", "utica-cortland-sample.json")) as f:
        feed = json.load(f)
    y, m, d = date.split("-")
    feed["Game"].update(Date=f"{int(m)}/{int(d)}/{y}", HasStarted=True, IsComplete=False, Period=2, ClockSeconds=600)
    for side, name in (("HomeTeam", home), ("VisitingTeam", away)):
        if name:
            feed["Game"][side].update(Name=name, Id=name[:3].upper(), Url="")
    feed["Plays"] = [p for p in feed.get("Plays", []) if p.get("Period", 1) <= 2]
    return json.dumps(feed).encode()


def test_board(date, site=None):
    """Today's scoreboard (data/scoreboard.json's shape) for date, built from the site's team files: every game
    that day, as scoreboard.py lists them (home team's view, Eastern start time, live-stats folder)."""
    import datetime
    import glob
    import json
    from zoneinfo import ZoneInfo
    site = site or SITE
    with open(os.path.join(site, "data", "teams.json")) as f:
        names = {t["slug"]: t["team"] for t in json.load(f)["teams"]}
    games = {}
    for path in sorted(glob.glob(os.path.join(site, "data", "teams", "*.json"))):
        with open(path) as f:
            for g in json.load(f).get("games") or []:
                if g["date"] == date and g["home"] in names and g["away"] in names:
                    games.setdefault(g["id"], g)
    out = []
    for n, g in enumerate(games.values()):
        t = g.get("start_utc")
        et = datetime.datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York")) if t else None
        p = g.get("pre")
        out.append({"id": 900000 + n, "start": t, "time": et.strftime("%I:%M %p").lstrip("0") if et else "",
                    "home": names[g["home"]], "away": names[g["away"]], "home_team": names[g["home"]], "away_team": names[g["away"]],
                    "home_id": g["home"], "away_id": g["away"], "site": None, "folder": g.get("folder"), "playoff": bool(g.get("playoff")),
                    **({"pre": {"us": p["home"], "them": p["away"], "usShots": p["homeShots"], "themShots": p["awayShots"]}} if p else {})})
    out.sort(key=lambda x: (x["start"] or "", x["home"]))
    return json.dumps({"date": date, "games": out}).encode()


def test_data_file(path, q, site=None):
    """A data file changed so a test can tell the page reads it. /testleague.json: league.json with the NCAA
    tournament's field size, at-large picks, year and finals host from ?field=&at_large=&year=&host=.
    /testconf.json?conf=<id>&unsource=<rule>: that conference's file with <rule> marked sourced but its link
    taken away (what the pipeline refuses to write: the page must never call it sourced); &sources=<rule>: <rule>
    gets a "sources" list (its source, then two links on one other site); &inject=1: the race's and bracket's
    counts become markup, which the page must never draw as markup.
    /testmatters.json?team=<id>&inject=1: that team's What matters file with its counts (days, games left,
    simulations, a finish and a win count) made markup the same way."""
    import json
    site = site or SITE
    one = lambda k: (q.get(k) or [None])[0]
    if path == "/testleague.json":
        with open(os.path.join(site, "data", "league.json")) as f:
            L = json.load(f)
        t = L["tournament"]
        for k in ("field", "at_large", "year"):
            if one(k):
                t["field_size" if k == "field" else k] = int(one(k))
        if one("host"):
            t["host"] = one("host")
        return json.dumps(L).encode()
    if path == "/testmatters.json":
        with open(os.path.join(site, "data", "matters", f"{one('team')}.json")) as f:
            M = json.load(f)
        if one("inject"):
            M["days"] = M["games_left"] = M["sims"] = INJECT
            for k, key in (("by_finish", "seed"), ("by_wins", "wins")):
                if M.get(k):
                    M[k][0][key] = INJECT
        return json.dumps(M).encode()
    with open(os.path.join(site, "data", "conferences", f"{one('conf')}.json")) as f:
        C = json.load(f)
    for r in C["rules"]:
        if r["rule"] == one("unsource"):
            r.update(status="sourced", source=None, source_url=None)
        if r["rule"] == one("sources"):
            r["sources"] = [r["source"], "https://example.org/one", "https://example.org/two"]
    if one("inject"):
        if C.get("race"):
            C["race"]["sims"] = INJECT
        if C.get("bracket"):
            C["bracket"]["teams"] = C["bracket"]["byes"] = INJECT
    return json.dumps(C).encode()


INJECT = '<i id="injected">9</i>'          # a count turned into markup (test_data_file)


def page_without(script, site=None):
    """The built index.html with one of its scripts left out, as if it never loaded (signal lost mid-update)."""
    with open(os.path.join(site or SITE, "index.html")) as f:
        page, n = re.subn(r'<script src="' + re.escape(script) + r'(\?[^"]*)?"></script>', "", f.read())
    if n != 1:
        raise ValueError(f"{script} isn't in the page once ({n})")
    return page


class TestServer(socketserver.ThreadingTCPServer):
    """The tests' local web server: one thread per connection, so a connection Chrome opens ahead and leaves
    idle (a preconnect) can't hold up the page's real requests behind it, and a page that closes a connection
    early (it had what it needed) isn't logged as an error."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    hits = {}            # path -> how many times it was asked for (a page that reloads itself)

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0].split("#")[0]
        _Quiet.hits[path] = _Quiet.hits.get(path, 0) + 1
        if path == "/nohub.html":                   # the app without hub.js
            body = with_clock(page_without("hub.js")).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path in ("/testfeed.json", "/testboard.json"):   # ?date=YYYY-MM-DD: a live game that day (live_feed),
            from urllib.parse import parse_qs, urlparse     # or that day's scoreboard (test_board)
            q = parse_qs(urlparse(self.path).query)
            date = (q.get("date") or ["2026-12-04"])[0]
            body = (live_feed(date, (q.get("home") or [None])[0], (q.get("away") or [None])[0]) if path == "/testfeed.json"
                    else test_board(date, self.directory))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path in ("/testleague.json", "/testconf.json", "/testmatters.json"):   # a data file changed for a test
            from urllib.parse import parse_qs, urlparse
            body = test_data_file(path, parse_qs(urlparse(self.path).query), self.directory)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path in TEST_PAGES:
            try:
                body, kind = with_clock(page_with_test(path)).encode(), "text/html"
            except ValueError as e:                   # TestPages says why; Chrome just gets an error page
                return self.send_error(500, str(e))
        elif path in ("/", "/index.html") and CLOCK_SCRIPT:     # the app itself, on the frozen clock
            with open(os.path.join(self.directory, "index.html")) as f:
                body, kind = with_clock(f.read()).encode(), "text/html"
        elif path.lstrip("/") in TEST_SCRIPTS:
            with open(os.path.join(HERE, path.lstrip("/")), "rb") as f:
                body, kind = f.read(), "text/javascript"
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(os.path.exists(os.path.join(SITE, "index.html")), "the built site isn't available")
class TestPages(unittest.TestCase):
    """The test-only pages really contain their test script (no Chrome needed)."""

    def test_every_test_page_has_its_script(self):
        for path, (marker, js) in TEST_PAGES.items():
            page = page_with_test(path)
            tag = f'<script src="{js}"></script>'
            self.assertEqual(page.count(tag), 1, path)
            if marker == FIRST_SCRIPT:     # ahead of every other script, so it runs first
                self.assertEqual(page.index("<script"), page.index(tag), f"{path}: {js} isn't the first script")
            self.assertTrue(os.path.exists(os.path.join(HERE, js)), js)

    def test_a_missing_marker_fails_loudly(self):
        with self.assertRaises(ValueError):
            inject("<html><body>no scripts here</body></html>", FIRST_SCRIPT, '<script src="x.js"></script>')
        with self.assertRaises(ValueError):
            inject("<html>no body end</html>", END_OF_BODY, '<script src="x.js"></script>')


class ConferenceLabels(unittest.TestCase):
    """How each conference's points, rules and automatic bid are known comes from its data file
    (data/conferences/<id>.json), never from lists in the page's code (no Chrome needed)."""

    def test_no_conference_lists_in_the_code(self):
        import sys
        import warnings
        sys.path.insert(0, HERE)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")            # ncaa.py's module-level file reads
            import ncaa
        for js in ("hub.js", "standings.js", "teams.js", "today.js", "app.js"):
            with open(os.path.join(HERE, "web", js)) as f:
                src = f.read()
            self.assertNotRegex(src, r"const CONF_\w+ = \[", f"{js}: a hard-coded conference list")
            for code in ncaa.CONFERENCES:
                self.assertNotIn(f'"{code}"', src, f"{js} names the conference {code!r}: take it from the data")

    def test_the_fixture_files_say_how_each_rule_is_known(self):
        import glob
        import json
        for path in glob.glob(os.path.join(HERE, "fixtures", "site", "data", "conferences", "*.json")):
            with open(path) as f:
                C = json.load(f)
            self.assertTrue(C["labels"], path)
            for r in C["rules"]:
                self.assertIn(r["status"], ("sourced", "inferred", "assumed"), path)
                if r["status"] == "sourced":
                    self.assertRegex(r["source"] or "", r"^https?://", f"{path}: {r['rule']} sourced without a link")


class TeamNamesFromData(unittest.TestCase):
    """The pages that name the build team (More, Goal alerts, Scorer mode) take its names from the data, and
    the alerts page holds no alert channel (no Chrome needed)."""

    def test_no_build_team_names_or_alert_channels_in_code(self):
        import json
        with open(os.path.join(HERE, "fixtures", "site", "data", "teams", "cortland.json")) as f:
            team = json.load(f)
        names = {team["team"], team["name"]} - {""}
        for js in ("more.js", "alerts.js", "scoremode.js"):
            with open(os.path.join(HERE, "web", js)) as f:
                src = f.read()
            for n in names:
                self.assertNotIn(n.lower(), src.lower(), f"{js} names {n!r}: take it from the data (persp)")
            for word in ("ntfy", "topic"):
                self.assertNotIn(word, src.lower(), f"{js} mentions {word!r}")


@unittest.skipUnless(CHROME and os.path.exists(os.path.join(SITE, "index.html")), "Chrome or the built site isn't available")
class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if CLOCK is not None and not getattr(Screens, "_clock_set", False):   # these tests' own clock reads the
            import sys                                                        # pages' frozen moment too
            sys.path.insert(0, os.path.join(HERE, "testenv"))
            import fakeclock
            fakeclock.fake_now(CLOCK)
            Screens._clock_set = True
        handler = functools.partial(_Quiet, directory=SITE)
        cls.httpd = TestServer(("127.0.0.1", 0), handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def render(self, page, profile=None):
        """The page's DOM once its scripts have run. profile: a Chrome profile folder to keep between
        renders (what the phone remembers, like a chosen look); without one each render starts fresh."""
        url = f"http://localhost:{self.port}/{page}"
        keep = [f"--user-data-dir={profile}"] if profile else []
        # no page at all (testenv/chrome gave up after two hung tries, on a very busy computer): once more, then
        # a failure that says so, never an empty page that a test reads as a page missing its content
        for _ in range(2):
            r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", *keep,
                                "--virtual-time-budget=8000", "--window-size=390,844", "--dump-dom", url],
                               capture_output=True, text=True, timeout=60)
            if "</html>" in r.stdout:
                return r.stdout
        self.fail(f"{page}: Chrome gave no page (exit {r.returncode}): {r.stderr.strip()[-300:]}")

    def route_result(self, page):
        """What test_routes_screen.js saw on page (a "routes.html..." address), and the page itself."""
        import html
        import json
        dom = self.render(page)
        m = re.search(r'<pre id="routeresult">(.*?)</pre>', dom, re.S)
        self.assertTrue(m, f"{page}: the routes test didn't finish")
        return json.loads(html.unescape(m.group(1))), dom

    def store_result(self, page):
        import html
        import json
        dom = self.render(page)
        m = re.search(r'<pre id="storeresult">(.*?)</pre>', dom, re.S)
        self.assertTrue(m, f"{page}: the storage test didn't finish")
        return json.loads(html.unescape(m.group(1))), dom

    def test_every_page_renders(self):
        problems = []
        for page, musts in PAGES.items():
            dom = self.render(page)
            for m in musts:
                if not re.search(m, dom, re.S):
                    problems.append(f"{page}: missing {m!r}")
            for n in NEVER:
                if re.search(n, dom):
                    problems.append(f"{page}: shows {n!r}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_a_finished_game_and_its_replay(self):
        # the newest final: its own page (box score, chart, players), and the same game replayed as if live
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            done = [g for g in json.load(f)["games"] if g.get("final")]
        if not done:
            self.skipTest("no finished games yet")
        g = done[-1]
        # a phone following the build team: its side of the board, in its color
        dom = self.render(f"routes.html?f=cortland#g-{g['date']}")
        for m in (r"Cortland players", r'id="gameChart"[^>]*aria-label="[^"]*\d+% at the start',
                  r'<span class="tn c-team">Cortland</span>'):     # the perspective team's side of the board
            self.assertRegex(dom, m)
        # a phone following nobody: the same game neutral, home team's side, no team color, back to Scores
        dom = self.render(f"#g-{g['date']}")
        self.assertRegex(dom, r"Cortland players")
        self.assertRegex(dom, r'id="gameChart"[^>]*data-roles="subject,opp"|data-roles="subject,opp"[^>]*id="gameChart"')
        self.assertNotIn('class="tn c-team"', dom)
        self.assertRegex(dom, r'href="#scores"[^>]*>\s*← Scores')
        dom = self.render(f"?demo={g['date']}&speed=600#today")
        self.assertRegex(dom, r'(?s)id="live"[^>]*>.*?(Live|Final)')
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_scorer_mode_taps(self):
        # typing survives other taps, the time nudges, "Added" shows and clears, and a second goal's editor
        # starts clean (it once got the first goal's team and player)
        import html
        url = f"http://localhost:{self.port}/scortest.html"
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--virtual-time-budget=15000",
                            "--window-size=390,844", "--dump-dom", url], capture_output=True, text=True, timeout=90)
        m = re.search(r'<pre id="result">(.*?)</pre>', r.stdout, re.S)
        self.assertTrue(m, "the scorer test didn't finish")
        got = html.unescape(m.group(1))
        for line in ['editor open after goal: true', 'typed time kept after a shot tap: "12:34"', 'typed player kept: "17"',
                     'added line: "✓ Added: Shot on goal, Cortland"', 'after -10 s: "12:24"', 'after +10 s twice: "12:44"',
                     'new editor\'s player is empty: ""', 'added line cleared after 2.5 s: ""']:
            self.assertIn(line, got)
        self.assertIn("Cortland goal (17)", got)                   # the first goal saved with what was typed
        self.assertNotIn("ERROR", got)
        self.assertRegex(got, r'new editor is for the other team: "(?!Cortland)')

    def test_goal_alerts_page(self):
        # as published today (no push key): no bell, and the page says alerts aren't on yet; with a key
        # (stand-in): the bell shows and the page offers the button (or, if Chrome blocks notifications, says how)
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            live = bool(json.load(f).get("push"))
        dom = self.render("#alerts")
        self.assertIn("Goal alerts", dom)
        if not live:
            self.assertRegex(dom, r'id="bellbtn"[^>]*hidden')
            self.assertIn("Goal alerts from the app aren't available yet", dom)
        # (alerts exist for the build team's games only: a phone that follows it gets the bell and the button;
        # a profile keeps the follow between the two pages)
        import tempfile
        with tempfile.TemporaryDirectory() as prof:
            self.render("routes.html?f=cortland#alerts", profile=prof)
            dom = self.render("pushtest.html#alerts", profile=prof)
        self.assertNotRegex(dom, r'id="bellbtn"[^>]*hidden')
        self.assertRegex(dom, r"Turn on goal alerts|Notifications are blocked|can't receive alerts")
        self.assertNotIn("aren't available yet", dom)
        for n in NEVER:
            self.assertNotRegex(dom, n)
        # following nobody: nothing to turn on, and no bell
        dom = self.render("pushtest.html#alerts")
        self.assertRegex(dom, r'id="bellbtn"[^>]*hidden')
        self.assertNotIn("Turn on goal alerts", dom)

    def test_more_and_alerts_follow_the_perspective(self):
        # More (more.js): no "odds" left in what people read; following nobody, the build team's games graded one
        # by one as the page always had them; a league-wide percentage only from 20 logged games (before that,
        # "too few games logged yet"), whoever's perspective it is
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            SJ = json.load(f)
        live = bool(SJ.get("push"))
        TR = SJ.get("track_record") or {}
        text = lambda dom: re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", dom))
        for page in ("#more/record", "#more/ratings", "#more/how", "routes.html?f=cortland#more/record"):
            self.assertNotRegex(text(self.render(page)), r"(?i)\bodds\b", page)
        for page in ("#more/record", "routes.html?f=cortland#more/record", "routes.html?f=williams#more/record"):
            dom = self.render(page)
            if "williams" not in page:
                self.assertIn("said Cortland", dom, page)
                self.assertRegex(dom, r"favorites \(55%\+\) that won", page)
            if TR.get("games") and TR["games"] < 20:
                self.assertRegex(dom, r"(?i)too few games logged yet", page)
                self.assertNotIn("favorites that won, all teams", dom, page)
                self.assertNotIn("league games logged before they were played", dom, page)
        self.assertNotIn("net goals per 60", self.render("#more/ratings"))
        # Goal alerts (alerts.js): one status line, the same as More > Settings. As published (no push key) it says
        # only that alerts from the app aren't available yet, whoever's phone it is; with a key (pushtest's
        # stand-in), every follower reads that each team they follow can have them (turned on team by team,
        # web/alerts.js alertsStatus), someone who follows no team that following one brings them, and nobody
        # has one team put in front of them
        alertsp = lambda dom: (re.search(r'id="alertsp"[^>]*>(.*?)</section>', dom, re.S) or [None, ""])[1]
        status = lambda dom: html.unescape((re.search(r'id="alertstatus"[^>]*>(.*?)</p>', dom, re.S) or [None, ""])[1])
        settings = lambda dom: html.unescape((re.search(r'<h3>Goal alerts</h3>\s*<p class="meta">(.*?)</p>', dom, re.S) or [None, ""])[1])
        for f in ("williams", "cortland", ""):
            dom = self.render(f"routes.html?f={f}#alerts")
            self.assertNotRegex(dom, r"<h3[^>]*>Cortland</h3>")     # one heading (Goal alerts), not the team's again
            if not live:
                self.assertEqual(status(dom), "Goal alerts from the app aren't available yet. This page will offer them once they are.", f)
                self.assertNotIn("Cortland", alertsp(dom), f)
                self.assertNotIn("Alerts are sent for", dom, f)
            self.assertEqual(settings(self.render(f"routes.html?f={f}#more/settings")), status(dom), f"{f}: Settings and the alerts page disagree")
        import tempfile
        every = "Available for every team you follow. Turn them on team by team."
        for f, want in (("williams", every), ("cortland", every), ("cortland,williams", every),
                        ("", "Follow a team to get alerts for its games.")):
            with tempfile.TemporaryDirectory() as prof:
                self.render(f"routes.html?f={f}#alerts", profile=prof)
                dom = self.render("pushtest.html#alerts", profile=prof)
            self.assertTrue(status(dom).startswith(want), (f, status(dom)))
            if "cortland" not in f:
                self.assertNotIn("Cortland", alertsp(dom), f)
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_a_saved_tab_that_no_longer_exists(self):
        dom = self.render("oldtab.html")
        self.assertRegex(dom, r'id="live"')                 # My teams (it used the old app), not a blank page
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_the_new_look_is_the_default(self):
        # a plain visit gets the new look (look.js marks the page before it draws); the pages still render
        for page in ("#today", "#standings/matters", "#t/cortland/players", "?look=new#today"):
            dom = self.render(page)
            self.assertRegex(dom, r'<html[^>]*data-look="tide"', page)
            self.assertRegex(dom, r'id="(d3|player|mattersprompt)"|What matters for Cortland', page)
            for n in NEVER:
                self.assertNotRegex(dom, n, page)

    def test_the_old_look_on_request_and_it_stays(self):
        # ?look=old: the old look (no data-look), and the phone keeps it on later plain visits until ?look=new
        import tempfile
        profile = tempfile.mkdtemp(prefix="rdl-chrome-")
        try:
            dom = self.render("?look=old#today", profile)
            self.assertNotRegex(dom, r"<html[^>]*data-look=", "?look=old")
            self.assertRegex(dom, r'id="d3"')
            self.assertRegex(dom, r'<meta name="theme-color" content="#EAF0F5" media="\(prefers-color-scheme: light\)">')
            self.assertNotRegex(self.render("#today", profile), r"<html[^>]*data-look=", "a later plain visit stays old")
            self.assertRegex(self.render("?look=new#today", profile), r'<html[^>]*data-look="tide"', "?look=new")
            self.assertRegex(self.render("#today", profile), r'<html[^>]*data-look="tide"', "back to the default")
        finally:
            shutil.rmtree(profile, ignore_errors=True)

    def test_the_tide_turned_card(self):
        # the new look names the goal the newest final swung on, under its chart; the current look doesn't
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            done = [g for g in json.load(f)["games"] if g.get("final")]
        if not done:
            self.skipTest("no finished games yet")
        page = f"#g-{done[-1]['date']}"
        dom = self.render("routes.html?f=cortland" + page)     # a phone following the build team
        self.assertRegex(dom, r'class="turn"><b>(The tide turned|The biggest swing came) with \d+:\d\d left in (the \d\w\w|\d*OT)</b>')
        self.assertRegex(dom, r"goal(?: for [^<]+)? took Cortland from (<1|>99|\d+)% to (<1|>99|\d+)%\.")
        self.assertNotIn('class="turn"', self.render("?look=old" + page))

    def test_a_phone_from_the_one_team_app_keeps_its_place(self):
        # its saved tab and player move into store.js's keys, it now follows the old app's team, and the
        # old keys stay (a rollback still reads them)
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        team = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))
        num = sorted(S["players"], key=lambda n: (len(n), n))[-1]   # any real player, not the default pick
        got, dom = self.store_result(f"storemigrate.html?num={num}")
        self.assertTrue(got["drawn"], got)
        self.assertEqual(got["follows"], [team])
        self.assertEqual(got["persp"], team)
        self.assertEqual(got["legacyTeam"], team)
        # its old tab (the team tab) lands on My teams now, which has that team's live card; the tab is saved as such
        self.assertEqual(got["tab"], "home")
        self.assertRegex(dom, r'data-tab="home" class="on"')
        self.assertRegex(dom, r'id="live"')
        self.assertEqual(got["players"], {f"player:{team}:{S['season']}": num})
        self.assertIsNone(got["pendingPlayer"])
        self.assertEqual(got["oldKeysKept"], {"tab": "cortland", "player": num})
        for n in NEVER:
            self.assertNotRegex(dom, n)
        # the team's players page still shows the player it had picked
        got, dom = self.store_result(f"storemigrate.html?num={num}#t/{team}/players")
        self.assertEqual(got["pickedChip"], num)

    def test_a_new_phone_follows_nobody_yet(self):
        got, dom = self.store_result("storefresh.html")
        self.assertTrue(got["drawn"], got)
        self.assertEqual(got["follows"], [])
        self.assertIsNone(got["persp"])
        self.assertIsNone(got["legacyTeam"])
        self.assertEqual(got["players"], {})
        self.assertFalse(got["migrated"]["legacy"], got["migrated"])
        self.assertEqual(got["oldKeysKept"], {"tab": None, "player": None})
        self.assertEqual(got["tab"], "scores")                 # first open: today's scores, and an invitation
        self.assertRegex(dom, r'id="followprompt"')
        self.assertRegex(dom, r'id="d3"')

    def test_another_teams_page_is_not_in_the_team_color(self):
        # #t/<id> of a team that isn't the perspective team: no is-perspective row but the perspective team's own
        dom = self.render("#t/williams")
        for m in re.finditer(r'<tr class="is-perspective"><td>(.*?)</td>', dom, re.S):
            self.assertIn("Cortland", m.group(1))
        self.assertNotRegex(dom, r'<tr class="is-perspective"><td>Williams')

    def test_every_old_link_lands(self):
        # the one-team app's addresses (bookmarks, shared links, goal-alert taps, the service worker's
        # notification click "./#today") land on today's page for the same thing, with no script error
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        team = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))
        done = [g for g in S["games"] if g.get("final")]
        with open(os.path.join(SITE, "data", "scoreboard.json")) as f:
            board = json.load(f)
        live_id = str(board["games"][0]["id"]) if board.get("games") else "0"
        import datetime
        days = {g["date"] for g in S["games"]}
        quiet = next(d for d in (str(datetime.date(2026, 12, 1) + datetime.timedelta(n)) for n in range(400)) if d not in days)
        cases = [   # (address, where it must end up (regex on location.hash), a heading it must show)
            ("routes.html#today", r"^#scores$", "Scores"),                       # follows nobody: today's scores
            (f"routes.html?f={team}#today", r"^#home$", "My teams"),               # follows the team: My teams
            (f"routes.html?f=williams&today={quiet}#today", r"^#home$", "My teams"),  # follows only others, no
                                                  # build-team game that day: their own page (game day: its own test)
            ("routes.html?oldtab=today", r"^$", "My teams"),                       # an old-app phone, bare address
            ("routes.html?oldtab=" + team, r"^$", "My teams"),                     # ... that was on the team tab
            (f"routes.html#{team}", rf"^#t/{team}$", "Schedule"),
            (f"routes.html#{team}/players", rf"^#t/{team}/players$", "Player"),
            (f"routes.html#{team}/schedule", rf"^#t/{team}/schedule$", "Schedule"),
            (f"routes.html#{team}/team", rf"^#t/{team}/stats$", f"{S['team']} team stats"),
            ("routes.html#standings/sunyac", r"^#standings/sunyac$", "SUNYAC race"),
            ("routes.html#t/williams/5", r"^#t/williams/players/5$", "Every player"),   # an old player link (any
                                                  # team with box scores has a player card, then every player)
            (f"routes.html#live/{live_id}", r"^#(live|g)/", None),        # today's game: its #g address when it has one
        ]
        if done:
            g = done[-1]
            cases.append((f"routes.html#g-{g['date']}", rf"^#g/{g['date']}-[a-z0-9-]+$", f"{S['team']} players"))
        problems = []
        for page, where, heading in cases:
            got, dom = self.route_result(page)
            if not re.search(where, got["hash"]):
                problems.append(f"{page}: ended on {got['hash']!r}")
            if heading and heading not in got["h2"]:
                problems.append(f"{page}: no {heading!r} heading in {got['h2']}")
            if got["errors"]:
                problems.append(f"{page}: errors {got['errors']}")
            problems += [f"{page}: shows {n!r}" for n in NEVER if re.search(n, dom)]
        self.assertEqual(problems, [], "\n".join(problems))

    def test_another_teams_page_and_following_it(self):
        # any team's page: a Follow button (aria-pressed), its schedule and roster; tapping Follow follows it,
        # makes it the perspective team (the first one followed) and puts it in the header
        got, dom = self.route_result("routes.html?click=follow#t/williams")
        self.assertEqual(got["clicked"], {"before": "false", "after": "true", "nameBefore": "Follow Williams", "nameAfter": "Following Williams"},
                         "the toggle's name holds the word it shows (voice control); aria-pressed says it's on")
        self.assertEqual(got["follows"], ["williams"])
        self.assertEqual(got["persp"], "williams")
        self.assertEqual(got["ctx"], "Williams · D3 ")
        self.assertFalse(got["chip"], "the follow chip goes once the team is followed")
        self.assertIn("Schedule", got["h2"])
        self.assertEqual(got["errors"], [])
        got, dom = self.route_result("routes.html#t/williams/players")
        self.assertRegex(dom, r'id="roster".*?<td>#\d+ ')
        self.assertFalse(got["chip"], "a team page has one Follow control, its own button (no floating chip)")
        self.assertEqual(got["errors"], [])
        # following from the sticky chip on a game page reached by a link: focus stays in the chip (not <body>)
        import json
        with open(os.path.join(SITE, "data", "teams", "williams.json")) as f:
            wg = next(g for g in json.load(f)["games"] if g.get("final"))
        got, dom = self.route_result(f"routes.html?click=chip#g/{wg['id']}")
        self.assertIn(got["clicked"]["id"], (wg["home"], wg["away"]))
        self.assertNotIn(got["clicked"]["focusAfter"], (None, "BODY"))
        self.assertEqual(got["follows"], [got["clicked"]["id"]])
        self.assertEqual(got["errors"], [])
        # head-to-head against the perspective team, from the game records
        got, dom = self.route_result("routes.html?f=cortland#t/williams")
        self.assertRegex(dom, r'id="h2h">vs Cortland this season: ')
        self.assertEqual(got["errors"], [])

    def test_a_goal_alert_tap_during_a_live_game(self):
        # critic item 2: an alert opens the bare address, often in a browser with nothing stored. The first
        # screen must show the build team's live game (on a local preview, ?today and ?feed stand in for game day)
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        nxt = next((g for g in S["games"] if not g.get("final") and not g.get("tbd") and g.get("status") != "postponed"), None)
        if not nxt:
            self.skipTest("no game left on the schedule")
        day = nxt["date"]
        # a push tap (sw.js) opens #today: the build team's live card at the top of the first screen
        got, dom = self.route_result(f"routes.html?today={day}&feed=testfeed.json%3Fdate%3D{day}#today")
        self.assertEqual(got["tab"], "scores")
        self.assertIsNotNone(got["liveTop"], "no live card on the first screen")
        self.assertLess(got["liveTop"], 844 - 250, "the live card starts below the first screen")
        self.assertRegex(got["liveText"] or "", r"^Live, ")
        self.assertIn(S["team"].upper(), (got["liveText"] or "").upper())
        self.assertEqual(got["errors"], [])
        # the bare address in a browser with nothing stored is any visitor's first open: today's games, the build
        # team's game one row among them, no big card for one team. Goal-alert taps don't land here: ntfy's click
        # and Web Push both open #today (alerts/tracker.py enrich, sw.js; test_tracker.py checks the click)
        feed = f"testfeed.json%3Fdate%3D{day}"
        got, dom = self.route_result(f"routes.html?today={day}&board=testboard.json%3Fdate%3D{day}&feedall={feed}")
        self.assertEqual(got["tab"], "scores")
        self.assertIsNone(got["liveTop"])
        self.assertTrue(got["prompt"])
        team = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))
        self.assertTrue(any(team in r["key"] for r in got["rows"]), got["rows"])
        self.assertEqual(got["errors"], [])

    def test_a_feed_from_another_day_is_not_tonights_game(self):
        # on game day the school's live-stats folder can still hold its last game's feed (yesterday's, stuck
        # in the 2nd period). The app checks the feed's own date against the scheduled game's, so that old game
        # is never shown as tonight's live one; the same feed dated today is (so the check is what keeps it out)
        import datetime
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        nxt = next((g for g in S["games"] if not g.get("final") and not g.get("tbd") and g.get("status") != "postponed"), None)
        if not nxt:
            self.skipTest("no game left on the schedule")
        day = nxt["date"]
        # (#today: the build team's card, as a goal-alert tap opens it; a first open lists the game as a row instead)
        got, dom = self.route_result(f"routes.html?today={day}&feed=testfeed.json%3Fdate%3D{day}#today")
        self.assertRegex(got["liveText"] or "", r"^Live, ", "the same feed dated today is the live game")
        self.assertRegex(got["liveText"] or "", r"2nd · \d+:\d\d", "the feed's clock is on the card")
        for other in (datetime.date.fromisoformat(day) - datetime.timedelta(days=1),
                      datetime.date.fromisoformat(day) + datetime.timedelta(days=1)):
            got, dom = self.route_result(f"routes.html?today={day}&feed=testfeed.json%3Fdate%3D{other.isoformat()}#today")
            self.assertNotRegex(got["liveText"] or "", r"^Live, ", f"a feed dated {other} shown as tonight's live game")
            self.assertNotRegex(got["liveText"] or "", r"2nd · \d+:\d\d", f"the {other} feed's clock is on the card")
            self.assertEqual(got["errors"], [])

    def test_the_followed_teams_replay_from_its_side_and_neutral(self):
        # ?demo replays the newest final through the live card. Following the build team: its side, as it
        # always was (its name first, "If <team> scores next", its short code on the power plays). Following
        # nobody: the same game from the home team's side, home/away wording, no team color.
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        done = [g for g in S["games"] if g.get("final")]
        if not done:
            self.skipTest("no finished games yet")
        g, team, short = done[-1], S["team"], (S.get("focus") or {}).get("short")
        slug = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", team.lower()))
        got, dom = self.route_result(f"routes.html?f={slug}&demo={g['date']}&speed=600#home")
        txt = got["liveText"] or ""                  # (as the replay starts)
        self.assertRegex(txt, rf"^(Live|Final), [^·]+ (Replay|Final) {re.escape(team)}(Home|Away) · ")
        self.assertIn(f"{team} wins", txt)
        self.assertRegex(txt, rf"If {re.escape(team)} scores next: \d+%If ")
        self.assertRegex(dom, r'(?s)id="live".*?<span class="tn c-team">' + re.escape(team) + "</span>")
        if short:
            self.assertRegex(dom, rf"power plays \({re.escape(short)}–")
        self.assertEqual(got["errors"], [])
        got, dom = self.route_result(f"routes.html?demo={g['date']}&speed=600#scores")
        txt = got["liveText"] or ""
        self.assertRegex(txt, r"^(Live|Final), ")
        self.assertIn("Home · ", txt)
        self.assertNotRegex(re.search(r'id="live".*?</section>', dom, re.S).group(0), r'class="[^"]*\bc-team\b')
        home_first = g["venue"] != "home"          # the opponent is home: it comes first
        first = txt.split(" Home · ")[0].split(" ")[-1]
        self.assertEqual(first == team.split(" ")[-1], not home_first, txt)
        self.assertEqual(got["errors"], [])

    def test_any_games_page(self):
        # #g/<id> of a game the build team isn't in: a finished one and one still to play, from the team files
        import json
        import glob
        fin = up = None
        for path in sorted(glob.glob(os.path.join(SITE, "data", "teams", "*.json"))):
            with open(path) as f:
                T = json.load(f)
            for g in T.get("games") or []:
                if T["slug"] in (g["home"],) and "cortland" not in (g["home"], g["away"]):
                    if g.get("final") and not fin:
                        fin = g
                    if not g.get("final") and g.get("pre") and not up:
                        up = g
            if fin and up:
                break
        if not (fin and up):
            self.skipTest("no finished or upcoming game of two other teams in the team files")
        got, dom = self.route_result(f"routes.html#g/{fin['id']}")
        self.assertEqual(got["errors"], [])
        self.assertRegex(got["gameText"] or "", r"Final")
        self.assertIn(f"{fin['final']['home']}–{fin['final']['away']}", got["gameText"])     # the home team first
        self.assertTrue(got["chip"], "a game reached by a link offers its teams' follow chips")
        got, dom = self.route_result(f"routes.html#g/{up['id']}")
        self.assertEqual(got["errors"], [])
        self.assertRegex(got["gameText"] or "", r"\d+%.*? wins.*\d+%.*? wins")
        self.assertRegex(got["gameText"] or "", r"Puck drop \(ET\)|Time not set")
        self.assertRegex(got["gameText"] or "", r"Home · ")
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_a_live_game_of_two_other_teams(self):
        # today's game of two teams nobody here follows, opened at its #g address: the live board from its feed
        # (LiveFeed), in home/away wording with no team color. Then the same page when its feed can't be reached.
        import json
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        names = {t["slug"]: t["team"] for t in TJ["teams"]}
        shown = {k: (TJ.get("display") or {}).get(v, v) for k, v in names.items()}       # the names the app shows
        with open(os.path.join(SITE, "data", "season.json")) as f:
            focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()))
        g = None
        for slug in sorted(names):
            if slug == focus:
                continue
            with open(os.path.join(SITE, "data", "teams", f"{slug}.json")) as f:
                T = json.load(f)
            g = next((x for x in T.get("games") or [] if x["home"] == slug and focus not in (x["home"], x["away"])
                      and not x.get("final") and x.get("pre") and x.get("folder") and x["away"] in names), None)
            if g:
                break
        if not g:
            self.skipTest("no upcoming game of two other teams with a live-stats folder")
        from urllib.parse import quote
        feed = quote(f"testfeed.json?date={g['date']}&home={names[g['home']]}&away={names[g['away']]}", safe="")
        got, dom = self.route_result(f"routes.html?today={g['date']}&feedall={feed}#g/{g['id']}")
        txt = got["gameText"] or ""
        self.assertRegex(txt, r"^Live, ")
        self.assertIn(f"If {shown[g['home']]} scores next: {shown[g['home']]} ", txt)
        self.assertRegex(txt, r"Home · .*Away")
        self.assertRegex(txt, r"shots on goal")
        panel = re.search(r'id="gamePanel".*?</section>', dom, re.S).group(0)
        self.assertNotRegex(panel, r'class="[^"]*\bc-team\b')
        self.assertEqual(got["errors"], [])
        got, dom = self.route_result(f"routes.html?today={g['date']}&feedall=nofeed.json#g/{g['id']}")
        self.assertIn("Can't reach the official live stats right now", got["gameText"] or "")
        self.assertEqual(got["errors"], [])

    def test_conference_tables_say_how_sure_the_points_are(self):
        # a conference with no published points system: records only, said plainly; never 2-2-1-1 as fact
        import json
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            T = json.load(f)
        unpub = next((t["slug"] for t in T["teams"] if t["conf"] in ("LEC", "MASCAC", "WIAC")), None)
        if not unpub:
            self.skipTest("no team in a conference without published points")
        got, dom = self.route_result(f"routes.html#t/{unpub}/race")
        self.assertRegex(dom, r"points system isn't recorded here")
        self.assertNotRegex(dom, r'id="conftable".*?<th scope="col">Pts</th>')
        self.assertEqual(got["errors"], [])

    def test_first_open_follow_a_team(self):
        # a phone that has never opened the app: Scores, with the "Follow a team" prompt on top. Its button opens
        # the picker (a modal with a search box and every team by conference); following Utica there makes it
        # the perspective team (the header's context line) and My teams shows its card
        got, dom = self.route_result("routes.html?click=pick:utica#scores")
        P = got["picker"]
        self.assertTrue(P["prompt"], "no Follow a team prompt on the first screen")
        self.assertTrue(P["open"] and P["modal"], P)
        self.assertTrue(P["search"])
        self.assertGreaterEqual(P["groups"], 8, "the picker lists teams by conference")
        self.assertTrue(P["focusInside"], "focus moves into the picker")
        self.assertEqual((P["before"], P.get("after")), ("false", "true"))
        self.assertEqual(P["mine"], ["Utica"])
        self.assertTrue(P["closed"])
        self.assertFalse(P["promptAfter"], "the prompt goes once a team is followed")
        self.assertEqual(P["doneLink"], ["Your teams are on My teams", "#home"], "a line where the prompt was")
        self.assertEqual(P["focusAfter"], "A.more", "focus lands on that line, not on <body>")
        self.assertEqual(P["eyebrow"], "Utica · D3 women's hockey")
        self.assertEqual(got["follows"], ["utica"])
        self.assertEqual(got["persp"], "utica")
        self.assertEqual(got["tab"], "home")
        self.assertEqual([c["team"] for c in got["cards"]], ["utica"])
        card = got["cards"][0]
        self.assertIn("#t/utica", card["links"])
        self.assertTrue(any(h.startswith("#g/") for h in card["links"]), card)
        self.assertEqual(got["errors"], [])
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_a_phone_from_the_one_team_app_gets_a_note(self):
        # the bare address on a phone that used the one-team app: My teams, that team's live card, and a
        # one-time note saying it's in your teams
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            team = json.load(f)["team"]
        slug = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", team.lower()))
        got, dom = self.route_result(f"routes.html?oldtab={slug}")
        self.assertEqual(got["tab"], "home")
        self.assertEqual(got["first"], "live")
        self.assertIn(team.upper(), (got["liveText"] or "").upper())
        self.assertEqual(got["note"], f"{team} is in your teams. Follow more from Teams.")
        self.assertTrue(got["legacySeen"], "the note is marked seen once shown: it never comes back")
        self.assertEqual(got["eyebrow"], f"{team} · D3 women's hockey")
        self.assertEqual(got["errors"], [])

    def test_a_replay_on_the_bare_address_is_on_the_first_screen(self):
        # critic item 2 again, with ?demo: a fresh browser on the bare address while the build team's game is
        # on (here a replay of its newest final) sees that game, live, at the top of the first screen
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            done = [g for g in json.load(f)["games"] if g.get("final")]
        if not done:
            self.skipTest("no finished games yet")
        got, dom = self.route_result(f"routes.html?demo={done[-1]['date']}")
        self.assertEqual(got["tab"], "scores")
        self.assertTrue(got["prompt"])
        self.assertIsNotNone(got["liveTop"])
        self.assertLess(got["liveTop"], 844 - 250, "the live game starts below the first screen")
        self.assertRegex(got["liveText"] or "", r"^Live, ")
        self.assertEqual(got["errors"], [])

    def test_the_scores_list(self):
        # every game that day from the scoreboard: the live one first (found by team ids: the feed names two
        # league teams, so it's only that game), then the rest by start time in Eastern time; each row links to
        # its game page; the followed team's row has a star, and the perspective team its color as well
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        nxt = next((g for g in S["games"] if not g.get("final") and not g.get("tbd") and g.get("status") != "postponed"), None)
        if not nxt:
            self.skipTest("no game left on the schedule")
        day, opp = nxt["date"], re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", nxt["team"].lower()))
        board = json.loads(test_board(day))
        if len(board["games"]) < 3:
            self.skipTest("too few games that day in the team files")
        feed = f"testfeed.json%3Fdate%3D{day}"
        got, dom = self.route_result(f"routes.html?f={opp}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall={feed}#scores")
        rows = got["rows"]
        self.assertEqual(len(rows), len(board["games"]), [r["key"] for r in rows])
        self.assertIn(opp, rows[0]["key"])
        self.assertTrue(rows[0]["when"].startswith("Live"), rows[0])
        self.assertTrue(rows[0]["star"] and rows[0]["persp"], rows[0])
        rest = rows[1:]
        self.assertTrue(all(re.match(r"^\d{1,2}:\d\d [AP]M ET$|^Time TBA$", r["when"]) for r in rest), [r["when"] for r in rest])
        self.assertFalse(any(r["persp"] for r in rest), "only the perspective team's game uses its color")
        self.assertTrue(all(r["href"] and r["href"].startswith("#g/") for r in rows))
        starts = {f"{day}-{g['home_id']}-{g['away_id']}": g["start"] or "9" for g in board["games"]}
        order = [starts[r["key"]] for r in rest]
        self.assertEqual(order, sorted(order), "upcoming games by start time")
        self.assertEqual(got["errors"], [])
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_no_tab_is_blank_for_a_new_phone(self):
        # following nobody, every tab shows something and nothing throws
        problems = []
        for tab in ("home", "scores", "standings", "teams", "more"):
            got, dom = self.route_result(f"routes.html#{tab}")
            if got["tab"] != tab:
                problems.append(f"#{tab}: on {got['tab']}")
            if not got["sections"]:
                problems.append(f"#{tab}: blank")
            if got["errors"]:
                problems.append(f"#{tab}: errors {got['errors']}")
            problems += [f"#{tab}: shows {n!r}" for n in NEVER if re.search(n, dom)]
        got, dom = self.route_result("routes.html#home")
        if not got["prompt"]:
            problems.append("#home: no Follow a team prompt")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_a_script_that_didnt_load(self):
        # hub.js lost on the way (signal dropped mid-update): the page says so instead of "Loading" forever, and
        # loads itself again once (the second miss stays on the message: never a reload loop)
        _Quiet.hits.clear()
        dom = self.render("nohub.html")
        self.assertIn("Part of the app didn't finish loading. Pull down to refresh.", dom)
        self.assertEqual(_Quiet.hits.get("/nohub.html"), 2, "one reload, then it stays on the message")

    def test_a_player_link_isnt_saved_as_your_pick(self):
        # #t/<build team>/players/<n> highlights that player; only tapping a chip saves a pick
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        team = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))
        num = sorted(S["players"], key=lambda n: (len(n), n))[-1]
        got, dom = self.route_result(f"routes.html#t/{team}/players/{num}")
        self.assertEqual(got["picked"], num)
        self.assertEqual(got["savedPlayers"], [])
        self.assertEqual(got["errors"], [])

    def test_what_matters_for_any_team(self):
        # What matters for the perspective team, whoever it is: the build team's from season.json as it always was;
        # any other's from data/matters/<id>.json, with its own conference's bye count; a team whose conference
        # publishes no rules gets the NCAA chances only; a missing file says so (no error, never blank)
        import json
        got, dom = self.route_result("routes.html?f=williams&seed=sub:standings=matters#standings")
        self.assertIn("What matters for Williams", got["h2"])
        self.assertEqual(got["errors"], [])
        got, dom = self.route_result("routes.html?f=cortland&seed=sub:standings=matters#standings")
        self.assertRegex(dom, r"What matters for Cortland")
        self.assertRegex(dom, r"top 2</small>")                 # the build team's view, unchanged
        self.assertEqual(got["errors"], [])
        with open(os.path.join(SITE, "data", "matters", "utica.json")) as f:
            M = json.load(f)
        got, dom = self.route_result("routes.html?f=utica#standings/matters")
        self.assertIn("What matters for Utica", got["h2"])
        if M["games"]:
            g = M["games"][0]
            self.assertRegex(dom, r'class="kg"')
            self.assertIn(f'href="#t/{g["home"]}"', dom)
        if M["byes"] and M["base"]["bye"] is not None:
            self.assertIn(f"{M['conference']} bye", dom)
            self.assertIn("If Utica finishes…", got["h2"])
        self.assertNotIn("top 2</small>", dom)               # (the build team's own wording)
        self.assertEqual(got["errors"], [])
        for n in NEVER:
            self.assertNotRegex(dom, n)
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            unpub = next((t["slug"] for t in json.load(f)["teams"] if t["conf"] in ("LEC", "MASCAC", "WIAC")), None)
        if unpub:
            got, dom = self.route_result(f"routes.html?f={unpub}#standings/matters")
            self.assertTrue(any(h.startswith("What matters for ") for h in got["h2"]), got["h2"])
            self.assertFalse(any(h.startswith("If ") and "finishes" in h for h in got["h2"]), got["h2"])
            self.assertIn("No conference finishes here", dom)
            self.assertEqual(got["errors"], [])
        got, dom = self.route_result("routes.html?f=williams&block=data/matters/#standings/matters")
        self.assertIn("What matters for Williams", got["h2"])
        self.assertIn("isn't available right now", dom)
        self.assertEqual(got["errors"], [])

    def test_conference_rules_say_how_each_is_known(self):
        # a conference's page: its table, its race and bracket where simulated, then its rules, each with how it's
        # known in words ("Sourced" only with its link); the labels from its file. One with no published rules:
        # the table only, records only, said plainly
        import json
        STATUS = {"sourced": "Sourced", "inferred": "Inferred", "assumed": "Assumed"}
        cap = lambda x: x[:1].upper() + x[1:]
        checked = 0
        for conf in ("uchc", "miac", "nescac", "cne"):
            path = os.path.join(SITE, "data", "conferences", f"{conf}.json")
            if not os.path.exists(path):
                continue
            with open(path) as f:
                C = json.load(f)
            got, dom = self.route_result(f"routes.html#standings/{conf}")
            self.assertEqual(got["errors"], [], conf)
            self.assertIn(f"{C['code']} table", got["h2"])
            self.assertIn(f"{C['code']} rules", got["h2"])
            self.assertEqual(got["labels"], [cap(x) for x in C["labels"]], conf)
            if C["race"]:
                self.assertIn(f"{C['code']} race", got["h2"])
                self.assertIn("Projected bracket", got["h2"])
                self.assertRegex(dom, r'(?s)(?:class="bk-card[^"]*".*?){3}')
                if any(rd.get("host") == "semifinal_site" for rd in (C.get("bracket") or {}).get("rounds", [])):
                    self.assertIn("where the semifinals were played", dom, conf)    # the final stays at their rink
            shown = {r["rule"]: r for r in got["rules"]}
            for r in C["rules"]:
                s = shown[r["rule"]]
                self.assertEqual(s["shown"], STATUS[r["status"]], f"{conf} {r['rule']}")
                if r["status"] == "sourced":
                    self.assertEqual(s["link"], r["source"], f"{conf} {r['rule']}")
                self.assertIn(r["text"], s["text"])
            for n in NEVER:
                self.assertNotRegex(dom, n)
            checked += 1
        self.assertGreater(checked, 0, "no conference files in the site")
        # a rule marked sourced without its link (which the pipeline refuses to write) is never shown as sourced
        got, dom = self.route_result("routes.html?swap=data/conferences/uchc.json=testconf.json%3Fconf%3Duchc%26unsource%3Dpoints#standings/uchc")
        pts = next(r for r in got["rules"] if r["rule"] == "points")
        self.assertEqual((pts["shown"], pts["status"], pts["link"]), ("No source recorded", "unsourced", None))
        self.assertFalse(any(r["shown"] == "Sourced" and not r["link"] for r in got["rules"]))
        self.assertEqual(got["errors"], [])
        # no published points system: records only (no points), no race, said plainly; its rules (how it's ordered,
        # its automatic bid, its tournament format) still listed with how each is known
        got, dom = self.route_result("routes.html#standings/lec")
        self.assertIn("LEC table", got["h2"])
        self.assertRegex(dom, r"points system isn't recorded here")
        self.assertNotRegex(dom, r'id="conftable".*?<th scope="col">Pts</th>')
        with open(os.path.join(SITE, "data", "conferences", "lec.json")) as f:
            self.assertEqual([r["rule"] for r in got["rules"]], [r["rule"] for r in json.load(f)["rules"] if r.get("text")])
        self.assertNotIn("LEC race", got["h2"])
        self.assertEqual(got["errors"], [])
        # the build team's conference keeps its own race and bracket and its own "Rules used, and where they come
        # from" with every source link it always had; the file's labels go under the race's heading, and there's
        # no second rules list
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        own = (S.get("focus") or {}).get("conference")
        if own and S.get("standings"):
            with open(os.path.join(SITE, "data", "conferences", f"{own.lower()}.json")) as f:
                C = json.load(f)
            got, dom = self.route_result(f"routes.html?f=cortland&waitfor=%23race%20.labels%20.pill#standings/{own.lower()}")
            self.assertIn(f"{own} race", got["h2"])
            self.assertIn("Playoff bracket", got["h2"])
            self.assertEqual(got["labels"], [cap(x) for x in C["labels"]])
            self.assertIn('class="rules-used"', dom)
            self.assertIn("Rules used, and where they come from", dom)
            for label, url in S["standings"]["rules"]["sources"]:
                self.assertIn(f'href="{html.escape(url)}"', dom, label)
            self.assertNotIn('id="confrules"', dom)
            self.assertNotIn('class="labels" data-wait', dom)    # the room kept for the labels is filled
            self.assertEqual(got["errors"], [])
        # the conference's file can't be had: its table from a team file, never blank or an error
        got, dom = self.route_result("routes.html?block=data/conferences/#standings/uchc")
        self.assertIn("UCHC table", got["h2"])
        self.assertRegex(dom, r'id="conftable"')
        self.assertEqual(got["errors"], [])

    def test_a_team_pages_standings_say_how_the_points_are_known(self):
        # the team page's Standings section: the conference file's labels and a link to its rules; without the
        # file, the plain table
        import json
        with open(os.path.join(SITE, "data", "conferences", "uchc.json")) as f:
            C = json.load(f)
        got, dom = self.route_result("routes.html#t/utica/race")
        self.assertIn("UCHC table", got["h2"])
        self.assertEqual(got["labels"], [x[:1].upper() + x[1:] for x in C["labels"]])
        self.assertIn('href="#standings/uchc"', dom)
        self.assertEqual(got["errors"], [])
        got, dom = self.route_result("routes.html?block=data/conferences/#t/utica/race")
        self.assertIn("UCHC table", got["h2"])
        self.assertEqual(got["labels"], [])
        self.assertEqual(got["errors"], [])

    def test_the_ncaa_page_takes_its_numbers_from_the_descriptor(self):
        # field size, at-large picks, byes, the finals host and the year come from league.json's tournament
        # descriptor (here also a changed copy, to show nothing is written in the code); the perspective team leads
        # and is highlighted
        import datetime
        import json
        with open(os.path.join(SITE, "data", "league.json")) as f:
            D = json.load(f)["tournament"]
        month = datetime.date.fromisoformat(D["selection_day"]).strftime("%B")
        got, dom = self.route_result("routes.html#standings/ncaa")
        self.assertEqual(got["ncaaMeta"], f"{D['field_size']} teams, {month} {D['year']}")
        self.assertIn(f"{D['field_size']}-team field", dom)
        self.assertEqual(got["errors"], [])
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        names = {t["slug"]: (TJ.get("display") or {}).get(t["team"], t["team"]) for t in TJ["teams"]}
        host = next(x for x in sorted(names) if x != D["host"])
        got, dom = self.route_result(f"routes.html?swap=data/league.json=testleague.json%3Ffield%3D99%26at_large%3D41%26year%3D2031%26host%3D{host}#standings/ncaa")
        self.assertEqual(got["ncaaMeta"], f"99 teams, {month} 2031")
        self.assertIn("99-team field", dom)
        self.assertIn("one of the 41 at-large picks", dom)
        self.assertIn(f"at {names[host]}", dom)
        self.assertEqual(got["errors"], [])
        # without the descriptor: the numbers from the projected bracket (its seeded teams and two in each
        # first-round game; its at-large list), the same as the descriptor's, no error
        with open(os.path.join(SITE, "data", "season.json")) as f:
            B = json.load(f)["ncaa"]["bracket"]
        got, dom = self.route_result("routes.html?block=data/league.json#standings/ncaa")
        self.assertEqual(got["ncaaMeta"], f"{len(B['seeds']) + 2 * len(B['first_round'])} teams")
        self.assertEqual(got["ncaaMeta"], f"{D['field_size']} teams")
        self.assertIn(f"one of the {len(B['at_large'])} at-large picks", dom)
        self.assertEqual(len(B["at_large"]), D["at_large"])
        self.assertEqual(got["errors"], [])
        # the perspective team (not the build team): its outlook first, its row in its highlight
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        row = next((r for r in S["ncaa"]["table"] if r["team"] != S["team"] and r["field"] >= 0.01), None)
        if row:
            slug = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", row["team"].lower()))
            got, dom = self.route_result(f"routes.html?f={slug}#standings/ncaa")
            self.assertRegex(dom, rf'makes the NCAA field')
            self.assertRegex(dom, r'<tr class="is-perspective"><td>(?:(?!</td>).)*' + re.escape(names.get(slug, row["team"])))
            self.assertEqual(got["errors"], [])

    def test_independents_sources_and_counts(self):
        # an independent (no conference): no table, and its missing automatic bid said as an independent's, on the
        # conference, NCAA, What matters and team pages (with or without the conference files)
        import json
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        ind = next((t["slug"] for t in TJ["teams"] if t["conf"] == "Independent"), None)
        if ind:
            got, dom = self.route_result("routes.html#standings/independent")
            self.assertIn("Independents have no conference table.", dom)
            self.assertEqual(got["errors"], [])
            for extra in ("", "&block=data/conferences/"):
                got, dom = self.route_result(f"routes.html?f={ind}{extra}#standings/ncaa")
                self.assertIn("no automatic bid as an independent", dom, extra)
                self.assertNotIn("the Independent has", dom)
                self.assertEqual(got["errors"], [])
            got, dom = self.route_result(f"routes.html?f={ind}#standings/matters")
            self.assertIn("independents have no conference table", dom)
            self.assertEqual(got["errors"], [])
            got, dom = self.route_result(f"routes.html#t/{ind}/race")
            self.assertNotIn("The Independent champion", dom)
            self.assertEqual(got["errors"], [])
        # a rule's "sources" list: every link, the main one first, each by its site ("Source n" where two share
        # one); the status is read out as "Status: …"; the labels are a named list
        path = os.path.join(SITE, "data", "conferences", "uchc.json")
        if os.path.exists(path):
            with open(path) as f:
                C = json.load(f)
            tb = next(r for r in C["rules"] if r["rule"] == "tiebreak")
            got, dom = self.route_result("routes.html?swap=data/conferences/uchc.json=testconf.json%3Fconf%3Duchc%26sources%3Dtiebreak#standings/uchc")
            shown = next(r for r in got["rules"] if r["rule"] == "tiebreak")
            self.assertEqual(shown["link"], tb["source"])
            li = re.search(r'<li data-rule="tiebreak".*?</li>', dom, re.S).group(0)
            host = re.sub(r"^www\.", "", re.match(r"https?://([^/]+)", tb["source"]).group(1))
            self.assertIn(f">{host}</a>", li)
            self.assertIn(">Source 2</a>", li)
            self.assertIn(">Source 3</a>", li)
            self.assertIn('href="https://example.org/two"', li)
            self.assertRegex(li, r'<span class="sr">Status: </span><span class="pill rst">')
            self.assertRegex(dom, r'<ul class="labels" role="list" aria-label="How the rules are known">')
            self.assertEqual(got["errors"], [])
            # counts from the files are numbers on the page, never markup
            got, dom = self.route_result("routes.html?swap=data/conferences/uchc.json=testconf.json%3Fconf%3Duchc%26inject%3D1#standings/uchc")
            self.assertNotIn('id="injected"', dom)
            self.assertEqual(got["errors"], [])
        got, dom = self.route_result("routes.html?f=utica&swap=data/matters/utica.json=testmatters.json%3Fteam%3Dutica%26inject%3D1#standings/matters")
        self.assertIn("What matters for Utica", got["h2"])
        self.assertNotIn('id="injected"', dom)
        self.assertEqual(got["errors"], [])

    def test_the_division_spelled_out(self):
        # the Teams line and the Scores note name the division in full (one constant in app.js); the header
        # keeps the short form
        got, dom = self.route_result("routes.html#teams")
        self.assertIn("Every Division III team and player.", dom)
        S, nxt, team, opp = self._next_game()
        day = nxt["date"]
        got, dom = self.route_result(f"routes.html?today={day}&board=testboard.json%3Fdate%3D{day}#scores")
        if got["rows"]:
            self.assertIn("Every Division III women's game today", dom)
        self.assertEqual(got["errors"], [])

    def test_tonight_around_for_other_followed_teams(self):
        # My teams, for a followed team other than the build team: under its card, tonight's games that matter to
        # it (from data/matters/<id>.json), with its NCAA chance as tonight stands. The build team's own panel is
        # the one it always had, and it gets no second one
        import glob
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()))
        pick = None
        for path in sorted(glob.glob(os.path.join(SITE, "data", "matters", "*.json"))):
            with open(path) as f:
                M = json.load(f)
            if M["team"] == focus:
                continue
            x = next((g for g in M["soon"] if g["own"] or (g.get("clear") and g["swing"] >= 0.005)), None)
            if x:
                pick = (M, x["date"])
                break
        if not pick:
            self.skipTest("no team has a game that matters in the next days")
        M, day = pick
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        name = next((TJ.get("display") or {}).get(t["team"], t["team"]) for t in TJ["teams"] if t["slug"] == M["team"])
        live = f"today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json"
        got, dom = self.route_result(f"routes.html?f={M['team']}&{live}&waitfor=.around:not([hidden])#home")
        A = [a for a in got["around"] if a["team"] == M["team"]]
        self.assertEqual(len(A), 1, got["around"])
        self.assertFalse(A[0]["hidden"], A[0])
        self.assertGreaterEqual(A[0]["games"], 1)
        self.assertIn(f"Tonight around D3 for {name}", A[0]["text"])
        self.assertRegex(A[0]["text"], rf"{re.escape(name)}'s NCAA chance as tonight stands · was (<1|>99|\d+)%")
        self.assertEqual(got["errors"], [])
        for n in NEVER:
            self.assertNotRegex(dom, n)
        # a day with nothing for it: no empty panel
        got, dom = self.route_result(f"routes.html?f={M['team']}&today=2026-12-20#home")
        self.assertTrue(all(a["hidden"] for a in got["around"]), got["around"])
        self.assertEqual(got["errors"], [])
        # the build team's follower: its own panel as before, no second one for it
        got, dom = self.route_result(f"routes.html?f={focus},{M['team']}&{live}&waitfor=.around:not([hidden])#home")
        self.assertEqual([a["team"] for a in got["around"]], [M["team"]])
        self.assertIn("live", [s for s in re.findall(r'<section class="panel" id="(\w+)"', dom)])
        self.assertEqual(got["errors"], [])

    def test_tonight_around_for_the_build_team_uses_the_clear_rule(self):
        # The build team's own panel keeps the same games as any other team's: its own, and others the
        # pipeline marks as clearly moving its chances (clear), not every game with a small listed effect
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))
        soon = ((S.get("ncaa") or {}).get("what_matters") or {}).get("soon") or []
        keep = lambda g: g["own"] or (g.get("clear") and g["swing"] >= 0.005)
        day = next((g["date"] for g in soon if keep(g) and any(h["date"] == g["date"] and not keep(h) and h["swing"] >= 0.005 for h in soon)), None)
        if not day:
            self.skipTest("no day in the next days where the clear rule leaves a game out")
        want = sum(1 for g in soon if g["date"] == day and keep(g))
        live = f"today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json"
        got, dom = self.route_result(f"routes.html?f={focus}&{live}&waitfor=%23around:not([hidden])#home")
        m = re.search(r'<section class="panel" id="around"[^>]*>(.*?)</section>', dom, re.S)
        self.assertIsNotNone(m, "no Tonight panel for the build team")
        self.assertIn(f"{want} game{' that matters' if want == 1 else 's that matter'}", m.group(1))
        self.assertEqual(got["errors"], [])

    def _next_game(self):
        """The build team's next game (season.json) and its opponent's id, or skip."""
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        nxt = next((g for g in S["games"] if not g.get("final") and not g.get("tbd") and g.get("status") != "postponed"), None)
        if not nxt:
            self.skipTest("no game left on the schedule")
        slug = lambda name: re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", name.lower()))
        return S, nxt, slug(S["team"]), slug(nxt["team"])

    def test_the_old_front_page_on_game_day(self):
        # #today (a goal-alert tap) on the build team's game day: a phone following its opponent lands on My teams;
        # one following only other teams lands on Scores, which shows the build team's live card on top
        import json
        S, nxt, team, opp = self._next_game()
        day = nxt["date"]
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            other = next(t["slug"] for t in json.load(f)["teams"] if t["slug"] not in (team, opp))
        live = f"today={day}&feed=testfeed.json%3Fdate%3D{day}"
        got, dom = self.route_result(f"routes.html?f={opp}&{live}#today")
        self.assertEqual(got["hash"], "#home")
        self.assertEqual(got["errors"], [])
        got, dom = self.route_result(f"routes.html?f={other}&{live}#today")
        self.assertEqual(got["hash"], "#scores")
        self.assertIsNotNone(got["liveTop"], "no live card on Scores")
        self.assertRegex(got["liveText"] or "", r"^Live, ")
        self.assertEqual(got["errors"], [])

    def test_an_opponents_page_during_the_game(self):
        # the build team's opponent's page while their game is on: "Live now" with the score, linking to the game
        # (not the pregame card)
        import json
        from urllib.parse import quote
        S, nxt, team, opp = self._next_game()
        day = nxt["date"]
        with open(os.path.join(SITE, "data", "teams", f"{opp}.json")) as f:
            g = next((x for x in json.load(f).get("games") or [] if x["date"] == day and team in (x["home"], x["away"])), None)
        if not g or not g.get("folder"):
            self.skipTest("the game has no live-stats folder in the team files")
        feed = quote(f"testfeed.json?date={day}", safe="")
        got, dom = self.route_result(f"routes.html?today={day}&feedall={feed}#t/{opp}")
        self.assertTrue(got["hubNext"], "no game card on the team page")
        text, href = got["hubNext"]
        self.assertRegex(text, r"^Live now, .*\b\d+, .* \d+")
        self.assertEqual(href, f"#g/{g['id']}")
        self.assertEqual(got["errors"], [])

    def test_all_teams_listed(self):
        dom = self.render("#teams")
        self.assertGreaterEqual(dom.count('class="trow"'), 70)

    # ---- scores ----
    # Scores and the Tonight panels (today.js), on test_scores_screen.js's page (/scorestest.html, registered here).
    def _scores(self, page):
        """What test_scores_screen.js saw on page (a "scorestest.html..." address), and the page itself."""
        import json
        TEST_PAGES.setdefault("/scorestest.html", (FIRST_SCRIPT, "test_scores_screen.js"))
        TEST_SCRIPTS.add("test_scores_screen.js")
        dom = self.render(page)
        m = re.search(r'<pre id="scoresresult">(.*?)</pre>', dom, re.S)
        self.assertTrue(m, f"{page}: the scores test didn't finish")
        return json.loads(html.unescape(m.group(1))), dom

    @staticmethod
    def _as_data(obj):
        """A scoreboard made up for a test, as test_scores_screen.js's boardjson= takes it."""
        import base64
        import json
        from urllib.parse import quote
        return quote(base64.b64encode(json.dumps(obj).encode()).decode(), safe="")

    def _two_game_days(self):
        """Two days in a row with 3 or more league games each in the team files (the first, the second), or skip."""
        import datetime
        import glob
        import json
        days = {}
        for path in glob.glob(os.path.join(SITE, "data", "teams", "*.json")):
            with open(path) as f:
                for g in json.load(f).get("games") or []:
                    days.setdefault(g["date"], set()).add(g["id"])
        for d in sorted(days):
            n = (datetime.date.fromisoformat(d) + datetime.timedelta(days=1)).isoformat()
            if len(days[d]) >= 3 and len(days.get(n, ())) >= 3:
                return d, n
        self.skipTest("no two game days in a row in the team files")

    def test_scores_say_when_the_scoreboard_didnt_load(self):
        # scoreboard.json didn't come: never "No games today", but a true message and a Try again that fetches it
        # again (and then lists every game)
        import json
        d, _ = self._two_game_days()
        board = json.loads(test_board(d))
        got, dom = self._scores(f"scorestest.html?f=&today={d}&fail=1&board=testboard.json%3Fdate%3D{d}&feedall=nofeed.json&act=retry#scores")
        self.assertIn("Today's full scoreboard isn't available right now.", got["first"]["d3"])
        self.assertNotIn("No games", got["first"]["d3"])
        self.assertTrue(got["first"]["retry"])
        self.assertTrue(got["acted"])
        self.assertGreaterEqual(got["boardAsks"], 2, "Try again fetched the scoreboard again")
        self.assertEqual(len(got["after"]["rows"]), len(board["games"]), got["after"]["d3"][:300])
        self.assertFalse(got["after"]["retry"])
        self.assertEqual(got["focus"], "H2", "after Try again, focus is on the list's heading, not lost")
        self.assertEqual(got["errors"], [])

    def test_scores_without_a_scoreboard_show_the_followed_teams_games(self):
        # no scoreboard: what the app knows is the followed teams' games, not only the build team's
        import json
        d, _ = self._two_game_days()
        with open(os.path.join(SITE, "data", "season.json")) as f:
            focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()))
        g = next(g for g in json.loads(test_board(d))["games"] if focus not in (g["home_id"], g["away_id"]))
        got, dom = self._scores(f"scorestest.html?f={g['home_id']}&today={d}&fail=1&feedall=nofeed.json#scores")
        self.assertIn("Here's what this app already knows.", got["first"]["d3"])
        self.assertIn(f"{d}-{g['home_id']}-{g['away_id']}", [r["key"] for r in got["first"]["rows"]], got["first"]["d3"][:300])
        self.assertEqual(got["errors"], [])

    def test_scores_from_another_day_say_so(self):
        # a scoreboard built for another day (an old copy): not "No games today" either
        import datetime
        d, _ = self._two_game_days()
        old = (datetime.date.fromisoformat(d) - datetime.timedelta(days=6)).isoformat()
        got, dom = self._scores(f"scorestest.html?f=&today={d}&board=testboard.json%3Fdate%3D{old}&feedall=nofeed.json#scores")
        self.assertIn("Today's games haven't loaded yet.", got["first"]["d3"])
        self.assertNotIn("No games", got["first"]["d3"])
        self.assertTrue(got["first"]["retry"])
        self.assertEqual(got["errors"], [])

    def test_scores_overnight_keep_last_nights_finals(self):
        # after midnight, before the next build: today's games from the scoreboard's next day, and a Yesterday
        # switch with last night's finals
        import json
        d, n = self._two_game_days()
        last = json.loads(test_board(d))["games"]
        for i, g in enumerate(last):
            g["final"] = {"home": 3, "away": i % 3}
        # one the schedule has no score for yet (a team outside the league, say), and no live stats
        last[-1].update(final=None, folder=None, link="https://example.edu/box.xml")
        board = {"date": d, "games": last, "listing": True, "next": dict(json.loads(test_board(n)), listing=True)}
        page = f"scorestest.html?f=&today={n}&boardjson={self._as_data(board)}&feedall=nofeed.json"
        got, dom = self._scores(page + "&act=yesterday#scores")
        first, after = got["first"], got["after"]
        self.assertEqual(len(first["rows"]), len(board["next"]["games"]), first["d3"][:300])
        self.assertIn("today", first["h2"])
        self.assertEqual(first["days"], [["prev", "false", "button"], ["today", "true", "button"]])
        self.assertTrue(got["acted"])
        self.assertIn("yesterday", after["h2"])
        self.assertEqual(len(after["rows"]), len(last))
        rows = {r["key"]: r for r in after["rows"]}
        gone = rows.pop(f"{d}-{last[-1]['home_id']}-{last[-1]['away_id']}")
        self.assertTrue(all(r["when"] == "Final" and r["button"].startswith("Recap") for r in rows.values()), after["rows"][:3])
        # played yesterday, no score yet: never drawn as still to start (no start time, no live stats note)
        self.assertEqual((gone["when"], gone["nofeed"]), ("No score yet", None))
        self.assertTrue(gone["button"].startswith("Game page"), gone)
        self.assertEqual(after["days"], [["prev", "true", "button"], ["today", "false", "button"]])
        self.assertEqual(got["focus"], "prev", "focus stays on the switch")
        self.assertEqual(got["errors"], [])

    def test_scores_rows_without_live_stats_say_so(self):
        # every game is listed, those whose school runs no live stats we can read saying so (with the school's
        # own live stats page when the scoreboard has one); the note names the buttons the rows have
        import json
        d, _ = self._two_game_days()
        with open(os.path.join(SITE, "data", "season.json")) as f:
            focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()))
        board = json.loads(test_board(d))
        a, b = [g for g in board["games"] if focus not in (g["home_id"], g["away_id"])][:2]   # (the build team's: its own folder)
        a.update(folder=None, link="", listed=False)
        b.update(folder=None, link="https://example.edu/live", listed=True)
        got, dom = self._scores(f"scorestest.html?f=&today={d}&boardjson={self._as_data(board)}&feedall=nofeed.json#scores")
        rows = {r["key"]: r for r in got["first"]["rows"]}
        self.assertEqual(len(rows), len(board["games"]))
        key = lambda g: f"{d}-{g['home_id']}-{g['away_id']}"
        self.assertEqual(rows[key(a)]["nofeed"], "No live stats for this game: the score comes with the final.")
        self.assertEqual(rows[key(b)]["school"], "https://example.edu/live")
        self.assertEqual(rows[key(b)]["nofeed"], "No live score here. Live stats on the school's site (opens another site)")
        with_feed = {key(g) for g in board["games"] if g["folder"]}
        self.assertTrue(with_feed and all(rows[k]["nofeed"] is None for k in with_feed), "a game with live stats says nothing")
        self.assertIn("Every Division III women's game today", got["first"]["note"])
        self.assertIn("Watch while it's on, Win chances before it starts, Recap once it's over", got["first"]["note"])
        self.assertNotIn("Tap Watch for", dom)
        self.assertEqual(got["errors"], [])

    def test_scores_live_rows_show_the_clock(self):
        # a live row says where the clock stands, from the game's feed (the test feed: 2nd period, 10:00 played)
        import json
        S, nxt, team, opp = self._next_game()
        day = nxt["date"]
        if len(json.loads(test_board(day))["games"]) < 2:
            self.skipTest("too few games that day")
        got, dom = self._scores(f"scorestest.html?f={opp}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=testfeed.json%3Fdate%3D{day}#scores")
        live = [r for r in got["first"]["rows"] if r["when"].startswith("Live")]
        self.assertTrue(live, got["first"]["rows"][:2])
        self.assertEqual(live[0]["when"], "Live 2nd · 10:00 left")
        self.assertEqual(got["errors"], [])

    def test_scores_read_a_game_the_board_names_one_team_of(self):
        # Sidearm spells a team its own way, so the board has no id for it: the game's own feed (naming both teams)
        # is still that game, and its row follows it (it once read as another game and stayed "7:00 PM ET")
        import json
        from urllib.parse import quote
        d, _ = self._two_game_days()
        board = json.loads(test_board(d))
        g = next(g for g in board["games"] if g["folder"])
        feed = quote(f"testfeed.json?date={d}&home={g['home_team']}&away={g['away_team']}", safe="")
        g.update(away="Some Other Spelling", away_team=None, away_id=None)
        got, dom = self._scores(f"scorestest.html?f=&today={d}&boardjson={self._as_data(board)}&feedall={feed}#scores")
        row = next(r for r in got["first"]["rows"] if r["key"] == f"sb-{g['id']}")
        self.assertEqual(row["when"], "Live 2nd · 10:00 left", row)
        self.assertEqual(got["errors"], [])

    def _around_games(self, M, day, keys):
        """today.js's aroundGames: the games a Tonight panel shows (its own and clear ones, none whose every result
        shows the same chances; the biggest one or two others, small, beside an own game alone)."""
        def shown(v):
            return "–" if v is None else ">99" if v >= 0.995 else "<1" if 0 < v < 0.005 else str(int(v * 100 + 0.5))
        flat = lambda x: all(len({shown(r.get(k)) for r in x["if"]}) <= 1 for k in keys)
        ok = lambda x: x["date"] == day and x.get("if") and not flat(x)
        main = [x for x in M["soon"] if ok(x) and (x["own"] or (x.get("clear") and x["swing"] >= 0.005))]
        if not main or any(not x["own"] for x in main):
            return main, []

        def one_way(x):          # some chance the tie leaves between the two wins', and the wins differ
            for k in keys:
                v = {r["result"]: r.get(k) for r in x["if"]}
                h, a, t = v.get(x["home"]), v.get(x["away"]), v.get("tie")
                if h is not None and a is not None and shown(h) != shown(a) and (t is None or (t - h) * (t - a) <= 0):
                    return True
            return False
        def apart(x):            # the wins show different chances (the "sure" flag's test, on the data as shown)
            for k in keys:
                v = {r["result"]: r.get(k) for r in x["if"]}
                if v.get(x["home"]) is not None and v.get(x["away"]) is not None and shown(v[x["home"]]) != shown(v[x["away"]]):
                    return True
            return False
        real = lambda x: (x["sure"] and apart(x)) if isinstance(x.get("sure"), bool) else (x["swing"] >= 0.02 and one_way(x))
        extra = sorted((x for x in M["soon"] if ok(x) and not x["own"] and x not in main and real(x)), key=lambda x: -x["swing"])[:2]
        return main, extra

    @staticmethod
    def _panel_shown(main, extra):
        """Is a Tonight panel drawn? Not for the team's own game alone (its lines fold into the card above)."""
        rows = main + extra
        return len(rows) > 1 or (len(rows) == 1 and not rows[0]["own"])

    def test_tonight_panels_leave_out_what_changes_nothing(self):
        # a followed team's panel: a game whose every result shows the same chances isn't shown (a panel of 0%
        # rows), and its own game alone brings the one or two biggest others, marked Smaller effect
        import glob
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()))
        flat_team = small_team = None
        for path in sorted(glob.glob(os.path.join(SITE, "data", "matters", "*.json"))):
            with open(path) as f:
                M = json.load(f)
            if M["team"] == focus:
                continue
            keys = ["field", "bye"] if M.get("byes") and M["base"].get("bye") is not None else ["field"]
            for day in sorted({x["date"] for x in M["soon"] if x["own"]}):
                main, extra = self._around_games(M, day, keys)
                if not flat_team and not main and not extra:
                    flat_team = (M["team"], day)
                if not small_team and main and extra:
                    small_team = (M["team"], day, len(main), len(extra))
        if not (flat_team or small_team):
            self.skipTest("no team plays a game that changes nothing, or plays alone, in the next days")
        if flat_team:
            t, day = flat_team
            got, dom = self._scores(f"scorestest.html?f={t}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json#home")
            A = [a for a in got["others"] if a["team"] == t]
            self.assertTrue(A and A[0]["hidden"], A)
            self.assertEqual(got["errors"], [])
        if small_team:
            t, day, n, m = small_team
            got, dom = self._scores(f"scorestest.html?f={t}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json#home")
            A = [a for a in got["others"] if a["team"] == t]
            self.assertTrue(A and not A[0]["hidden"], A)
            self.assertEqual((A[0]["games"], A[0]["small"]), (n + m, m))
            self.assertIn(f"{n} game{' that matters' if n == 1 else 's that matter'} · {m} smaller", A[0]["text"])
            self.assertIn("Smaller effect", A[0]["text"])
            self.assertIn("except those marked Smaller effect, which aren't added in", A[0]["text"])
            self.assertEqual(got["errors"], [])

    def test_the_build_teams_panel_agrees_with_its_snapshot(self):
        # My teams for the build team: the Tonight panel's "was" is the number the snapshot tile shows, and the
        # tile counts a player's points in words that agree with the numbers ("1 assist", not "1 assists")
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))
        M = (S.get("ncaa") or {}).get("what_matters") or {}
        day = next((x["date"] for x in M.get("soon") or [] if x["own"] and self._panel_shown(*self._around_games(M, x["date"], ["field", "top2"]))), None)
        one = next((n for n, p in S["players"].items() if (p.get("g") or 0) + (p.get("a") or 0) == 1), None)
        if not day or not one:
            self.skipTest("no game of the build team's in the next days, or no player with one point")
        page = f"scorestest.html?f={focus}&seed=player:{focus}:{S['season']}={one}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json#home"
        got, dom = self._scores(page)
        self.assertRegex(got["snapshot"], r"\b1 pt\b")
        self.assertRegex(got["snapshot"], r": (0 goals, 1 assist|1 goal, 0 assists)\b")
        self.assertTrue(got["around"] and not got["around"]["hidden"], got["around"])
        tile = re.search(r"(<1|>99|\d+)% to make the NCAA field", got["snapshot"])
        was = re.search(r"NCAA chance as tonight stands · was (<1|>99|\d+)%", got["around"]["text"])
        self.assertTrue(tile and was, (got["snapshot"], got["around"]["text"][:300]))
        self.assertEqual(tile.group(1), was.group(1))
        self.assertEqual(got["errors"], [])

    def test_tonight_smaller_effects_are_real_ones(self):
        # beside a team's own game alone, "Smaller effect" games are only ones that move its chances one way by 2
        # points or more: never a game whose tie alone changes anything (33/30/33), nor a 1-point wobble
        import glob
        import json
        old = lambda M, day: sorted((x for x in M["soon"] if x["date"] == day and x.get("if") and not x["own"] and x["swing"] >= 0.01),
                                    key=lambda x: -x["swing"])[:2]
        for path in sorted(glob.glob(os.path.join(SITE, "data", "matters", "*.json"))):
            with open(path) as f:
                M = json.load(f)
            keys = ["field", "bye"] if M.get("byes") and M["base"].get("bye") is not None else ["field"]
            for day in sorted({x["date"] for x in M["soon"] if x["own"]}):
                main, extra = self._around_games(M, day, keys)
                if main and len(extra) < len(old(M, day)) and all(x["own"] for x in main):
                    got, dom = self._scores(f"scorestest.html?f={M['team']}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json#home")
                    A = [a for a in got["others"] if a["team"] == M["team"]]
                    self.assertTrue(A, got["others"])
                    self.assertEqual(A[0]["small"], len(extra), (M["team"], day, A[0]["text"][:400]))
                    self.assertEqual(got["errors"], [])
                    return
        self.skipTest("no panel in the next days where noise would have been shown")

    def test_tonight_panels_share_one_explainer(self):
        # two followed teams with a panel each: one short explainer, under the first panel only
        import glob
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()))
        by_day = {}
        for path in sorted(glob.glob(os.path.join(SITE, "data", "matters", "*.json"))):
            with open(path) as f:
                M = json.load(f)
            if M["team"] == focus:
                continue
            keys = ["field", "bye"] if M.get("byes") and M["base"].get("bye") is not None else ["field"]
            for day in sorted({x["date"] for x in M["soon"]}):
                if self._panel_shown(*self._around_games(M, day, keys)):
                    by_day.setdefault(day, []).append(M["team"])
        day, teams = next(((d, t) for d, t in sorted(by_day.items()) if len(t) >= 2), (None, None))
        if not day:
            self.skipTest("no day with two teams' panels")
        got, dom = self._scores(f"scorestest.html?f={teams[0]},{teams[1]}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json#home")
        shown = [a for a in got["others"] if not a["hidden"]]
        self.assertGreaterEqual(len(shown), 2, got["others"])
        self.assertEqual(dom.count('class="note aroundnote"'), 1)
        self.assertIn("Each result moves", shown[0]["text"])
        self.assertIn("and the totals follow tonight's live scores", shown[0]["text"])
        self.assertNotIn("Each result moves", shown[1]["text"])
        self.assertEqual(got["errors"], [])

    def test_my_teams_full_layout_only_for_the_main_team(self):
        # the build team followed second: a team card like any other followed team, not its snapshot and live card
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", json.load(f)["team"].lower()))
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            other = next(t["slug"] for t in json.load(f)["teams"] if t["slug"] != focus)
        got, dom = self._scores(f"scorestest.html?f={other},{focus}&feedall=nofeed.json#home")
        self.assertNotIn('id="snapshot"', dom)
        self.assertIn(f'class="panel teamcard" data-team="{focus}"', dom)
        got, dom = self._scores(f"scorestest.html?f={focus},{other}&feedall=nofeed.json#home")
        self.assertIn('id="snapshot"', dom)
        self.assertEqual(got["errors"], [])

    def _live_page(self, extra="", f=None, hashpart="#scores"):
        """The page test_scores_live_rows_show_the_clock reads (the build team's next game live in the 2nd period,
        followed by its opponent's fan), with extra parameters; (what the page saw, the dom, the day)."""
        S, nxt, team, opp = self._next_game()
        day = nxt["date"]
        got, dom = self._scores(f"scorestest.html?f={f or opp}&today={day}&board=testboard.json%3Fdate%3D{day}"
                                f"&feedall=testfeed.json%3Fdate%3D{day}{extra}{hashpart}")
        return got, dom, day

    def test_scores_a_feed_opened_before_the_game_isnt_live(self):
        # a school's feed says HasStarted with nothing played (1st period, 0-0, no plays, the clock at 20:00 or
        # unreadable), before the scheduled start: the game is still to start, not "Live 1st · 20:00 left" with Watch
        # (6 of "8 live" one night at 6:25 PM)
        for clock in (1200, 0, None):
            patch = {"Game": {"HasStarted": True, "IsComplete": False, "Period": 1, "ClockSeconds": clock,
                              "HomeTeam": {"Score": 0}, "VisitingTeam": {"Score": 0}}, "Plays": []}
            got, dom, day = self._live_page(f"&feedpatch={self._as_data(patch)}")
            rows = got["first"]["rows"]
            self.assertTrue(rows, got["first"]["d3"][:300])
            self.assertFalse([r for r in rows if r["when"].startswith("Live") or r["button"].startswith("Watch")], (clock, rows[:3]))
            self.assertNotRegex(got["first"]["d3"][:200], r"\d+ live", clock)
            self.assertTrue(all(r["when"].endswith("ET") or r["when"] == "Time TBA" for r in rows), rows[:3])
            self.assertEqual(got["errors"], [])

    def test_scores_redraw_keeps_the_focused_link(self):
        # game night: a goal in a live game redraws the list, and the Watch link the keyboard is on stays focused
        # (it once fell back to the page itself on every feed update)
        got, dom, day = self._live_page("&act=focuswatch")
        self.assertTrue(got["focused"] and got["focused"]["cls"] == "watch", got.get("focused"))
        self.assertEqual(got["focusAfter"], got["focused"], "focus stays on the same row's Watch link")
        before = next(r for r in got["first"]["rows"] if r["key"] == got["focused"]["key"])
        after = next(r for r in got["after"]["rows"] if r["key"] == got["focused"]["key"])
        self.assertNotEqual(before["score"], after["score"], "the goal really redrew the row")
        self.assertEqual(got["errors"], [])

    def test_scores_name_a_team_by_its_full_name(self):
        # a league team teams.json doesn't list (WestConn): the scoreboard's registry name, never "Westconn"
        import json
        d, _ = self._two_game_days()
        board = json.loads(test_board(d))
        g = next(g for g in board["games"] if not g["folder"]) if any(not g["folder"] for g in board["games"]) else board["games"][0]
        g.update(away="Westconn", away_team="Westconn", away_id="westconn", away_name="Western Connecticut State", rec=None)
        got, dom = self._scores(f"scorestest.html?f=&today={d}&boardjson={self._as_data(board)}&feedall=nofeed.json#scores")
        row = next(r for r in got["first"]["rows"] if r["key"] == f"{d}-{g['home_id']}-westconn")
        self.assertTrue(row["teams"].startswith("Western Connecticut State"), row)
        self.assertNotIn("Westconn", got["first"]["d3"])
        self.assertEqual(got["errors"], [])

    def test_scores_without_a_scoreboard_follow_the_games_live(self):
        # no scoreboard: a followed team's game is still followed live from its own feed (its record's folder), and
        # once over it says Final with a Recap, never a start time and Win chances
        import json
        from urllib.parse import quote
        day = "2026-12-04"
        with open(os.path.join(SITE, "data", "teams", "williams.json")) as f:
            g = next((x for x in json.load(f)["games"] if x["date"] == day and x.get("folder")), None)
        if not g:
            self.skipTest("Williams has no game with live stats on the frozen day")
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            names = {t["slug"]: t["team"] for t in json.load(f)["teams"]}
        feed = quote(f"testfeed.json?date={day}&home={names[g['home']]}&away={names[g['away']]}", safe="")
        page = f"scorestest.html?f=williams&today={day}&fail=1&feedall={feed}"
        got, dom = self._scores(page + "#scores")
        row = next(r for r in got["first"]["rows"] if r["key"] == g["id"])
        self.assertEqual((row["when"], row["button"].split(" ·")[0]), ("Live 2nd · 10:00 left", "Watch"), row)
        done = {"Game": {"IsComplete": True, "Period": 3}}
        got, dom = self._scores(page + f"&feedpatch={self._as_data(done)}#scores")
        row = next(r for r in got["first"]["rows"] if r["key"] == g["id"])
        self.assertEqual((row["when"], row["button"].split(" ·")[0]), ("Final", "Recap"), row)
        self.assertEqual(got["errors"], [])

    def test_my_teams_folds_a_lone_game_into_its_card(self):
        # a followed team whose Tonight panel would hold only its own game: no panel repeating the card, but the
        # game's results folded into the card; a statistically clear smaller game ("sure" in the data) brings
        # the panel back, marked Smaller effect and not added in
        import base64
        import json
        day = "2026-12-04"
        with open(os.path.join(SITE, "data", "matters", "williams.json")) as f:
            M = json.load(f)
        main, extra = self._around_games(M, day, ["field"])
        if self._panel_shown(main, extra):
            self.skipTest("Williams has more than its own game tonight in the frozen data")
        page = f"scorestest.html?f=williams&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json"
        got, dom = self._scores(page + "#home")
        A = [a for a in got["others"] if a["team"] == "williams"]
        self.assertTrue(A and A[0]["hidden"], A)
        F = [x for x in got["folds"] if x["team"] == "williams"]
        self.assertTrue(F and not F[0]["hidden"], got["folds"])
        self.assertIn("Tonight's game and Williams's chances, as it stands: NCAA", F[0]["text"])
        self.assertRegex(F[0]["text"], r"Williams wins \d+% likely \d+% NCAA")
        self.assertEqual(dom.count('class="note aroundnote"'), 0, "no explainer for a panel that isn't there")
        # the data's "sure" flag: a clear smaller game makes it a panel again; with every other game unsure, folded
        other = next(x for x in M["soon"] if x["date"] == day and not x["own"])
        for x in M["soon"]:
            x["sure"] = x is other
        mt = base64.b64encode(json.dumps(M).encode()).decode()
        main, extra = self._around_games(M, day, ["field"])
        self.assertTrue(extra, "the mirror agrees the sure game is shown")
        got, dom = self._scores(page + f"&matters=williams:{self._as_data_raw(mt)}#home")
        A = [a for a in got["others"] if a["team"] == "williams"]
        self.assertTrue(A and not A[0]["hidden"], A)
        self.assertEqual((A[0]["games"], A[0]["small"]), (2, 1), A[0]["text"][:300])
        self.assertIn("Smaller effect", A[0]["text"])
        self.assertTrue([x for x in got["folds"] if x["team"] == "williams"][0]["hidden"])
        for x in M["soon"]:
            x["sure"] = False
        mt = base64.b64encode(json.dumps(M).encode()).decode()
        got, dom = self._scores(page + f"&matters=williams:{self._as_data_raw(mt)}#home")
        self.assertTrue([a for a in got["others"] if a["team"] == "williams"][0]["hidden"])
        self.assertEqual(got["errors"], [])

    def test_scores_a_game_long_past_its_start_isnt_still_to_start(self):
        # nothing heard of a game hours after its start (no live stats, no final yet): never its start time and
        # Win chances, as if it were still to come
        import json
        day = "2026-12-04"
        board = json.loads(test_board(day))
        g = board["games"][0]
        g.update(start="2026-12-04T12:00:00Z", time="7:00 AM", folder=None, link="")       # 7 AM: 5 hours before the frozen noon
        got, dom = self._scores(f"scorestest.html?f=&boardjson={self._as_data(board)}&feedall=nofeed.json#scores")
        row = next(r for r in got["first"]["rows"] if r["key"] == f"{day}-{g['home_id']}-{g['away_id']}")
        self.assertEqual((row["when"], row["button"].split(" ·")[0]), ("No score yet", "Game page"), row)
        self.assertEqual(got["errors"], [])

    def test_my_teams_folds_the_main_teams_lone_game_into_where_it_stands(self):
        # the build team as the main team, its own game alone tonight: its results under its tiles, no panel
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        focus = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))
        M = (S.get("ncaa") or {}).get("what_matters") or {}
        day = next((x["date"] for x in M.get("soon") or [] if x["own"] and self._around_games(M, x["date"], ["field", "top2"])[0]), None)
        if not day:
            self.skipTest("no game of the build team's in the next days")
        got, dom = self._scores(f"scorestest.html?f={focus}&today={day}&board=testboard.json%3Fdate%3D{day}&feedall=nofeed.json&ownonly=1#home")
        self.assertTrue(got["around"] and got["around"]["hidden"], got["around"])
        F = [x for x in got["folds"] if x["team"] == "main"]
        self.assertTrue(F and not F[0]["hidden"], got["folds"])
        self.assertRegex(F[0]["text"], r"Tonight's game and .+'s chances, as it stands: NCAA (<1|>99|\d+)% · top 2 (<1|>99|\d+)%")
        self.assertEqual(got["errors"], [])

    @staticmethod
    def _as_data_raw(b64):
        from urllib.parse import quote
        return quote(b64, safe="")

    def test_my_teams_read_out_a_followed_teams_goal(self):
        # a followed team that isn't the build team: a goal in its game is read out for screen readers on My teams
        # (from its side, with the scorer), as the build team's live card does
        import json
        from urllib.parse import quote
        day = "2026-12-04"
        with open(os.path.join(SITE, "data", "teams", "williams.json")) as f:
            g = next((x for x in json.load(f)["games"] if x["date"] == day and x.get("folder")), None)
        if not g:
            self.skipTest("Williams has no game with live stats on the frozen day")
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            names = {t["slug"]: t["team"] for t in json.load(f)["teams"]}
        feed = quote(f"testfeed.json?date={day}&home={names[g['home']]}&away={names[g['away']]}", safe="")
        got, dom = self._scores(f"scorestest.html?f=williams&today={day}&board=testboard.json%3Fdate%3D{day}&feedall={feed}&act=goal#home")
        scorer = names[g["home"]] + " goal, scored by "
        self.assertTrue([x for x in got["said"] if scorer in x], got["said"])
        self.assertEqual(len([x for x in got["said"] if scorer in x]), 1, "said once")
        self.assertEqual(got["errors"], [])

    # ---- data ----
    def _site_copy(self, edit):
        """A copy of the built site with some data files changed by edit(root), served on its own port for the
        rest of the test. Returns a render function for that copy (same arguments as render)."""
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        root = os.path.join(tmp, "site")
        shutil.copytree(SITE, root)
        edit(root)
        httpd = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=root))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]

        def render(page):
            r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                                "--virtual-time-budget=8000", "--window-size=390,844", "--dump-dom",
                                f"http://localhost:{port}/{page}"], capture_output=True, text=True, timeout=60)
            return r.stdout
        return render

    @staticmethod
    def _rows(dom, section):
        """[[cell text, ...], ...] of the first table in the section with this id."""
        import html as _h
        m = re.search(r'id="%s".*?<tbody>(.*?)</tbody>' % section, dom, re.S)
        if not m:
            return []
        txt = lambda c: _h.unescape(re.sub(r"<[^>]+>", "", c)).strip()
        return [[txt(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)] for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", dom[m.start(1):m.end(1)], re.S)]

    def test_points_with_an_unknown_shootout_are_marked_provisional(self):
        # a conference table (and its race) never prints split shootout points as fact: "9.5*" and a note; a total
        # with no unknown shootout has no mark. The race lists teams by points so far, like the table.
        import json

        def edit(root):
            p = os.path.join(root, "data", "conferences", "cne.json")
            with open(p) as f:
                C = json.load(f)
            C["table"][0]["pts"], C["table"][0]["so_unknown"] = 9.5, 1
            C["table"][1]["pts"], C["table"][1]["so_unknown"] = 8.5, 1
            for r in C["table"][2:]:                                     # only these two are provisional, whatever the data
                r.pop("so_unknown", None)
            # rows 3 and 4 tied on points, the lower one projected higher: the race keeps the table's order for them
            C["table"][3]["pts"] = C["table"][2]["pts"] = min(C["table"][2]["pts"], 8)
            tied = C["table"][3]["id"]
            if C.get("race") and C["race"].get("teams"):
                C["race"]["teams"] = C["race"]["teams"][::-1]          # projected order differs from points order
                for t in C["race"]["teams"]:
                    if t["id"] == tied:
                        t["proj_points"] = 99
            with open(p, "w") as f:
                json.dump(C, f)
        render = self._site_copy(edit)
        dom = render("routes.html#standings/cne")
        rows = self._rows(dom, "conftable")
        self.assertTrue(rows, "no CNE table")
        self.assertEqual(rows[0][2], "9.5* (provisional)")
        self.assertEqual(rows[1][2], "8.5* (provisional)")
        self.assertTrue(all("*" not in r[2] for r in rows[2:]), rows)
        self.assertIn("isn't known yet, so its points are split evenly", dom)
        race = self._rows(dom, "confrace")
        if race:
            pts = [float(r[1].split("*")[0]) for r in race if r[1] not in ("–", "")]
            self.assertEqual(pts, sorted(pts, reverse=True), race)
            self.assertIn("In order of points so far (tied teams in table order)", dom)
            names = [r[0] for r in race]
            self.assertLess(names.index(rows[2][0]), names.index(rows[3][0]), (rows[2][0], rows[3][0], names))

    def test_record_only_conferences_show_their_rules(self):
        # the Little East keeps no points system, but its title is an NCAA automatic bid from 2026-27 and its
        # tournament format is worked out from its first tournament: the page says both, with how each is known
        # and its sources (the conference file as the next build writes it: fixtures/site)
        import shutil as _sh

        def edit(root):
            _sh.copy(os.path.join(HERE, "fixtures", "site", "data", "conferences", "lec.json"),
                     os.path.join(root, "data", "conferences", "lec.json"))
        render = self._site_copy(edit)
        dom = render("routes.html#standings/lec")
        self.assertIn("LEC table", dom)
        self.assertIn("points system isn't recorded here", dom)
        self.assertRegex(dom, r'<li class="pill">Points not recorded</li>\s*<li class="pill">Format inferred</li>')
        self.assertIn("LEC rules", dom)
        self.assertRegex(dom, r'(?s)data-rule="automatic_bid" data-status="sourced">.*?automatic NCAA bid.*?'
                              r'href="https://ncaaorg\.s3\.amazonaws\.com/[^"]*2026-27D3WIH_CoachConnectReport\.pdf"')
        self.assertRegex(dom, r'(?s)data-rule="format" data-status="inferred">.*?href="https://littleeast\.com/')
        self.assertNotIn("LEC race", dom)

    def test_the_build_teams_race_is_in_points_order(self):
        # the SUNYAC race (season.json standings, sorted by projection) is listed by points so far
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        own = ((S.get("focus") or {}).get("conference") or "").lower()
        if not (own and S.get("standings")):
            self.skipTest("no build-team race in the site")
        dom = self.render(f"routes.html?f=cortland&waitfor=%23race%20.labels%20.pill#standings/{own}")
        rows = self._rows(dom, "race")
        pts = [int(r[2]) for r in rows]
        self.assertEqual(len(rows), len(S["standings"]["table"]))
        self.assertEqual(pts, sorted(pts, reverse=True), rows)
        self.assertIn("in order of points so far", dom)

    def test_ncaa_first_teams_out_are_in_the_table(self):
        # every team the bracket's "first teams out" line names has a row in the table under it, and the seeding
        # says it comes from projected NPI (each seed's given in the legend)
        import json

        def edit(root):
            p = os.path.join(root, "data", "season.json")
            with open(p) as f:
                S = json.load(f)
            N = S["ncaa"]
            low = [r["team"] for r in N["table"] if r["field"] < 0.01][-2:]      # two long shots, far down the table
            N["bracket"]["first_out"] = N["bracket"]["first_out"][:2] + low
            with open(p, "w") as f:
                json.dump(S, f)
            self._low = low
        render = self._site_copy(edit)
        dom = render("routes.html#standings/ncaa")
        m = re.search(r"First teams out \(in the table below\): ([^<]*)\.</p>", dom)
        self.assertTrue(m, "no first-teams-out line")
        named = [x.strip() for x in m.group(1).split(",")]
        self.assertEqual(len(named), 4)
        rows = self._rows(dom, "ncaa")
        shown = [re.sub(r"\s+[A-Z]{2,}$", "", r[0]).strip() for r in rows]
        for t in named:
            self.assertTrue(any(s.startswith(t) for s in shown), (t, shown))
        self.assertIn("Seeds come from projected NPI", dom)
        with open(os.path.join(SITE, "data", "season.json")) as f:
            top = json.load(f)["ncaa"]["bracket"]["seeds"][0]
        self.assertRegex(dom, r"\(1 [^,<]+ %.1f," % top["npi"])                # the top seed with its projected NPI

    def test_schedule_gaps_and_a_closed_program_are_said(self):
        # MASCAC games between schools whose sites can't be read aren't in the schedule: the conference page says how
        # many, the NCAA table shows no automatic-bid chance for its teams ("–", never "0%"), with the reason under it;
        # Anna Maria, closed in 2026, is listed apart with its source instead of a 0-0-0 row
        import json
        gap = {"missing": 23, "games": 45, "exact": True, "withheld": True, "teams": {"salem-st": 8},
               "text": "23 of the 45 MASCAC regular-season games aren't in our schedule: they're between schools whose sites "
                       "can't be read automatically (Salem State). With that many missing, automatic-bid chances aren't shown for the MASCAC."}
        closed = {"id": "anna-maria", "text": "Anna Maria College closed at the end of its spring 2026 semester, so its women's "
                  "hockey team has no 2026-27 season.", "source": "https://thehockeynews.com/womens/college/x"}

        def edit(root):
            p = os.path.join(root, "data", "conferences", "mascac.json")
            with open(p) as f:
                C = json.load(f)
            C["table"] = [r for r in C["table"] if r["id"] != "anna-maria"]
            C["members"] = [m for m in C["members"] if m != "anna-maria"]
            C.update(schedule_gap=gap, not_playing=[closed])
            with open(p, "w") as f:
                json.dump(C, f)
            p = os.path.join(root, "data", "season.json")
            with open(p) as f:
                S = json.load(f)
            N = S["ncaa"]
            masc = [r for r in N["table"] if r["conf"] == "MASCAC"]
            for r in masc:
                r["aq"] = None
            masc[0]["field"] = max(masc[0]["field"], 0.2)          # so it's in the table shown
            N["table"].remove(masc[0])
            N["table"].insert(0, masc[0])
            N["schedule_gaps"] = {"MASCAC": dict(gap, teams={"Salem St": {"missing": 8, "text": "x"}})}
            with open(p, "w") as f:
                json.dump(S, f)
            self._masc = masc[0]["team"]
        render = self._site_copy(edit)
        dom = html.unescape(render("routes.html#standings/mascac"))
        self.assertIn(gap["text"], dom)
        self.assertIn(closed["text"], dom)
        self.assertIn('href="https://thehockeynews.com/womens/college/x"', dom)
        self.assertNotIn("Anna Maria</a></td><td>0-0-0", dom)
        dom = render("routes.html#standings/ncaa")
        self.assertIn(gap["text"], html.unescape(dom))
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            name = json.load(f).get("display", {}).get(self._masc, self._masc)
        row = next(r for r in self._rows(dom, "ncaa") if r[0].startswith(name))
        self.assertEqual(row[3], "–", row)                                    # auto bid: withheld, not 0%

    # ---- neutral ----
    # First open, team neutrality, going back, many teams and the address move, appearance, update reloads (app.js,
    # hub.js, teams.js, more.js, alerts.js, store.js, look.js), on test_neutral_screen.js's page (/neutraltest.html).
    def _neutral(self, page, size=(390, 844), budget=8000, profile=None, frame=None):
        """What test_neutral_screen.js saw on page (a "neutraltest.html..." address), and the page itself.
        frame=(w, h): the page in a frame that size (headless Chrome's window is never narrower than 500 px)."""
        import json
        TEST_PAGES.setdefault("/neutraltest.html", (FIRST_SCRIPT, "test_neutral_screen.js"))
        TEST_SCRIPTS.add("test_neutral_screen.js")
        keep = [f"--user-data-dir={profile}"] if profile else []
        if frame:                  # the page in a frame that size, inside the same address (test_neutral_screen.js)
            page = page.replace("neutraltest.html?", f"neutraltest.html?frame={frame[0]}x{frame[1]}&", 1)
            size = (max(600, frame[0] + 20), frame[1] + 200)
        url = f"http://localhost:{self.port}/{page}"
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", *keep,
                            f"--virtual-time-budget={budget}", f"--window-size={size[0]},{size[1]}", "--dump-dom",
                            url], capture_output=True, text=True, timeout=180)
        m = re.search(r'<pre id="neutralresult">(.*?)</pre>', r.stdout, re.S)
        self.assertTrue(m, f"{page}: the neutral test didn't finish")
        return json.loads(html.unescape(m.group(1))), r.stdout

    def _build(self):
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        return S, re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))

    def test_neutral_first_open_is_todays_list_not_one_teams_card(self):
        # a phone that follows nobody, on a day the build team plays: the Follow prompt, then straight away the
        # list of today's games with the build team's game as an ordinary row (no big card for one team), and
        # the first row on the first screen of a 375-px phone
        S, team = self._build()
        nxt = next((g for g in S["games"] if not g.get("final") and not g.get("tbd") and g.get("status") != "postponed"), None)
        if not nxt:
            self.skipTest("no game left on the schedule")
        day = nxt["date"]
        got, dom = self._neutral(f"neutraltest.html?f=&today={day}&board=testboard.json%3Fdate%3D{day}&act=layout", frame=(375, 667))
        self.assertEqual(got["errors"], [])
        self.assertEqual((got["vw"], got["vh"]), (375, 667))
        self.assertIsNone(got["live"], "a first open shows no big card for the build team's game")
        self.assertEqual(got["order"][:2], ["followprompt", "d3"], got["order"])
        self.assertLess(got["prompt"], got["list"])
        self.assertIsNotNone(got["rowBottom"], "no games listed")
        self.assertLessEqual(got["rowBottom"], got["vh"] - 64, "the first game row isn't on the first screen (above the tab bar)")
        got2, dom = self._neutral(f"neutraltest.html?f=&today={day}&board=testboard.json%3Fdate%3D{day}&act=layout")
        self.assertNotIn('id="live"', dom)
        self.assertRegex(dom, rf'data-game="{day}-[a-z0-9-]*{team}')        # its game: a row like any other
        # the old front page's address (a goal-alert tap) still opens on the build team's card
        got, dom = self._neutral(f"neutraltest.html?f=&today={day}&board=testboard.json%3Fdate%3D{day}&act=layout#today", frame=(375, 667))
        self.assertIsNotNone(got["live"])
        self.assertEqual(got["errors"], [])

    def test_neutral_what_matters_by_address_asks_which_team(self):
        # following nobody, #standings/matters (an old link, a saved page) never opens on one team's page
        got, dom = self.route_result("routes.html#standings/matters")
        self.assertNotIn("What matters for", dom)
        self.assertRegex(dom, r'(?s)id="mattersprompt".*?data-picker')
        self.assertEqual(got["tab"], "standings")
        self.assertEqual(got["errors"], [])
        # a saved What matters, following nobody: the general NCAA picture
        got, dom = self.route_result("routes.html?seed=sub:standings=matters#standings")
        self.assertNotIn("What matters for", dom)
        self.assertIn("NCAA tournament", dom)
        # following a team: its own What matters, as before
        got, dom = self.route_result("routes.html?f=williams#standings/matters")
        self.assertNotIn('id="mattersprompt"', dom)
        self.assertEqual(got["errors"], [])

    def test_neutral_back_goes_back_and_keeps_the_tab(self):
        import json
        # Standings, then a team's page: Standings stays lit, Back says Standings and goes back (no new entry)
        got, dom = self._neutral("neutraltest.html?f=&act=nav:%23standings,%23t/williams")
        self.assertEqual(got["steps"][1]["tab"], "standings", got["steps"])
        self.assertEqual(got["steps"][1]["back"]["text"], "← Standings", got)
        self.assertEqual(got["landed"], "#standings")
        self.assertEqual(got["grew"], 2, "Back added a history entry instead of going back")
        self.assertEqual(got["errors"], [])
        # Standings, then a game: the same (the game page draws its own back link)
        with open(os.path.join(SITE, "data", "teams", "williams.json")) as f:
            wg = next(g for g in json.load(f)["games"] if g.get("final"))
        got, dom = self._neutral(f"neutraltest.html?f=&act=nav:%23standings,%23g/{wg['id']}")
        self.assertEqual(got["steps"][1]["tab"], "standings", got["steps"])
        self.assertEqual(got["steps"][1]["back"]["text"], "← Standings", got)
        self.assertEqual(got["landed"], "#standings")
        self.assertEqual(got["errors"], [])
        # a team page opened cold (a shared link): its own address, Teams lit
        got, dom = self.route_result("routes.html#t/williams")
        self.assertRegex(dom, r'<a class="back" href="#teams">← All teams</a>')
        self.assertEqual(got["tab"], "teams")
        # the header's search is the only magnifier: the Teams tab has its own icon
        self.assertNotRegex(dom, r'data-tab="teams"><svg[^>]*><circle cx="11" cy="11" r="6.5"')

    def test_neutral_appearance_setting(self):
        import tempfile
        with tempfile.TemporaryDirectory() as prof:
            got, dom = self._neutral("neutraltest.html?f=&act=theme:dark", profile=prof)
            self.assertTrue(got["found"])
            self.assertIsNone(got["before"]["attr"])
            self.assertEqual(got["after"]["attr"], "dark")
            self.assertEqual(got["after"]["metas"], ["#114148", "#114148"], "the phone's top bar follows the choice")
            dark_bg = got["after"]["bg"]
            self.assertEqual(got["checked"], ["dark"])
            self.assertEqual(got["stored"], '"dark"')
            self.assertTrue(got["alertsLink"], "Settings leads to the alerts page")
            self.assertEqual(got["errors"], [])
            # the next visit is dark before anything draws (look.js, in <head>)
            dom = self.render("#scores", profile=prof)
            self.assertRegex(dom, r'<html[^>]*data-theme="dark"')
            self.assertRegex(dom, r'<meta name="theme-color" content="#114148" media="\(prefers-color-scheme: light\)"')
            # light, then the phone's own setting again
            got, dom = self._neutral("neutraltest.html?act=theme:light", profile=prof)
            self.assertEqual((got["after"]["attr"], got["after"]["metas"]), ("light", ["#0B3B40", "#0B3B40"]))
            self.assertNotEqual(got["after"]["bg"], dark_bg, "the page looks the same in light and dark")
            got, dom = self._neutral("neutraltest.html?act=theme:system", profile=prof)
            self.assertEqual((got["after"]["attr"], got["after"]["metas"], got["stored"]), (None, ["#0B3B40", "#114148"], '"system"'))
            self.assertEqual(got["errors"], [])
            # a chosen "Same as this phone" stays, whatever appearance a link with teams brings
            got, dom = self._neutral("neutraltest.html?act=none#import=1;f=williams;t=dark", profile=prof)
            self.assertNotRegex(dom, r'<html[^>]*data-theme=')
            self.assertEqual(got["follows"], ["williams"])

    def test_neutral_a_link_brings_teams_once(self):
        # the address move's handoff (and moving to another phone): #import=<code> follows the teams in it and the
        # player picked, once; a phone that follows teams already keeps them first
        import tempfile
        S, team = self._build()
        num = sorted(S["players"], key=lambda n: (len(n), n))[-1]
        code = f"1;f=williams,{team};p={team}:{S['season']}:{num}"
        with tempfile.TemporaryDirectory() as prof:
            got, dom = self._neutral(f"neutraltest.html?f=norwich#import={code}", profile=prof)
            self.assertEqual(got["hash"], "#home")
            self.assertEqual(got["follows"], ["norwich", "williams", team])
            self.assertEqual(got["note"], f"Added from your link: Williams, {S['team']}.")
            self.assertEqual(got["errors"], [])
            # once: opened again after unfollowing Williams, it stays unfollowed
            got, dom = self._neutral(f"neutraltest.html?f=norwich,{team}#import={code}", profile=prof)
            self.assertEqual(got["follows"], ["norwich", team])
            self.assertEqual(got["note"], "")
            # the player came along: the team's players page shows that pick
            dom = self.render(f"#t/{team}/players", profile=prof)
            self.assertRegex(dom, rf'aria-selected="true" data-num="{num}"')
        # the old address's banner links to the new one with this phone's teams in it
        got, dom = self._neutral(f"neutraltest.html?f={team},williams&moved=https%3A%2F%2Fexample.org%2Fnew%2F&act=moved")
        self.assertIsNotNone(got["moved"])
        self.assertIn("This app has a new address", got["moved"]["text"])
        self.assertTrue(got["moved"]["href"].startswith(f"https://example.org/new/#import=1%3Bf%3D{team}%2Cwilliams"), got["moved"]["href"])
        self.assertEqual(got["errors"], [])

    def test_neutral_an_update_waits_for_any_followed_teams_game(self):
        # a new version while a game of a team this phone follows is on: the page offers the update instead of
        # reloading (any followed team, not only the build team); with no followed game on, it reloads
        import base64
        import datetime
        import json
        from urllib.parse import quote
        S, team = self._build()
        # a day the build team doesn't play (its own live card can't be what holds the reload); the game's start is
        # half an hour ago by the real clock, which the update check reads
        days = {g["date"] for g in S["games"]}
        day = next(d for d in (str(datetime.date(2026, 12, 1) + datetime.timedelta(n)) for n in range(400)) if d not in days)
        start = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        board = {"date": day, "games": [{"id": 1, "start": start, "time": "", "home": "Williams", "away": "Middlebury", "home_team": "Williams",
                                         "away_team": "Middlebury", "home_id": "williams", "away_id": "middlebury", "folder": None}]}
        b = quote("data:application/json;base64," + base64.b64encode(json.dumps(board).encode()).decode(), safe="")
        page = f"neutraltest.html?today={day}&board={b}&newv=next-version&wait=125000"
        got, dom = self._neutral(page + "&f=williams#scores", budget=450000)
        from urllib.parse import parse_qs
        v = lambda got: parse_qs(got["search"].lstrip("?")).get("v")
        self.assertTrue(got["updbar"], "no 'New version ready' offer")
        self.assertIsNone(v(got), "it reloaded during the followed team's game")
        self.assertEqual(got["errors"], [])
        got, dom = self._neutral(page + "&f=norwich#scores", budget=450000)
        self.assertEqual(v(got), ["next-version"], "with no followed game on, the new version loads by itself")
        # the same game already final on the scoreboard holds nothing; and after midnight the scoreboard can be dated
        # the day before, with today's games as its "next" list: the game there still holds the reload
        enc = lambda B: quote("data:application/json;base64," + base64.b64encode(json.dumps(B).encode()).decode(), safe="")
        done = json.loads(json.dumps(board))
        done["games"][0]["final"] = {"home": 3, "away": 1}
        got, dom = self._neutral(f"neutraltest.html?today={day}&board={enc(done)}&newv=next-version&wait=125000&f=williams#scores", budget=450000)
        self.assertEqual(v(got), ["next-version"], "a finished game held the update")
        prev = str(datetime.date.fromisoformat(day) - datetime.timedelta(days=1))
        got, dom = self._neutral(f"neutraltest.html?today={day}&board={enc({'date': prev, 'games': [], 'next': board})}&newv=next-version&wait=125000&f=williams#scores", budget=450000)
        self.assertTrue(got["updbar"], "today's game in the scoreboard's next list didn't hold the update")
        self.assertIsNone(v(got))

    def test_neutral_team_picker_is_a_to_z_and_says_what_the_app_is(self):
        import json
        got, dom = self._neutral("neutraltest.html?f=&act=picker#scores")
        self.assertRegex(got["what"], r"follows Division III women's hockey: live scores")
        self.assertEqual(got["names"], sorted(got["names"], key=str.lower), "the picker isn't A to Z")
        self.assertTrue(all(re.fullmatch(r"[A-Z]", g) for g in got["groups"]), got["groups"])
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            T = json.load(f)
        self.assertEqual(len(got["names"]), len(T["teams"]))
        names = T.get("conference_names") or {}
        if names:          # spelled out where the data has them
            self.assertTrue(any(v in c for c in got["confs"] for v in names.values()))
        self.assertEqual(got["errors"], [])

    def test_neutral_model_record_says_what_it_covers(self):
        S, team = self._build()
        if not any(g.get("final") and g.get("preThen") for g in S["games"]):
            self.skipTest("no graded games yet")
        # following nobody: every team's record first; the one team graded game by game is folded and named as such
        dom = self.render("#more/record")
        sc = re.search(r'id="scorecard"[^>]*>(.*?)</section>', dom, re.S).group(1)
        self.assertRegex(sc, r"all teams")
        self.assertRegex(sc, rf"<details[^>]*><summary>One team graded game by game: {S['team']}, \d+ games?</summary>")
        self.assertLess(sc.index("Every team's games count here"), sc.index("<details"))
        # its own phone: its games first, as always
        dom = self.render(f"routes.html?f={team}#more/record")
        sc = re.search(r'id="scorecard"[^>]*>(.*?)</section>', dom, re.S).group(1)
        self.assertNotIn("One team graded game by game", sc)
        self.assertRegex(sc, rf"{S['team']} · \d+ games?")

    def test_neutral_more_sections_fit_a_small_phone(self):
        # More's section links (Accuracy, Ratings, About, Settings) all show on a 320- and a 375-px phone: Settings
        # (the way to Appearance and to the alerts page) is never scrolled out of sight
        for w in (320, 375):
            got, dom = self._neutral("neutraltest.html?act=segs#more/settings", frame=(w, 700))
            self.assertTrue(got["segs"] and got["segs"]["fits"], (w, got["segs"]))
            self.assertEqual([x[0] for x in got["segs"]["items"]][-1], "Settings")

    def test_neutral_no_developer_words_in_my_copy(self):
        # what people read in these files: no tools or places only the builder knows, US spelling
        for js in ("app.js", "hub.js", "teams.js", "more.js", "alerts.js"):
            with open(os.path.join(HERE, "web", js)) as f:
                src = "\n".join(l for l in f.read().splitlines() if not l.lstrip().startswith("//"))
            for bad in (r"\bthe Mac\b", r"\bfavourite", r"\bcolour", r"\bbehaviour", r"\bcentre\b", r"\btagged\b"):
                self.assertNotRegex(src, bad, f"{js}: {bad}")

    def _neutral_copy(self, edit):
        """A copy of the built site with some data files changed by edit(root), on its own port: (port, root)."""
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        root = os.path.join(tmp, "site")
        shutil.copytree(SITE, root)
        edit(root)
        httpd = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=root))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1], root

    def test_neutral_back_leaves_a_team_page_in_one_tap_and_keeps_your_place(self):
        # a team's own sections are one page: Back from any of them names the page before it and goes there
        got, dom = self._neutral("neutraltest.html?f=&act=nav:%23standings,%23t/williams,%23t/williams/players,%23t/williams/stats")
        self.assertEqual([s["back"]["text"] for s in got["steps"][1:]], ["← Standings"] * 3, got["steps"])
        self.assertEqual(got["landed"], "#standings", got)
        self.assertEqual(got["grew"], 4, "Back added a history entry instead of going back")
        self.assertEqual(got["errors"], [])
        # Back lands where you were on the page you left (a long list, scrolled well down)
        got, dom = self._neutral("neutraltest.html?f=&scroll=900&act=nav:%23teams,%23t/williams")
        self.assertGreater(got["scrolledTo"], 600, got)
        self.assertEqual(got["landed"], "#teams")
        self.assertLessEqual(abs(got["scrollBack"] - got["scrolledTo"]), 4, got)
        self.assertEqual(got["errors"], [])

    def test_neutral_a_link_with_unknown_or_cut_off_teams(self):
        # a team id that isn't in the league (a typo, a link cut short in a message) is never followed, never
        # becomes the main team, and the note says so
        got, dom = self._neutral("neutraltest.html?f=#import=1;f=notateam,williams")
        self.assertEqual(got["follows"], ["williams"])
        self.assertEqual(got["note"], "Added from your link: Williams. One team in the link wasn't found; the link may have been cut short.")
        self.assertRegex(dom, r'id="ctx">Williams · ')
        self.assertEqual(got["errors"], [])
        got, dom = self._neutral("neutraltest.html?f=#import=1;f=willi")
        self.assertEqual(got["follows"], [])
        self.assertEqual(got["note"], "Nothing was added from your link. One team in the link wasn't found; the link may have been cut short.")
        # cut off inside a %-escape: the page still opens (My teams), with the teams named before the cut
        got, dom = self._neutral("neutraltest.html?f=#import=1%3Bf%3Dwilliams%2Cmiddlebury%3Bt%3Dda%2")
        self.assertEqual(got["errors"], [])
        self.assertEqual(got["hash"], "#home")
        self.assertEqual(got["follows"], ["williams", "middlebury"])
        self.assertNotIn("Loading the season", dom)
        # a link with no teams in it (from a phone that followed none): no note at all
        got, dom = self._neutral("neutraltest.html?f=#import=1")
        self.assertEqual((got["note"], got["follows"]), ("", []))
        # Settings shows the link to copy or share; a tap on this phone would change nothing
        dom = self.render("routes.html?f=williams#more/settings")
        self.assertRegex(dom, r'<p class="meta" id="teamlink"[^>]*>http://localhost:\d+/routes\.html#import=1%3Bf%3Dwilliams</p>')
        self.assertNotRegex(dom, r'<a[^>]*id="teamlink"')
        self.assertRegex(dom, r'<div class="row"><button type="button" class="followbtn" data-picker')

    def test_neutral_any_teams_player_card_scouting_and_coverage(self):
        import json
        with open(os.path.join(SITE, "data", "teams", "williams.json")) as f:
            W = json.load(f)
        if not W.get("lines") or not (W.get("stats") or {}).get("skaters"):
            self.skipTest("no player lines in the site")
        # any team's player: season totals and a game log from its file's lines (not only the build team's)
        top = W["stats"]["skaters"][0]
        dom = self.render("routes.html#t/williams/players")
        card = re.search(r'id="pcard"[^>]*>(.*?)</section>', dom, re.S)
        self.assertTrue(card, "no player card on another team's page")
        self.assertIn(f"#{top['num']} {top['name'].title()}", html.unescape(card.group(1)))
        rows = self._neutral_rows(card.group(1))
        self.assertEqual(len(rows), top["gp"])
        self.assertEqual([sum(int(r[k]) for r in rows) for k in (1, 2, 3)], [top["g"], top["a"], top["sog"]])
        self.assertRegex(card.group(1), r'<a href="#g/\d{4}-\d\d-\d\d-')
        goalie = W["stats"]["goalies"][0]
        dom = self.render(f"routes.html#t/williams/players/{goalie['num']}")
        card = re.search(r'id="pcard"[^>]*>(.*?)</section>', dom, re.S).group(1)
        rows = self._neutral_rows(card)
        self.assertEqual((sum(int(r[1]) for r in rows), sum(int(r[2]) for r in rows)), (goalie["saves"], goalie["ga"]))
        # how much of the season the box scores cover: "N of M games"
        self.assertIn(f"From {self._neutral_cover(W)}' box scores", html.unescape(self.render("routes.html#t/williams/stats")))
        # the next game's opponent scouted from its own file, for any matchup
        nxt = next((g for g in W["games"] if not g.get("final")), None)
        if nxt:
            opp = nxt["away"] if nxt["home"] == "williams" else nxt["home"]
            with open(os.path.join(SITE, "data", "teams", f"{opp}.json")) as f:
                O = json.load(f)
            if (O.get("stats") or {}).get("gp"):
                dom = self.render(f"routes.html?today={nxt['date']}#t/williams/schedule")
                sc = re.search(r'id="hubscout"[^>]*>(.*?)</section>', dom, re.S)
                self.assertTrue(sc, "no scouting card for the next opponent")
                self.assertIn(f"Scouting {O['name']}", html.unescape(sc.group(1)))
                self.assertIn(f"From {self._neutral_cover(O)}' box scores.", html.unescape(sc.group(1)))
                self.assertNotRegex(sc.group(1), r"#\d+ [A-Z]\. [A-Z]{3,}", "names in capitals")
        # a school without live stats says so on its schedule
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            dark = [t["slug"] for t in json.load(f)["teams"] if t.get("live_stats") is False]
        if dark:
            self.assertIn("home games can't be followed live here (we found no live stats we can read on the school's site), so they show the final score.", html.unescape(self.render(f"routes.html#t/{dark[0]}/schedule")))
        self.assertNotIn('id="nolive"', self.render("routes.html#t/williams/schedule"))

    @staticmethod
    def _neutral_rows(section):
        txt = lambda c: html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
        body = re.search(r"<tbody>(.*?)</tbody>", section, re.S)
        return [[txt(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)] for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body.group(1) if body else "", re.S)]

    def test_neutral_a_team_pages_table_marks_provisional_points(self):
        # a team page's conference table, like the conference's own page: points that split a shootout whose winner
        # isn't known yet are marked "9.5*" with the note, never printed as the sourced total
        import json
        pick = {}

        def edit(root):
            for path in sorted(os.listdir(os.path.join(root, "data", "teams"))):
                p = os.path.join(root, "data", "teams", path)
                with open(p) as f:
                    T = json.load(f)
                rows = T.get("conference") or []
                if len(rows) >= 3 and all(isinstance(r.get("pts"), (int, float)) for r in rows):
                    rows[0]["pts"], rows[0]["so_unknown"] = rows[0]["pts"] + 0.5, 1
                    with open(p, "w") as f:
                        json.dump(T, f)
                    pick["id"] = T["slug"]
                    return
        port, root = self._neutral_copy(edit)
        if not pick:
            self.skipTest("no team with a points table")
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--virtual-time-budget=8000",
                            "--window-size=390,844", "--dump-dom", f"http://localhost:{port}/#t/{pick['id']}/race"],
                           capture_output=True, text=True, timeout=60)
        table = re.search(r'id="conftable"[^>]*>(.*?)</section>', r.stdout, re.S)
        self.assertTrue(table, "no conference table")
        rows = self._neutral_rows(table.group(1))
        self.assertTrue(rows[0][2].endswith("* (provisional)"), rows)
        self.assertTrue(all("*" not in x[2] for x in rows[1:]), rows)
        self.assertIn("isn't known yet, so its points are split evenly", table.group(1))

    def test_neutral_a_team_pages_game_today_after_midnight(self):
        # after midnight the scoreboard file can still be the day before's, with today's games as its "next" list:
        # a team page's game-day card still finds today's game there (its live-stats folder) and shows it live
        import base64
        import json
        from urllib.parse import quote
        with open(os.path.join(SITE, "data", "teams", "williams.json")) as f:
            g = next((x for x in json.load(f)["games"] if not x.get("final") and x["home"] == "williams"), None)
        if not g:
            self.skipTest("no home game left")
        day = g["date"]

        def edit(root):                    # the team file doesn't know the game's folder: only the scoreboard does
            p = os.path.join(root, "data", "teams", "williams.json")
            with open(p) as f:
                T = json.load(f)
            for x in T["games"]:
                if x["id"] == g["id"]:
                    x["folder"] = None
            with open(p, "w") as f:
                json.dump(T, f)
        port, root = self._neutral_copy(edit)
        today = json.loads(test_board(day, root))
        for b in today["games"]:
            if b["home_id"] == "williams":
                b["folder"] = "testfolder"
        prev = (__import__("datetime").date.fromisoformat(day) - __import__("datetime").timedelta(days=1)).isoformat()
        board = {"date": prev, "games": [], "next": today}
        bq = quote("data:application/json;base64," + base64.b64encode(json.dumps(board).encode()).decode(), safe="")
        with open(os.path.join(root, "data", "teams.json")) as f:
            names = {t["slug"]: t["team"] for t in json.load(f)["teams"]}
        feed = quote(f"testfeed.json?date={day}&home={names[g['home']]}&away={names[g['away']]}", safe="")
        page = f"neutraltest.html?f=&today={day}&board={bq}&feedurl={feed}&wait=3000#t/williams/schedule"
        TEST_PAGES.setdefault("/neutraltest.html", (FIRST_SCRIPT, "test_neutral_screen.js"))
        TEST_SCRIPTS.add("test_neutral_screen.js")
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--virtual-time-budget=15000",
                            "--window-size=390,844", "--dump-dom", f"http://localhost:{port}/{page}"],
                           capture_output=True, text=True, timeout=120)
        card = re.search(r'id="hubnext"[^>]*>(.*?)</section>', r.stdout, re.S)
        self.assertTrue(card, "no game-day card")
        self.assertIn("Live now", card.group(1))
        m = re.search(r'<pre id="neutralresult">(.*?)</pre>', r.stdout, re.S)
        self.assertEqual(json.loads(html.unescape(m.group(1)))["errors"], [])


    @staticmethod
    def _neutral_cover(T):
        """What a team page says its box scores cover: every box score counts (lines.games has one each)."""
        b = T["box_scores"]
        have = max(b["have"], len((T.get("lines") or {}).get("games") or []), (T.get("stats") or {}).get("gp") or 0)
        games = max(b["games"], have)
        return f"all {games} games" if have == games else f"{have} of {games} games"

    def _neutral_copy_dom(self, port, page, budget=8000):
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", f"--virtual-time-budget={budget}",
                            "--window-size=390,844", "--dump-dom", f"http://localhost:{port}/{page}"],
                           capture_output=True, text=True, timeout=120)
        return r.stdout

    def test_neutral_box_score_counts_agree_with_the_games_shown(self):
        # a file whose box_scores count only league games (Curry: 3 of 6) beside a 5-game log and GP 5: every
        # note on the page counts all 5 box scores, never a number smaller than the games listed above it
        import json
        with open(os.path.join(SITE, "data", "teams", "curry.json")) as f:
            C = json.load(f)
        if not (C.get("lines") and (C.get("stats") or {}).get("skaters")):
            self.skipTest("no player lines for Curry")
        n, games = len(C["lines"]["games"]), C["box_scores"]["games"]

        def edit(root):
            p = os.path.join(root, "data", "teams", "curry.json")
            with open(p) as f:
                T = json.load(f)
            T["box_scores"]["have"] = n - 2
            with open(p, "w") as f:
                json.dump(T, f)
        port, root = self._neutral_copy(edit)
        want = f"all {games} games" if n == games else f"{n} of {games} games"
        dom = html.unescape(self._neutral_copy_dom(port, "#t/curry/players"))
        card = re.search(r'id="pcard"[^>]*>(.*?)</section>', dom, re.S).group(1)
        self.assertIn(f"Game by game from Curry's box scores ({want}).", card)
        self.assertIn(f"Season totals from Curry's box scores ({want}).", dom)
        self.assertNotIn(f"{n - 2} of {games}", dom)
        dom = html.unescape(self._neutral_copy_dom(port, "#t/curry/stats"))
        self.assertIn(f"From {want}' box scores", dom)

    def test_neutral_no_live_stats_says_so_and_never_offers_to_follow(self):
        # a school with no live stats we can read (live_stats false): its schedule says its home games can't be
        # followed live, and today's home game card (for it and for its opponent) offers the game page, not "Follow
        # the game"; a team not checked yet (live_stats null) says nothing either way
        import json
        with open(os.path.join(SITE, "data", "teams", "curry.json")) as f:
            C = json.load(f)
        g = next((x for x in C["games"] if not x.get("final") and x["home"] == "curry" and not x.get("folder")), None)
        if C.get("live_stats") is not False or not g:
            self.skipTest("Curry has live stats now, or no home game left")
        day = g["date"]
        dom = html.unescape(self.render(f"routes.html?today={day}#t/curry/schedule"))
        self.assertIn("Curry's home games can't be followed live here (we found no live stats we can read on the school's site), so they show the final score.", dom)
        for page in (f"routes.html?today={day}#t/curry/schedule", f"routes.html?today={day}#t/{g['away']}/schedule"):
            card = re.search(r'id="hubnext"[^>]*>(.*?)</section>', html.unescape(self.render(page)), re.S).group(1)
            self.assertNotIn("Follow the game", card, page)
            self.assertIn("No live score for this game: the final score shows here after it ends.", card, page)
            self.assertIn(">Game page</a>", card, page)
        # a school whose live stats were never checked: nothing said, and the game can be followed

        def edit(root):
            for name in ("teams.json", "teams/curry.json"):
                p = os.path.join(root, "data", name)
                with open(p) as f:
                    T = json.load(f)
                for t in T["teams"] if name == "teams.json" else [T]:
                    if t.get("slug") == "curry":
                        t["live_stats"] = None
                with open(p, "w") as f:
                    json.dump(T, f)
        port, root = self._neutral_copy(edit)
        dom = html.unescape(self._neutral_copy_dom(port, f"routes.html?today={day}#t/curry/schedule"))
        self.assertNotIn('id="nolive"', dom)
        self.assertNotIn("No live score for this game", dom)
        self.assertIn("Follow the game", re.search(r'id="hubnext"[^>]*>(.*?)</section>', dom, re.S).group(1))

    def test_neutral_a_cold_start_takes_a_new_version_at_once(self):
        # opened from the phone's saved copy with a newer version out: it loads the new version right away (not
        # at the 2-minute check), except during a followed team's game, when it offers it instead
        import base64
        import datetime
        import json
        from urllib.parse import parse_qs, quote
        S, team = self._build()
        days = {g["date"] for g in S["games"]}
        day = next(d for d in (str(datetime.date(2026, 12, 1) + datetime.timedelta(n)) for n in range(400)) if d not in days)
        start = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        board = {"date": day, "games": [{"id": 1, "start": start, "time": "", "home": "Williams", "away": "Middlebury", "home_team": "Williams",
                                         "away_team": "Middlebury", "home_id": "williams", "away_id": "middlebury", "folder": None}]}
        b = quote("data:application/json;base64," + base64.b64encode(json.dumps(board).encode()).decode(), safe="")
        v = lambda got: parse_qs(got["search"].lstrip("?")).get("v")
        got, dom = self._neutral(f"neutraltest.html?today={day}&board={b}&newv=next-version&f=norwich#scores", budget=15000)
        self.assertEqual(v(got), ["next-version"], "a cold start stayed on the old version")
        self.assertEqual(got["errors"], [])
        got, dom = self._neutral(f"neutraltest.html?today={day}&board={b}&newv=next-version&f=williams#scores", budget=15000)
        self.assertTrue(got["updbar"], "no 'New version ready' offer at the start of a followed team's game")
        self.assertIsNone(v(got), "it reloaded during the followed team's game")

    def test_neutral_grouped_teams_say_only_the_record(self):
        # the Teams list under each conference's heading: a row says the team's record, not the conference again;
        # a search result (no heading) still names the conference
        import json
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        full = (TJ.get("conference_names") or {}).get("NESCAC") or "NESCAC"
        w = next(t for t in TJ["teams"] if t["slug"] == "williams")
        dom = html.unescape(self.render("routes.html#teams"))
        row = re.search(r'<a class="tgo" href="#t/williams"><span><b>.*?</b><small>(.*?)</small>', dom, re.S)
        self.assertTrue(row, "no Williams row")
        self.assertEqual(row.group(1), w["record"])
        self.assertIn(full, dom)                          # as the group's heading

    def test_neutral_player_names_full_where_known(self):
        # a team file with players' full names shows them on the player card, its chips and the lists; without
        # one, the initial and surname ("M. Steinbach"), never in capitals or with a stray leading dot
        import json
        with open(os.path.join(SITE, "data", "teams", "curry.json")) as f:
            C = json.load(f)
        sk = (C.get("stats") or {}).get("skaters") or []
        if not sk or not C.get("lines"):
            self.skipTest("no Curry players")
        top = sk[0]

        def edit(root):
            p = os.path.join(root, "data", "teams", "curry.json")
            with open(p) as f:
                T = json.load(f)
            T["stats"]["skaters"][0]["full"] = "Maya Testname"
            for r in T.get("roster") or []:
                if r.get("num") == top["num"]:
                    r["full"] = "Maya Testname"
            T["stats"]["skaters"][1]["name"] = ". " + T["stats"]["skaters"][1]["name"]
            with open(p, "w") as f:
                json.dump(T, f)
        port, root = self._neutral_copy(edit)
        dom = html.unescape(self._neutral_copy_dom(port, "#t/curry/players"))
        card = re.search(r'id="pcard"[^>]*>(.*?)</section>', dom, re.S).group(1)
        self.assertIn(f"<h3>#{top['num']} Maya Testname</h3>", card)
        roster = re.search(r'id="roster"[^>]*>(.*?)</section>', dom, re.S).group(1)
        self.assertIn(f"#{top['num']} Maya Testname</td>", roster)
        self.assertNotRegex(roster, r"#\d+ \. ", "a stray leading dot")
        self.assertNotRegex(roster, r"#\d+ [A-Z]\. [A-Z]{3,}", "names in capitals")


    # ---- game ----
    # A game's page (game.js, scoremode.js) and the board's layout (app.html, look.css), on test_game_screen.js's
    # page (/gametest.html). Its own server adds a feed that moves on between fetches (gamefeed.json) and a frame
    # page that shows the app at a phone's width below Chrome's smallest window (gameframe.html).
    @classmethod
    def _game_server(cls):
        if getattr(cls, "_gport", None):
            return cls._gport
        import json
        from urllib.parse import parse_qs, urlparse
        TEST_PAGES.setdefault("/gametest.html", (FIRST_SCRIPT, "test_game_screen.js"))
        TEST_SCRIPTS.add("test_game_screen.js")
        asked = {}

        class Game(_Quiet):
            def do_GET(self):
                path, q = self.path.split("?")[0], parse_qs(urlparse(self.path).query)
                one = lambda k, d=None: (q.get(k) or [d])[0]
                if path == "/gamefeed.json":
                    # the test feed (live_feed); &early=N: its first N answers stop at the end of the 1st period
                    # (a goal and a new period come in after); &final=1: the game is over
                    f = json.loads(live_feed(one("date"), one("home"), one("away")))
                    k = one("key", "")
                    asked[k] = asked.get(k, 0) + 1
                    if asked[k] <= int(one("fail", "0")):          # &fail=N: its first N answers are a 404
                        self.send_response(404)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    if asked[k] <= int(one("early", "0")):
                        f["Plays"] = [p for p in f["Plays"] if p.get("Period", 1) <= 1]
                        f["Game"].update(Period=1, ClockSeconds=1150)
                    if one("final"):
                        f["Game"].update(IsComplete=True, Period=3, ClockSeconds=1200)
                    sc = {"HomeTeam": 0, "VisitingTeam": 0}
                    for p in f["Plays"]:
                        if p.get("Type") == "Goal":
                            sc[(p.get("Player") or {}).get("Team") or "HomeTeam"] += 1
                    for side in sc:
                        f["Game"][side]["Score"] = sc[side]
                    body, kind = json.dumps(f).encode(), "application/json"
                elif path == "/gameframe.html":   # the app in a frame of the given size (a 320 px phone)
                    body = ("<!doctype html><body style='margin:0'><iframe id=f style='border:0;display:block' width='%s' height='%s'></iframe><script>"
                            "const f=document.getElementById('f');f.src=new URLSearchParams(location.search).get('u');"
                            "const t=setInterval(()=>{try{const r=f.contentDocument.getElementById('gameresult');if(r){clearInterval(t);"
                            "const p=document.createElement('pre');p.id='gameresult';p.textContent=r.textContent;document.body.appendChild(p)}}catch(e){}},100)"
                            "</script>" % (int(one("w", "320")), int(one("h", "700")))).encode()
                    kind = "text/html"
                else:
                    return super().do_GET()
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(Game, directory=SITE))
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        cls._gport = httpd.server_address[1]
        return cls._gport

    @staticmethod
    def _game_focus():
        """season.json and the build team's id."""
        import json
        with open(os.path.join(SITE, "data", "season.json")) as f:
            S = json.load(f)
        return S, re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", S["team"].lower()))

    def _game(self, page, size=(390, 844), budget=8000):
        """What test_game_screen.js saw on page (a "gametest.html..." or "gameframe.html..." address)."""
        import json
        port = self._game_server()
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                            f"--virtual-time-budget={budget}", f"--window-size={size[0]},{size[1]}", "--dump-dom",
                            f"http://localhost:{port}/{page}"], capture_output=True, text=True, timeout=180)
        m = re.search(r'<pre id="gameresult"[^>]*>(.*?)</pre>', r.stdout, re.S)
        self.assertTrue(m, f"{page}: the game test didn't finish")
        return json.loads(html.unescape(m.group(1)))

    def _two_other_teams_game(self, favored_away=False):
        """An upcoming game of two other teams with win chances and a live-stats folder (the away team the favorite
        if asked), its teams' names as the feed and the app give them."""
        import glob
        import json
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        names = {t["slug"]: t["team"] for t in TJ["teams"]}
        shown = {k: (TJ.get("display") or {}).get(v, v) for k, v in names.items()}
        S, focus = self._game_focus()
        for path in sorted(glob.glob(os.path.join(SITE, "data", "teams", "*.json"))):
            with open(path) as f:
                T = json.load(f)
            for g in T.get("games") or []:
                p = g.get("pre")
                if (g["home"] == T["slug"] and focus not in (g["home"], g["away"]) and not g.get("final") and p and g.get("folder")
                        and g["away"] in names and (not favored_away or p["away"] > p["home"] + 0.3)):
                    return g, names, shown
        self.skipTest("no upcoming game of two other teams with win chances")

    def _feed_q(self, g, names, **extra):
        from urllib.parse import quote, urlencode
        q = urlencode({"date": g["date"], "home": names[g["home"]], "away": names[g["away"]], **extra})
        return quote("gamefeed.json?" + q, safe="")

    def test_game_rows_show_penalties_assists_and_time_left(self):
        # another team's live game: each goal with its assists and strength, each penalty with the player, the
        # infraction and its length (with the power play it gave), every time said as time left in the period
        g, names, shown = self._two_other_teams_game()
        got = self._game(f"gametest.html?f=&today={g['date']}&feedall={self._feed_q(g, names)}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertRegex(got["clock"] or "", r"^2nd · ~?\d+:\d\d left$")
        pen = next((r for r in got["rows"] if " penalty: " in r["what"]), None)
        self.assertTrue(pen, f"no penalty row: {got['rows']}")
        self.assertRegex(pen["what"], r"penalty: Dee Skaterd")          # "Penalty on COR Skaterd,Dee for Tripping (2 min)"
        self.assertRegex(pen["sub"], r"^Tripping · 2 min")
        goal = next(r for r in got["rows"] if r["what"].startswith(f"{shown[g['home']]} goal"))
        self.assertIn("Ada Skatera #4", goal["what"])
        self.assertEqual(goal["sub"], "Power-play goal · Assist: Bo Skaterb")
        self.assertTrue(all(re.match(r"^(1st|2nd|3rd|OT|\d+OT) \d+:\d\d left$", r["t"]) for r in got["rows"]), got["rows"])
        # the build team's finished game, on a phone following nobody: the real box score's penalties and names
        S, team = self._game_focus()
        done = [x for x in S["games"] if x.get("final")]
        if done:
            got = self._game(f"gametest.html?f=#g-{done[-1]['date']}")
            self.assertEqual(got["errors"], [])
            import json
            with open(os.path.join(SITE, done[-1]["final"]["sheet"])) as f:
                sheet = json.load(f)
            if any(p.get("Type") == "Penalty" for p in sheet.get("Plays", [])):
                self.assertTrue(any(" penalty" in r["what"] for r in got["rows"]), got["rows"])
            self.assertTrue(got["players"])
            self.assertFalse([p for p in got["players"] if re.search(r"[A-Z]{3,}", p)], "box-score names in capitals")
        # a penalty on the bench (the feeds name the player "TEAM") and the feeds' run-together infraction codes
        # ("TOOMANYPLAYERSONICE"), on a real final of the build team's: "Bench", and the infraction in words
        import json
        for x in done:
            with open(os.path.join(SITE, x["final"]["sheet"])) as f:
                plays = json.load(f).get("Plays", [])
            if any(p.get("Type") == "Penalty" and ((p.get("Player") or {}).get("FirstName") or "").upper() == "TEAM" for p in plays):
                got = self._game(f"gametest.html?f=#g-{x['date']}")
                self.assertEqual(got["errors"], [])
                pens = [r for r in got["rows"] if " penalty" in r["what"]]
                self.assertTrue(any(r["what"].replace(r["sub"] or "", "").strip().endswith("penalty: Bench") for r in pens), pens)
                self.assertFalse([r for r in pens if re.search(r"\bTeam\b|[A-Za-z]{16,}|Toomany|Delaying|Crosscheck|Bodycheck", r["what"] + " " + (r["sub"] or ""))], pens)
                if any("TOOMANYPLAYERSONICE" in (p.get("Narrative") or "") for p in plays):
                    self.assertTrue(any((r["sub"] or "").startswith("Too many players on the ice") for r in pens), pens)
                break

    def test_game_headline_shows_both_chances_then_the_winner(self):
        # a neutral phone: both teams' chances at one size in the scoreboard's order (never one side's "8% Utica wins"
        # as the headline); the chart and the play list say whose chance they show. Once it's over, the headline is
        # who won, never a 0% and a 100%
        g, names, shown = self._two_other_teams_game(favored_away=True)
        got = self._game(f"gametest.html?f=#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        ev = got["even"]
        self.assertEqual([re.sub(r"^\d+% ", "", e["text"]) for e in ev], [f"{shown[g['home']]} wins", f"{shown[g['away']]} wins"], got["even"])
        self.assertEqual(ev[0]["size"], ev[1]["size"])
        got = self._game(f"gametest.html?f=&today={g['date']}&feedall={self._feed_q(g, names)}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertEqual(len(got["even"]), 2)
        home = re.escape(shown[g["home"]])
        self.assertTrue(any(re.match(rf"The line shows {home}'s chance to win", c) for c in got["caps"]), got["caps"])
        self.assertTrue(any(re.match(rf"The number after each play is {home}'s chance to win", c) for c in got["caps"]), got["caps"])
        got = self._game(f"gametest.html?f=&today={g['date']}&feedall={self._feed_q(g, names, final=1)}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertNotRegex(got["headline"] or "", r"^0%|^100%")
        self.assertRegex(got["headline"] or "", r"^(Tie \d+–\d+|.+ won \d+–\d+)")
        # the build team's own phone: its own chance leads, as it always has (no captions: it's its team's page)
        S, team = self._game_focus()
        nxt = next((x for x in S["games"] if not x.get("final") and x.get("pre") and not x.get("tbd")), None)
        if nxt:
            import datetime
            day = (datetime.date.fromisoformat(nxt["date"]) - datetime.timedelta(days=1)).isoformat()
            got = self._game(f"gametest.html?f={team}&today={day}&feedall=nofeed.json#g-{nxt['date']}")
            self.assertEqual(got["even"], [])
            self.assertRegex(got["headline"] or "", rf"^\d+% {re.escape(S['team'])} wins$")
            self.assertEqual(got["caps"], [])

    def test_game_changes_are_announced(self):
        # the open game's goal and new period, said through the live region (with the score), once they come in;
        # nothing is said for what was already there when the page opened
        g, names, shown = self._two_other_teams_game()
        got = self._game(f"gametest.html?f=&today={g['date']}&until=under%20way&feedall={self._feed_q(g, names, early=2, key='a')}#g/{g['id']}",
                         budget=60000)
        self.assertEqual(got["errors"], [])
        said = " | ".join(got["said"])
        self.assertRegex(said, rf"{re.escape(shown[g['home']])} goal, scored by Ada Skatera\. The 2nd period is under way\. "
                               rf"{re.escape(shown[g['home']])} 1, {re.escape(shown[g['away']])} 1\.")
        self.assertNotIn("Cam Skaterc", said)                 # the 1st period's goal was on the page from the start
        # the followed team's own live card says the same
        S, team = self._game_focus()
        nxt = next((x for x in S["games"] if not x.get("final") and not x.get("tbd") and x.get("status") != "postponed"), None)
        if nxt:
            from urllib.parse import quote
            feed = quote(f"gamefeed.json?date={nxt['date']}&early=2&key=b", safe="")
            got = self._game(f"gametest.html?f={team}&today={nxt['date']}&until=under%20way&feed={feed}#home", budget=60000)
            self.assertRegex(" | ".join(got["said"]), r"goal, scored by .*The 2nd period is under way\. .*\d+%")

    def test_game_without_plays_says_what_it_has(self):
        # another team's game from weeks ago (its plays are gone from the live stats): not a lone card over blank
        # space, but what this page has and why, the two teams' meetings and their pages
        import glob
        import json
        S, focus = self._game_focus()
        for path in sorted(glob.glob(os.path.join(SITE, "data", "teams", "*.json"))):
            with open(path) as f:
                T = json.load(f)
            meets = {}
            for x in T.get("games") or []:
                meets.setdefault(tuple(sorted((x["home"], x["away"]))), []).append(x)
            pick = next((v for k, v in meets.items() if focus not in k and len(v) > 1 and v[0].get("final") and v[0]["home"] == T["slug"]), None)
            if pick:
                break
        else:
            self.skipTest("no two teams that meet twice")
        g = pick[0]
        got = self._game(f"gametest.html?f=&today=2027-03-31#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertRegex(got["nopbp"] or "", r"^The final score, from the official results ?The official live stats keep a game's plays for only a few days")
        self.assertNotIn("Final score from the official results.", got["panelText"])     # (said once, in the note)
        self.assertEqual(len(got["meetings"]), len(pick))
        self.assertEqual([m["current"] for m in got["meetings"]].count("page"), 1)
        self.assertRegex(got["panelText"], r": schedule and stats")

    def test_game_final_whose_live_stats_cant_be_reached_keeps_trying(self):
        # another team's final from yesterday whose live stats can't be reached: the page says so (never that the
        # plays are gone), and keeps asking, so the goals and the chart show once the feed answers
        import datetime
        import glob
        import json
        S, focus = self._game_focus()
        g = None
        for path in sorted(glob.glob(os.path.join(SITE, "data", "teams", "*.json"))):
            with open(path) as f:
                T = json.load(f)
            g = next((x for x in T.get("games") or [] if x.get("final") and x.get("folder") and focus not in (x["home"], x["away"])
                      and x["home"] == T["slug"]), None)
            if g:
                break
        if not g:
            self.skipTest("no final of two other teams with a live-stats folder")
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            names = {t["slug"]: t["team"] for t in json.load(f)["teams"]}
        day = (datetime.date.fromisoformat(g["date"]) + datetime.timedelta(days=1)).isoformat()
        got = self._game(f"gametest.html?f=&today={day}&feedall=nofeed.json#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertRegex(got["nopbp"] or "", r"couldn't reach the official live stats")
        self.assertNotRegex(got["nopbp"] or "", r"no longer|only a few days")
        got = self._game(f"gametest.html?f=&today={day}&untilel=.log%20li&feedall={self._feed_q(g, names, final=1, fail=1, key='retry')}#g/{g['id']}",
                         budget=90000)
        self.assertEqual(got["errors"], [])
        self.assertIsNone(got["nopbp"])
        self.assertTrue(got["rows"], "the plays never came after the first try failed")

    def test_game_layout_sideways_wide_and_narrow(self):
        g, names, shown = self._two_other_teams_game()
        page = f"gametest.html?f=&today={g['date']}&feedall={self._feed_q(g, names)}#g/{g['id']}"
        # a phone on its side (844 x 390): the score and the big win chance both above the tab bar, and the follow
        # chip at the end of the page, not over the score card
        got = self._game(page, size=(844, 390))
        self.assertLessEqual(got["big"]["bottom"], got["tabs"]["top"], got)
        self.assertLessEqual(got["sb"]["bottom"], got["tabs"]["top"], got)
        if got["chip"]:
            self.assertFalse(got["chipFixed"])
            self.assertGreaterEqual(got["chip"]["top"], got["sb"]["bottom"])
        # a wide screen (1000 x 800): the card centered, not the left half with the right empty
        got = self._game(page, size=(1000, 800))
        p = got["panel"]
        self.assertLess(abs(p["left"] - (got["vw"] - p["right"])), 3, got)
        self.assertGreater(p["width"], 700)
        # phones 320 px wide (in a frame: Chrome's window can't be that narrow) and 375: nothing wider than the
        # screen, and every control big enough to tap
        from urllib.parse import quote
        for w in (320, 375):
            got = self._game(f"gameframe.html?w={w}&h=700&u={quote(page, safe='')}", size=(500, 760))
            self.assertEqual(got["vw"], w)
            self.assertLessEqual(got["docW"], w, f"the page is wider than a {w} px screen")
            self.assertEqual(got["small"], [], f"too small to tap at {w} px")
            if got["chipH"] is not None:                     # the follow chip floats over the page: one line, not a panel
                self.assertLess(got["chipH"], 60, f"the follow chip is {got['chipH']} px tall at {w} px")
            self.assertEqual(got["errors"], [])

    def test_text_can_be_selected_and_controls_are_big_enough(self):
        # iOS Speak Selection needs text that can be selected: only controls and the chart (dragged to scrub) opt out
        g, names, shown = self._two_other_teams_game()
        got = self._game(f"gametest.html?f=&today={g['date']}&feedall={self._feed_q(g, names)}#g/{g['id']}")
        self.assertNotEqual(got["selectBody"], "none")
        self.assertNotEqual(got["selectText"], "none")
        self.assertEqual(got["selectChart"], "none")
        for page in ("gametest.html?f=cortland#t/cortland", "gametest.html?f=cortland#standings/sunyac", "gametest.html?f=#t/williams"):
            got = self._game(page)
            self.assertEqual(got["small"], [], page)
        with open(os.path.join(HERE, "web", "app.html")) as f:
            css = f.read()
        self.assertNotRegex(css, r"(?m)^body\{[^}]*user-select:none")

    def test_team_names_in_tables_open_their_own_row(self):
        # a standings table's rows are 30 px apart: a team name's tap area stays in its row, so a tap anywhere in a
        # row never opens the team in the row below or above
        got = self._game("gametest.html?f=cortland#standings/sunyac")
        self.assertEqual(got["errors"], [])
        self.assertEqual(got["spill"], [])

    def test_game_players_are_the_viewers_team_or_both(self):
        # the build team's finished game: its own phone sees its players, as always; the other team's follower sees
        # that team's; a phone following neither sees both teams'
        import json
        S, team = self._game_focus()
        done = [x for x in S["games"] if x.get("final")]
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            names = {t["slug"]: t["team"] for t in json.load(f)["teams"]}
        x = next((x for x in reversed(done) if re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", (x.get("team") or x["opponent"]).lower())) in names), None)
        if not x:
            self.skipTest("no final against a league team")
        opp = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", (x.get("team") or x["opponent"]).lower()))
        got = self._game(f"gametest.html?f={team}#g-{x['date']}")
        self.assertEqual(got["playerHeads"], [f"{S['team']} players"])
        got = self._game(f"gametest.html?f={opp}#g-{x['date']}")
        self.assertEqual(len(got["playerHeads"]), 1, got["playerHeads"])
        self.assertNotIn(S["team"], got["playerHeads"][0])
        got = self._game(f"gametest.html?f=#g-{x['date']}")
        self.assertEqual(len(got["playerHeads"]), 2, got["playerHeads"])
        self.assertTrue(any(h == f"{S['team']} players" for h in got["playerHeads"]))
        self.assertEqual(got["errors"], [])

    def test_old_live_link_after_midnight_finds_todays_game(self):
        # after midnight, before the next build: scoreboard.json is yesterday's with today's list as its next day.
        # An old #live/<scoreboard id> link to one of today's games still lands on that game's page
        import base64
        import datetime
        import json
        from urllib.parse import quote
        g, names, shown = self._two_other_teams_game()
        prev = (datetime.date.fromisoformat(g["date"]) - datetime.timedelta(days=1)).isoformat()
        today = json.loads(test_board(g["date"]))
        b = next(x for x in today["games"] if x["home_id"] == g["home"] and x["away_id"] == g["away"])
        board = {"date": prev, "games": [], "next": today}
        bj = quote(base64.b64encode(json.dumps(board).encode()).decode(), safe="")
        got = self._game(f"gametest.html?f=&today={g['date']}&boardjson={bj}#live/{b['id']}")
        self.assertEqual(got["errors"], [])
        self.assertEqual(got["hash"], f"#g/{quote(g['id'], safe='')}")
        self.assertNotIn("isn't on today's list", got["panelText"] or "")

    def test_build_teams_game_page_says_each_change_once(self):
        # a follower of the build team on its live game's page, reached by its id while the build team's own card
        # follows the same game (its team file didn't load, so the page can't tell it's the card's game): the card
        # and the page share one feed, and each change is said once, not by both
        S, team = self._game_focus()
        nxt = next((x for x in S["games"] if not x.get("final") and not x.get("tbd") and x.get("status") != "postponed"), None)
        if not nxt:
            self.skipTest("no game left on the build team's schedule")
        from urllib.parse import quote
        opp = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", (nxt.get("team") or nxt["opponent"]).lower()))
        home, away = (opp, team) if nxt.get("venue") == "away" else (team, opp)
        feed = quote(f"gamefeed.json?date={nxt['date']}&early=2&key=once", safe="")
        got = self._game(f"gametest.html?f={team}&today={nxt['date']}&until=under%20way&feedall={feed}&missing=data/teams/{team}.json"
                         f"&gamefolder={nxt['date']}:{opp}#g/{nxt['date']}-{home}-{away}", budget=60000)
        self.assertEqual(got["errors"], [])
        said = [x for x in got["announced"] if "under way" in x]
        self.assertEqual(len(said), 1, got["announced"])
        self.assertTrue(got["cardFollows"])                  # (the card was following the same game all along)

    def test_game_code_loads_only_when_a_game_needs_it(self):
        # game.js (a game's page, the live board, the chart: a fifth of the app's code) isn't loaded on a first open
        # that shows no game: a neutral phone's Scores, Teams and Standings never run it. A game page loads it and
        # draws, and so does the build team's card on its follower's My teams (the card is there, never "Loading")
        g, names, shown = self._two_other_teams_game()
        for page in ("f=#scores", "f=#teams", "f=#standings", f"f=#t/{g['home']}"):
            got = self._game(f"gametest.html?{page}")
            self.assertEqual(got["errors"], [], page)
            self.assertFalse(got["gameScript"], f"{page}: game.js is loaded with the page")
            self.assertFalse(got["gameReady"], f"{page}: game.js ran")
        got = self._game(f"gametest.html?f=&today={g['date']}&feedall={self._feed_q(g, names)}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertTrue(got["gameReady"])
        self.assertTrue(got["chart"])
        self.assertRegex(got["clock"] or "", r"left$")
        S, team = self._game_focus()
        got = self._game(f"gametest.html?f={team}#home")
        self.assertEqual(got["errors"], [])
        self.assertEqual(got["panelId"], "live")
        self.assertRegex(got["panelText"] or "", r"\d")
        self.assertNotIn("Loading", got["panelText"])
        # no signal and no saved copy of game.js: the page says so, with a way to try again (never "Loading" for ever)
        got = self._game(f"gametest.html?f=&gamejs=gone.js#g/{g['id']}")
        self.assertEqual(got["panelId"], "gameWait")
        self.assertRegex(got["panelText"], r"^(Couldn't load this game\.|No connection).* Try again$")
        got = self._game(f"gametest.html?f={team}&gamejs=gone.js#home")
        self.assertRegex(got["panelText"], r"^(Couldn't load this game\.|No connection).* Try again$")
        with open(os.path.join(SITE, "sw.js")) as f:              # still saved for offline use at install
            self.assertIn('"game.js"', re.search(r"const FIRST = \[(.*?)\];", f.read(), re.S).group(1))

    def test_other_teams_final_with_its_published_chance_has_the_chart(self):
        # another team's final whose win chances were published before it (teams.json "pre", as the build carries
        # them onto every final): the chance at puck drop, and the chart through the plays while the feed has them;
        # once the plays are gone, the chance and the note on what's missing, never a bare card
        import datetime
        import glob
        import json
        S, focus = self._game_focus()
        g = None
        for path in sorted(glob.glob(os.path.join(SITE, "data", "teams", "*.json"))):
            with open(path) as f:
                T = json.load(f)
            g = next((x for x in T.get("games") or [] if x.get("final") and x.get("folder") and focus not in (x["home"], x["away"])
                      and x["home"] == T["slug"]), None)
            if g:
                break
        if not g:
            self.skipTest("no final of two other teams with a live-stats folder")
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        names = {t["slug"]: t["team"] for t in TJ["teams"]}
        home = (TJ.get("display") or {}).get(names[g["home"]], names[g["home"]])
        day = (datetime.date.fromisoformat(g["date"]) + datetime.timedelta(days=1)).isoformat()
        got = self._game(f"gametest.html?f=&today={day}&pre={g['id']}&untilel=.log%20li&feedall={self._feed_q(g, names, final=1)}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertTrue(got["chart"], got["panelText"])
        self.assertRegex(got["panelText"], rf"Win chance at the start: {re.escape(home)} \d+%, as published before the game")
        self.assertTrue(got["rows"])
        later = (datetime.date.fromisoformat(g["date"]) + datetime.timedelta(days=20)).isoformat()
        got = self._game(f"gametest.html?f=&today={later}&pre={g['id']}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertFalse(got["chart"])
        self.assertRegex(got["panelText"], rf"Win chance at the start: {re.escape(home)} \d+%, as published before the game")
        self.assertRegex(got["nopbp"] or "", r"^The final score, from the official results")

    def test_power_plays_and_chart_use_each_teams_own_short_code(self):
        # another team's live game: "power plays (ABC–XYZ)" uses the league's code for each team (teams.json
        # "short"), never the feed's own; and when a team has no code of its own and the feed's is the other team's,
        # no codes at all rather than "(XYZ–XYZ)"
        g, names, shown = self._two_other_teams_game()
        feed = self._feed_q(g, names)
        h, a = g["home"], g["away"]
        got = self._game(f"gametest.html?f=&today={g['date']}&teamshort={h}:QHM,{a}:QAW&feedall={feed}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertIn("power plays (QHM–QAW)", got["panelText"])
        clash = names[a][:3].upper()                     # the test feed's code for the away team
        got = self._game(f"gametest.html?f=&today={g['date']}&teamshort={h}:{clash},{a}:&feedall={feed}#g/{g['id']}")
        self.assertEqual(got["errors"], [])
        self.assertRegex(got["panelText"], r"power plays(?! \()")
        self.assertNotIn(f"({clash}–{clash})", got["panelText"])

    def test_followed_teams_card_speaks_before_any_game_page_opens(self):
        # a phone that follows another team (not the build team), on My teams with that team's game live: its card
        # says each goal and new period, with no game page opened yet (game.js, which loads only when a game needs
        # it, isn't on the page: nothing the card uses may live there)
        g, names, shown = self._two_other_teams_game()
        got = self._game(f"gametest.html?f={g['home']}&today={g['date']}&until=under%20way"
                         f"&feedall={self._feed_q(g, names, early=2, key='card')}#home", budget=60000)
        self.assertEqual(got["errors"], [])
        self.assertFalse(got["gameScript"])
        self.assertRegex(" | ".join(got["said"]), rf"{re.escape(shown[g['home']])} goal, scored by Ada Skatera\. The 2nd period is under way\.")

    def test_build_teams_opponents_follower_hears_each_change_once(self):
        # a phone that follows the build team's opponent tonight (not the build team): on My teams, the opponent's
        # card and the build team's live card (shown for its opponent's followers too) follow the same game; each
        # change is said once, and nothing the opponent's card checks waits on game.js (loaded only when needed)
        S, team = self._game_focus()
        nxt = next((x for x in S["games"] if not x.get("final") and not x.get("tbd") and x.get("status") != "postponed"), None)
        if not nxt:
            self.skipTest("no game left on the build team's schedule")
        from urllib.parse import quote
        opp = re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", (nxt.get("team") or nxt["opponent"]).lower()))
        feed = quote(f"gamefeed.json?date={nxt['date']}&early=2&key=opp", safe="")
        got = self._game(f"gametest.html?f={opp}&today={nxt['date']}&until=under%20way&feedall={feed}"
                         f"&gamefolder={nxt['date']}:{opp}#home", budget=60000)
        self.assertEqual(got["errors"], [])
        said = [x for x in got["announced"] if "under way" in x]
        self.assertEqual(len(said), 1, got["announced"])
        # from the side the card shows this phone: its own team (the opponent) first, with its own chance
        them = re.escape(nxt["opponent"])
        self.assertRegex(said[0], rf"under way\. {them} \d+, .+ \d+\. {them} has a \d+% chance to win\.$")
        # no signal for game.js (and no saved copy): the build team's card can't follow the game, so the
        # opponent's card says each change itself
        feed = quote(f"gamefeed.json?date={nxt['date']}&early=2&key=opp-nojs", safe="")
        got = self._game(f"gametest.html?f={opp}&today={nxt['date']}&until=under%20way&feedall={feed}"
                         f"&gamefolder={nxt['date']}:{opp}&gamejs=gone.js#home", budget=60000)
        self.assertEqual(got["errors"], [])
        said = [x for x in got["announced"] if "under way" in x]
        self.assertEqual(len(said), 1, got["announced"])

    def test_names_and_numbers_never_break_inside_a_word_at_320(self):
        # a 320 px phone: a long team name on the scoreboard steps down in size rather than break ("Plattsburg" /
        # "h"), and no table, record or stat splits a word or a number across lines. Both looks: the old one's
        # capitals are wider. The pages with the longest names: games, team pages, standings, My teams, Scores
        import glob
        import json
        from urllib.parse import quote
        S, team = self._game_focus()
        with open(os.path.join(SITE, "data", "teams.json")) as f:
            TJ = json.load(f)
        shown = {t["slug"]: (TJ.get("display") or {}).get(t["team"], t["team"]) for t in TJ["teams"]}
        word = lambda slug: max(len(w) for w in shown[slug].split())
        # the upcoming and the finished game of two other teams with the longest single word in a name
        best = {}
        for path in sorted(glob.glob(os.path.join(SITE, "data", "teams", "*.json"))):
            with open(path) as f:
                for g in json.load(f).get("games") or []:
                    if g["home"] in shown and g["away"] in shown and team not in (g["home"], g["away"]):
                        k = "final" if g.get("final") else "next"
                        if word(g["home"]) + word(g["away"]) > best.get(k, (0, None))[0]:
                            best[k] = (word(g["home"]) + word(g["away"]), g)
        longest = max((t for t in shown if t != team), key=word)
        pages = [f"f=#g/{g['id']}" for _, g in best.values()]
        pages += [f"f={team}#g-{x['date']}" for x in S["games"][-3:]]      # the build team's own, as its phone sees them
        pages += [f"f=#t/{longest}", f"f=#t/{longest}/schedule", f"f={team}#t/{team}/players", f"f={team}#standings",
                  f"f={team}#standings/ncaa", f"f={team},{longest}#home", f"f={team}#scores"]
        self.assertGreater(word(longest), 10)
        for look in ("old", "new"):                   # (the new look last: the look a phone keeps)
            for pg in pages:
                got = self._game(f"gameframe.html?w=320&h=700&u={quote(f'gametest.html?look={look}&{pg}', safe='')}", size=(500, 760))
                self.assertEqual(got["errors"], [], pg)
                self.assertLessEqual(got["docW"], 320, f"{look} look, {pg}: wider than the screen")
                self.assertEqual(got["broken"], [], f"{look} look, {pg}: split across lines")

if __name__ == "__main__":
    import sys
    if "--freeze" in sys.argv:
        freeze()
        print(f"froze site/data into {FROZEN}; now run python3 test_screens.py: nothing may skip")
        sys.exit(0)
    unittest.main(verbosity=1)
