#!/usr/bin/env python3
"""scoreboard.py: the day's list is every league game on the schedule, joined to Sidearm's list of games with
live stats; plus yesterday's and tomorrow's lists. No network: Sidearm's list is a made-up one handed in.
  python3 test_scoreboard.py"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scoreboard  # noqa: E402

DAY = date(2026, 12, 4)


def listing(home, away, utc, link="", division="DIII", sport="whockey", gid=1):
    """One game as Sidearm's cross-school list gives it."""
    return {"id": gid, "sport": {"shortname": sport}, "division": {"name": division},
            "home_team": {"name": home}, "away_team": {"name": away},
            "date_info": {"datetime_utc": utc, "time": ""}, "media": {"livestats": link}}


def record(day, home, away, utc, folder=None, final=None, n=1, neutral=False, playoff=False):
    """One game record (docs/data-contracts.md section 2)."""
    return {"id": f"{day}-{home}-{away}" + (f"-{n}" if n > 1 else ""), "date": day, "start_utc": utc, "home": home, "away": away,
            "neutral": neutral, "playoff": playoff, "folder": folder, "final": final,
            "pre": {"home": 2.0, "away": 1.5, "homeShots": 30.0, "awayShots": 25.0}, "pre_source": "published"}


RECORDS = [
    # tonight: one Sidearm lists, one it doesn't (Western New England's), and yesterday's final
    record("2026-12-04", "norwich", "vermont-st-castleton", "2026-12-04T23:00:00Z", folder="norwichu"),
    record("2026-12-04", "western-new-eng", "worcester-st", "2026-12-05T00:40:00Z", folder="wneu"),
    record("2026-12-04", "concordia-moorhead", "augsburg", "2026-12-05T00:00:00Z"),
    record("2026-12-03", "williams", "plattsburgh", "2026-12-03T23:30:00Z", folder="williams", final={"home": 2, "away": 1}),
    record("2026-12-05", "plattsburgh", "williams", "2026-12-05T20:00:00Z", folder="plattsburgh"),
]
LISTED = {
    "2026-12-04": [
        listing("Norwich University", "Vermont State University Castleton", "2026-12-04T23:00:00Z",
                "https://sidearmstats.com/norwichu/whockey/", gid=11),
        listing("Concordia College-Moorhead", "Augsburg University", "2026-12-05T00:00:00Z",
                "https://www.statbroadcast.com/events/statbroadcast.php?gid=x", gid=12),
        listing("SUNY Morrisville", "Hiram College", "2026-12-05T00:00:00Z",
                "https://sidearmstats.com/morrisvillestate/whockey/", gid=13),         # two league teams, no record yet
        listing("Elmira College", "Example Tech", "2026-12-05T00:00:00Z",
                "https://sidearmstats.com/elmira/whockey/", gid=16),                   # a made-up team outside the league
        listing("St. Lawrence University", "Colgate University", "2026-12-05T00:00:00Z", gid=14),   # Division I, mislabeled
        listing("Some Men's Team", "Other", "2026-12-05T00:00:00Z", sport="mhockey", gid=15),
    ],
}


def fake_fetch(day):
    return LISTED.get(day.isoformat(), [])


