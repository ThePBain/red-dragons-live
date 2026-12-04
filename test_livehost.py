#!/usr/bin/env python3
"""Live-feed folders (livehost.py) with a fake fetcher: no network.   python3 test_livehost.py"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import livehost  # noqa: E402

PAGE = '<html><script>var livestats_foldername = "%s";</script></html>'
DAY = date(2026, 12, 3)


class HTTPError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP Error {code}")
        self.code = code


class Fake:
    """Answers by URL: a (text, final_url) pair, or an exception to raise. Records every URL asked."""
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, url):
        self.asked.append(url)
        a = self.answers.get(url)
        if a is None:
            raise HTTPError(404)
        if isinstance(a, Exception):
            raise a
        return a


def url(host):
    return f"https://{host}/sidearmstats/whockey/summary"


class Discover(unittest.TestCase):
    def test_success(self):
        f = Fake({url("www.example.com"): (PAGE % "exampleco", url("www.example.com"))})
        self.assertEqual(livehost.discover_folder("https://www.example.com", fetch=f), "exampleco")
        self.assertEqual(f.asked, [url("www.example.com")])
        self.assertEqual(livehost.check("https://www.example.com", f)[0], "ok")

    def test_bare_host_and_url_agree(self):
        f = Fake({url("example.com"): (PAGE % "ex", url("example.com"))})
        self.assertEqual(livehost.discover_folder("example.com", fetch=f), "ex")
        self.assertEqual(livehost.host_of("https://WWW.Example.com:443/x"), "example.com")

    def test_no_folder_on_page(self):
        f = Fake({url("plain.edu"): ("<html>athletics</html>", url("plain.edu"))})
        self.assertEqual(livehost.check("plain.edu", f)[:2], ("none", None))

    def test_404_is_none_and_block_is_error(self):
        self.assertEqual(livehost.check("gone.edu", Fake({}))[0], "none")
        f = Fake({url("blocked.edu"): HTTPError(403)})
        status, folder, note = livehost.check("blocked.edu", f)
        self.assertEqual((status, folder), ("error", None))
        self.assertIn("403", note)
        self.assertEqual(livehost.check("t.edu", Fake({url("t.edu"): TimeoutError()}))[0], "error")
        self.assertIsNone(livehost.discover_folder("blocked.edu", fetch=f))     # never raises, like the tracker's

    def test_redirect_to_a_site_without_live_stats(self):
        # e.g. a school whose old athletics domain now forwards to a college site that isn't Sidearm
        f = Fake({url("gomules.example"): ("<html>college news</html>", "https://www.college.example/athletics/")})
        status, folder, note = livehost.check("https://gomules.example", f)
        self.assertEqual((status, folder), ("none", None))
        self.assertIn("college.example", note)

    def test_redirect_to_another_sidearm_host(self):
        f = Fake({url("old.example"): (PAGE % "newfold", "https://new.example/sidearmstats/whockey/summary")})
        status, folder, note = livehost.check("old.example", f)
        self.assertEqual((status, folder), ("ok", "newfold"))
        self.assertIn("new.example", note)

    def test_redirect_to_the_feed_site(self):
        f = Fake({url("s.example"): ("", "https://sidearmstats.com/sfold/whockey/")})
        self.assertEqual(livehost.check("s.example", f)[:2], ("ok", "sfold"))

    def test_odd_folder_text_rejected(self):
        f = Fake({url("x.example"): (PAGE % "a b/../c", url("x.example"))})
        self.assertEqual(livehost.check("x.example", f)[:2], ("none", None))

    def test_never_fetch(self):
        f = Fake({})
        for site in ("https://goamcats.com", "https://stats.ncaa.org", "https://www.sunyacsports.com",
                     "https://someschool.prestosports.com"):
            self.assertTrue(livehost.never_fetch(site), site)
            self.assertEqual(livehost.check(site, f)[0], "none")
        self.assertEqual(f.asked, [])                  # not one request
        self.assertFalse(livehost.never_fetch("https://notgoamcats.com"))
        with self.assertRaises(livehost.NeverFetch):     # the real fetcher refuses too
            livehost.fetch_text("https://stats.ncaa.org/teams/1")

    def test_redirect_to_never_fetch_is_refused(self):
        h = livehost._Redirects()
        with self.assertRaises(livehost.NeverFetch):
            h.redirect_request(None, None, 302, "Found", {}, "https://www.goamcats.com/sports/x")

    def test_fake_raising_never_fetch(self):
        f = Fake({url("ok.example"): livehost.NeverFetch("redirects to goamcats.com")})
        self.assertEqual(livehost.check("ok.example", f)[0], "none")


class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "live-folders.json")
        self.slept = []

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_all(self, hosts, fake, today, **kw):
        return livehost.resolve_all(hosts, fetch=fake, path=self.path, today=today, sleep=self.slept.append, **kw)

    def test_success_written_atomically(self):
        f = Fake({url("a.example"): (PAGE % "afold", url("a.example")),
                  url("www.b.example"): (PAGE % "bfold", url("www.b.example"))})
        got = self.run_all(["https://a.example", "https://www.b.example"], f, DAY)
        self.assertEqual(got, {"a.example": "afold", "b.example": "bfold"})
        data = livehost.load(self.path)
        self.assertEqual(data["a.example"], {"folder": "afold", "checked": "2026-12-03", "status": "ok",
                                             "confirmed": "2026-12-03"})
        self.assertFalse(os.path.exists(self.path + ".tmp"))
        self.assertEqual(self.slept, [1.0])            # one pause between the two requests
        self.assertEqual(livehost.folder_for("https://www.b.example/sports/x", livehost.load(self.path)), "bfold")
        self.assertIsNone(livehost.folder_for("https://unknown.example", livehost.load(self.path)))

    def test_redirect_host_recorded_as_via(self):
        # Colby-style: the listed domain forwards to a new Sidearm domain; links may use either
        f = Fake({url("gomules.example"): (PAGE % "colbyish", "https://mulesathletics.example/sidearmstats/whockey/summary")})
        got = self.run_all(["https://gomules.example"], f, DAY)
        self.assertEqual(got, {"gomules.example": "colbyish"})
        cache = livehost.load(self.path)
        self.assertEqual(cache["gomules.example"]["via"], "mulesathletics.example")
        self.assertNotIn("note", cache["gomules.example"])
        self.assertEqual(livehost.folder_for("https://www.mulesathletics.example/sidearmstats/whockey", cache), "colbyish")
        # a later failure keeps folder and via
        self.run_all(["https://gomules.example"], Fake({}), DAY + timedelta(days=30))
        e = livehost.load(self.path)["gomules.example"]
        self.assertEqual((e["folder"], e["via"], e["status"]), ("colbyish", "mulesathletics.example", "none"))

    def test_fresh_entries_are_not_fetched(self):
        f = Fake({url("a.example"): (PAGE % "afold", url("a.example"))})
        self.run_all(["a.example"], f, DAY)
        self.run_all(["a.example"], f, DAY + timedelta(days=29))
        self.assertEqual(len(f.asked), 1)
        self.run_all(["a.example"], f, DAY + timedelta(days=30))     # ok entries: 30 days
        self.assertEqual(len(f.asked), 2)
        self.run_all(["a.example"], f, DAY + timedelta(days=30), force=True)
        self.assertEqual(len(f.asked), 3)

    def test_failure_keeps_the_good_folder(self):
        good = Fake({url("a.example"): (PAGE % "afold", url("a.example"))})
        self.run_all(["a.example"], good, DAY)
        later = DAY + timedelta(days=31)
        bad = Fake({url("a.example"): HTTPError(503)})
        got = self.run_all(["a.example"], bad, later)
        self.assertEqual(got, {"a.example": "afold"})
        e = livehost.load(self.path)["a.example"]
        self.assertEqual((e["folder"], e["status"], e["checked"], e["confirmed"]), ("afold", "error", later.isoformat(), "2026-12-03"))
        # a bot-check page with no folder doesn't drop it either
        blank = Fake({url("a.example"): ("<html>checking your browser</html>", url("a.example"))})
        got = self.run_all(["a.example"], blank, later + timedelta(days=7))
        self.assertEqual(got, {"a.example": "afold"})
        self.assertEqual(livehost.load(self.path)["a.example"]["status"], "none")
        # and a later success replaces it with what the page says now
        moved = Fake({url("a.example"): (PAGE % "afold2", url("a.example"))})
        got = self.run_all(["a.example"], moved, later + timedelta(days=14))
        self.assertEqual(got, {"a.example": "afold2"})
        self.assertNotIn("note", livehost.load(self.path)["a.example"])

    def test_retry_ttl_for_none_and_error(self):
        f = Fake({url("err.example"): HTTPError(403)})
        self.run_all(["err.example", "none.example"], f, DAY)
        self.assertEqual(len(f.asked), 2)
        self.run_all(["err.example", "none.example"], f, DAY + timedelta(days=6))
        self.assertEqual(len(f.asked), 2)
        self.run_all(["err.example", "none.example"], f, DAY + timedelta(days=7))
        self.assertEqual(len(f.asked), 4)
        data = livehost.load(self.path)
        self.assertEqual((data["err.example"]["status"], data["none.example"]["status"]), ("error", "none"))
        self.assertIsNone(data["err.example"]["folder"])

    def test_never_fetch_hosts_recorded_without_a_request(self):
        f = Fake({})
        got = self.run_all(["https://goamcats.com", "https://stats.ncaa.org"], f, DAY)
        self.assertEqual(got, {"goamcats.com": None, "stats.ncaa.org": None})
        self.assertEqual(f.asked, [])
        self.assertEqual(self.slept, [])
        self.assertEqual(livehost.load(self.path)["goamcats.com"]["status"], "none")

    def test_duplicates_and_bad_file(self):
        with open(self.path, "w") as fh:
            fh.write("{not json")
        f = Fake({url("a.example"): (PAGE % "afold", url("a.example"))})
        got = self.run_all(["https://a.example", "https://www.a.example", ""], f, DAY)
        self.assertEqual(got, {"a.example": "afold"})
        self.assertEqual(len(f.asked), 1)

    def test_stale_on_bad_dates(self):
        self.assertTrue(livehost.stale(None))
        self.assertTrue(livehost.stale({"status": "ok", "checked": "nonsense"}))
        self.assertFalse(livehost.stale({"status": "ok", "checked": DAY.isoformat()}, DAY))


class CommittedFile(unittest.TestCase):
    """data/live-folders.json, if present, has the agreed shape and covers data/d3-sites.json."""
    def test_shape(self):
        if not os.path.exists(livehost.PATH):
            self.skipTest("no data/live-folders.json")
        data = livehost.load()
        self.assertTrue(data)
        for host, e in data.items():
            self.assertEqual(host, livehost.host_of(host), host)
            self.assertIn(e["status"], ("ok", "none", "error"), host)
            date.fromisoformat(e["checked"])
            self.assertTrue(e["folder"] is None or livehost.OK_FOLDER.fullmatch(e["folder"]), host)
            if e["status"] == "ok":
                self.assertTrue(e["folder"], host)
        missing = [h for h in map(livehost.host_of, livehost.site_hosts()) if h not in data]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
