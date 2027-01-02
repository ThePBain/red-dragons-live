#!/usr/bin/env python3
"""Entitlements (DESIGN 12.7, R-9): features.py and web/features.js are one check.   python3 test_features.py

  - the two name lists (with each default and private mark) are the same, in the same order;
  - both give the same answer on one table of cases (true/false values, league and team settings, a block that
    leaves a name out, no block) and both refuse a name that isn't a feature;
  - flags.json's block publishes every name, defaults all on (today's public behaviour); a typo fails the build;
  - the alert job asks them: every kind the tracker sends maps to a feature, a kind switched off isn't sent and the
    game's state moves on byte for byte as if it had been, the followed player's alerts and the win-chance line go
    through alert.player and odds.in_alerts, and the switches come from the published leagues.json.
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

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "alerts"))
import features  # noqa: E402
import tracker   # noqa: E402

NODE = next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node", "/usr/bin/node") if os.path.exists(p)), None) \
    or shutil.which("node")
SAMPLES = os.path.join(HERE, "alerts", "samples")

# (name, ctx, block, expected): the answers both implementations must give
CASES = [
    ("alert.goal", None, None, True),
    ("alert.goal", {"league": "d3-mens-hockey"}, {}, True),
    ("alert.goal", None, {"alert.goal": False}, False),
    ("odds.live", {"league": "d1-mens-hockey"}, {"odds.live": {"on": True, "leagues": {"d1-mens-hockey": False}}}, False),
    ("odds.live", {"league": "d3-mens-hockey"}, {"odds.live": {"on": True, "leagues": {"d1-mens-hockey": False}}}, True),
    ("odds.live", {"league": "d1-mens-hockey", "team": "m1--minnesota"},
     {"odds.live": {"on": True, "leagues": {"d1-mens-hockey": False}, "teams": {"m1--minnesota": True}}}, True),
    ("odds.live", {"team": "cortland"}, {"odds.live": {"on": False, "teams": {"cortland": True}}}, True),
    ("odds.live", {"team": "williams"}, {"odds.live": {"on": False, "teams": {"cortland": True}}}, False),
    ("stats.players", {}, {"stats.players": {"leagues": {"x": False}}}, True),         # no "on": the default
    ("stats.whatmatters", None, {"stats.players": False}, True),                        # a name the block leaves out
    ("alert.player", {"league": "d3-womens-hockey"}, {"alert.player": {"on": False}}, False),
]

JS = r"""
const F = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const out = { names: F.NAMES, defaults: F.defaults(), private: F.NAMES.filter(F.isPrivate), answers: [] };
for (const [name, ctx, block] of cases) out.answers.push(F.allowed(name, ctx, block === null ? null : block));
let threw = false;
try { F.allowed("alert.gaol", null, null); } catch (e) { threw = true; }
out.unknownThrows = threw;
F.use({ "alert.goal": false });
out.afterUse = [F.allowed("alert.goal"), F.allowed("alert.final")];
process.stdout.write(JSON.stringify(out));
"""


def sample(name):
    with open(os.path.join(SAMPLES, name), encoding="utf-8") as f:
        return json.load(f)


def run_game(feed, team="cortland", ctx=None):
    """Every alert a live run sends for a finished game (one poll per play, then on until final) and the game's
    state after it, as JSON."""
    gs, t, out = {}, 1_000_000.0, []
    snaps = list(tracker.snapshots(feed))
    for snap in snaps:
        t += tracker.LIGHT_POLL
        tracker.note_activity(gs, snap, t)
        out += tracker.process(snap, gs, team, t, ctx)
    while not gs.get("final") and t < 1_000_000 + 10_000 * 60:
        t += tracker.LIGHT_POLL
        tracker.note_activity(gs, snaps[-1], t)
        out += tracker.process(snaps[-1], gs, team, t, ctx)
    return out, json.dumps(gs, sort_keys=True)


class Switches:
    """tracker's published switches set to `block` for the length of a with-block (read as if from leagues.json)."""

    def __init__(self, block):
        self.block = block

    def __enter__(self):
        self.saved = dict(tracker._features)
        tracker._features.update(at=1e18, mod=features, block=self.block)     # "just read": never re-read meanwhile

    def __exit__(self, *exc):
        tracker._features.clear()
        tracker._features.update(self.saved)


class SameCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not NODE:
            raise unittest.SkipTest("no node to run web/features.js")
        r = subprocess.run([NODE, "-e", JS, os.path.join(HERE, "web", "features.js"),
                            json.dumps([[n, c, b] for n, c, b, _ in CASES])], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        cls.js = json.loads(r.stdout)

    def test_the_name_lists_match(self):
        self.assertEqual(self.js["names"], list(features.NAMES))
        self.assertEqual(self.js["defaults"], {n: features.default(n) for n in features.NAMES})
        self.assertEqual(self.js["private"], [n for n in features.NAMES if features.private(n)])

    def test_the_names_the_design_lists_are_there(self):
        for n in ("alert.goal", "alert.period", "alert.final", "alert.start", "alert.player", "odds.live",
                  "odds.in_alerts", "stats.whatmatters", "stats.players"):
            self.assertIn(n, features.NAMES)
        self.assertEqual([n for n in features.NAMES if features.private(n)], ["alert.player"])

    def test_both_give_the_same_answers(self):
        py = [features.allowed(n, c, b) for n, c, b, _ in CASES]
        self.assertEqual(py, [want for *_, want in CASES])
        self.assertEqual(self.js["answers"], py)

    def test_an_unknown_name_is_refused_by_both(self):
        self.assertTrue(self.js["unknownThrows"])
        with self.assertRaises(KeyError):
            features.allowed("alert.gaol")

    def test_the_app_uses_the_block_it_is_handed(self):
        self.assertEqual(self.js["afterUse"], [False, True])


class Published(unittest.TestCase):
    def test_flags_json_publishes_every_name_all_on(self):
        with open(os.path.join(HERE, "flags.json")) as f:
            flags = json.load(f)
        block = features.published(flags.get("features"))
        self.assertEqual(list(block), list(features.NAMES))
        self.assertTrue(all(v is True for v in block.values()), block)        # today's public behaviour
        self.assertEqual(features.published(None), {n: True for n in features.NAMES})

    def test_a_typo_or_a_bad_value_stops_the_build(self):
        with self.assertRaises(ValueError):
            features.published({"alert.gaol": False})
        for bad in ("no", {"on": "yes"}, {"leagues": ["x"]}, {"teams": {"cortland": 1}}, {"off": True}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                features.published({"odds.live": bad})
        self.assertEqual(features.published({"odds.live": {"on": True, "leagues": {"d1-mens-hockey": False}}})["odds.live"],
                         {"on": True, "leagues": {"d1-mens-hockey": False}})

    def test_read_finds_the_block_in_leagues_json(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "leagues.json")
            self.assertIsNone(features.read(p))                          # no file yet: the defaults
            with open(p, "w") as f:
                json.dump({"app": {"features": {"alert.goal": False}}, "leagues": []}, f)
            self.assertEqual(features.read(p), {"alert.goal": False})
        finally:
            shutil.rmtree(d)


class Lint(unittest.TestCase):
    """lint.py feature_problems (DESIGN 12.7): the alert kinds and the gated UI sections go through features."""

    def test_the_tree_passes(self):
        import lint
        self.assertEqual(lint.feature_problems(), [])

    def test_a_new_ungated_section_fails_and_a_gated_one_passes(self):
        import lint
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x.js")
        with open(p, "w") as f:
            f.write("// O.prob( in a comment doesn't count\nconst p = O.prob(pre, st);\nconst m = S.ncaa.what_matters;\n")
        got = lint.feature_problems([p], baseline={})
        self.assertEqual(len(got), 2, got)
        self.assertTrue(any('Features.allowed("odds.live")' in x and "lines 2)" in x for x in got), got)
        rel = os.path.relpath(p, HERE).replace(os.sep, "/")
        self.assertEqual(lint.feature_problems([p], baseline={rel: {"odds.live": 1, "stats.whatmatters": 1}}), [])
        with open(p, "w") as f:
            f.write('if (Features.allowed("odds.live", ctx)) {\n  const p = O.prob(pre, st);\n}\n'
                    'const m = Features.allowed("stats.whatmatters", ctx) ? S.ncaa.what_matters : null;\n')
        self.assertEqual(lint.feature_problems([p], baseline={}), [])

    def test_a_tracker_kind_without_a_feature_fails(self):
        import lint
        with open(os.path.join(HERE, "alerts", "tracker.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(lint.feature_problems([], tracker_src=src), [])
        bad = src.replace("def _process(feed, gs, team_match, now):\n",
                          'def _process(feed, gs, team_match, now):\n    yield ("penalty", {"title": "x"})\n', 1)
        self.assertNotEqual(bad, src)
        self.assertEqual(lint.feature_problems([], tracker_src=bad),
                         ["alerts/tracker.py: _process sends 'penalty' alerts with no feature in KIND_FEATURE"])
        unfiltered = src.replace("feature_on(KIND_FEATURE[kind], ctx)", "True")
        self.assertTrue(lint.feature_problems([], tracker_src=unfiltered))


class TrackerKinds(unittest.TestCase):
    def test_every_kind_the_tracker_sends_has_a_feature(self):
        with open(os.path.join(HERE, "alerts", "tracker.py"), encoding="utf-8") as f:
            src = f.read()
        body = src[src.index("def _process("):src.index("# ---------------------------------------------------------------- following a game live")]
        kinds = set(re.findall(r'\("(\w+)", (?:\{"title"|final_alert)', body))
        self.assertEqual(kinds, set(tracker.KIND_FEATURE))
        self.assertTrue(set(tracker.KIND_FEATURE.values()) <= set(features.NAMES))

    def test_all_on_is_exactly_todays_alerts(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        with Switches(None):
            plain, state = run_game(feed)
        with Switches(features.published(None)):
            on, state_on = run_game(feed, ctx={"league": "d3-womens-hockey", "team": "cortland"})
        self.assertEqual(on, plain)
        self.assertEqual(state_on, state)
        titles = [a["title"] for a in plain]
        self.assertTrue(any(t.startswith("FINAL") for t in titles) and any(t.startswith("End of") for t in titles))
        self.assertTrue(any("goal" in t.lower() for t in titles))

    def test_a_kind_switched_off_is_not_sent_and_the_state_is_the_same(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        with Switches(None):
            plain, state = run_game(feed)
        kind_of = lambda t: ("final" if t.startswith("FINAL") else "period" if t.startswith("End of") else
                             "start" if t.startswith("Live:") else "goal")
        for kind, name in tracker.KIND_FEATURE.items():
            with Switches({name: False}):
                got, st = run_game(feed)
            self.assertEqual(st, state, name)                       # pick/state keys byte-identical
            self.assertEqual([a["title"] for a in got], [a["title"] for a in plain if kind_of(a["title"]) != kind], name)
        # one league off, another on
        block = {"alert.goal": {"on": True, "leagues": {"d3-womens-hockey": False}}}
        with Switches(block):
            off, _ = run_game(feed, ctx={"league": "d3-womens-hockey", "team": "cortland"})
            on, _ = run_game(feed, ctx={"league": "d3-mens-hockey", "team": "m3--cortland"})
        self.assertEqual(on, plain)
        self.assertFalse([a for a in off if kind_of(a["title"]) == "goal"])

    def test_joining_late_sends_the_start_alert_through_its_feature(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        snap = list(tracker.snapshots(feed))[80]
        with Switches(None):
            first = tracker.process(snap, {}, "cortland", 1_000_000.0)
        self.assertTrue(first and first[0]["title"].startswith("Live:"), first)
        with Switches({"alert.start": False}):
            gs = {}
            self.assertEqual(tracker.process(snap, gs, "cortland", 1_000_000.0), [])
            self.assertTrue(gs.get("init"))

    def test_the_followed_players_alerts_go_through_alert_player(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        pens = [p for p in feed["Plays"] if p.get("Type") == "Penalty" and (p.get("Player") or {}).get("UniformNumber")]
        self.assertTrue(pens)
        num = pens[0]["Player"]["UniformNumber"]
        side = pens[0]["Player"]["Team"]
        cfg = {"focus_player": num, "team_match": feed["Game"][side]["Name"].lower()}
        before = copy.deepcopy(feed)
        before["Plays"] = [p for p in feed["Plays"] if p is not pens[0]]
        for block, want in ((None, 1), ({"alert.player": False}, 0)):
            with Switches(block):
                gs = {}
                self.assertEqual(tracker.focus_plays(before, cfg, gs), [])
                got = tracker.focus_plays(feed, cfg, gs)
                self.assertEqual(len(got), want, block)
                self.assertIn(pens[0]["Id"], gs["focus_seen"])          # remembered either way: never sent late

    def test_the_win_chance_line_goes_through_odds_in_alerts(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        game = {"date": "2026-02-25", "app_alerts": True, "side": "HomeTeam", "pre": {"us": 2, "them": 3}}
        cfg = {"team_match": "cortland", "team_name": "Cortland"}
        asked = []
        saved = tracker.game_odds
        tracker.game_odds = lambda f, g: asked.append(1) or {"p": [0.5, 0.1, 0.4], "period": 2, "left": 600}
        try:
            with Switches(None):
                on = tracker.enrich([{"title": "Cortland goal! Cortland 1, Potsdam 0", "message": "x"}], feed, game, cfg)
            with Switches({"odds.in_alerts": False}):
                off = tracker.enrich([{"title": "Cortland goal! Cortland 1, Potsdam 0", "message": "x"}], feed, game, cfg)
        finally:
            tracker.game_odds = saved
        self.assertEqual(len(asked), 1)                              # switched off: the model isn't even run
        self.assertIn("Win chance", on[0]["push"]["message"])
        self.assertNotIn("Win chance", off[0]["push"]["message"])
        self.assertNotIn("Win odds", off[0]["message"])

    def test_an_app_alert_pick_carries_its_league(self):
        # R1 review: AppAlertGames._follow built the game without the pick's league, so alert_ctx always answered D3
        # women's and a league's switch never applied to its own picks
        from datetime import datetime, timedelta
        feed = sample("cortland-potsdam-2026-02-25.json")
        now = datetime(2026, 2, 25, 18, 0, tzinfo=tracker.TZ)
        seen = []

        def follow(cfg, game, st, notifier, **k):
            seen.append((cfg, game))
            return True
        apps = tracker.AppAlertGames({}, {}, {}, now + timedelta(hours=4), lambda: {}, dry_run=True,
                                     push=lambda team, skip: None, follow=follow)
        # the picks come from the tracker's own picker (pick_push_games), from board rows: one a league's, one D3 women's
        # (no league on the row); R1 review: the picker dropped the row's league, so a real pick never carried one
        row = {"date": "2026-02-25", "home": "Oswego", "away": "Potsdam", "home_name": "Oswego", "away_name": "Potsdam",
               "folder": "oswego", "start": "2026-02-26T00:00:00Z", "final": False}
        board = {"date": "2026-02-25", "games": [
            dict(row, home_id="m3--oswego", away_id="m3--potsdam", league="d3-mens-hockey", sport="mhockey"),
            dict(row, home_id="oswego", away_id="potsdam", sport="whockey")]}
        picks = tracker.pick_push_games(board, {"m3--oswego": 3, "oswego": 2}, now, now + timedelta(hours=8))
        self.assertEqual([(p["team"], p.get("league")) for p in picks], [("m3--oswego", "d3-mens-hockey"), ("oswego", None)])
        for p in picks:
            apps._follow(p)
        (cfg_m, men), (cfg_w, women) = seen
        self.assertEqual((men["league"], women["league"]), ("d3-mens-hockey", "d3-womens-hockey"))
        kind_goal = lambda alerts: [a for a in alerts if "goal" in a["title"].lower() and not a["title"].startswith(("FINAL", "End of", "Live:"))]
        with Switches({"alert.goal": {"on": True, "leagues": {"d3-mens-hockey": False}}}):
            off, _ = run_game(feed, ctx=tracker.alert_ctx(men, cfg_m))
            on, _ = run_game(feed, ctx=tracker.alert_ctx(women, cfg_w))
        self.assertFalse(kind_goal(off))
        self.assertTrue(kind_goal(on))

    def test_the_switches_come_from_the_published_leagues_json(self):
        d = tempfile.mkdtemp()
        saved_env, saved = os.environ.get("RDL_SEASON"), dict(tracker._features)
        try:
            with open(os.path.join(d, "season.json"), "w") as f:
                json.dump({}, f)
            with open(os.path.join(d, "leagues.json"), "w") as f:
                json.dump({"app": {"features": {"alert.final": False}}}, f)
            os.environ["RDL_SEASON"] = os.path.join(d, "season.json")
            tracker._features.update(at=None)
            self.assertFalse(tracker.feature_on("alert.final"))
            self.assertTrue(tracker.feature_on("alert.goal"))
            self.assertEqual(tracker.alert_ctx({}, {"team_id": "cortland"}), {"league": "d3-womens-hockey", "team": "cortland"})
            self.assertEqual(tracker.alert_ctx({"league": "d3-mens-hockey", "team_id": "m3--oswego"}, {"team_id": "cortland"}),
                             {"league": "d3-mens-hockey", "team": "m3--oswego"})
        finally:
            if saved_env is None:
                os.environ.pop("RDL_SEASON", None)
            else:
                os.environ["RDL_SEASON"] = saved_env
            tracker._features.clear()
            tracker._features.update(saved)
            shutil.rmtree(d)

    def test_the_alert_job_copy_carries_features_py(self):
        import export_site
        self.assertIn("features.py", export_site.ALERT_JOB_FILES)
        self.assertEqual(export_site.site_role("alerts/features.py"), "job")


if __name__ == "__main__":
    unittest.main()
