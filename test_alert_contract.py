#!/usr/bin/env python3
"""The contract the family goal alerts depend on, frozen so an app change can't quietly break them.
   python3 test_alert_contract.py        (no network; a few seconds)

The alerts (alerts/tracker.py on GitHub Actions) read the published site: data/season.json for the
game's pre-game odds, playoff flag, goalie and power-play tables and the season lines, and run
alerts/live_odds.js (tools/live_odds.js with its require rewritten to ../odds.js) on the live feed.

  season data     the built site/data/season.json still has every field the alerts read, with the same
                  types and formats (and the frozen copy in fixtures/alerts/season.json does too)
  golden odds     live_odds.js, laid out as the workflow runs it, gives byte-identical output on saved
                  Cortland feeds (fixtures/alerts/live_odds_golden.txt); the tracker's own live_odds()
                  and season_line() agree with it
  odds.js         loads under node as CommonJS, with side / walk / prob and the rest the script uses
  legacy          manifest id/scope, the service worker's cache name and alert tap-through, the version
                  meta, the require rewrite and the two workflows
  workflows       the alert job keeps the family's ntfy alerts (secret, schedule, one run at a time, saved
                  state), starts its next run only from a job that may do nothing else, and hands the app-alert
                  keys over only behind the WEB_PUSH switch; the backup's database key never sits with the
                  right to push

A deliberate model or output change: look at the diff, then refreeze with
   python3 test_alert_contract.py --freeze           (rewrites the golden file only)
   python3 test_alert_contract.py --freeze-season    (re-trims fixtures/alerts/season.json from site/)
"""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "alerts")
SEASON_FIXTURE = os.path.join(FIX, "season.json")
GOLDEN = os.path.join(FIX, "live_odds_golden.txt")
SITE_SEASON = os.path.join(HERE, "site", "data", "season.json")
SITE_PAGE = os.path.join(HERE, "site", "index.html")
ODDS_JS = os.path.join(HERE, "web", "odds.js")
LIVE_ODDS_JS = os.path.join(HERE, "tools", "live_odds.js")
TRACKER_DIR = os.path.join(HERE, "alerts")
EXPORT = os.path.join(HERE, "export_site.py")
WORKFLOWS = os.path.join(HERE, ".github", "workflows")
# (AlertWorkflows reads another folder's copies when this is set: how its checks were shown to fail on old ones)
WORKFLOWS_UNDER_TEST = os.environ.get("ALERT_WORKFLOWS_DIR") or WORKFLOWS
NODE = next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), None) \
    or shutil.which("node")

# saved Cortland feeds: Dec 1, 2026 at Williams (rebuilt from the box score; a game in the frozen season,
# so the goalie and power-play adjustments run) and the real Sidearm feed of the Feb 25, 2026 SUNYAC
# first round against Potsdam (a playoff game, not in this season's data)
WILLIAMS = ("williams-cortland-2026-12-01.json", "2026-12-01")
POTSDAM = ("cortland-potsdam-2026-02-25.json", "2026-02-25")
DEFAULT_PRE = {"us": 2.6, "them": 2.4}          # what the tracker sends when the date isn't in the season