class Scoreboard(unittest.TestCase):
    def build(self, fetch=fake_fetch, records=RECORDS):
        return scoreboard.build(DAY, records=records, fetch=fetch, R={"teams": {}})

    def test_every_scheduled_game_is_on_the_list(self):
        sb = self.build()
        self.assertEqual(sb["date"], "2026-12-04")
        names = {(g["away_id"], g["home_id"]) for g in sb["games"]}
        self.assertEqual(names, {("vermont-st-castleton", "norwich"), ("worcester-st", "western-new-eng"),
                                 ("augsburg", "concordia-moorhead"), ("hiram", "morrisville"), (None, "elmira")})
        wne = next(g for g in sb["games"] if g["home_id"] == "western-new-eng")
        # not on Sidearm's list: still a game, with the schedule's folder, start, id and pregame rates
        self.assertFalse(wne["listed"])
        self.assertEqual(wne["folder"], "wneu")
        self.assertEqual(wne["rec"], "2026-12-04-western-new-eng-worcester-st")
        self.assertEqual(wne["time"], "7:40 PM")
        self.assertEqual(wne["pre"], {"us": 2.0, "them": 1.5, "usShots": 30.0, "themShots": 25.0})
        self.assertIsNone(wne["final"])

    def test_a_listed_game_gets_its_record(self):
        sb = self.build()
        nor = next(g for g in sb["games"] if g["home_id"] == "norwich")
        self.assertTrue(nor["listed"])
        self.assertEqual(nor["rec"], "2026-12-04-norwich-vermont-st-castleton")
        self.assertEqual(nor["folder"], "norwichu")
        self.assertEqual(nor["id"], 11)                       # the old id stays (old #live/<id> links)
        # a school whose live stats aren't Sidearm's: no folder, its own page kept as the link
        cmh = next(g for g in sb["games"] if g["home_id"] == "concordia-moorhead")
        self.assertIsNone(cmh["folder"])
        self.assertIn("statbroadcast", cmh["link"])
        # a listed game the schedule doesn't have yet: on the list, with no record
        mor = next(g for g in sb["games"] if g["home_id"] == "morrisville")
        self.assertIsNone(mor["rec"])
        self.assertEqual(mor["folder"], "morrisvillestate")
        # a team outside the league: on the list too, its name as listed
        elm = next(g for g in sb["games"] if g["home_id"] == "elmira")
        self.assertEqual((elm["away"], elm["away_id"], elm["rec"]), ("Example Tech", None, None))

    def test_a_team_sidearm_spells_its_own_way_is_one_game(self):
        # Sidearm spells WestConn a way the registry doesn't know (as it once did "Western Connecticut"); the schedule has
        # the game: one row, the record's
        # (both teams named, its id and final), whether it's found by the same start or by the same rink
        recs = [record("2026-12-04", "keene-st", "westconn", "2026-12-04T19:00:00Z", folder="keenestate", final={"home": 4, "away": 1})]
        for start, link in [("2026-12-04T19:10:00Z", ""), ("2026-12-04T22:00:00Z", "https://sidearmstats.com/keenestate/whockey/")]:
            lst = [listing("Keene State College", "Westconn Example Spelling", start, link, gid=7)]
            sb = self.build(fetch=lambda d: lst if d == DAY else [], records=recs)
            self.assertEqual([(g["home_id"], g["away_id"], g["rec"], g["final"]) for g in sb["games"]],
                             [("keene-st", "westconn", "2026-12-04-keene-st-westconn", {"home": 4, "away": 1})], start)
        # a different game of the same team that night (another start, another rink) isn't taken for it
        lst = [listing("Keene State College", "Westconn Example Spelling", "2026-12-04T23:30:00Z", gid=7)]
        sb = self.build(fetch=lambda d: lst if d == DAY else [], records=recs)
        self.assertEqual(len(sb["games"]), 2)

    def test_every_game_carries_the_names_to_show(self):
        # the registry's name for a league team ("Western Connecticut State", never the pipeline's short "Westconn"),
        # whether the game is listed, found from a team Sidearm spells its own way, or on the schedule alone; a team
        # outside the league keeps the name Sidearm lists it by
        recs = [record("2026-12-04", "keene-st", "westconn", "2026-12-04T19:00:00Z", folder="keenestate"),
                record("2026-12-04", "westconn", "norwich", "2026-12-04T23:00:00Z")]
        lst = [listing("Keene State College", "Westconn Example Spelling", "2026-12-04T19:05:00Z", gid=7),
               listing("Elmira College", "Example Tech", "2026-12-05T00:00:00Z", "https://sidearmstats.com/elmira/whockey/", gid=8)]
        sb = self.build(fetch=lambda d: lst if d == DAY else [], records=recs)
        got = {(g["home_id"], g["away_id"]): (g["home_name"], g["away_name"]) for g in sb["games"]}
        self.assertEqual(got[("keene-st", "westconn")], ("Keene State", "Western Connecticut State"))
        self.assertEqual(got[("westconn", "norwich")], ("Western Connecticut State", "Norwich"))
        self.assertEqual(got[("elmira", None)], ("Elmira", "Example Tech"))
        sched = next(g for g in sb["games"] if g["home_id"] == "westconn")
        self.assertEqual(sched["home"], "Western Connecticut State", "a schedule-only game's names are the shown ones too")

    def test_yesterday_and_tomorrow(self):
        sb = self.build()
        self.assertEqual(sb["prev"]["date"], "2026-12-03")
        self.assertEqual([(g["home_id"], g["final"]) for g in sb["prev"]["games"]], [("williams", {"home": 2, "away": 1})])
        self.assertEqual(sb["next"]["date"], "2026-12-05")
        self.assertEqual([g["rec"] for g in sb["next"]["games"]], ["2026-12-05-plattsburgh-williams"])
        self.assertTrue(sb["listing"] and sb["prev"]["listing"] and sb["next"]["listing"])

    def test_a_final_from_the_other_side(self):
        # neutral ice: the listing's home is the record's away; the final follows the listing's sides
        recs = [record("2026-12-04", "williams", "plattsburgh", "2026-12-04T23:30:00Z", final={"home": 3, "away": 1}, neutral=True)]
        sb = self.build(fetch=lambda d: [listing("Plattsburgh State", "Williams College", "2026-12-04T23:30:00Z")] if d == DAY else [], records=recs)
        g = sb["games"][0]
        self.assertEqual((g["home_id"], g["final"]), ("plattsburgh", {"home": 1, "away": 3}))
        self.assertTrue(g["neutral"])

    def test_a_doubleheader_joins_by_start(self):
        recs = [record("2026-12-04", "norwich", "vermont-st-castleton", "2026-12-04T17:00:00Z", folder="norwichu"),
                record("2026-12-04", "norwich", "vermont-st-castleton", "2026-12-04T21:00:00Z", folder="norwichu", n=2)]
        lst = [listing("Norwich University", "Vermont State University Castleton", "2026-12-04T21:05:00Z", gid=2),
               listing("Norwich University", "Vermont State University Castleton", "2026-12-04T17:00:00Z", gid=1)]
        sb = self.build(fetch=lambda d: lst if d == DAY else [], records=recs)
        self.assertEqual([(g["id"], g["rec"]) for g in sb["games"]],
                         [(1, "2026-12-04-norwich-vermont-st-castleton"), (2, "2026-12-04-norwich-vermont-st-castleton-2")])

    def test_sidearms_list_failing(self):
        def down(d):
            raise OSError("offline")
        sb = self.build(fetch=down)
        # the schedule's games all the same, flagged
        self.assertFalse(sb["listing"])
        self.assertEqual(len(sb["games"]), 3)
        self.assertTrue(all(not g["listed"] for g in sb["games"]))
        # and nothing at all to go on: fail as before, so the build keeps the last scoreboard
        with self.assertRaises(OSError):
            self.build(fetch=down, records=[])

    def test_a_site_build_uses_its_own_schedule(self):
        # during a site build (the season read once, ncaa.reuse_crawls): the build's game records, no second read;
        # outside one, build() alone has no schedule (Sidearm's list only, as before)
        import ncaa
        import ratings
        import teams
        calls = []
        saved = (ncaa._REUSE, ncaa.season_games, teams.game_records)
        self.addCleanup(lambda: (setattr(ncaa, "_REUSE", saved[0]), setattr(ncaa, "season_games", saved[1]),
                                 setattr(teams, "game_records", saved[2])))
        ncaa._REUSE = {ratings.SEASON: ([], [])}
        ncaa.season_games = lambda season: calls.append(season) or ([], [])
        teams.game_records = lambda played, remaining, R: RECORDS
        sb = scoreboard.build(DAY, fetch=fake_fetch, R={"teams": {}})
        self.assertEqual(calls, [ratings.SEASON])
        self.assertIn("2026-12-04-western-new-eng-worcester-st", [g["rec"] for g in sb["games"]])
        ncaa._REUSE = None
        sb = scoreboard.build(DAY, fetch=fake_fetch, R={"teams": {}})
        self.assertEqual(len(sb["games"]), 4, "no build: the listing alone")

    def test_run_by_hand_reads_the_last_build(self):
        # no site build running: the records come from the built team files, never a crawl
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "teams"))
            for team, games in (("norwich", RECORDS[:1]), ("vermont-st-castleton", RECORDS[:1]), ("williams", RECORDS[3:])):
                with open(os.path.join(d, "data", "teams", team + ".json"), "w") as f:
                    json.dump({"games": games}, f)
            got = scoreboard.schedule_records({"teams": {}}, site_dir=d)
        self.assertEqual(sorted(r["id"] for r in got), sorted(r["id"] for r in RECORDS[:1] + RECORDS[3:]))


if __name__ == "__main__":
    unittest.main(verbosity=1)
