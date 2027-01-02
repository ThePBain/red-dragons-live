#!/usr/bin/env python3
"""Every team's what-matters and the conference pages (data/matters, data/conferences), from the
projection's own simulations.   python3 test_league_pages.py

- The build team's season.json `ncaa.what_matters` is the same, byte for byte, as before the
  per-team counting (fixtures/ncaa/what-matters-head.json was written by the code before it, on a
  fixed season, seed and simulation count; regenerate it only when the model changes on purpose).
- The simulation runs for any build team, including teams whose conference has no automatic bid
  (it used to stop with an UnboundLocalError for them).
- Rule labels: every conference page has them, and no rule is "sourced" without a recorded link.
No network: the season is data/ncaa-fixtures/2025-26.json cut in January, the ratings a frozen copy."""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import ncaa      # noqa: E402
import focus     # noqa: E402
import standings  # noqa: E402
import teams     # noqa: E402
import check_site  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "ncaa")
CUT = "2026-01-20"
SIMS = 1000          # what the golden file was made with


def season():
    games = json.load(open(os.path.join(HERE, "data", "ncaa-fixtures", "2025-26.json")))
    played = [g for g in games if g["date"] < CUT]
    remaining = [{k: g[k] for k in ("date", "home", "away", "conf", "neutral", "post")} for g in games if g["date"] >= CUT]
    return played, remaining


def ratings_fixture():
    return json.load(open(os.path.join(FIX, "ratings.json")))


def run(team=None, sims=SIMS, per_team=True):
    """ncaa.simulate on the fixture season, with `team` as the build team (default: focus.json's)."""
    saved, build_team, minis = focus.TEAM, ncaa.BUILD_TEAM, list(ncaa.MINIS)
    ncaa.MINIS[:] = []
    try:
        if team:
            focus.TEAM = team
            ncaa.BUILD_TEAM = team          # simulate's build team (league.json build_team, read at import)
        played, remaining = season()
        return ncaa.simulate(played, remaining, ratings_fixture(), sims=sims, seed=11, today=CUT, per_team=per_team)
    finally:
        focus.TEAM, ncaa.BUILD_TEAM = saved, build_team
        ncaa.MINIS[:] = minis


OUT = None


def out():
    global OUT
    if OUT is None:
        OUT = run()
    return OUT


class BuildTeamUnchanged(unittest.TestCase):
    def test_what_matters_is_byte_identical_to_before(self):
        with open(os.path.join(FIX, "what-matters-head.json")) as f:
            want = f.read().strip()
        w = json.loads(json.dumps(out()["what_matters"]))
        # the one field added since (Dec 4, 2026): "sure" on every soon[] game; everything else is unchanged
        for g in w["soon"]:
            self.assertIsInstance(g.pop("sure"), bool, g)
        got = json.dumps(w, separators=(",", ":"), sort_keys=True)
        self.assertEqual(got, want)

    def test_per_team_flag_changes_nothing_in_season_json(self):
        small = run(sims=150, per_team=False)
        big = run(sims=150, per_team=True)
        for k in ("matters", "races"):
            self.assertIn(k, big)
            del big[k]
        self.assertEqual(json.dumps(small, sort_keys=True), json.dumps(big, sort_keys=True))

    def test_the_build_teams_page_agrees_with_season_json(self):
        o = out()
        w, m = o["what_matters"], o["matters"][focus.TEAM]
        self.assertEqual(w["base"]["field"], m["base"]["field"])
        self.assertEqual(w["base"]["top2"], m["base"]["bye"])           # a 2-bye conference: top 2 is the bye
        self.assertEqual(w["by_finish"], m["by_finish"])
        self.assertEqual(w["by_wins"], m["by_wins"])
        rename = lambda g: dict(g, **{"if": [{("bye" if k == "top2" else k): v for k, v in r.items()} for r in g["if"]]})
        self.assertEqual([rename(g) for g in w["games"]], m["games"][:len(w["games"])])
        self.assertEqual([rename(g) for g in w["soon"]], m["soon"])


class SureEffects(unittest.TestCase):
    """soon[] "sure": a home win and an away win really move the team's chances (the 3.5-standard-error gap
    test the key games use), however small the move, so the app can follow a 2-point game as a real one."""

    @staticmethod
    def outcomes(n=100000, seed=5):
        import random
        rnd = random.Random(seed)
        todo = [{"date": "2027-01-21", "home": "A", "away": "B"}, {"date": "2027-01-21", "home": "C", "away": "D"},
                {"date": "2027-01-22", "home": "X", "away": "E"}]
        rows = []
        for _ in range(n):
            r1, r2, r3 = rnd.choice((0, 0, 1, 2, 2)), rnd.choice((0, 0, 1, 2, 2)), rnd.choice((0, 0, 1, 2, 2))
            # game 1 (A-B) moves X's chance 2 points (51% after A wins, 49% after B wins); game 2 (C-D) not at all
            p = 0.50 + (0.01 if r1 == 0 else -0.01 if r1 == 2 else 0)
            rows.append((bytes([r1, r2, r3]), {"field": rnd.random() < p, "aq": False, "seed": None, "wins": 0}))
        return todo, rows

    def test_a_small_real_effect_is_sure_and_noise_is_not(self):
        todo, rows = self.outcomes()
        m = ncaa.what_matters(todo, rows, "X", "2027-01-21", byes=0)
        soon = {(g["home"], g["away"]): g for g in m["soon"]}
        self.assertEqual(set(soon), {("A", "B"), ("C", "D"), ("X", "E")})
        self.assertTrue(all(isinstance(g["sure"], bool) for g in m["soon"]))
        self.assertLess(soon[("A", "B")]["swing"], 0.03)             # under 3 points...
        self.assertTrue(soon[("A", "B")]["sure"])                     # ...and still real
        self.assertFalse(soon[("C", "D")]["sure"])                    # no effect: noise only
        self.assertFalse(soon[("A", "B")]["clear"])                   # not one of the key games (under 3 points)

    def test_the_matters_page_carries_it(self):
        todo, rows = self.outcomes()
        m = ncaa.what_matters(todo, rows, "Cortland", "2027-01-21", byes=0)
        bye = lambda g: dict(g, **{"if": [{("bye" if k == "top2" else k): v for k, v in r.items()} for r in g["if"]]})
        m = dict(m, games=[bye(g) for g in m["games"]], soon=[bye(g) for g in m["soon"]])     # data/matters' key
        page = teams.matters_page("Cortland", m)
        want = {(teams.slug(g["home"]), teams.slug(g["away"])): g["sure"] for g in m["soon"]}
        self.assertTrue(page["soon"])
        self.assertEqual({(g["home"], g["away"]): g["sure"] for g in page["soon"]},
                         {k: want[k] for k in ((g["home"], g["away"]) for g in page["soon"])})
        self.assertIn(True, [g["sure"] for g in page["soon"]])


