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

# page -> things that must appear in the rendered page (regexes)
PAGES = {
    "#today": [r'id="live"[^>]*>.*?(Cortland|CORTLAND)', r"Today",
               r'data-tab="cortland"[^>]*>(?:(?!</a>).)*Cortland</a>'],   # the team tab is named for the perspective team
    "#cortland/players": [r'id="player"', r"#\d+ "],
    "#cortland/schedule": [r"<h2>Schedule</h2>", r'class="game'],
    "#standings/matters": [r"What matters for Cortland"],
    # brackets: every game box drawn (SUNYAC 2 + 2 + 1 + champion; NCAA 5 + 4 + 2 + 1 + champion), joined by lines
    "#standings/sunyac": [r"SUNYAC race", r"Playoff bracket", r'(?:class="bk-card[^"]*".*?){6}', r'<path d="M',
                          # the perspective team's row and bracket slot: its color plus a star, never color alone
                          # (is-perspective; any other followed team is the neutral is-followed)
                          r'<tr class="is-perspective"><td>(?:(?!</td>).)*<span class="star" aria-hidden="true">★</span><span class="sr"> \(followed team\)</span>',
                          r'class="bk-slot[^"]*\bis-perspective"',
                          # the bracket's star comes after the name
                          r'class="bk-name">(?:(?!</b>).)*</span><span class="star"'],
    "#standings/ncaa": [r"NCAA tournament", r"Projected bracket", r'(?:class="bk-card[^"]*".*?){13}', r'<path d="M'],
    "#more/record": [r"Tested on past seasons", r'class="relchart"'],
    "#teams": [r'class="trow"'],
    # another team's page: its own row is the neutral is-page-team, never the perspective team's color
    "#t/williams": [r"WILLIAMS|Williams", r"Players|Coming up|Results", r'<tr class="is-page-team"><td>Williams'],
    "#more/how": [r"How the odds work", r"scoring rate"],
    "#cortland/team": [r"Cortland team stats"],
    "#more/ratings": [r"Team ratings", r'<tr class="is-perspective"><td>(?:(?!</td>).)*class="star"'],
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


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0].split("#")[0]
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
        dom = self.render(f"#g-{g['date']}")
        for m in (r"Cortland players", r'id="gameChart"[^>]*aria-label="[^"]*\d+% at the start',
                  r'<span class="tn c-team">Cortland</span>'):     # the perspective team's side of the board
            self.assertRegex(dom, m)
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

    def test_a_saved_tab_that_no_longer_exists(self):
        dom = self.render("oldtab.html")
        self.assertRegex(dom, r'id="live"')                 # Today, not a blank or broken page
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_the_new_look_is_the_default(self):
        # a plain visit gets the new look (look.js marks the page before it draws); the pages still render
        for page in ("#today", "#standings/matters", "#cortland/players", "?look=new#today"):
            dom = self.render(page)
            self.assertRegex(dom, r'<html[^>]*data-look="tide"', page)
            self.assertRegex(dom, r'id="(live|player)"|What matters for Cortland', page)
            for n in NEVER:
                self.assertNotRegex(dom, n, page)

    def test_the_old_look_on_request_and_it_stays(self):
        # ?look=old: the old look (no data-look), and the phone keeps it on later plain visits until ?look=new
        import tempfile
        profile = tempfile.mkdtemp(prefix="rdl-chrome-")
        try:
            dom = self.render("?look=old#today", profile)
            self.assertNotRegex(dom, r"<html[^>]*data-look=", "?look=old")
            self.assertRegex(dom, r'id="live"')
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
        dom = self.render(page)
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
        self.assertEqual(got["tab"], "cortland")
        self.assertRegex(dom, r'id="player"')                  # it opened on the tab it was on
        self.assertEqual(got["players"], {f"player:{team}:{S['season']}": num})
        self.assertIsNone(got["pendingPlayer"])
        self.assertEqual(got["pickedChip"], num)
        self.assertEqual(got["oldKeysKept"], {"tab": "cortland", "player": num})
        for n in NEVER:
            self.assertNotRegex(dom, n)

    def test_a_new_phone_follows_nobody_yet(self):
        got, dom = self.store_result("storefresh.html")
        self.assertTrue(got["drawn"], got)
        self.assertEqual(got["follows"], [])
        self.assertIsNone(got["persp"])
        self.assertIsNone(got["legacyTeam"])
        self.assertEqual(got["players"], {})
        self.assertFalse(got["migrated"]["legacy"], got["migrated"])
        self.assertEqual(got["oldKeysKept"], {"tab": None, "player": None})
        self.assertRegex(dom, r'id="live"')                    # Today, the default tab

    def test_another_teams_page_is_not_in_the_team_color(self):
        # #t/<id> of a team that isn't the perspective team: no is-perspective row but the perspective team's own
        dom = self.render("#t/williams")
        for m in re.finditer(r'<tr class="is-perspective"><td>(.*?)</td>', dom, re.S):
            self.assertIn("Cortland", m.group(1))
        self.assertNotRegex(dom, r'<tr class="is-perspective"><td>Williams')

    def test_all_teams_listed(self):
        dom = self.render("#teams")
        self.assertGreaterEqual(dom.count('class="trow"'), 70)


if __name__ == "__main__":
    unittest.main(verbosity=1)
