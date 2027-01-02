#!/usr/bin/env python3
"""The write fence (DESIGN 12.1): building another league changes nothing D3 women's owns.   python3 test_league_fence.py

A made-up league, fixtures/league-fence/ (never a real league: registry/test-fence holds D3 women's settings copied
or made up, 8 teams in two conferences with the registry's optional fields; data/boxscores.json a box-score cache
whose names are written the ways pages and feeds write them, rank marks, markup, trailing spaces, a short code,
double-encoded UTF-8, plus three games against names the registry can't place; pages/box.html a box score), is
built in a copy of this tree (tools/golden.copy_tree; the frozen D3 women's site data, fixtures/site/data, as its
site/data) in its own process: RDL_LEAGUE=test-fence, the made-up registry through RDL_TEST_REGISTRY (read only
under the gate's network block, league.py), the clock at the golden's moment, sleeps skipped. The build runs the
league-aware writers: the ratings fit, the box-score reader, play-by-play, the team, conference and search files,
the prediction log, a cached page, the live-folder file and the unmatched-names report.

Every file in the copy is hashed (sha256) before and after. The only changes allowed are the league's own: under
data/leagues/test-fence/, site/data/test-fence/, and data/cache names starting "test-fence--". Anything else
changed, added or removed fails, naming the file. The build must also have written into each of those places
(so a build that wrote nothing can't pass), emit no bare id (no team's slug without "tf--", DESIGN 12.3) and
leave out and report exactly the names the registry can't place.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import golden  # noqa: E402

LEAGUE = "test-fence"
FIXTURE = os.path.join(HERE, "fixtures", "league-fence")
# the league's own places in a tree (paths.py's layout for a league that isn't D3 women's)
OWN = ("data/leagues/test-fence/", "site/data/test-fence/", "data/cache/test-fence--")
SKIP = re.compile(r"(^|/)__pycache__/|\.pyc$")
# names in the corpus the registry can't place: outside teams, and a code two teams share (no context given)
UNPLACED = {"Zulu State", "Outside Tech", "ASU"}

# The network, answered at the fetch layer only (ratings.get: every page the crawl, the schedule reader, NCAA.com's
# scoreboards and Sidearm's game list ask for; boxscore.get: play-by-play), from pages made here: each of six teams'
# schedule page lists its one game on Dec 12 (Golf and Hotel have none: NCAA.com's upcoming list is read for them),
# NCAA.com's days have no games, Sidearm's list has one game on Dec 4 (Charlie against Zulu State, outside the league),
# one box score (BOX_KEY) is pages/box.html, so play-by-play converts one game. Everything else fails as offline. ASKED: every URL asked.
# Also the NCAA bracket, fence_bracket/fence_play: the made-up league's 4-team field has no bracket of its own until
# the bracket templates (R3); only the bracket is stubbed, ncaa.build/simulate run.
FETCH = r"""
import json as _json, re as _re
FENCE_GAMES = [("Alpha", "Bravo"), ("Charlie", "Delta"), ("Echo", "Foxtrot")]
ASKED = []


def _site(team):
    return "https://" + team.lower() + ".example"


def schedule_html(team):
    rows = []
    for h, a in FENCE_GAMES:
        if team in (h, a):
            opp, kind = (a, "home") if team == h else (h, "away")
            rows.append('<li class="sidearm-schedule-game sidearm-schedule-' + kind + '-game"><div class="sidearm-schedule-game-'
                        'opponent-date"><span>Dec 12 (Sat)</span><span>3:00 PM</span></div><div class="sidearm-schedule-game-'
                        'opponent-name"><a href="' + _site(opp) + '/">' + opp + '</a></div></li>')
    return ("<html><head><title>2026-27 Men's Ice Hockey Schedule - " + team + "</title></head><body><ul>\n"
            + "\n".join(rows) + "\n</ul></body></html>")


