#!/usr/bin/env python3
"""First-load budget (owner requirement R-5): what a phone downloads before the app's first screen is drawn,
for 4 kinds of phone, must stay within 10% of the recorded baseline (fixtures/firstload/baseline.json).

Counted: the page (HTML), its scripts (JS), styles (CSS), fonts and data files (JSON), each request that
STARTED before the first screen was drawn (in flight then counts too: the phone was waiting for it). Its bytes
uncompressed (the files as served) and gzip (what a server sending gzip sends: level 6, the usual default;
fonts, woff2 and compressed already, as they are), and how many requests. Other requests before the first
screen (icons, the web manifest, outside addresses such as a school's live feed) are recorded, not budgeted. "Drawn" is what the screen tests wait for
(test_routes_screen.js): a section in #app and no placeholder still loading.

How: test_screens.py's frozen site (the app built now from web/, the frozen data, its server and headless
Chrome with no network), a fresh Chrome profile per phone (nothing cached), the page's clock at noon on a busy
Saturday (DAY) with that day's scoreboard (fixtures/firstload/scoreboard.json: every game that day in the
frozen team files, 31 games, as test_screens.test_board lists them, plus the day before and after). The
page's own Performance entries (the navigation and every resource, with its start time) say what was fetched
and when; this file reads the bytes of each from the served files.

The phones (STATES): follows nobody; a phone that used the one-team app (its old rdl-* keys: it now follows
the legacy team); one that follows one D3 women's team other than the legacy team; one that follows 4 teams.

  python3 test_firstload.py            check against the baseline (skips, loudly, without Chrome; the gate's
                                       --strict counts a skip as a failure)
  python3 test_firstload.py --record   measure and write the baseline (when the first load is meant to change:
                                       say why in the round's notes)
  python3 test_firstload.py --board    rebuild the busy-Saturday scoreboard from the frozen team files
"""
import datetime
import functools
import gzip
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

FIX = os.path.join(HERE, "fixtures", "firstload")
BASELINE = os.path.join(FIX, "baseline.json")
BOARD = os.path.join(FIX, "scoreboard.json")
DAY = "2026-12-05"                          # a Saturday: 31 games in the frozen team files
CLOCK = "2026-12-05T12:00:00-05:00"         # noon: every game still to start
MARGIN = 1.10                               # +10% over the baseline fails
GZIP_LEVEL = 6
BUDGETED = ("html", "js", "css", "font", "data")
STATES = {   # what the phone remembers (raw localStorage values) before it opens the app
    "no follows": {},
    "legacy Cortland phone": {"rdl-tab": "cortland", "rdl-player": "12"},
    "follows one other D3W team": {"st:v1:follows": json.dumps(["williams"])},
    "follows 4 teams": {"st:v1:follows": json.dumps(["cortland", "williams", "middlebury", "st-olaf"])},
}
PAGE = "/firstload.html"

# before every other script (served as MEASURE_JS): seed the phone's storage (once a visit), then watch for the first screen and,
# once the page has settled, write every request with its start time and when the screen was drawn
MEASURE = r"""(() => {
  const q = new URLSearchParams(location.search);
  try { if (!sessionStorage.getItem("fl-seeded")) { sessionStorage.setItem("fl-seeded", "1");
    const s = JSON.parse(q.get("ls") || "{}"); for (const k of Object.keys(s)) localStorage.setItem(k, s[k]); } } catch (e) {}
  const drawn = () => document.querySelector("#app section") && !document.querySelector("#app .empty[id], #tp, #gamePanel > .empty");
  let at = null;
  const check = () => { if (at == null && drawn()) at = performance.now(); };
  new MutationObserver(check).observe(document, { childList: true, subtree: true, attributes: true });
  const tick = setInterval(check, 5);
  const report = () => {
    clearInterval(tick);
    const nav = performance.getEntriesByType("navigation");
    const out = { render: at, hash: location.hash, follows: window.Store ? window.Store.follows() : null,
      entries: nav.concat(performance.getEntriesByType("resource")).map((e) => ({ name: e.name, start: e.startTime, type: e.initiatorType })) };
    const pre = document.createElement("pre");
    pre.id = "firstload";
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  };
  window.addEventListener("load", () => setTimeout(report, 2500));
})();
"""
MEASURE_JS = "/firstload-measure.js"        # (a file, not inline: the page's CSP allows only its own scripts)


def clock_script(iso):
    """test_screens' frozen-clock script, reading `iso` instead of the frozen moment."""
    ms = round(datetime.datetime.fromisoformat(iso).timestamp() * 1000)
    script = ("<script>(()=>{const R=Date,F=%d,S=R.now();function D(...a){if(!new.target)return new R(D.now()).toString();"
              "return a.length?new R(...a):new R(D.now())}D.prototype=R.prototype;D.now=()=>F+(R.now()-S);D.UTC=R.UTC;"
              "D.parse=R.parse;self.Date=D})()</script>")
    return script % ms


