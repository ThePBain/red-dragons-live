#!/usr/bin/env python3
"""Screen tests: open every page of the built site in headless Chrome and check it really renders
(the other tests check the math, not the screens).  python3 test_screens.py

Serves site/ on a local port, loads each page with Chrome's --dump-dom after the scripts have run,
and looks for what must be on it. Skips (passes, with a note) when Chrome isn't installed.

RDL_TEST_SITE=<dir> serves another built site instead of site/ (a frozen fixture, say).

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
SITE = os.path.abspath(os.environ.get("RDL_TEST_SITE") or os.path.join(HERE, "site"))
CHROMES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome") or "",
           shutil.which("chromium") or "", shutil.which("chromium-browser") or ""]
CHROME = next((c for c in CHROMES if c and os.path.exists(c)), None)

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
    "#standings/matters": [r"What matters for Cortland"],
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
    # another team's page: a Follow button, its schedule, and (reached by a link) the sticky follow chip
    "#t/williams": [r"<h2>Williams</h2>", r"<h2>Schedule</h2>", r'id="hubhead".*?data-follow="williams"[^>]*aria-pressed="false"',
                    r'id="followchip"', r'href="#g/'],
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


class _Quiet(http.server.SimpleHTTPRequestHandler):
    hits = {}            # path -> how many times it was asked for (a page that reloads itself)

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0].split("#")[0]
        _Quiet.hits[path] = _Quiet.hits.get(path, 0) + 1
        if path == "/nohub.html":                   # the app without hub.js
            body = page_without("hub.js").encode()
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
                body, kind = page_with_test(path).encode(), "text/html"
            except ValueError as e:                   # TestPages says why; Chrome just gets an error page
                return self.send_error(500, str(e))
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
        handler = functools.partial(_Quiet, directory=SITE)
        cls.httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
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
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", *keep,
                            "--virtual-time-budget=8000", "--window-size=390,844", "--dump-dom", url],
                           capture_output=True, text=True, timeout=60)
        return r.stdout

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
            self.assertIn("switched on yet", dom)
        dom = self.render("pushtest.html#alerts")
        self.assertNotRegex(dom, r'id="bellbtn"[^>]*hidden')
        self.assertRegex(dom, r"Turn on goal alerts|Notifications are blocked|can't receive alerts")
        self.assertNotIn("switched on yet", dom)
        for n in NEVER:
            self.assertNotRegex(dom, n)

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
                self.assertRegex(dom, r"favourites \(55%\+\) that won", page)
            if TR.get("games") and TR["games"] < 20:
                self.assertRegex(dom, r"(?i)too few games logged yet", page)
                self.assertNotIn("favorites that won, all teams", dom, page)
                self.assertNotIn("league games logged before they were played", dom, page)
        self.assertNotIn("net goals per 60", self.render("#more/ratings"))
        # Goal alerts (alerts.js): the build team's section, named from the data, for every viewer (the family's
        # way in is unchanged); another team's follower reads that its alerts aren't available yet
        dom = self.render("routes.html?f=williams#alerts")
        self.assertIn("Alerts for Williams games aren't available yet", dom)
        self.assertNotRegex(dom, r"<h3[^>]*>Cortland</h3>")     # one heading (Goal alerts), not the team's again
        self.assertIn("every Cortland goal", dom)
        if not live:
            self.assertIn("switched on yet", dom)
        dom = self.render("routes.html?f=cortland#alerts")
        self.assertNotIn("aren't available yet", dom)
        self.assertIn("every Cortland goal", dom)
        dom = self.render("#alerts")
        self.assertIn("sent only for Cortland games", dom)
        self.assertNotIn("aren't available yet", dom)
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
            self.assertRegex(dom, r'id="(d3|player)"|What matters for Cortland', page)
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
            ("routes.html#t/williams/5", r"^#t/williams/players/5$", "Players"),   # an old player link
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
        self.assertTrue(got["chip"], "a visitor by link sees the follow chip")
        self.assertEqual(got["errors"], [])
        # following from the sticky chip: the chip goes and focus moves to the page's own Follow button (not <body>)
        got, dom = self.route_result("routes.html?click=chip#t/williams")
        self.assertEqual(got["clicked"], {"id": "williams", "focusAfter": "hubhead:williams"})
        self.assertEqual(got["follows"], ["williams"])
        self.assertFalse(got["chip"])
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
        got, dom = self.route_result(f"routes.html?today={day}&feed=testfeed.json%3Fdate%3D{day}")
        self.assertEqual(got["tab"], "scores")
        self.assertIsNotNone(got["liveTop"], "no live card on the first screen")
        self.assertLess(got["liveTop"], 844 - 250, "the live card starts below the first screen")
        self.assertRegex(got["liveText"] or "", r"^Live, ")
        self.assertIn(S["team"].upper(), (got["liveText"] or "").upper())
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
        got, dom = self.route_result(f"routes.html?today={day}&feed=testfeed.json%3Fdate%3D{day}")
        self.assertRegex(got["liveText"] or "", r"^Live, ", "the same feed dated today is the live game")
        self.assertRegex(got["liveText"] or "", r"2nd · \d+:\d\d", "the feed's clock is on the card")
        for other in (datetime.date.fromisoformat(day) - datetime.timedelta(days=1),
                      datetime.date.fromisoformat(day) + datetime.timedelta(days=1)):
            got, dom = self.route_result(f"routes.html?today={day}&feed=testfeed.json%3Fdate%3D{other.isoformat()}")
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
        # no published rules: the table only (records, no points), no rules list, no race
        got, dom = self.route_result("routes.html#standings/lec")
        self.assertIn("LEC table", got["h2"])
        self.assertRegex(dom, r"points system isn't recorded here")
        self.assertNotRegex(dom, r'id="conftable".*?<th scope="col">Pts</th>')
        self.assertEqual(got["rules"], [])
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


if __name__ == "__main__":
    unittest.main(verbosity=1)