class AnyBuildTeam(unittest.TestCase):
    def test_teams_outside_the_aq_conferences_do_not_crash(self):
        # LEC, the Independent, WIAC, and a UCHC team for contrast
        for t in ("Norwich", "Salve Regina", "Wisconsin-River Falls", "Utica"):
            o = run(t, sims=120, per_team=False)
            w = o["what_matters"]
            self.assertEqual(w["team"], t)
            if ncaa.byes_of(ncaa.CONF[t]):
                self.assertIsNotNone(w["base"]["top2"])
            else:
                self.assertIsNone(w["base"]["top2"], t)                  # no rules, no bye chance made up
                self.assertEqual(w["by_finish"], [], t)

    def test_every_team_has_a_what_matters(self):
        m = out()["matters"]
        self.assertEqual(set(m), set(ncaa.TEAMS))
        for t, page in m.items():
            self.assertTrue(0 <= page["base"]["field"] <= 1, t)
            byes = ncaa.byes_of(ncaa.CONF[t])
            if not byes:
                self.assertIsNone(page["base"]["bye"], t)
                self.assertTrue(all(r["bye"] is None for g in page["games"] for r in g["if"]), t)
            else:
                self.assertTrue(0 <= page["base"]["bye"] <= 1, t)
            if ncaa.CONF[t] not in ncaa.AQ_CONFERENCES:
                self.assertEqual(page["by_finish"], [], t)
            self.assertTrue(all(g["own"] for g in page["games"] if t in (g["home"], g["away"])))

    def test_bye_counts_come_from_each_conferences_rules(self):
        self.assertEqual({c: ncaa.byes_of(c) for c in ncaa.CONFERENCES},
                         {c: (ncaa.FORMATS[ncaa.CONF_RULES[c]["format"]]["byes"] if c in ncaa.CONF_RULES else None)
                          for c in ncaa.CONFERENCES})
        self.assertIsNone(ncaa.byes_of("LEC"))
        self.assertEqual(ncaa.byes_of("MIAC"), 3)
        self.assertEqual(ncaa.byes_of("MAC"), 0)


class Counting(unittest.TestCase):
    def test_popcount_without_bit_count(self):
        for x in (0, 1, 6, 2 ** 6000 - 1, (2 ** 5999) | 5):
            self.assertEqual(ncaa.popcount(x), bin(x).count("1"))
        with open(os.path.join(HERE, "ncaa.py")) as f:
            self.assertNotIn(".bit_count(", f.read())                     # Python 3.10+, the Mac runs 3.9

    def test_masks_count_the_same_as_a_loop(self):
        import random
        rnd = random.Random(3)
        todo = [{"date": "2026-12-01", "home": "A", "away": "B"}, {"date": "2026-12-02", "home": "B", "away": "C"}]
        c = ncaa.SimCounts(todo, 777)
        for t in "ABC":
            c.team(t)
        rows = []
        for s in range(777):
            res = [rnd.choice((0, 1, 2)) for _ in todo]
            f = rnd.random() < 0.4
            rows.append((res, f))
            c.field["A"][s] = f
            for i, r in enumerate(res):
                c.results[i][s] = r
        F = c.mask(c.field["A"], 1)
        for i in range(2):
            for r, M in c.game(i).items():
                self.assertEqual(ncaa.popcount(M), sum(1 for res, _ in rows if res[i] == r))
                self.assertEqual(ncaa.popcount(M & F), sum(1 for res, f in rows if res[i] == r and f))