def make_board(site=None):
    """DAY's scoreboard as scoreboard.json has it (today's games, yesterday's and tomorrow's), from the frozen
    team files (test_screens.test_board)."""
    one = lambda d: json.loads(T.test_board(d, site))
    day = datetime.date.fromisoformat(DAY)
    board = one(DAY)
    prev, nxt = one(str(day - datetime.timedelta(days=1))), one(str(day + datetime.timedelta(days=1)))
    for x in prev["games"]:
        x.pop("pre", None)
    board.update(listing=True, prev=prev, next=nxt)
    return board


def built_page():
    with open(os.path.join(T.SITE, "index.html"), "rb") as f:
        return f.read()


class Handler(T._Quiet):
    """test_screens' server, plus the measured page and the busy day's scoreboard."""
    def do_GET(self):
        path = urlparse(self.path).path
        if path == PAGE:
            page = built_page().decode().replace("<head>", "<head>" + clock_script(CLOCK), 1)
            body, kind = T.inject(page, T.FIRST_SCRIPT, f'<script src="{MEASURE_JS}"></script>').encode(), "text/html"
        elif path == MEASURE_JS:
            body, kind = MEASURE.encode(), "text/javascript"
        elif path == "/data/scoreboard.json":
            with open(BOARD, "rb") as f:
                body, kind = f.read(), "application/json"
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    return {".html": "html", ".js": "js", ".css": "css", ".woff2": "font", ".woff": "font", ".json": "data"}.get(ext, "other")


def served(path):
    """The bytes the test's server sends for a path (the page: the built index.html, without the test's own
    clock and measuring scripts), None if it has no such file."""
    if path in ("/", "/index.html", PAGE):
        return built_page()
    if path == "/data/scoreboard.json":
        with open(BOARD, "rb") as f:
            return f.read()
    p = os.path.join(T.SITE, path.lstrip("/"))
    if os.path.isfile(p):
        with open(p, "rb") as f:
            return f.read()
    return None


def tally(report):
    """What one phone fetched before its first screen: totals of the budgeted kinds, by kind, and the rest."""
    out = {"requests": 0, "raw": 0, "gzip": 0, "by_kind": {}, "other": [], "outside": [], "missing": [], "paths": []}
    for e in report["entries"]:
        if e["start"] > report["render"]:
            continue
        u = urlparse(e["name"])
        if u.hostname not in ("localhost", "127.0.0.1"):
            out["outside"].append(e["name"])
            continue
        path = "/index.html" if u.path in ("/", PAGE) else u.path
        if path == MEASURE_JS:                  # this test's own script
            continue
        k = "html" if path == "/index.html" else "other" if path == "/manifest.json" else kind_of(path)
        if k not in BUDGETED:
            out["other"].append(path)
            continue
        body = served(path)
        if body is None:
            out["missing"].append(path)
            body = b""
        # (fonts are woff2, compressed already: a server sends them as they are)
        raw = len(body)
        gz = raw if k == "font" else len(gzip.compress(body, GZIP_LEVEL, mtime=0))
        b = out["by_kind"].setdefault(k, {"requests": 0, "raw": 0, "gzip": 0})
        for d in (out, b):
            d["requests"] += 1
            d["raw"] += raw
            d["gzip"] += gz
        out["paths"].append(path)
    for k in ("other", "outside", "missing", "paths"):
        out[k] = sorted(out[k])
    return out


class Server:
    def __enter__(self):
        self.httpd = T.TestServer(("127.0.0.1", 0), functools.partial(Handler, directory=T.SITE))
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()

    def measure(self, storage):
        """The first-load report of one phone (fresh Chrome profile, storage seeded first)."""
        url = f"http://localhost:{self.port}{PAGE}?ls={quote(json.dumps(storage), safe='')}"
        for _ in range(2):
            r = subprocess.run([T.CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                                "--virtual-time-budget=10000", "--window-size=390,844", "--dump-dom", url],
                               capture_output=True, text=True, timeout=60)
            m = re.search(r'<pre id="firstload">(.*?)</pre>', r.stdout, re.S)
            if m:
                import html
                return json.loads(html.unescape(m.group(1)))
        raise AssertionError(f"{url}: no first-load report (exit {r.returncode}): {r.stderr.strip()[-300:]}")


def measure_all():
    out = {}
    with Server() as s:
        for name, storage in STATES.items():
            rep = s.measure(storage)
            if rep["render"] is None:
                raise AssertionError(f"{name}: the first screen was never drawn")
            out[name] = dict(tally(rep), hash=rep["hash"], follows=rep["follows"])
    return out


def over(now, base, margin=MARGIN):
    """The budget lines one phone breaks: requests, raw or gzip bytes past baseline x margin."""
    return [f"{k}: {now[k]} > {base[k]} x {margin:g} = {base[k] * margin:.0f}" for k in ("requests", "raw", "gzip")
            if now[k] > base[k] * margin]