def fake_get(url, tries=3):
    ASKED.append(url)
    host = _re.sub(r"^https?://", "", url).split("/")[0]
    if host == "aggregation-service.sidearmsports.com":      # Dec 4 (the build's day): one game against an outside team
        return _json.dumps({"data": [{"id": 9001, "sport": {"shortname": "mhockey"}, "division": {"name": "TEST"},
                                      "home_team": {"name": "#3 Charlie University"}, "away_team": {"name": "Zulu State"},
                                      "media": {"livestats": ""}, "date_info": {"datetime_utc": "2026-12-05T00:00:00Z",
                                                                                "time": "7:00 PM"}}]
                                     if "start_date=2026-12-04T05" in url else []})
    if host == "www.ncaa.com":
        return "<html><body>no games</body></html>"
    team = next((h.title() for h in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot") if host == h + ".example"), None)
    if team and "/schedule/" in url:
        return schedule_html(team)
    raise OSError("not one of the fence's pages: " + url)


BOX_KEY = "fence0.example/sports/mens-ice-hockey/stats/2026-27/x/boxscore/100"      # Alpha-Bravo: pages/box.html


def fake_box(url):
    ASKED.append(url)
    if url == "https://" + BOX_KEY:        # one box score converts (pbp's write path); the rest fail (its failure branch)
        with open("fixtures/league-fence/pages/box.html") as f:     # both children run in the tree's root
            return f.read()
    raise OSError("no play-by-play page in the fence: " + url)


def fence_bracket(field_npi, conf_of=None):
    t = sorted(field_npi, key=lambda x: (-field_npi[x], x))
    return {"seeds": [], "first_round": [(t[0], t[3]), (t[1], t[2])], "quarters": []}


def fence_play(br, nv, S, host=None):
    reach, won = {}, []
    for h, v in br["first_round"]:
        reach[h] = reach[v] = 3
        w, _ = S.playoff(h, v, neutral=True)
        reach[w] = 4
        won.append(w)
    w, _ = S.playoff(won[0], won[1], neutral=True)
    reach[w] = 5
    return reach


def install():
    import ratings, boxscore, ncaa
    ratings.get, boxscore.get = fake_get, fake_box
    ncaa.build_bracket, ncaa.play_ncaa = fence_bracket, fence_play
"""

CHILD = r"""
import json, os, shutil, sys, time
root, fixture, epoch = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.join(root, "testenv"))
import fakeclock
fakeclock.fake_now(epoch)
time.sleep = lambda s: None
os.chdir(root)
sys.path.insert(0, root)
import paths, league
L = league.current()
assert L.id == "test-fence" and not paths.legacy(L), L
site = os.path.join(root, "site")
report = {}
# the league's tracked data starts as the fixture's (what a crawl would have saved), plus one game of last season:
# the Aug 1 turnover (ratings.load_cache) moves it to the league's untracked cache
os.makedirs(paths.repo_data(root), exist_ok=True)
with open(os.path.join(fixture, "data", "boxscores.json")) as f:
    box = json.load(f)
box["games"]["old.example/sports/mens-ice-hockey/stats/2025-26/x/boxscore/1"] = {
    "date": "2026-02-14", "home": "Alpha", "away": "Bravo", "gh": 2, "ga": 1, "sh": 30, "sa": 25, "ot": False, "so": False,
    "neutral": False, "names": ["Alpha", "Bravo"]}
with open(paths.repo_data(root, "boxscores.json"), "w") as f:
    json.dump(box, f)
exec(FETCH)
install()
import ratings
report["archived"] = len(ratings.load_cache()["games"])
ratings.crawl(verbose=False)       # seeded from the registry's sites (no build team): the fence's pages
with open(os.path.join(fixture, "pages", "box.html")) as f:
    report["parse_box"] = ratings.parse_box(f.read())
R = ratings.cmd_fit()
import ncaa, teams, predlog, netcache, livehost, pbp
games = ratings.unique_games(ratings.load_cache())
report["schedule"] = ncaa.season_games(ratings.SEASON)[1]      # schedules/<season>.json, ncaa-days.json, ncaa-upcoming.json
report["rules_checks"] = ncaa.rules_checks()
report["past_added"] = ncaa.PAST_ADDED
played = [dict(g, conf=ncaa.CONF.get(g["home"]) == ncaa.CONF.get(g["away"]), post=False) for g in games]
remaining = [{"date": "2026-12-05", "home": "Alpha", "away": "Hotel", "neutral": False, "conf": False, "post": False}]
teams.write_league_pages(site, played, None, updated="2026-12-04T12:00")
built = teams.build(site, played=played, remaining=remaining, R=R, ncaa_out={}, feeds=[], known={}, logged={}, names={})
report["teams"] = [t["slug"] for t in built["teams"]]
report["track_record"] = predlog.update(played, remaining, R)
report["cached"] = netcache.cached("fence-probe.html", lambda: "<html>probe</html>")
report["folders"] = livehost.resolve_all(["https://alpha.example", "https://bravo.example"], sleep=lambda s: None,
    fetch=lambda url: ('livestats_foldername = "alphafold"' if "alpha" in url else "no folder here", url))
try:
    pbp.main()                      # one box score converts (FETCH), the rest fail, into the league's pbp folder
except SystemExit:
    pass
report["unmatched_report"] = ratings.unmatched_report()
report["unmatched"] = ratings.UNMATCHED
report["asked"] = ASKED
print("FENCE-REPORT " + json.dumps(report, sort_keys=True, default=str))
"""

# then the whole build, as update.py runs it (build_league.py: crawl -> fit -> pbp -> every export section, in the
# staging copies, the swap), in a process of its own, the network answered by FETCH (installed once build_league has
# set the league's staging folder, before the engine is imported)
BUILD_CHILD = r"""
import json, os, sys, time
root, epoch = sys.argv[1], float(sys.argv[2])
sys.path.insert(0, os.path.join(root, "testenv"))
import fakeclock
fakeclock.fake_now(epoch)
time.sleep = lambda s: None
os.chdir(root)
sys.path.insert(0, root)
exec(FETCH)
import build_league
run = build_league.run_steps


def fetch_stubbed(*a, **k):
    install()
    return run(*a, **k)


build_league.run_steps = fetch_stubbed
code = build_league.main(["test-fence", "--out", os.path.join(root, "site")])
print("FENCE-BUILD " + json.dumps({"code": code, "asked": ASKED}))
"""


def digest(root):
    """{rel: sha256} of every file under root (.git and compiled Python left out)."""
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if SKIP.search(rel) or os.path.islink(p):
                continue
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
            out[rel] = h.hexdigest()
    return out


def guarded_placeholders():
    """{rel: placeholder text} for D3 women's site data files the fence copy must hold: every site/data/ file in the golden
    manifest (fixtures/golden/d3w.json), each with its recorded entry, and site/data/leagues.json and today.json."""
    with open(os.path.join(HERE, "fixtures", "golden", "d3w.json")) as f:
        files = json.load(f)["files"]
    out = {rel: json.dumps({"fence_placeholder": v}, sort_keys=True) for rel, v in files.items() if rel.startswith("site/data/")}
    for rel in ("site/data/leagues.json", "site/data/today.json"):
        out.setdefault(rel, json.dumps({"fence_placeholder": rel}))
    return out


def own(rel):
    return rel.startswith(OWN)


def violations(before, after):
    """Every file outside the league's own places that the build changed, added or removed: [(what, rel)]."""
    out = []
    for rel in sorted(set(before) | set(after)):
        if own(rel) or before.get(rel) == after.get(rel):
            continue
        out.append(("added" if rel not in before else "removed" if rel not in after else "changed", rel))
    return out


def strings(obj):
    """Every string in a JSON value, dict keys included."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)
    elif isinstance(obj, str):
        yield obj


class Fence(unittest.TestCase):
    """The rule itself, on made-up snapshots."""

    def test_a_change_outside_the_league_fails(self):
        before = {"data/ratings.json": "a", "data/leagues/test-fence/ratings.json": "b", "site/data/teams.json": "c"}
        after = {"data/ratings.json": "x", "data/leagues/test-fence/ratings.json": "y", "site/data/test-fence/teams.json": "z",
                 "data/cache/test-fence--p.html": "p", "data/cache/sched-x.html": "q"}
        self.assertEqual(violations(before, after), [("added", "data/cache/sched-x.html"), ("changed", "data/ratings.json"),
                                                     ("removed", "site/data/teams.json")])

    def test_nothing_changed_passes(self):
        snap = {"data/ratings.json": "a", "registry/d3-womens-hockey/teams.json": "b"}
        self.assertEqual(violations(snap, dict(snap)), [])


class Build(unittest.TestCase):
    """A real build of the made-up league in a copy of this tree."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rdl-fence-")
        cls.root = os.path.join(cls.tmp, "tree")
        golden.copy_tree(HERE, cls.root)
        site_data = os.path.join(cls.root, "site", "data")
        shutil.copytree(os.path.join(HERE, "fixtures", "site", "data"), site_data)   # D3 women's site data to guard
        # every other D3 women's site data file the golden manifest lists (season.json, teams.json, players.json,
        # scoreboard.json, health.json, games/...) and the index files update.py writes (leagues.json, today.json): a
        # placeholder where the fixtures have none, so the build deleting or editing one shows, not only creating one
        for rel, text in guarded_placeholders().items():
            p = os.path.join(cls.root, rel)
            if not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as f:
                    f.write(text)
        for top in ("index.html", "sw.js", "manifest.json"):
            with open(os.path.join(cls.root, "site", top), "w") as f:
                f.write("<!-- the fence's stand-in for the built app -->\n")
        cls.before = digest(cls.root)
        env = golden.build_env(cls.root)
        env.update(RDL_LEAGUE=LEAGUE, RDL_TEST_REGISTRY=os.path.join(cls.root, "fixtures", "league-fence", "registry"))
        prefix = f"FETCH = {FETCH!r}\n"
        r = subprocess.run([golden.python(), "-c", prefix + CHILD, cls.root, os.path.join(cls.root, "fixtures", "league-fence"),
                            str(golden.EPOCH)], cwd=cls.root, env=env, capture_output=True, text=True, timeout=600)
        cls.out, cls.code = r.stdout + r.stderr, r.returncode
        line = next((x for x in r.stdout.splitlines() if x.startswith("FENCE-REPORT ")), None)
        cls.report = json.loads(line[len("FENCE-REPORT "):]) if line else None
        cls.mid = digest(cls.root)
        # the whole build through build_league.py (every writer a real build runs), digested again
        b = subprocess.run([golden.python(), "-c", prefix + BUILD_CHILD, cls.root, str(golden.EPOCH)], cwd=cls.root, env=env,
                           capture_output=True, text=True, timeout=600)
        cls.build_out = b.stdout + b.stderr
        line = next((x for x in b.stdout.splitlines() if x.startswith("FENCE-BUILD ")), None)
        cls.build = json.loads(line[len("FENCE-BUILD "):]) if line else None
        cls.after = digest(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.assertEqual(self.code, 0, self.out[-3000:])
        self.assertIsNotNone(self.report, self.out[-3000:])

    def test_the_guarded_set_is_whole(self):
        # the D3 women's site files a league build must never touch are all in the 'before' snapshot (deleting one
        # would show), and the set can't shrink unnoticed
        for name in ("season", "teams", "players", "scoreboard", "health", "league", "leagues", "today"):
            self.assertIn(f"site/data/{name}.json", self.before, name)
        self.assertTrue([rel for rel in self.before if rel.startswith("site/data/games/")])
        self.assertTrue([rel for rel in self.before if rel.startswith("site/data/matters/")])
        self.assertLessEqual(set(guarded_placeholders()), set(self.before))

    def test_nothing_outside_the_league_changes(self):
        for when, snap in (("the writers' run", self.mid), ("the whole build", self.after)):
            bad = violations(self.before, snap)
            self.assertEqual(bad, [], f"the new league's build wrote outside its own folders ({when}):\n" +
                             "\n".join(f"  {what}: {rel}" for what, rel in bad[:40]))

    def test_the_whole_build_finishes(self):
        # build_league.py's run: crawl, fit, play-by-play and every export section, then the swap (health ok)
        self.assertIsNotNone(self.build, self.build_out[-3000:])
        with open(os.path.join(self.root, "site", "data", LEAGUE, "health.json")) as f:
            h = json.load(f)
        self.assertEqual(self.build["code"], 0, (h.get("error"), self.build_out[-3000:]))
        self.assertTrue(h["ok"], h)
        self.assertEqual(set(h["sections"].values()), {"ok"}, h["sections"])
        for rel in ("site/data/test-fence/ncaa.json", "data/leagues/test-fence/unmatched-names.json",
                    "data/leagues/test-fence/schedules/2026-27.json", "data/leagues/test-fence/ncaa-days.json"):
            self.assertIn(rel, self.after, rel)
        self.assertFalse([rel for rel in self.after if "/.stage-" in rel or "/.old-" in rel])

    def test_no_build_team_privileges(self):
        # build_team is null outside D3 women's (DESIGN 12.2): the crawl starts from the registry's sites, never the
        # focus team's; no what_matters for one team; no vs_cortland lists
        for asked in (self.report["asked"], self.build["asked"]):
            self.assertFalse([u for u in asked if "cortland" in u.lower()], asked)
            self.assertIn("https://alpha.example/sports/mens-ice-hockey/schedule/2026-27", asked)
        with open(os.path.join(self.root, "site", "data", LEAGUE, "ncaa.json")) as f:
            nc = json.load(f)
        self.assertNotIn("what_matters", nc)
        self.assertEqual(nc["rules"]["checks"], [])          # no past real field recorded: nothing to check against
        self.assertIsNone(nc["bracket"]["finals_site"])
        with open(os.path.join(self.root, "site", "data", LEAGUE, "teams", "tf--alpha.json")) as f:
            self.assertNotIn("vs_cortland", json.load(f))

    def test_it_reads_no_other_leagues_fixtures(self):
        self.assertEqual(self.report["rules_checks"], [])
        self.assertEqual(self.report["past_added"], os.path.join(self.root, "fixtures", "ncaa", LEAGUE, "{season}-added.json"))
        self.assertEqual(sorted((g["home"], g["away"]) for g in self.report["schedule"]),
                         [("Alpha", "Bravo"), ("Charlie", "Delta"), ("Echo", "Foxtrot")])

    def test_play_by_play_is_converted_into_the_league_cache(self):
        # R1 review: every box score failed in the fence, so pbp's write path never ran and a write into D3 women's data/pbp
        # went unnoticed; one converts now, into the league's cache, after the writers' run and after the whole build
        rel = "data/leagues/" + LEAGUE + "/cache/pbp/"
        for when, snap in (("the writers' run", self.mid), ("the whole build", self.after)):
            got = [r for r in snap if r.startswith(rel) and r.endswith(".json")]
            self.assertTrue(got, f"no converted play-by-play in {rel} after {when}")
            self.assertEqual(violations(self.before, snap), [], when)
        for asked in (self.report["asked"], self.build["asked"]):
            self.assertTrue([u for u in asked if "/boxscore/" in u and "fence0.example" not in u])     # and some failed

    def test_raw_data_goes_to_the_untracked_cache(self):
        # DESIGN 12.5 storage: last season's box scores (the Aug 1 turnover) and play-by-play in data/leagues/<league>/cache/
        own = os.path.join(self.root, "data", "leagues", LEAGUE)
        self.assertTrue(os.path.isfile(os.path.join(own, "cache", "boxscores-2025-26.json")))
        self.assertFalse(os.path.exists(os.path.join(own, "boxscores-2025-26.json")))
        self.assertTrue(os.path.isdir(os.path.join(own, "cache", "pbp")))
        self.assertFalse(os.path.exists(os.path.join(own, "pbp")))
        with open(os.path.join(own, "boxscores.json")) as f:
            self.assertFalse([k for k in json.load(f)["games"] if k.startswith("old.example")])

    def test_conference_ids_are_qualified(self):
        with open(os.path.join(self.root, "site", "data", LEAGUE, "conferences", "tfa.json")) as f:
            self.assertEqual(json.load(f)["id"], "tf--tfa")

    def test_scoreboard_ids_are_qualified_strings(self):
        # DESIGN 12.3: every scoreboard row id outside D3 women's is a string "<date>-<code>--..." (a game against a team
        # outside the league: "<date>-<code>--x-...", ids.outside_record_id), never Sidearm's number
        with open(os.path.join(self.root, "site", "data", LEAGUE, "scoreboard.json")) as f:
            sb = json.load(f)
        seen = 0
        for block in (sb, sb["prev"], sb["next"]):
            for x in block["games"]:
                seen += 1
                self.assertIsInstance(x["id"], str, x)
                self.assertTrue(x["id"].startswith(block["date"] + "-tf--"), x)
                if not (x["home_id"] and x["away_id"]):
                    self.assertTrue(x["id"].startswith(block["date"] + "-tf--x-"), x)
        self.assertTrue(seen)
        self.assertEqual([(x["id"], x["home_id"], x["home_name"], x["away_name"]) for x in sb["games"]],
                         [("2026-12-04-tf--x-charlie-zulu-state", "tf--charlie", "Charlie University", "Zulu State")])

    def test_every_game_record_names_two_league_teams(self):
        # the season's game records (team pages) are league games only; a game against a team outside the league shows
        # on the scoreboard with an ids.outside_record_id id (test_scoreboard_ids_are_qualified_strings). Every record
        # there is has two qualified team ids and a qualified id (DESIGN 12.3)
        d = os.path.join(self.root, "site", "data", LEAGUE, "teams")
        seen = 0
        for name in os.listdir(d):
            with open(os.path.join(d, name)) as f:
                for g in json.load(f).get("games") or []:
                    seen += 1
                    self.assertTrue(g["home"].startswith("tf--") and g["away"].startswith("tf--"), g)
                    self.assertIn("tf--", g["id"], g)
        self.assertTrue(seen)

    def test_it_wrote_into_each_of_its_own_places(self):
        new = [rel for rel in self.after if own(rel) and self.before.get(rel) != self.after[rel]]
        for place in OWN:
            self.assertTrue(any(rel.startswith(place) for rel in new), f"nothing written under {place}")
        for rel in ("data/leagues/test-fence/ratings.json", "data/leagues/test-fence/predlog.json",
                    "data/leagues/test-fence/live-folders.json", "data/leagues/test-fence/unmatched-names.json",
                    "site/data/test-fence/teams.json", "site/data/test-fence/players.json",
                    "site/data/test-fence/teams/tf--alpha.json", "site/data/test-fence/conferences/tfa.json",
                    "data/cache/test-fence--fence-probe.html"):
            self.assertIn(rel, self.after, rel)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "data", "leagues", "test-fence", "cache", "pbp")))

    def test_ids_are_qualified(self):
        self.assertEqual(sorted(self.report["teams"]), [f"tf--{n}" for n in
                         ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel")])
        bare = {"alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "zulu-state", "outside-tech", "asu",
                "tfa", "tfb"}                             # conference ids too (teams.conf_id)
        for rel in self.after:
            if rel.startswith("site/data/test-fence/") and rel.endswith(".json"):
                with open(os.path.join(self.root, rel)) as f:
                    found = bare & set(strings(json.load(f)))
                self.assertFalse(found, f"{rel}: bare ids {sorted(found)}")

    def test_rows_that_name_a_team_carry_its_id(self):
        # R1 review (DESIGN 12.3): ncaa.json's table and bracket and the team pages' results/upcoming rows named teams with
        # no id; every object naming a league team carries the matching id, and no key is a team's name
        with open(os.path.join(FIXTURE, "registry", LEAGUE, "teams.json")) as f:
            reg = json.load(f)
        rows = reg["teams"] if isinstance(reg, dict) else reg
        canon = {t["canon"]: t["id"] for t in (rows.values() if isinstance(rows, dict) else rows)}
        pair = {"team": ("id", "slug"), "opp": ("opp_id",), "home": ("home_id",), "away": ("away_id",), "host": ("host_id",),
                "home_team": ("home_id",), "away_team": ("away_id",)}
        bad, named = [], 0

        def walk(x, where):
            nonlocal named
            if isinstance(x, dict):
                bad.extend(f"{where}: key {k!r}" for k in x if k in canon)
                for k, idk in pair.items():
                    if x.get(k) in canon:
                        named += 1
                        if not any(x.get(i) == canon[x[k]] for i in idk):
                            bad.append(f"{where}: {k} {x[k]!r} without {'/'.join(idk)}")
                for k, v in x.items():
                    walk(v, f"{where}/{k}")
            elif isinstance(x, list):
                for v in x:
                    walk(v, where + "[]")
        for rel in self.after:
            if rel.startswith("site/data/test-fence/") and rel.endswith(".json"):
                with open(os.path.join(self.root, rel)) as f:
                    walk(json.load(f), rel)
        self.assertEqual(bad, [])
        self.assertGreater(named, 0)
        with open(os.path.join(self.root, "site", "data", LEAGUE, "ncaa.json")) as f:
            br = json.load(f)["bracket"]
        self.assertTrue(set(br["at_large"]) | set(br["aq"].values()) <= set(canon.values()), br)

    def test_live_folder_keys_name_the_sport(self):
        with open(os.path.join(self.root, "data", "leagues", "test-fence", "live-folders.json")) as f:
            self.assertEqual(sorted(json.load(f)), ["alpha.example/mhockey", "bravo.example/mhockey"])
        self.assertEqual(self.report["folders"], {"alpha.example": "alphafold", "bravo.example": None})

    def test_names_resolve_exactly_and_the_rest_are_reported(self):
        self.assertEqual(set(self.report["unmatched"]), UNPLACED)         # every registry name in the corpus placed
        with open(os.path.join(self.root, "data", "leagues", "test-fence", "unmatched-names.json")) as f:
            rep = json.load(f)
        self.assertEqual(rep["league"], LEAGUE)
        self.assertEqual(set(rep["names"]), UNPLACED)
        self.assertTrue(rep["names"]["Outside Tech"]["known_outside"])
        self.assertFalse(rep["names"]["Zulu State"]["known_outside"])
        b = self.report["parse_box"]
        self.assertEqual((b["home"], b["away"], b["gh"], b["ga"]), ("Bravo", "Alpha", 3, 2))

    def test_unplaced_games_are_left_out_of_the_ratings(self):
        with open(os.path.join(self.root, "data", "leagues", "test-fence", "ratings.json")) as f:
            R = json.load(f)
        self.assertEqual(sorted(R["teams"]), ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"])
        self.assertEqual(sum(t["gp"] for t in R["teams"].values()), 2 * 12)     # the 12 league games, each counted twice


if __name__ == "__main__":
    unittest.main()