# the rewrite export_site.py does when it copies the script into the published alerts/
REWRITE = ('require("../web/odds.js")', 'require("../odds.js")')
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
JERSEY = re.compile(r"^\d{1,2}$")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def contract_problems(S, strict=True):
    """Everything the alert path reads from season.json, with its type and format; [] when it all holds.
    strict=False is for the live site: before the season's first converted games goalies/pp/players/est_toi
    are empty and an opponent may have no pp entry yet, and the alert path copes with both (odds.js falls
    back to [1,1], tracker.season_line returns None), so only types and formats are checked there."""
    bad = []
    if not isinstance(S, dict):
        return ["season.json is not an object"]
    # tools/live_odds.js: S.team (us), S.goalies[team][LASTNAME], S.pp[team] = [pp, pk], games[].date/team
    if not (isinstance(S.get("team"), str) and S["team"]):
        bad.append("team: not a non-empty string")
    elif S["team"] != "Cortland":
        bad.append(f"team: {S['team']!r}, the alerts follow 'Cortland'")
    G = S.get("goalies")
    if not isinstance(G, dict) or (strict and not G):
        bad.append("goalies: not a non-empty object")
    else:
        for t, v in G.items():
            if not isinstance(v, dict) or not all(isinstance(k, str) and is_num(x) for k, x in v.items()):
                bad.append(f"goalies[{t!r}]: not {{LASTNAME: number}}")
                break
            if any(k != k.upper() for k in v):
                bad.append(f"goalies[{t!r}]: names not upper case (odds.js matches them upper case)")
                break
    P = S.get("pp")
    if not isinstance(P, dict) or (strict and not P):
        bad.append("pp: not a non-empty object")
    else:
        for t, v in P.items():
            if not (isinstance(v, list) and len(v) == 2 and all(is_num(x) for x in v)):
                bad.append(f"pp[{t!r}]: not [pp, pk] numbers")
                break
        if strict and isinstance(S.get("team"), str) and S["team"] not in P:
            bad.append(f"pp: no entry for {S.get('team')!r}")
    # alerts/tracker.py live_odds(): games[].date (YYYY-MM-DD, matched to the feed's date), .pre, .playoff
    games = S.get("games")
    if not isinstance(games, list) or (strict and not games):
        bad.append("games: not a non-empty list")
        games = []
    for i, g in enumerate(games):
        where = f"games[{i}]"
        if not isinstance(g, dict):
            bad.append(f"{where}: not an object")
            continue
        d = g.get("date")
        if not (isinstance(d, str) and DATE.match(d)):
            bad.append(f"{where}.date: {d!r} is not a YYYY-MM-DD string")
        else:
            try:
                date.fromisoformat(d)
            except ValueError:
                bad.append(f"{where}.date: {d!r} is not a real date")
        if not isinstance(g.get("playoff"), bool):
            bad.append(f"{where}.playoff: {g.get('playoff')!r} is not true/false")
        if not (isinstance(g.get("team"), str) and g["team"]):
            bad.append(f"{where}.team: not a non-empty string")
        elif strict and g.get("playoff") is False and isinstance(P, dict) and g["team"] not in P:
            bad.append(f"{where}.team: {g['team']!r} has no pp entry (the name live_odds.js looks up)")
        pre = g.get("pre")
        if not isinstance(pre, dict):
            bad.append(f"{where}.pre: not an object")
        else:
            for k in ("us", "them", "usShots", "themShots"):
                if not (is_num(pre.get(k)) and pre[k] > 0):
                    bad.append(f"{where}.pre.{k}: {pre.get(k)!r} is not a positive number")
    # alerts/tracker.py season_line(): players[str(n)].gp/g/a/sog/pm (ints), est_toi[str(n)].goals/toi
    pl = S.get("players")
    if not isinstance(pl, dict) or (strict and not pl):
        bad.append("players: not a non-empty object")
    else:
        for n, p in pl.items():
            if not JERSEY.match(n):
                bad.append(f"players: key {n!r} is not a jersey number string")
                break
            if not isinstance(p, dict) or not all(is_int(p.get(k)) for k in ("gp", "g", "a", "sog", "pm")):
                bad.append(f"players[{n!r}]: gp/g/a/sog/pm not all whole numbers")
                break
    est = S.get("est_toi")
    if not isinstance(est, dict):
        bad.append("est_toi: not an object")
    else:
        for n, e in est.items():
            if not JERSEY.match(n):
                bad.append(f"est_toi: key {n!r} is not a jersey number string")
                break
            if not (isinstance(e, dict) and is_int(e.get("goals")) and is_num(e.get("toi"))):
                bad.append(f"est_toi[{n!r}]: goals (whole number) / toi (number) missing")
                break
    return bad


def trim_season(S):
    """Just the fields the alert path reads (fixtures/alerts/season.json)."""
    return {"season": S.get("season"), "team": S["team"], "goalies": S["goalies"], "pp": S["pp"],
            "players": S["players"], "est_toi": S["est_toi"],
            "games": [{k: g.get(k) for k in ("date", "team", "opponent", "playoff", "pre")} for g in S["games"]]}


def published_layout(tmp, season_path):
    """The gh-pages checkout the alerts workflow runs in: alerts/live_odds.js, odds.js, data/season.json."""
    os.makedirs(os.path.join(tmp, "alerts"))
    os.makedirs(os.path.join(tmp, "data"))
    shutil.copy(ODDS_JS, os.path.join(tmp, "odds.js"))
    with open(LIVE_ODDS_JS) as f:
        js = f.read().replace(*REWRITE)
    with open(os.path.join(tmp, "alerts", "live_odds.js"), "w") as f:
        f.write(js)
    shutil.copy(season_path, os.path.join(tmp, "data", "season.json"))