class Budget(unittest.TestCase):
    """The arithmetic, without Chrome."""
    def test_over_the_margin_fails(self):
        base = {"requests": 20, "raw": 1000, "gzip": 300}
        self.assertEqual(over(dict(base), base), [])
        self.assertEqual(over({"requests": 22, "raw": 1100, "gzip": 330}, base), [])
        self.assertEqual(over({"requests": 23, "raw": 1101, "gzip": 330}, base),
                         ["requests: 23 > 20 x 1.1 = 22", "raw: 1101 > 1000 x 1.1 = 1100"])

    def test_a_tally_counts_only_what_started_before_the_first_screen(self):
        rep = {"render": 100.0, "entries": [
            {"name": "http://localhost:1/firstload.html?ls=%7B%7D", "start": 0, "type": "navigation"},
            {"name": "http://localhost:1/app.js?v=1", "start": 10, "type": "script"},
            {"name": "http://localhost:1/data/season.json?v=1", "start": 20, "type": "fetch"},
            {"name": "http://localhost:1/icons/icon-192.png", "start": 30, "type": "link"},
            {"name": "https://sidearmstats.com/x/whockey/game.json", "start": 40, "type": "fetch"},
            {"name": "http://localhost:1/data/players.json", "start": 150, "type": "fetch"}]}
        t = tally(rep)
        self.assertEqual(t["requests"], 3)
        self.assertEqual(sorted(t["by_kind"]), ["data", "html", "js"])
        self.assertEqual(t["by_kind"]["html"]["raw"], len(built_page()))
        self.assertEqual(t["other"], ["/icons/icon-192.png"])
        self.assertEqual(t["outside"], ["https://sidearmstats.com/x/whockey/game.json"])
        self.assertLess(t["gzip"], t["raw"])

    def test_the_board_is_a_busy_saturday(self):
        with open(BOARD) as f:
            board = json.load(f)
        self.assertEqual(board["date"], DAY)
        self.assertEqual(datetime.date.fromisoformat(DAY).weekday(), 5)
        self.assertGreaterEqual(len(board["games"]), 25)
        self.assertEqual(board, json.loads(json.dumps(make_board())), "the board isn't the frozen team files' (--board)")

    def test_the_baseline_has_every_phone(self):
        with open(BASELINE) as f:
            base = json.load(f)
        self.assertEqual(sorted(base["states"]), sorted(STATES))
        for name, b in base["states"].items():
            self.assertGreater(b["requests"], 0, name)
            self.assertGreater(b["raw"], b["gzip"], name)


@unittest.skipUnless(T.CHROME and T.CLOCK is not None, "headless Chrome or test_screens' frozen site isn't available")
class FirstLoad(unittest.TestCase):
    def test_each_phone_within_the_budget(self):
        with open(BASELINE) as f:
            base = json.load(f)["states"]
        got = measure_all()
        problems = []
        for name in STATES:
            now, b = got[name], base[name]
            bad = over(now, b)
            if bad:
                extra = sorted(set(now["paths"]) - set(b["paths"]))
                problems.append(f"{name}: " + "; ".join(bad) + (f" (new requests: {', '.join(extra)})" if extra else ""))
            if now["missing"]:
                problems.append(f"{name}: asked for files the site doesn't have: {now['missing']}")
            print(f"  {name}: {now['requests']} requests, {now['raw']} bytes, {now['gzip']} gzip "
                  f"(baseline {b['requests']}, {b['raw']}, {b['gzip']})")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_each_phone_lands_where_it_did(self):
        # the same screen as recorded (the old-app phone follows its team): a first load that changed because
        # the phone now lands elsewhere is a different question from one that grew
        with open(BASELINE) as f:
            base = json.load(f)["states"]
        got = measure_all()
        for name in STATES:
            self.assertEqual((got[name]["hash"], got[name]["follows"]), (base[name]["hash"], base[name]["follows"]), name)


def record():
    got = measure_all()
    doc = {"about": "test_firstload.py: what each phone fetched before the first screen (requests that started "
                    "before it was drawn), HTML+JS+CSS+fonts+data, raw and gzip (level %d); the test fails past x%g"
                    % (GZIP_LEVEL, MARGIN),
           "clock": CLOCK, "board": os.path.relpath(BOARD, HERE), "recorded_from": git_head(),
           "states": got}
    os.makedirs(FIX, exist_ok=True)
    with open(BASELINE, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    for name, g in got.items():
        print(f"{name}: {g['requests']} requests, {g['raw']} bytes, {g['gzip']} gzip")


def git_head():
    r = subprocess.run(["git", "-C", HERE, "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or "?"


if __name__ == "__main__":
    if "--board" in sys.argv:
        os.makedirs(FIX, exist_ok=True)
        with open(BOARD, "w") as f:
            json.dump(make_board(), f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"wrote {BOARD}")
        sys.exit(0)
    if "--record" in sys.argv:
        if not T.CHROME:
            sys.exit("test_firstload: no headless Chrome here: can't record")
        record()
        sys.exit(0)
    unittest.main(verbosity=1)