class ConferenceRules(unittest.TestCase):
    def test_every_conference_has_labels_and_statuses(self):
        for c in ncaa.CONFERENCES:
            rules = ncaa.conference_rules(c)
            self.assertTrue(ncaa.rule_labels(c, rules), c)
            for r in rules:
                self.assertIn(r["status"], ("sourced", "inferred", "assumed"), (c, r["rule"]))
                self.assertTrue(r["text"], (c, r["rule"]))
                self.assertEqual(r["source"], r["source_url"])

    def test_a_sourced_rule_always_has_a_recorded_link(self):
        urls = set(ncaa.recorded_sources().values())
        for c in ncaa.CONFERENCES:
            for r in ncaa.conference_rules(c):
                if r["status"] == "sourced":
                    self.assertIn(r["source"], urls, (c, r["rule"]))
        # and the code refuses to call one sourced without a link
        saved = ncaa.RULE_SOURCES["UCHC"]["points"]
        try:
            ncaa.RULE_SOURCES["UCHC"]["points"] = ("sourced", None, "made up")
            with self.assertRaises(ValueError):
                ncaa.conference_rules("UCHC")
            ncaa.RULE_SOURCES["UCHC"]["points"] = ("sourced", "No such source", "made up")
            with self.assertRaises(KeyError):
                ncaa.conference_rules("UCHC")
        finally:
            ncaa.RULE_SOURCES["UCHC"]["points"] = saved

    def test_unsourced_rules_are_never_labelled_sourced(self):
        status = {(c, r["rule"]): r["status"] for c in ncaa.CONFERENCES for r in ncaa.conference_rules(c)}
        # what the code itself says no source states (CONF_RULES "verified", TIEBREAKS, RULES)
        for k in (("NESCAC", "points"), ("NESCAC", "tiebreak"), ("UCHC", "points"), ("CNE", "tiebreak"),
                  ("SUNYAC", "tiebreak"), ("SUNYAC", "points"), ("UCHC", "format"), ("NESCAC", "format"),
                  ("NCHA", "format"), ("MAC", "format"), ("CNE", "format"),
                  # a published rule followed only in part or in another way (UCHC leaves out the record
                  # against the top seeds; MIAC and NCHA use only their first steps; MAC compares points where
                  # the MAC compares won-loss records), and a game recap
                  ("UCHC", "tiebreak"), ("MIAC", "tiebreak"), ("NCHA", "tiebreak"), ("MAC", "tiebreak"),
                  ("NESCAC", "shootout_points")):
            self.assertNotEqual(status[k], "sourced", k)
        self.assertEqual(status[("SUNYAC", "tiebreak")], "assumed")
        self.assertIn("tiebreak assumed", ncaa.rule_labels(standings_conf()))
        for c in ("WIAC", "Independent"):
            self.assertEqual(ncaa.rule_labels(c), ["rules not recorded"])
            self.assertEqual({r["rule"] for r in ncaa.conference_rules(c)}, {"order", "automatic_bid"})
        # automatic bids from 2026-27 without a recorded points system: the tournament format, inferred from the
        # 2026 tournament, and the order by record, assumed; never points
        for c in ("LEC", "MASCAC"):
            self.assertEqual(ncaa.rule_labels(c), ["points not recorded", "format inferred"])
            rules = {r["rule"]: r for r in ncaa.conference_rules(c)}
            self.assertEqual(set(rules), {"order", "format", "playoff_teams", "byes", "automatic_bid"})
            self.assertEqual((rules["order"]["status"], rules["format"]["status"]), ("assumed", "inferred"))
            self.assertTrue(rules["format"]["source"])
            self.assertIs(rules["automatic_bid"]["value"], True)

    def test_notes_and_texts_are_plain_words(self):
        for c in ncaa.CONFERENCES:
            for r in ncaa.conference_rules(c):
                for k in ("text", "note"):
                    self.assertIsNone(check_site.CODE_WORDS.search(r[k] or ""), (c, r["rule"], k, r[k]))
        # what the check rejects, and what it lets through
        for bad in ("checked in USCHO's table (standings.py)", "as the 2026 bracket did (ncaa.py RULES)",
                    "(ncaa.selection_day)", "(see shootout_points)", "same as format_code"):
            self.assertTrue(check_site.CODE_WORDS.search(bad), bad)
        for ok in ("at-large teams by the NCAA Power Index", "the 2025-26 manual", "head-to-head, then wins"):
            self.assertIsNone(check_site.CODE_WORDS.search(ok), ok)

    def test_every_link_is_recorded_and_the_first_is_the_source(self):
        urls = set(ncaa.recorded_sources().values())
        for c in ncaa.CONFERENCES:
            for r in ncaa.conference_rules(c):
                self.assertLessEqual(set(r["sources"]), urls, (c, r["rule"]))
                self.assertEqual(r["sources"][:1] or [None], [r["source"]], (c, r["rule"]))
                self.assertEqual(check_site.rule_problems(c, [r]), [], (c, r["rule"]))

    def test_sunyac_rules_name_what_supports_what(self):
        rules = {r["rule"]: r for r in ncaa.conference_rules("SUNYAC")}
        src = lambda name: ncaa.source_url(name)
        canton, preview = src("SUNY Canton 2026-27"), src("Cortland 2026 tournament preview")
        fmt = rules["format"]
        self.assertEqual(fmt["sources"], [canton, preview])
        self.assertIn("Canton", fmt["note"])
        self.assertIn("Reseeding", fmt["note"])
        self.assertIn("school", fmt["note"])                     # the reseeding rests on a school's page
        for k in ("playoff_teams", "byes"):
            self.assertEqual((rules[k]["status"], rules[k]["sources"]), ("sourced", [canton]), k)
        tb = rules["tiebreak"]
        self.assertEqual(tb["status"], "assumed")
        self.assertTrue(tb["text"].endswith("then a coin flip"), tb["text"])
        self.assertEqual(tb["source"], src("ECAC women's tie-breaking"))
        for bit in ("18 points", "a split", "8 wins", "Oswego was seeded 2nd"):
            self.assertIn(bit, tb["note"])
        so = rules["shootout_points"]
        self.assertEqual(so["status"], "inferred")
        self.assertIn(src("Cortland report"), so["sources"])
        self.assertIn(src("Oswego report"), so["sources"])
        # the coin flip is only the SUNYAC race's (standings.rank); others don't claim one
        self.assertNotIn("coin flip", {r["rule"]: r for r in ncaa.conference_rules("CNE")}["tiebreak"]["text"])

    def test_the_where_from_summary_agrees_with_the_labels(self):
        # CONF_RULES "verified" (season.json ncaa.conference_rules) never calls a rule checked without
        # saying so: a tiebreak followed in part says "only in part", a format whose link isn't recorded says so
        for c, r in ncaa.CONF_RULES.items():
            src = ncaa.RULE_SOURCES[c]
            if src["tiebreak"][0] == "inferred" and src["tiebreak"][1]:
                self.assertIn("tiebreakers only in part", r["verified"], c)
            if src["format"][0] != "sourced":
                self.assertIn("isn't recorded", r["verified"], c)

    def test_partly_modelled_tiebreaks_say_so(self):
        note = lambda c: {r["rule"]: r for r in ncaa.conference_rules(c)}["tiebreak"]["note"]
        self.assertIn("first 4 of 10", note("MIAC"))
        self.assertIn("aren't used", note("NCHA"))
        self.assertIn("Left out", note("UCHC"))
        self.assertIn("won-loss", note("MAC"))

    def test_automatic_bid_says_which_season_it_comes_from(self):
        for c in ncaa.CONFERENCES:
            r = ncaa.conference_rules(c)[-1]
            self.assertEqual((r["rule"], r["status"], r["note"]), ("automatic_bid", "sourced", ncaa.AQ_NOTE))
        self.assertEqual(ncaa.AQ_NOTE, ncaa.field_rules(ncaa.ratings.SEASON)["note"])
        self.assertIn("Sept. 16, 2026", ncaa.field_rules("2026-27")["note"])
        self.assertIn("2025-26", ncaa.field_rules("2025-26")["note"])

    def test_nescac_final_is_where_the_semifinals_were(self):
        """The template says what conference_tournament does: the highest seed left after the
        quarterfinals hosts the semifinals and the final, even after it loses its semifinal."""
        b = ncaa.bracket_template("eight_one_site")
        self.assertEqual([r["host"] for r in b["rounds"]], ["higher_seed", "highest_seed_left", "semifinal_site"])
        seeds = list(ncaa.CONFERENCES["NESCAC"])[:8]

        class S:                                    # seed 1 wins its quarterfinal, then loses to seed 4
            def __init__(self):
                self.log = []

            def playoff(self, home, away, neutral=False):
                w = home if not (home == seeds[0] and away == seeds[3]) else away
                self.log.append((home, away, neutral))
                return w, {"home": home, "away": away, "gh": 1, "ga": 0, "neutral": neutral}
        sim = S()
        ncaa.conference_tournament("NESCAC", seeds, sim)
        self.assertEqual(sim.log[4:6], [(seeds[0], seeds[3], False), (seeds[1], seeds[2], True)])   # both at seed 1's rink
        self.assertEqual(sim.log[6], (seeds[1], seeds[3], True))     # still there after seed 1 lost: neutral for both

    def test_bracket_templates_follow_the_formats(self):
        for fmt, f in ncaa.FORMATS.items():
            b = ncaa.bracket_template(fmt)
            seeds = sorted(s["seed"] for r in b["rounds"] for g in r["games"] for s in g["slots"] if "seed" in s)
            self.assertEqual(seeds, list(range(1, f["teams"] + 1)), fmt)
            first = {s["seed"] for g in b["rounds"][0]["games"] for s in g["slots"] if "seed" in s}
            self.assertEqual(f["teams"] - len(first), f["byes"], fmt)       # the teams not in round 1 have byes
            self.assertEqual(b["rounds"][-1]["name"], "final")