def snapshots(feed, n=8):
    """The feed as it looked part way through: plays cut at n even points, header at the last play,
    then the whole saved feed as it is."""
    plays = feed.get("Plays") or []
    step = max(1, len(plays) // n)
    for k in range(0, len(plays), step):
        f = copy.deepcopy(feed)
        f["Plays"] = plays[:k]
        last = plays[k - 1] if k else {"Period": 1, "ClockSeconds": 0}
        f["Game"]["Period"] = int(last.get("Period") or 1)
        f["Game"]["ClockSeconds"] = int(last.get("ClockSeconds") or 0)
        f["Game"]["HasStarted"] = bool(k)
        f["Game"]["IsComplete"] = False
        yield f"{k}/{len(plays)}", f
    yield f"full/{len(plays)}", feed


def tracker_args(season, game_date):
    """The pre-game odds and playoff flag, picked from season.json the way tracker.live_odds() does."""
    g = next((x for x in season.get("games", []) if x.get("date") == game_date), None)
    pre = (g or {}).get("pre") or DEFAULT_PRE
    return pre, bool(g and g.get("playoff"))


def run_live_odds(script, cwd, env_season, pre, playoff, feed):
    env = dict(os.environ, RDL_SEASON=env_season)
    r = subprocess.run([NODE, script, json.dumps(pre)] + (["playoff"] if playoff else []), cwd=cwd, env=env,
                       input=json.dumps(feed), capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise AssertionError(f"live_odds.js failed: {r.stderr.strip()[-400:]}")
    return norm(r.stdout)


def norm(text):
    """live_odds output with floats rounded to 9 places, so a different node version's last-digit
    printing can't fail the golden comparison (real changes move the 2nd-3rd decimal)."""
    try:
        o = json.loads(text)
    except ValueError:
        return text
    def r(x):
        if isinstance(x, float):
            return round(x, 9)
        if isinstance(x, list):
            return [r(v) for v in x]
        if isinstance(x, dict):
            return {k: r(v) for k, v in x.items()}
        return x
    return json.dumps(r(o), separators=(",", ":"))


def golden_lines(script, cwd, env_season, season):
    """Every case in the golden file, as (label, stdout)."""
    out = []
    for name, day in (WILLIAMS, POTSDAM):
        feed = load(os.path.join(FIX, name))
        pre, playoff = tracker_args(season, day)
        for label, f in snapshots(feed):
            out.append((f"{name} {label}", run_live_odds(script, cwd, env_season, pre, playoff, f)))
    # the playoff path on the real Sidearm feed (it was a playoff game; the tracker passes the flag
    # when the season data says so)
    feed = load(os.path.join(FIX, POTSDAM[0]))
    for label, f in snapshots(feed, 4):
        out.append((f"{POTSDAM[0]} playoff {label}", run_live_odds(script, cwd, env_season, DEFAULT_PRE, True, f)))
    return out


def import_tracker():
    sys.dont_write_bytecode = True
    if TRACKER_DIR not in sys.path:
        sys.path.insert(0, TRACKER_DIR)
    import tracker
    return tracker


def render(lines, season_lines):
    return "".join(f"{a}\t{b}\n" for a, b in lines) + "".join(f"season_line {n}\t{s}\n" for n, s in season_lines)


def season_lines(tracker):
    S = load(SEASON_FIXTURE)
    return [(n, tracker.season_line(n)) for n in sorted(S["players"], key=int) + ["99"]]


def build_golden():
    """The golden text from today's code, laid out as the workflow runs it."""
    tmp = tempfile.mkdtemp()
    try:
        published_layout(tmp, SEASON_FIXTURE)
        lines = golden_lines(os.path.join("alerts", "live_odds.js"), tmp, "data/season.json", load(SEASON_FIXTURE))
        tracker = import_tracker()
        saved = os.environ.get("RDL_SEASON")
        os.environ["RDL_SEASON"] = SEASON_FIXTURE
        try:
            sl = season_lines(tracker)
        finally:
            if saved is None:
                os.environ.pop("RDL_SEASON", None)
            else:
                os.environ["RDL_SEASON"] = saved
        return render(lines, sl)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(os.path.exists(SITE_SEASON), "no built site here (site/data/season.json)")
class SiteSeason(unittest.TestCase):
    """The built season data still has what the alerts read."""

    def test_current_site_season_keeps_the_contract(self):
        bad = contract_problems(load(SITE_SEASON), strict=False)
        self.assertFalse(bad, "site/data/season.json broke what the alerts read:\n  " + "\n  ".join(bad[:10]))

    @unittest.skipUnless(NODE, "node not found")
    def test_tracker_gets_odds_from_the_current_site(self):
        # the whole alert path on today's data: tracker.live_odds -> season.json -> live_odds.js
        tracker = import_tracker()
        tmp = tempfile.mkdtemp()
        here, env = os.getcwd(), dict(os.environ)
        try:
            published_layout(tmp, SITE_SEASON)
            os.chdir(tmp)
            os.environ.update(RDL_LIVE_ODDS="alerts/live_odds.js", RDL_SEASON="data/season.json")
            S = load(SITE_SEASON)
            day = next((g.get("date") for g in S.get("games") or [] if g.get("playoff") is not True), None)
            if day is None or not S.get("players"):
                self.skipTest("no regular-season games or player totals in the built season yet")
            feed = load(os.path.join(FIX, WILLIAMS[0]))
            o = tracker.live_odds(feed, day)
            self.assertIsInstance(o, dict)
            self.assertEqual(sorted(o), ["final", "left", "p", "period", "shots"])
            self.assertAlmostEqual(sum(o["p"]), 1.0, places=6)
            first = sorted(S["players"], key=int)[0]
            self.assertTrue(tracker.season_line(first).startswith("Season ("))
        finally:
            os.chdir(here)
            os.environ.clear()
            os.environ.update(env)
            shutil.rmtree(tmp, ignore_errors=True)


class FrozenSeason(unittest.TestCase):
    def test_fixture_keeps_the_contract_and_stays_small(self):
        bad = contract_problems(load(SEASON_FIXTURE))
        self.assertFalse(bad, "\n".join(bad[:10]))
        self.assertLess(os.path.getsize(SEASON_FIXTURE), 150_000)

    def test_live_site_check_allows_a_preseason_file(self):
        # Aug 1 to the first converted game: no goalies, pp or player totals yet, an opponent without pp
        T = copy.deepcopy(load(SEASON_FIXTURE))
        T["goalies"], T["pp"], T["players"], T["est_toi"] = {}, {}, {}, {}
        self.assertEqual(contract_problems(T, strict=False), [])
        self.assertNotEqual(contract_problems(T), [])
        T["games"][0]["playoff"] = 0          # formats are still checked
        self.assertNotEqual(contract_problems(T, strict=False), [])

    def test_contract_check_catches_breaks(self):
        S = load(SEASON_FIXTURE)
        for path, value in ((("games", 0, "date"), "12/1/2026"), (("games", 0, "playoff"), 0),
                            (("games", 0, "pre"), [2.6, 2.4]), (("team",), ""), (("pp", "Cortland"), 1.1),
                            (("players", "10", "pm"), "+2"), (("est_toi", "10", "toi"), None)):
            T = copy.deepcopy(S)
            box = T
            for k in path[:-1]:
                box = box[k]
            box[path[-1]] = value
            self.assertNotEqual(contract_problems(T), [], f"{path} = {value!r} went unnoticed")
        T = copy.deepcopy(S)
        T["players"] = {"#" + k: v for k, v in T["players"].items()}
        self.assertNotEqual(contract_problems(T), [])
        T = copy.deepcopy(S)
        T["schedule"] = T.pop("games")
        self.assertNotEqual(contract_problems(T), [])


@unittest.skipUnless(NODE, "node not found")
class GoldenOdds(unittest.TestCase):
    """live_odds.js on saved Cortland feeds, byte for byte."""

    @classmethod
    def setUpClass(cls):
        with open(GOLDEN, encoding="utf-8") as f:
            cls.golden = f.read()

    def test_published_layout_matches_golden(self):
        got = build_golden()
        if got != self.golden:
            want, have = self.golden.splitlines(), got.splitlines()
            diff = [f"  want {a}\n  got  {b}" for a, b in zip(want, have) if a != b][:5]
            self.fail(f"live odds changed ({len(want)} lines expected, {len(have)} got); first differences:\n"
                      + "\n".join(diff) + "\nIf this is meant, refreeze: python3 test_alert_contract.py --freeze")

    def test_repo_layout_matches_published(self):
        # tools/live_odds.js run from the repo (the Mac tracker) gives the same as the published copy
        lines = golden_lines(LIVE_ODDS_JS, HERE, SEASON_FIXTURE, load(SEASON_FIXTURE))
        self.assertEqual(render(lines, []), "".join(l for l in self.golden.splitlines(True)
                                                    if not l.startswith("season_line ")))

    def test_tracker_live_odds_reads_the_same(self):
        tracker = import_tracker()
        tmp = tempfile.mkdtemp()
        here, env = os.getcwd(), dict(os.environ)
        try:
            published_layout(tmp, SEASON_FIXTURE)
            os.chdir(tmp)
            os.environ.update(RDL_LIVE_ODDS="alerts/live_odds.js", RDL_SEASON="data/season.json")
            want = dict(l.split("\t", 1) for l in self.golden.splitlines())
            for name, day in (WILLIAMS, POTSDAM):
                feed = load(os.path.join(FIX, name))
                self.assertEqual(norm(json.dumps(tracker.live_odds(feed, day))), want[f"{name} full/{len(feed['Plays'])}"])
            # the game in the season data got its own pre-game odds and the goalie/power-play adjustments
            self.assertNotEqual(want[f"{WILLIAMS[0]} 0/{len(load(os.path.join(FIX, WILLIAMS[0]))['Plays'])}"],
                                run_live_odds("alerts/live_odds.js", tmp, "data/season.json", DEFAULT_PRE, False,
                                              next(snapshots(load(os.path.join(FIX, WILLIAMS[0]))))[1]))
        finally:
            os.chdir(here)
            os.environ.clear()
            os.environ.update(env)
            shutil.rmtree(tmp, ignore_errors=True)

    def test_output_shape(self):
        for line in self.golden.splitlines():
            label, out = line.split("\t", 1)
            if label.startswith("season_line "):
                continue
            o = json.loads(out)
            self.assertEqual(sorted(o), ["final", "left", "p", "period", "shots"], label)
            self.assertEqual(len(o["p"]), 3, label)
            self.assertAlmostEqual(sum(o["p"]), 1.0, places=6, msg=label)
            self.assertEqual(len(o["shots"]), 2, label)
            self.assertTrue(is_int(o["period"]) and is_int(o["left"]), label)
        self.assertIn("season_line 99\tNone", self.golden)
        self.assertRegex(self.golden, r"season_line \d+\tSeason \(\d+ gp\): \d+G \d+A, \d+ SOG, \+/- [+-]\d+")


@unittest.skipUnless(NODE, "node not found")
class OddsModule(unittest.TestCase):
    def test_odds_js_loads_as_commonjs(self):
        js = ("const O = require(process.argv[1]);"
              "const need = ['side', 'walk', 'prob', 'withPP', 'goalieAdjust', 'headerClock'];"
              "const miss = need.filter((k) => typeof O[k] !== 'function');"
              "if (miss.length) { console.error('missing: ' + miss); process.exit(1); }"
              "if (typeof window !== 'undefined' || typeof document !== 'undefined') process.exit(2);"
              "process.stdout.write('ok');")
        r = subprocess.run([NODE, "-e", js, ODDS_JS], capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout), (0, "ok"), r.stderr)

    def test_side_finds_cortland(self):
        js = ("const O = require(process.argv[1]); const fs = require('fs');"
              "process.stdout.write(process.argv.slice(2).map((p) => O.side(JSON.parse(fs.readFileSync(p)), 'cortland')).join(' '));")
        r = subprocess.run([NODE, "-e", js, ODDS_JS, os.path.join(FIX, WILLIAMS[0]), os.path.join(FIX, POTSDAM[0])],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout, "VisitingTeam HomeTeam", r.stderr)


class Legacy(unittest.TestCase):
    """Things installed phones and the published alerts already rely on."""

    def read(self, *p):
        with open(os.path.join(HERE, *p), encoding="utf-8") as f:
            return f.read()

    def test_manifest_scope(self):
        m = json.loads(self.read("web", "manifest.json"))
        self.assertEqual((m.get("id"), m.get("start_url"), m.get("scope")), ("./", "./", "./"))

    def test_service_worker(self):
        sw = self.read("web", "sw.js")
        self.assertRegex(sw, r'const CACHE = "rdl-v2";')
        self.assertRegex(sw, r'k\.startsWith\("rdl-"\) && k !== CACHE')
        click = sw[sw.index('addEventListener("notificationclick"'):]
        self.assertRegex(click, r'\(e\.notification\.data && e\.notification\.data\.url\) \|\| "\./#today"')

    def test_version_meta(self):
        self.assertIn("<head>", self.read("web", "app.html"))        # where export_site.py puts it
        self.assertIn('<meta name="rdl-version" content="{v}">', self.read("export_site.py"))
        if os.path.exists(SITE_PAGE):
            with open(SITE_PAGE, encoding="utf-8") as f:
                self.assertRegex(f.read(), r'<meta name="rdl-version" content="[0-9a-f]{12}">')

    def test_require_rewrite_still_applies(self):
        self.assertIn(REWRITE[0], self.read("tools", "live_odds.js"))
        self.assertIn(".replace('%s', '%s')" % REWRITE, self.read("export_site.py"))
        self.assertIn("process.env.RDL_SEASON", self.read("tools", "live_odds.js"))

    def test_workflows(self):
        for w in ("alerts.yml", "season.yml"):
            self.assertTrue(os.path.exists(os.path.join(WORKFLOWS, w)), w)
        wf = self.read(".github", "workflows", "alerts.yml")
        self.assertRegex(wf, r"RDL_LIVE_ODDS: alerts/live_odds\.js")
        self.assertRegex(wf, r"RDL_SEASON: data/season\.json")


def workflow_jobs(text):
    """A workflow's jobs as {name: its lines}, cut at the two-space-indented job names under jobs:."""
    body = text[text.index("\njobs:") + 6:]
    parts = re.split(r"(?m)^  ([A-Za-z_][\w-]*):\s*(?:#.*)?$", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def workflow_top(text):
    """The workflow's lines above jobs: (its triggers, concurrency and default permissions)."""
    return text[:text.index("\njobs:")]


class AlertWorkflows(unittest.TestCase):
    """The workflows the alerts run in: what the family's ntfy alerts need, and what keeps keys apart."""

    def read(self, name):
        with open(os.path.join(WORKFLOWS_UNDER_TEST, name), encoding="utf-8") as f:
            return f.read()

    def test_ntfy_alerts_keep_what_they_need(self):
        wf = self.read("alerts.yml")
        top = workflow_top(wf)
        self.assertRegex(top, r'cron: "\*/15 \* \* \* \*"')
        self.assertRegex(top, r"group: game-alerts\s+cancel-in-progress: false")
        job = workflow_jobs(wf)["alerts"]
        self.assertRegex(job, r"NTFY_TOPIC: \$\{\{ secrets\.NTFY_TOPIC \}\}")
        self.assertRegex(job, r"alerts/tracker\.py cloud")
        for step in ("restore", "save"):     # the saved state: same file, same keys, so nothing is sent twice
            self.assertRegex(job, r"actions/cache/%s@[0-9a-f]{40}[^\n]*\n\s+(?:if: [^\n]+\n\s+)?with:\n"
                                  r"\s+path: alerts-state\.json\n\s+key: alerts-state-\$\{\{ github\.run_id \}\}" % step)

    def test_no_team_or_date_written_in(self):
        wf = self.read("alerts.yml")
        self.assertNotRegex(wf.lower(), r"cortland")
        self.assertNotRegex(wf, r"20\d\d-\d\d-\d\d")

    def test_app_alert_keys_only_behind_the_switch(self):
        wf = self.read("alerts.yml")
        for key in ("VAPID_PRIVATE_KEY", "SUPABASE_SECRET_KEY"):
            lines = [l for l in wf.splitlines() if "secrets." + key in l]
            for l in lines:
                self.assertRegex(l, r"\$\{\{ vars\.WEB_PUSH == 'on' && secrets\.%s \|\| '' \}\}" % key, l)

    def test_the_next_run_starts_from_its_own_job(self):
        wf = self.read("alerts.yml")
        top, jobs = workflow_top(wf), workflow_jobs(wf)
        self.assertNotRegex(top, r"actions: write")
        self.assertRegex(top, r"permissions:\n  contents: read\s*$")
        self.assertNotRegex(jobs["alerts"], r"actions: write")
        self.assertNotIn("gh workflow run", jobs["alerts"])
        chain = jobs.get("chain", "")
        self.assertRegex(chain, r"needs: alerts")
        self.assertRegex(chain, r"if: needs\.alerts\.result == 'success' && needs\.alerts\.outputs\.chain == 'yes'")
        self.assertRegex(chain, r"permissions:\n\s+actions: write[^\n]*\n\s+contents: read\n")
        self.assertNotRegex(chain, r"secrets\.")
        # it asks first whether another run is already queued or running (tracker.py chain-check, 10 = yes)
        self.assertLess(chain.index("tracker.py chain-check"), chain.index("gh workflow run alerts.yml"))
        self.assertRegex(chain, r'if \[ "\$rc" = "10" \]; then exit 0; fi')
        # and only after the run above saved its state
        self.assertRegex(jobs["alerts"], r"cache/save@[0-9a-f]{40}[^\n]*\n\s+if: always\(\)")

    def test_one_failed_start_doesnt_end_the_chain(self):
        # the hand-over's own script, run in bash as Actions runs it (-e -o pipefail), with a fake gh: a start that
        # GitHub refuses once is tried again; one that failed but went through isn't started twice; 3 failures fail
        # the job (so the health check sees it) after 2 waits
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("no bash")
        chain = workflow_jobs(self.read("alerts.yml"))["chain"]
        m = re.search(r"(?ms)- name: Start the next run\n.*?^( +)run: \|\n(.*?)(?=^\1\S|\Z)", chain)
        self.assertTrue(m, "the chain job has a 'Start the next run' step")
        lines = m.group(2).splitlines()
        pad = min(len(l) - len(l.lstrip()) for l in lines if l.strip())
        script = "\n".join(l[pad:] for l in lines) + "\n"
        fake_gh = r'''#!%s
import json, os, sys
d = os.environ["FAKE"]
log = lambda what: open(os.path.join(d, "log"), "a").write(what + "\n")
starts = lambda: sum(1 for l in open(os.path.join(d, "log")) if l.startswith("start")) if os.path.exists(os.path.join(d, "log")) else 0
if sys.argv[1:3] == ["run", "list"]:
    log("list")
    if os.environ.get("LIST") == "fail":
        sys.exit(1)
    runs = [{"databaseId": 1, "status": "in_progress", "displayTitle": "Game alerts (cloud)"}]
    if os.environ.get("LIST") == "busy" or (os.environ.get("WENT_THROUGH") and starts()):
        runs.append({"databaseId": 2, "status": "queued", "displayTitle": "Game alerts (cloud)"})
    print(json.dumps(runs))
elif sys.argv[1:3] == ["workflow", "run"]:
    n = starts() + 1
    log("start " + " ".join(sys.argv[3:]))
    sys.exit(1 if n <= int(os.environ.get("FAIL", "0")) else 0)
else:
    sys.exit(2)
''' % sys.executable

        def run(**env):
            with tempfile.TemporaryDirectory() as tmp:
                fake, work = os.path.join(tmp, "bin"), os.path.join(tmp, "work")
                os.makedirs(fake)
                os.makedirs(os.path.join(work, "alerts"))
                shutil.copy(os.path.join(HERE, "alerts", "tracker.py"), os.path.join(work, "alerts", "tracker.py"))
                for name, text in (("gh", fake_gh), ("sleep", '#!/bin/sh\necho "sleep $1" >> "$FAKE/log"\n'),
                                   ("python3", '#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)):
                    with open(os.path.join(fake, name), "w") as f:
                        f.write(text)
                    os.chmod(os.path.join(fake, name), 0o755)
                e = {"PATH": fake + os.pathsep + os.environ.get("PATH", ""), "FAKE": tmp, "GITHUB_RUN_ID": "1",
                     "GITHUB_REPOSITORY": "SomeFan/hockey-live", **env}
                r = subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=work, env=e,
                                   capture_output=True, text=True, timeout=60)
                path = os.path.join(tmp, "log")
                log = open(path).read().split("\n") if os.path.exists(path) else []
                return r.returncode, [l for l in log if l.startswith("start")], [l for l in log if l.startswith("sleep")]

        rc, starts, sleeps = run()
        self.assertEqual((rc, len(starts), sleeps), (0, 1, []))
        self.assertEqual(starts[0], "start alerts.yml -R SomeFan/hockey-live --ref main -f mode=cloud")
        rc, starts, sleeps = run(FAIL="1")                     # one refusal: tried again after a wait
        self.assertEqual((rc, len(starts), len(sleeps)), (0, 2, 1))
        rc, starts, sleeps = run(FAIL="2")
        self.assertEqual((rc, len(starts), len(sleeps)), (0, 3, 2))
        rc, starts, sleeps = run(FAIL="9")                     # GitHub down: 3 tries, then the job fails
        self.assertNotEqual(rc, 0)
        self.assertEqual((len(starts), len(sleeps)), (3, 2))
        rc, starts, _ = run(FAIL="1", WENT_THROUGH="1")       # "failed" but queued: not started twice
        self.assertEqual((rc, len(starts)), (0, 1))
        rc, starts, _ = run(LIST="busy")                      # another game-day run is waiting: none started
        self.assertEqual((rc, len(starts)), (0, 0))
        rc, starts, _ = run(LIST="fail")                      # the list can't be read: start one anyway
        self.assertEqual((rc, len(starts)), (0, 1))

    def test_checkouts_keep_no_token(self):
        for name in ("alerts.yml", "supabase-backup.yml"):
            for job, text in workflow_jobs(self.read(name)).items():
                if "contents: write" in text:
                    continue                 # (the backup's save job pushes with it)
                for m in re.finditer(r"actions/checkout@[0-9a-f]{40}[^\n]*\n((?:\s{8,}[^\n]*\n)*)", text):
                    self.assertRegex(m.group(1), r"persist-credentials: false", "%s: %s" % (name, job))

    def test_season_nudge_checks_for_a_running_alert_run(self):
        wf = self.read("season.yml")
        i = wf.index("gh workflow run alerts.yml")
        self.assertIn("gh run list", wf[:i][-800:])
        self.assertRegex(wf, r"gh workflow run alerts\.yml -R \"\$GITHUB_REPOSITORY\" --ref main -f mode=cloud")

    def test_test_dry_and_check_runs_never_stand_in_for_a_game_day_run(self):
        # they never start the next run, so a waiting one mustn't stop the chain, the season nudge or the Mac
        wf = self.read("alerts.yml")
        m = re.search(r"(?m)^run-name: (.+)$", workflow_top(wf))
        self.assertTrue(m, "alerts.yml names each run after its mode")
        title = lambda mode: m.group(1).replace("${{ inputs.mode || 'cloud' }}", mode or "cloud")
        self.assertIn("${{ inputs.mode || 'cloud' }}", m.group(1))
        tracker = import_tracker()
        import cloudwatch
        for mode in ("test", "dry", "check"):
            self.assertRegex(title(mode), tracker.NOT_A_GAME_RUN)
            self.assertRegex(title(mode), cloudwatch.NOT_A_GAME_RUN)
        for mode in ("cloud", None):                       # a scheduled run has no inputs: cloud
            self.assertNotRegex(title(mode), tracker.NOT_A_GAME_RUN)
        self.assertRegex(workflow_jobs(wf)["chain"], r"gh run list [^\n]*--json databaseId,status,displayTitle ")
        nudge = self.read("season.yml")
        q = re.search(r"gh run list [^\n]*--json status,displayTitle --jq '([^']+)'", nudge)
        self.assertTrue(q, "the season nudge reads each run's name")
        jq = shutil.which("jq")
        if jq:                                            # the nudge's own filter, on a sample list
            runs = [{"status": "queued", "displayTitle": title("test")}, {"status": "in_progress", "displayTitle": title("dry")},
                    {"status": "completed", "displayTitle": title("cloud")}]
            count = lambda rs: subprocess.run([jq, q.group(1)], input=json.dumps(rs), capture_output=True, text=True).stdout.strip()
            self.assertEqual(count(runs), "0")
            self.assertEqual(count(runs + [{"status": "queued", "displayTitle": title("cloud")}]), "1")
            self.assertEqual(count([{"status": "queued", "displayTitle": "Game alerts"}]), "1")     # named before
        with open(os.path.join(HERE, "cloudwatch.py"), encoding="utf-8") as f:
            self.assertIn('"status,createdAt,event,displayTitle"', f.read())

    def test_the_mode_is_a_fixed_list_and_anything_else_is_refused(self):
        # a typed "Test" or "cloud " used to fall through to a full cloud run whose title the chain, the nudge and
        # the Mac don't treat as a test run, nor as a game-day run that hands over: it could follow the game, count
        # as cover and never start the next run
        wf = self.read("alerts.yml")
        m = re.search(r"(?ms)^      mode:\n(.*?)(?=^    \S|^  \S|^\S)", workflow_top(wf))
        self.assertTrue(m, "alerts.yml has a mode input")
        self.assertRegex(m.group(1), r"(?m)^        type: choice$")
        opts = re.search(r"(?m)^        options: \[([^\]]*)\]$", m.group(1))
        self.assertTrue(opts, "the mode's options are listed")
        self.assertEqual([o.strip() for o in opts.group(1).split(",")], ["cloud", "test", "dry", "check"])
        self.assertRegex(m.group(1), r"(?m)^        default: cloud$")
        case = re.search(r'(?ms)^( *)case "\$MODE" in\n.*?^\1esac$', wf)
        self.assertTrue(case, "the run step picks what to do by mode")
        script = "\n".join(line[len(case.group(1)):] for line in case.group(0).splitlines())
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("no bash")
        def run(mode):
            r = subprocess.run([bash, "-c", 'PY=echo\n' + script], env={"MODE": mode, "PATH": os.environ.get("PATH", "")},
                               capture_output=True, text=True)
            return r.returncode, r.stdout
        rc, out = run("cloud")
        self.assertEqual((rc, out.strip()), (0, "alerts/tracker.py cloud --lookahead 75"))
        self.assertEqual(run("test"), (0, "alerts/tracker.py test\n"))
        for typed in ("Test", "cloud ", "CLOUD", "dry-run", "x"):
            rc, out = run(typed)
            self.assertNotEqual(rc, 0, typed)
            self.assertNotIn("tracker.py", out, typed)
        # and if a run were ever titled loosely, it still doesn't count as cover anywhere
        tracker = import_tracker()
        import cloudwatch
        for title in ("Game alerts (Test)", "Game alerts ( dry ) ", "Game alerts (CHECK)"):
            self.assertRegex(title, tracker.NOT_A_GAME_RUN)
            self.assertRegex(title, cloudwatch.NOT_A_GAME_RUN)
        self.assertEqual(tracker.NOT_A_GAME_RUN.pattern, cloudwatch.NOT_A_GAME_RUN.pattern)
        jq = shutil.which("jq")
        q = re.search(r"gh run list [^\n]*--json status,displayTitle --jq '([^']+)'", self.read("season.yml"))
        if jq and q:
            runs = [{"status": "queued", "displayTitle": t} for t in ("Game alerts (Test)", "Game alerts ( dry ) ")]
            out = subprocess.run([jq, q.group(1)], input=json.dumps(runs), capture_output=True, text=True).stdout.strip()
            self.assertEqual(out, "0")

    def test_backup_key_never_meets_the_push_right(self):
        wf = self.read("supabase-backup.yml")
        self.assertNotRegex(workflow_top(wf), r"contents: write")
        jobs = workflow_jobs(wf)
        keyed = [j for j, t in jobs.items() if "secrets.SUPABASE_SECRET_KEY" in t]
        self.assertTrue(keyed)
        for j in keyed:
            self.assertNotRegex(jobs[j], r"contents: write", j)
            self.assertRegex(jobs[j], r"permissions:\n\s+contents: read\n", j)
        for j, t in jobs.items():
            if "contents: write" in t:
                self.assertNotRegex(t, r"secrets\.", j)
                self.assertNotRegex(t, r"python3? ", j)          # runs none of the repo's code
        # the key reaches only the step that uses it
        for j in keyed:
            self.assertNotRegex(jobs[j], r"(?m)^    env:\n(?:      .*\n)*      SUPABASE_SECRET_KEY", j)


if __name__ == "__main__":
    if "--freeze-season" in sys.argv:
        os.makedirs(FIX, exist_ok=True)
        with open(SEASON_FIXTURE, "w", encoding="utf-8") as f:
            json.dump(trim_season(load(SITE_SEASON)), f, indent=1, ensure_ascii=False)
            f.write("\n")
        print(f"wrote {os.path.relpath(SEASON_FIXTURE, HERE)} ({os.path.getsize(SEASON_FIXTURE)} bytes)")
        sys.exit(0)
    if "--freeze" in sys.argv:
        text = build_golden()
        with open(GOLDEN, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {os.path.relpath(GOLDEN, HERE)} ({len(text.splitlines())} lines)")
        sys.exit(0)
    unittest.main()