def standings_conf():
    return ncaa.CONF[standings.MEMBERS[0]]


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        played, _ = season()
        cls.written = teams.write_league_pages(cls.tmp, played, out(), updated="2026-01-20T06:00")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def page(self, sub, name):
        with open(os.path.join(self.tmp, "data", sub, f"{name}.json")) as f:
            return json.load(f)

    def test_conference_pages(self):
        race = {"MIAC", "NCHA", "MAC", "NESCAC", "UCHC", "CNE"}            # D8: sourced formats, simulated
        for c in ncaa.CONFERENCES:
            p = self.page("conferences", c.lower())
            self.assertEqual((p["id"], p["code"]), (c.lower(), c))
            self.assertTrue(p["labels"], c)
            # this season's members: a team with no season (ncaa.NOT_PLAYING: Anna Maria closed in 2026) is listed
            # apart, with why, and has no table row (before Dec 4, 2026 it sat in the MASCAC table at 0-0-0)
            self.assertEqual(p["members"], [teams.slug(t) for t in ncaa.CONFERENCES[c] if not ncaa.not_playing(t)])
            self.assertEqual([x["id"] for x in p["not_playing"]], ["anna-maria"] if c == "MASCAC" else [])
            for x in p["not_playing"]:
                self.assertTrue(x["text"] and x["source"].startswith("https://"))
            if c in race:
                self.assertEqual(p["race_source"], "simulated")
                self.assertEqual(len(p["race"]["teams"]), len(ncaa.CONFERENCES[c]))
                for r in p["race"]["teams"]:
                    self.assertAlmostEqual(sum(r["places"]), 1, delta=0.01)
                    self.assertLessEqual(r["title"], r["playoffs"] + 1e-9)
                self.assertAlmostEqual(sum(r["title"] for r in p["race"]["teams"]), 1, delta=0.01)
                self.assertIsNotNone(p["bracket"])
            elif c == standings_conf():
                self.assertEqual((p["race_source"], p["race"]), ("standings", None))   # its own race, season.json
                self.assertIsNotNone(p["bracket"])
            else:
                self.assertEqual((p["race"], p["bracket"], p["tournament"], p["table_order"]), (None, None, None, "record"))
                self.assertTrue(all(r["pts"] is None for r in p["table"]), c)          # never 2-2-1-1 as fact
            ids = {r["id"] for r in p["table"]}
            self.assertLessEqual(ids, set(p["members"]))

    def test_no_points_for_conferences_without_rules_in_team_files(self):
        played, _ = season()
        for c in ("LEC", "MASCAC", "WIAC"):
            rows = teams.conf_table(c, played)
            self.assertTrue(rows)
            self.assertTrue(all(p is None for _, p, _, _ in rows), c)
            wins = [int(rec.split("-")[0]) for _, _, rec, _ in rows]
            self.assertEqual(wins, sorted(wins, reverse=True))
        with open(os.path.join(HERE, "teams.py")) as f:
            self.assertNotIn("(2, 2, 1, 1)", f.read())

    def test_matters_pages(self):
        keys = {"team", "season", "updated", "sims", "conference", "byes", "playoff_teams", "days", "games_left",
                "base", "by_finish", "by_wins", "games", "soon"}
        ids = {teams.slug(t) for t in ncaa.TEAMS}
        for t in ncaa.TEAMS:
            p = self.page("matters", teams.slug(t))
            self.assertEqual(set(p), keys, t)
            self.assertEqual(set(p["base"]), {"field", "bye", "aq"})
            for g in p["games"] + p["soon"]:
                self.assertIn(g["home"], ids)
                self.assertIn(g["away"], ids)
                for r in g["if"]:
                    self.assertTrue(r["result"] == "tie" or r["result"] in ids, r)
                    self.assertNotIn("top2", r)
            own = [g for g in p["games"] if teams.slug(t) in (g["home"], g["away"])]
            self.assertTrue(all(g["own"] for g in own))
            self.assertLessEqual(len([g for g in p["games"] if not g["own"]]), 4)
            self.assertLessEqual(len([g for g in p["soon"] if not g["own"]]), 5)

    def test_sizes_within_budget(self):
        self.assertEqual([p for p in check_site.team_file_sizes(self.tmp)], [])
        each, _ = check_site.DIR_BUDGET["data/matters"]
        sizes = [os.path.getsize(p) for p in self.written if "/matters/" in p]
        self.assertEqual(len(sizes), len(ncaa.TEAMS))
        self.assertLessEqual(max(sizes), each)
        # and the budget catches a page that grows
        big = os.path.join(self.tmp, "data", "matters", "zz-big.json")
        with open(big, "w") as f:
            f.write(" " * (each + 1))
        try:
            self.assertTrue(any("zz-big" in p for p in check_site.team_file_sizes(self.tmp)))
        finally:
            os.remove(big)

    def test_matters_pages_fit_the_budget_on_a_busy_day(self):
        """The largest page of 2025-26 (Jan 9: 11 key games), and a made-up worst case: 15 own games in the
        next 21 days (the page keeps the 8 soonest), long team names, every result possible."""
        each, _ = check_site.DIR_BUDGET["data/matters"]
        saved = list(ncaa.MINIS)
        try:
            with open(os.path.join(HERE, "data", "ncaa-fixtures", "2025-26.json")) as f:
                games = json.load(f)
            cut = "2026-01-09"
            played = [g for g in games if g["date"] < cut]
            rem = [{k: g[k] for k in ("date", "home", "away", "conf", "neutral", "post")} for g in games if g["date"] >= cut]
            o = ncaa.simulate(played, rem, ratings_fixture(), sims=SIMS, seed=11, today=cut, per_team=True)
        finally:
            ncaa.MINIS[:] = saved
        rows = {r["team"]: r for r in o["table"]}
        size = lambda p: len(json.dumps(p, separators=(",", ":"), sort_keys=True))
        biggest = max(size(teams.matters_page(t, m, rows.get(t), SIMS, updated="2026-01-09T06:00"))
                      for t, m in o["matters"].items() if m)
        self.assertGreater(biggest, 5000)                  # really the busy case
        self.assertLessEqual(biggest, each)
        # the made-up worst case
        long = sorted(ncaa.TEAMS, key=lambda t: -len(teams.slug(t)))
        t, rivals = long[0], long[1:16]
        m = o["matters"][t]
        res = lambda h, a: [{"result": r, "chance": 0.3333, "field": 0.1234, "bye": 0.5678} for r in (h, "tie", a)]
        g = lambda i, h, a, own: {"date": f"2026-01-{10 + i:02d}", "home": h, "away": a, "own": own, "conf": True,
                                  "neutral": False, "clear": True, "swing": 0.123, "if": res(h, a)}
        worst = dict(m, games=[g(i, t, r, True) for i, r in enumerate(rivals)] + [g(i, rivals[i], rivals[-1 - i], False) for i in range(8)],
                     soon=[g(i, t, r, True) for i, r in enumerate(rivals[:3])] + [g(i, rivals[i], rivals[-1 - i], False) for i in range(8)],
                     by_finish=[{"seed": k, "chance": 0.123, "field": 0.123, "aq": 0.123} for k in range(1, 12)],
                     by_wins=[{"wins": k, "chance": 0.123, "field": 0.123} for k in range(12)])
        page = teams.matters_page(t, worst, rows.get(t), SIMS, updated="2026-01-09T06:00")
        self.assertEqual(sum(x["own"] for x in page["games"]), teams.MATTERS_OWN)
        self.assertEqual([x["date"] for x in page["games"] if x["own"]][-1], "2026-01-17")   # the 8 soonest
        self.assertLessEqual(size(page), each)

    def test_check_site_reads_the_pages(self):
        T = {"conferences": list(ncaa.CONFERENCES), "teams": [{"slug": teams.slug(t)} for t in ncaa.TEAMS]}
        self.assertEqual(check_site.league_pages(self.tmp, T, True), [])
        p = os.path.join(self.tmp, "data", "conferences", "lec.json")
        saved = open(p).read()
        try:
            page = json.loads(saved)
            page["rules"][0].update(status="sourced", source=None)
            page["rules"][-1].update(note="the 2025-26 manual (ncaa.py RULES)")
            page["labels"] = []
            with open(p, "w") as f:
                json.dump(page, f)
            problems = "\n".join(check_site.league_pages(self.tmp, T, True))
            self.assertIn("sourced without a link", problems)
            self.assertIn("no labels", problems)
            self.assertIn("code name in it", problems)
        finally:
            with open(p, "w") as f:
                f.write(saved)

    def test_stale_pages_go(self):
        stale = os.path.join(self.tmp, "data", "conferences", "old-conf.json")
        with open(stale, "w") as f:
            f.write("{}")
        played, _ = season()
        teams.write_league_pages(self.tmp, played, out(), updated="2026-01-20T06:00")
        self.assertFalse(os.path.exists(stale))


class Fixtures(unittest.TestCase):
    """fixtures/site samples have the shapes the build writes (docs/data-contracts.md sections 5-6)."""

    def test_samples_match_the_build(self):
        d = os.path.join(HERE, "fixtures", "site", "data")
        with tempfile.TemporaryDirectory() as tmp:
            played, _ = season()
            teams.write_league_pages(tmp, played, out(), updated="x")
            for sub in ("matters", "conferences"):
                built = os.path.join(tmp, "data", sub)
                for f in os.listdir(os.path.join(d, sub)):
                    want = json.load(open(os.path.join(built, f)))
                    have = json.load(open(os.path.join(d, sub, f)))
                    self.assertEqual(set(have), set(want), f)
                    if sub == "conferences":
                        self.assertEqual(have["rules"], want["rules"], f)       # the labels as the code has them
                        self.assertEqual(have["labels"], want["labels"], f)


class PlayerLines(unittest.TestCase):
    """Every team's per-game player lines (data/teams/<id>.json `lines`, docs/data-contracts.md section 3):
    one line for each game a player played, adding up to her season totals, tied to the team's game records,
    and small enough for a whole season."""

    @staticmethod
    def feeds():
        """The fixture box score (Jan 9, Utica 1 Cortland 2) and two made-up ones for Cortland, given out of
        date order: Dec 5 at Utica again (#7 spelled the other way, a #44 who played only then, #9 with a line
        of zeros) and Jan 20 against a team outside the league."""
        with open(os.path.join(HERE, "fixtures", "pbp", "utica-cortland-sample.json")) as f:
            jan9 = json.load(f)
        dec5 = json.loads(json.dumps(jan9))
        dec5["Meta"]["date"], dec5["Game"]["Date"] = "2026-12-05", "12/5/2026"
        sk = dec5["Stats"]["VisitingTeam"]["PlayerGroups"]["Skaters"]["Values"]
        sk[0].update(Name=". Cara SKATERC", Goals="2", Assists="0", Shots="5", PlusMinus="+1")
        sk[1].update(Goals="0", Assists="0", Shots="0", PlusMinus="0")
        sk.append(dict(sk[2], Uni="44", Name="Z. NEWONE", Goals="0", Assists="1", Shots="2", PlusMinus="-1"))
        jan20 = json.loads(json.dumps(jan9))
        jan20["Meta"]["date"], jan20["Game"]["Date"] = "2027-01-20", "1/20/2027"
        jan20["Game"]["HomeTeam"]["Name"] = "Example Tech"
        return [jan9, dec5, jan20]

    GAMES = [{"id": "2026-12-05-utica-cortland", "date": "2026-12-05", "home": "utica", "away": "cortland", "final": {"home": 1, "away": 2}},
             {"id": "2027-01-09-utica-cortland", "date": "2027-01-09", "home": "utica", "away": "cortland", "final": {"home": 1, "away": 2}},
             {"id": "2027-02-19-cortland-utica", "date": "2027-02-19", "home": "cortland", "away": "utica", "final": None}]

    def test_one_line_per_game_played_adding_up_to_the_totals(self):
        stats, lines = teams.season_players("Cortland", self.feeds(), self.GAMES)
        self.assertEqual(lines["games"], [0, 1, None])          # Dec 5, Jan 9, then the game outside the league
        self.assertEqual(lines["skaters"]["7"], "2 0 5 1,1 1 3 0,1 1 3 0")     # both spellings: one player
        self.assertEqual(lines["skaters"]["9"], "0,1 1 1 0,1 1 1 0")           # all zeros: "0"
        self.assertEqual(lines["skaters"]["44"], "0 1 2 -1")                    # only Dec 5: nothing after it
        self.assertEqual(lines["goalies"], {"30": "2 1,2 1,2 1"})
        for grp, fields in (("skaters", ("g", "a", "sog")), ("goalies", ("saves", "ga"))):
            self.assertEqual(set(lines[grp]), {r["num"] or r["name"] for r in stats[grp]})
            for r in stats[grp]:
                cells = lines[grp][r["num"] or r["name"]].split(",")
                played = [[0] * 4 if c == "0" else [int(x) for x in c.split()] for c in cells if c]
                self.assertEqual(len(played), r["gp"], r)
                for i, k in enumerate(fields):
                    self.assertEqual(sum(p[i] for p in played), r[k], (r, k))
                self.assertNotIn("lines", r)
        self.assertEqual(teams.season_players("Elmira", self.feeds(), []), (None, None))

    def test_the_lines_are_every_teams(self):
        """Both sides of a box score get lines, not just the build team's."""
        _, lines = teams.season_players("Utica", self.feeds(), self.GAMES)
        self.assertEqual(lines["games"], [0, 1])
        self.assertEqual(lines["skaters"]["4"], "1 0 2 0,1 0 2 0")

    def test_team_files_carry_lines_box_score_coverage_and_live_stats(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        g = lambda d, h, a, gh, ga: {"date": d, "home": h, "away": a, "neutral": False, "post": False, "conf": False,
                                     "gh": gh, "ga": ga, "ot": False, "so": False}
        played = [g("2026-12-05", "Utica", "Cortland", 1, 2), g("2027-01-09", "Utica", "Cortland", 1, 2),
                  g("2027-01-10", "Worcester St", "Cortland", 0, 3)]
        teams.build(tmp, played=played, remaining=[], R=ratings_fixture(), feeds=self.feeds(), today="2027-01-21")
        def load(t):
            with open(os.path.join(tmp, "data", "teams", f"{t}.json")) as f:
                return json.load(f)
        co, wo = load("cortland"), load("worcester-st")
        # every box score counts, as the stats and lines count them: 3 box scores, 2 of its 3 listed games plus Jan 20
        # against a team outside the league, which isn't one of the listed games; so "3 of 4 games" (before Dec 4,
        # 2026 it said "2 of 3" next to stats from 3 games; earlier still "3 of 3", and a page could say "7 of 5")
        self.assertEqual(co["box_scores"], {"have": 3, "games": 4, "listed": 2,
                                            "unlisted": [{"date": "2027-01-20", "id": None, "name": "Example Tech"}]})
        self.assertEqual(co["box_scores"]["have"], co["stats"]["gp"])
        self.assertEqual(co["box_scores"]["have"], len(co["lines"]["games"]))
        self.assertEqual(co["box_scores"]["listed"], sum(i is not None for i in co["lines"]["games"]))
        self.assertEqual(co["box_scores"]["games"], len(co["results"]) + len(co["box_scores"]["unlisted"]))
        self.assertEqual([co["games"][i]["id"] if i is not None else None for i in co["lines"]["games"]],
                         ["2026-12-05-utica-cortland", "2027-01-09-utica-cortland", None])
        self.assertEqual((wo["box_scores"], wo["lines"]), ({"have": 0, "games": 1, "listed": 0, "unlisted": []}, None))
        folders = teams.live_folders()
        self.assertTrue(folders and set(folders) != set(teams.ids.all_ids()))        # some have live stats, some don't
        with open(os.path.join(tmp, "data", "teams.json")) as f:
            index = json.load(f)["teams"]
        for t in index:
            self.assertIs(t["live_stats"] is True, t["slug"] in folders, t["slug"])
            self.assertEqual(load(t["slug"])["live_stats"], t["live_stats"])
        for t in load("cortland"), load("worcester-st"):
            self.assertLessEqual(t["box_scores"]["have"], t["box_scores"]["games"], t["slug"])
        # three answers: true (a folder), false (checked: none, or the site turns automated reads away), null (never
        # checked: a school added since the last check). Before Dec 4, 2026 the unchecked ones said false too
        status = teams.live_status({"curryathletics.com": {"status": "none", "folder": None},
                                    "cortlandreddragons.com": {"status": "ok", "folder": "cortland"}})
        self.assertEqual((status["curry"], status["hiram"], status["cortland"]), (False, None, True))
        self.assertIn(False, [t["live_stats"] for t in index])
        # every team's one abbreviation, none shared (the registry's codes share five: Hamline and Hamilton were both
        # HAM, Williams and Wilkes WIL), and every conference's full name, each from a recorded source
        shorts = [t["short"] for t in index]
        self.assertTrue(all(shorts) and len(set(shorts)) == len(shorts), shorts)
        by = {t["slug"]: t["short"] for t in index}
        self.assertEqual((by["cortland"], by["hamilton"], by["hamline"], by["wilkes"], by["williams"]), ("COR", "HAM", "HU", "WIL", "WC"))
        with open(os.path.join(tmp, "data", "teams.json")) as f:
            names = json.load(f)["conference_names"]
        self.assertEqual(set(names), set(teams.ncaa.CONFERENCES))
        self.assertEqual((names["SUNYAC"], names["LEC"]), ("State University of New York Athletic Conference", "Little East Conference"))
        for c, (full, src) in teams.CONFERENCE_NAMES.items():
            self.assertEqual(names[c], full)
            self.assertTrue(src is None and c == "Independent" or src.startswith("https://"), c)
        self.assertEqual(check_site.team_file_sizes(tmp), [])
        for t in ("cortland", "elmira", "plattsburgh", "utica"):       # the samples have the fields the build writes
            with open(os.path.join(HERE, "fixtures", "site", "data", "teams", f"{t}.json")) as f:
                sample = json.load(f)
            self.assertEqual(set(sample), set(load(t)), t)
            self.assertEqual(set(sample["lines"]), {"games", "skaters", "goalies"})

    def test_a_full_season_fits_8_kb_a_team(self):
        """A made-up heavy team (25 skaters and 2 goalies dressed for all 30 games, every line non-zero) and the
        real box scores so far, scaled up to 30 games: each team's lines stay within 8 KB."""
        size = lambda o: len(json.dumps(o, separators=(",", ":"), sort_keys=True))
        heavy = {"games": list(range(30)), "skaters": {str(n): ",".join(["0 1 3 -1"] * 30) for n in range(2, 27)},
                 "goalies": {"1": ",".join(["28 2"] * 30), "30": ",".join(["14 1"] * 30)}}
        self.assertLessEqual(size(heavy), 8000)
        import scouting
        feeds = scouting.load_feeds()
        by = teams.feeds_by_team(feeds)
        worst = 0
        for t in ncaa.TEAMS:
            stats, lines = teams.season_players(t, by.get(t, []), [])
            if lines:
                worst = max(worst, size(lines) / len(lines["games"]))
        if feeds:
            self.assertLessEqual(worst * 30, 8000)


class FullNames(unittest.TestCase):
    """Players' full names from the schools' roster pages (rosters.py), on saved pages: no network."""

    @staticmethod
    def page():
        with open(os.path.join(HERE, "fixtures", "rosters", "cortland-roster.html")) as f:
            return f.read()

    def test_a_sidearm_roster_page_gives_numbers_and_names(self):
        import rosters
        # four players; the coach's card (same layout, a /roster/coaches/ link) is left out
        self.assertEqual(rosters.parse(self.page()), [["1", "Isabelle", "Deutz"], ["2", "Gillian", "Dinsmore"],
                                                      ["4", "Rian", "Faery"], ["5", "Bella", "Jayme"]])
        self.assertEqual(rosters.parse(""), [])

    def test_box_score_names_map_to_the_roster(self):
        import rosters
        players = rosters.parse(self.page()) + [["7", "Ava", "Van Dyke"], ["8", "Ann", "Smith"], ["9", "Amy", "Smith"]]
        f = rosters.full_name
        self.assertEqual(f("I. DEUTZ", "1", players), "Isabelle Deutz")
        self.assertEqual(f(". Isabelle Deutz", "1", players), "Isabelle Deutz")
        self.assertEqual(f("DEUTZ, ISABELLE", "", players), "Isabelle Deutz")        # no number: the one Deutz
        self.assertEqual(f("R. FAERY", "14", players), "Rian Faery")                 # number changed, name unique
        self.assertEqual(f("A. VAN DYKE", "7", players), "Ava Van Dyke")
        self.assertEqual(f("A. SMITH", "8", players), "Ann Smith")                   # two A. Smiths: the number decides
        self.assertIsNone(f("A. SMITH", "", players))                                # ...and without one, nobody
        self.assertIsNone(f("B. DEUTZ", "1", players))                               # another initial: not her
        self.assertIsNone(f("Z. NOBODY", "99", players))
        self.assertIsNone(f("I. DEUTZ", "1", []))

    def test_team_files_carry_full_names_where_a_roster_was_read(self):
        import rosters
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        feeds = PlayerLines.feeds()
        # the fixture box score's Cortland skater #7 and goalie #30, on a made-up Cortland roster page
        stats, _ = teams.season_players("Cortland", feeds, [])
        sk = next(r for r in stats["skaters"] if r["num"] == "7")
        gk = next(r for r in stats["goalies"] if r["num"] == "30")
        first = lambda n: teams.name_key(n)[0] + "ara"
        last = lambda n: teams.name_key(n)[1].title()
        names = {"season": "2026-27", "teams": {"cortland": {"read": "2026-12-04", "url": None, "players": [
            ["7", first(sk["name"]), last(sk["name"])], ["30", first(gk["name"]), last(gk["name"])]]}}}
        g = lambda d, h, a, gh, ga: {"date": d, "home": h, "away": a, "neutral": False, "post": False, "conf": False,
                                     "gh": gh, "ga": ga, "ot": False, "so": False}
        teams.build(tmp, played=[g("2027-01-09", "Utica", "Cortland", 1, 2)], remaining=[], R=ratings_fixture(),
                    feeds=feeds, today="2027-01-21", names=names, logged={})
        with open(os.path.join(tmp, "data", "teams", "cortland.json")) as f:
            co = json.load(f)
        with open(os.path.join(tmp, "data", "teams", "utica.json")) as f:
            ut = json.load(f)
        want = f"{first(sk['name'])} {last(sk['name'])}"
        self.assertEqual(next(r for r in co["stats"]["skaters"] if r["num"] == "7")["full"], want)
        self.assertEqual(next(r for r in co["roster"] if r["num"] == "7")["full"], want)
        self.assertEqual(next(r for r in co["stats"]["goalies"] if r["num"] == "30")["full"], f"{first(gk['name'])} {last(gk['name'])}")
        self.assertTrue(all("full" not in r for r in co["roster"] if r["num"] not in ("7", "30")))      # the rest keep initials
        self.assertTrue(all("full" not in r for r in ut["roster"]))                                    # no roster read: initials
        with open(os.path.join(tmp, "data", "players.json")) as f:
            people = json.load(f)
        self.assertIn([want, "7", "cortland"], people)
        self.assertEqual(check_site.team_file_sizes(tmp), [])

    def test_sites_never_read_are_skipped(self):
        import rosters
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        asked = []

        def fetch(url):
            asked.append(url)
            return self.page() if "cortlandreddragons" in url else ""
        data = rosters.refresh(fetch=fetch, path=os.path.join(tmp, "r.json"), today="2026-12-04", sleep=lambda s: None)
        self.assertFalse([u for u in asked if teams.ids.entry("curry")["site"].split("//")[1] in u])         # PrestoSports
        self.assertFalse([u for u in asked if "goamcats" in u])
        self.assertEqual(data["teams"]["cortland"]["players"][0], ["1", "Isabelle", "Deutz"])
        self.assertNotIn("curry", data["teams"])
        # read again within a week: nothing is fetched; a page that stops reading keeps the names read before
        asked.clear()
        rosters.refresh(fetch=fetch, path=os.path.join(tmp, "r.json"), today="2026-12-06", sleep=lambda s: None)
        self.assertEqual(asked, [])
        data = rosters.refresh(fetch=lambda u: "", path=os.path.join(tmp, "r.json"), today="2026-12-12", sleep=lambda s: None)
        self.assertEqual(data["teams"]["cortland"]["players"][0], ["1", "Isabelle", "Deutz"])

    def test_the_committed_names_are_well_formed(self):
        import rosters
        data = rosters.load()
        if not data:
            self.skipTest("no data/rosters.json here")
        for tid, v in data["teams"].items():
            self.assertIn(tid, teams.ids.all_ids())
            import livehost
            self.assertFalse(livehost.never_fetch(teams.ids.entry(tid)["site"]), tid)
            for p in v["players"]:
                self.assertEqual(len(p), 3, (tid, p))
                self.assertTrue(p[0] == "" or p[0].isdigit(), (tid, p))


class LiveStatusChecked(unittest.TestCase):
    def test_every_school_has_been_checked(self):
        # before Dec 4, 2026 Hiram, Roger Williams, Saint Joseph, Westconn and Worcester State were null (not checked)
        status = teams.live_status()
        self.assertEqual([t for t, v in status.items() if v is None], [])
        self.assertEqual((status["hiram"], status["roger-williams"], status["westconn"]), (True, True, True))
        self.assertEqual((status["saint-joseph"], status["worcester-st"]), (False, False))      # PrestoSports sites


if __name__ == "__main__":
    unittest.main()
