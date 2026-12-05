"""Replays real feeds from samples/ through the alert logic.  Run: python3 test_tracker.py"""

import copy
import json
import os
import unittest
import urllib.parse

import tracker

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples")


def sample(name):
    with open(os.path.join(SAMPLES, name), encoding="utf-8") as f:
        return json.load(f)


def replay(feed, team="cortland", join_at=0, linger=True):
    """Alert titles a live run would have produced, polling once per play."""
    gs, t, out = {}, 1_000_000.0, []
    snaps = list(tracker.snapshots(feed))
    for k, snap in enumerate(snaps):
        if k < join_at:
            continue
        t += tracker.LIGHT_POLL
        tracker.note_activity(gs, snap, t)
        out += [a["title"] for a in tracker.process(snap, gs, team, t)]
    while linger and not gs.get("final") and t < 1_000_000 + 10_000 * 60:
        t += tracker.LIGHT_POLL
        tracker.note_activity(gs, snaps[-1], t)
        out += [a["title"] for a in tracker.process(snaps[-1], gs, team, t)]
    return out


class Replays(unittest.TestCase):
    def test_home_win(self):
        self.assertEqual(replay(sample("cortland-potsdam-2026-02-25.json")), [
            "Potsdam goal: Cortland 0, Potsdam 1",
            "Cortland goal! Cortland 1, Potsdam 1",
            "End of 1st: Cortland 1, Potsdam 1",
            "Cortland goal! Cortland 2, Potsdam 1",
            "Cortland goal! Cortland 3, Potsdam 1",
            "End of 2nd: Cortland 3, Potsdam 1",
            "Cortland goal! Cortland 4, Potsdam 1",
            "FINAL: Cortland 4, Potsdam 1",
        ])

    def test_road_game_from_cortland_side(self):
        titles = replay(sample("cortland-at-oswego-2026-02-28.json"))
        self.assertEqual(titles[0], "Cortland goal! Cortland 1, Oswego State 0")
        self.assertEqual(titles[-1], "FINAL: Cortland 2, Oswego State 1")

    def test_overtime_goal_ends_game(self):
        titles = replay(sample("nazareth-wilkes-ot-2026-03-21.json"), team="nazareth")
        self.assertEqual(titles[-2:], ["Nazareth goal! Nazareth 2, Wilkes 1", "FINAL: Nazareth 2, Wilkes 1"])

    def test_shootout_is_a_tie_with_a_winner(self):
        feed = sample("canton-buffstate-shootout-2026-02-21.json")
        gs, t = {}, 0.0
        alerts = []
        for snap in tracker.snapshots(feed):
            t += 20
            tracker.note_activity(gs, snap, t)
            alerts += tracker.process(snap, gs, "canton", t)
        final = alerts[-1]
        self.assertEqual(final["title"], "FINAL: Canton 3, Buffalo State 3")
        self.assertIn("Buffalo State won the shootout 3-2", final["message"])
        # shootout attempts are logged as Goal plays but must not count as goals
        self.assertEqual(sum("goal" in a["title"] for a in alerts), 6)

    def test_joining_late_does_not_replay_old_goals(self):
        titles = replay(sample("cortland-potsdam-2026-02-25.json"), join_at=80)
        self.assertEqual(titles[0], "Live: Cortland 3, Potsdam 1")
        self.assertEqual(titles[1:], ["End of 2nd: Cortland 3, Potsdam 1",
                                      "Cortland goal! Cortland 4, Potsdam 1",
                                      "FINAL: Cortland 4, Potsdam 1"])

    def test_feed_that_never_logs_the_end_still_finishes(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        last_end = max(i for i, p in enumerate(feed["Plays"]) if tracker.is_period_end(p["Narrative"]))
        feed["Plays"] = feed["Plays"][:last_end]
        titles = replay(feed)
        self.assertEqual(titles[-1], "FINAL: Cortland 4, Potsdam 1")

    def test_tie_after_short_overtime_without_shootout(self):
        feed = sample("canton-buffstate-shootout-2026-02-21.json")
        feed["Plays"] = [p for p in feed["Plays"] if not tracker.is_shootout(p) and int(p["Period"]) < 5]
        titles = replay(feed, team="canton")
        self.assertEqual(titles[-2:], ["End of OT: Canton 3, Buffalo State 3", "FINAL: Canton 3, Buffalo State 3"])

    def _through_first_cortland_goal(self):
        snaps = list(tracker.snapshots(sample("cortland-potsdam-2026-02-25.json")))
        gs = {}
        for k, snap in enumerate(snaps[:21]):  # through Aneborn's first goal (1-1)
            tracker.note_activity(gs, snap, k * 20.0)
            tracker.process(snap, gs, "cortland", k * 20.0)
        reviewed = copy.deepcopy(snaps[21])
        reviewed["Game"]["HomeTeam"]["Score"] = 0
        return gs, snaps[21], reviewed

    def test_goal_taken_off_the_board(self):
        gs, _, reviewed = self._through_first_cortland_goal()
        self.assertEqual(tracker.process(reviewed, gs, "cortland", 1000.0), [])
        later = 1000.0 + tracker.CORRECTION_HOLD
        titles = [a["title"] for a in tracker.process(reviewed, gs, "cortland", later)]
        self.assertEqual(titles, ["Score correction: Cortland 0, Potsdam 1"])

    def test_feed_reset_does_not_resend_goals(self):
        # the feed comes back empty (0-0, no plays) for minutes, then restored: no "correction",
        # and no goal is announced a second time
        gs, restored, _ = self._through_first_cortland_goal()
        wiped = copy.deepcopy(restored)
        wiped["Plays"] = []
        for s in ("HomeTeam", "VisitingTeam"):
            wiped["Game"][s]["Score"] = 0
        sent = []
        for t in range(1000, 1000 + int(tracker.CORRECTION_HOLD) * 3, 20):
            sent += tracker.process(wiped, gs, "cortland", float(t))
        sent += tracker.process(restored, gs, "cortland", 2000.0)
        self.assertEqual([a["title"] for a in sent], [])

    def test_goal_off_and_back_after_the_hold_is_a_score_update(self):
        # a real correction (the goal stays off past the hold) and then the scorer puts it back
        gs, restored, reviewed = self._through_first_cortland_goal()
        tracker.process(reviewed, gs, "cortland", 1000.0)
        titles = [a["title"] for a in tracker.process(reviewed, gs, "cortland", 1000.0 + tracker.CORRECTION_HOLD)]
        self.assertEqual(titles, ["Score correction: Cortland 0, Potsdam 1"])
        back = [a["title"] for a in tracker.process(restored, gs, "cortland", 1200.0 + tracker.CORRECTION_HOLD)]
        self.assertEqual(back, ["Score update: Cortland 1, Potsdam 1"])

    def test_goal_deleted_and_reentered_sends_nothing(self):
        # live at Holy Cross 2026-10-18: the scorer pulled a goal and re-entered it 20s later
        gs, restored, reviewed = self._through_first_cortland_goal()
        self.assertEqual(tracker.process(reviewed, gs, "cortland", 1000.0), [])
        self.assertEqual(tracker.process(restored, gs, "cortland", 1020.0), [])
        self.assertEqual(tracker.process(restored, gs, "cortland", 1200.0), [])

    def test_goal_recredited_to_another_player_sends_nothing(self):
        # the scorer fixes who scored: same score, different name on the goal
        gs, restored, _ = self._through_first_cortland_goal()
        fixed = copy.deepcopy(restored)
        for p in fixed["Plays"]:
            if p.get("Type") == "Goal":
                p["Narrative"] = p["Narrative"].replace("by COR", "by COR Somebody,Else")
                (p.get("Player") or {}).update(FirstName="Else", LastName="Somebody")
                break
        self.assertEqual(tracker.process(fixed, gs, "cortland", 1000.0), [])
        self.assertEqual(tracker.process(fixed, gs, "cortland", 1200.0), [])

    def test_goal_entered_late_alerts_once(self):
        # a goal typed in late lands earlier in the play list than plays logged after it: one alert
        snaps = list(tracker.snapshots(sample("cortland-potsdam-2026-02-25.json")))
        gs = {}
        for k, snap in enumerate(snaps[:19]):                  # up to just before the 1-1 goal
            tracker.note_activity(gs, snap, k * 20.0)
            tracker.process(snap, gs, "cortland", k * 20.0)
        after = copy.deepcopy(snaps[21])
        plays = after["Plays"]
        gi = max(i for i, q in enumerate(plays) if q.get("Type") == "Goal")
        goal = plays.pop(gi)
        plays.insert(max(0, gi - 3), goal)                     # entered late: sits among earlier plays
        titles = []
        for t in (1000.0, 1020.0, 1200.0):
            tracker.note_activity(gs, after, t)
            titles += [x["title"] for x in tracker.process(after, gs, "cortland", t)]
        self.assertEqual(sum(1 for x in titles if "goal" in x.lower()), 1, titles)

    def test_single_assist_has_no_blank_name(self):
        goals = tracker.goal_list(sample("cortland-at-oswego-2026-02-28.json")["Plays"])
        self.assertEqual(goals[0]["assists"], ["Emma McLean"])


class Archive(unittest.TestCase):
    """follow_game saves each game's stat sheet, and keeps it current for a while after the final."""

    def test_stat_sheet_saved_and_refreshed_after_final(self):
        import tempfile
        feed = sample("cortland-potsdam-2026-02-25.json")
        snaps = list(tracker.snapshots(feed))
        corrected = copy.deepcopy(feed)
        corrected["Game"]["Notes"] = "assist fixed after the game"
        pos = {"i": 0, "after_final": 0}

        class Clock:  # fake time so the 60-minute post-game tail runs instantly
            now = 1_000_000.0
            def time(self): return Clock.now
            def sleep(self, s): Clock.now += s

        def fake_fetch(folder, sport, detail):
            if pos["i"] >= len(snaps):           # game over: the scorer edits the sheet
                pos["after_final"] += 1
                return corrected
            snap = snaps[pos["i"]]
            if detail == "game":
                pos["i"] += 1
            return snap

        class Quiet:
            def deliver(self, alert): pass
            def flush(self): pass

        saved = dict(fetch_feed=tracker.fetch_feed, time=tracker.time, FEEDS_DIR=tracker.FEEDS_DIR, log=tracker.log,
                     publish_site=tracker.publish_site)
        published = []
        with tempfile.TemporaryDirectory() as tmp:
            try:
                tracker.fetch_feed, tracker.time, tracker.FEEDS_DIR = fake_fetch, Clock(), tmp
                tracker.log = lambda msg: None
                tracker.publish_site = lambda: published.append(True)   # never start the real update in tests
                game = {"id": "t1", "date": "2026-02-25", "start": "2026-02-25T19:00:00-05:00", "tba": False,
                        "venue": "home", "opponent": "Potsdam (SUNYAC First Round)"}
                state = {}
                done = tracker.follow_game({"sport": "whockey", "team_match": "cortland", "home_folder": "cortland"},
                                           game, state, Quiet(), folder="cortland",
                                           deadline=tracker.datetime(2100, 1, 1, tzinfo=tracker.TZ),
                                           state_path=os.path.join(tmp, "state.json"))
                self.assertTrue(done)
                path = os.path.join(tmp, "2026-02-25-potsdam-sunyac-first-round.json")
                self.assertTrue(os.path.exists(path))
                with open(path, encoding="utf-8") as f:
                    sheet = json.load(f)
                self.assertEqual(sheet["Game"]["Notes"], "assist fixed after the game")  # post-final edit kept
                self.assertEqual(len(sheet["Plays"]), len(feed["Plays"]))
                self.assertGreaterEqual(pos["after_final"], tracker.ARCHIVE_TAIL // tracker.ARCHIVE_EVERY)
                self.assertEqual(published, [True])                     # site update handed off once
            finally:
                for k, v in saved.items():
                    setattr(tracker, k, v)


class Enrich(unittest.TestCase):
    """Alerts carry Red Dragons Live: win odds, the followed player's line, a tap-through."""

    def test_goal_and_period_end_alerts(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        game = {"date": "2026-02-25", "opponent": "Potsdam"}
        cfg = {"team_match": "cortland", "focus_player": "7"}
        out = tracker.enrich([{"title": "Cortland goal! Cortland 1, Potsdam 1", "message": "Aneborn", "click": "https://stats"},
                              {"title": "End of 3rd: Cortland 4, Potsdam 1", "message": "Shots"}], feed, game, cfg)
        # a tap opens the app on the game (#today), not the bare address: in a browser with nothing stored (an
        # iPhone's Safari, apart from the home-screen app) that is a neutral first open with no card for this game
        self.assertEqual(out[0]["click"], tracker.site_url() + "#today")
        self.assertEqual(out[1]["click"], tracker.site_url() + "#today")
        self.assertEqual(out[0]["actions"][0]["url"], "https://stats")
        self.assertIn("#7 F. ANEBORN: 3G 0A", out[1]["message"])
        # the app's alerts (everyone) leave the followed player out; the rest is the same
        self.assertNotIn("ANEBORN: 3G", out[1]["push"]["message"])
        self.assertTrue(out[1]["push"]["message"].startswith("Shots"))
        self.assertEqual(out[1]["push"]["title"], out[1]["title"])
        if tracker.live_odds(feed, "2026-02-25") is not None:
            self.assertIn("Win chance: Cortland", out[0]["push"]["message"])     # the app's wording for everyone
        if tracker.live_odds(feed, "2026-02-25") is not None:     # node + ~/rink-tracker present
            self.assertIn("Win odds: Cortland", out[0]["message"])

    def test_odds_failure_never_blocks_an_alert(self):
        saved = tracker.live_odds
        try:
            tracker.live_odds = lambda *a: (_ for _ in ()).throw(RuntimeError("no node"))
            out = tracker.enrich([{"title": "Cortland goal!", "message": "x"}], sample("cortland-potsdam-2026-02-25.json"),
                                 {"date": "2026-02-25"}, {"team_match": "cortland"})
            self.assertEqual(out[0]["message"], "x")
        finally:
            tracker.live_odds = saved


class Focus(unittest.TestCase):
    """The followed player: her goals and assists are called out, her penalties get an alert."""

    def test_her_goal_is_called_out(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        cfg = {"team_match": "cortland", "focus_player": "7"}          # Aneborn scored 3
        saved = tracker.live_odds
        try:
            tracker.live_odds = lambda *a: None
            out = tracker.enrich([{"title": "Cortland goal! Cortland 4, Potsdam 1", "message": "x"}], feed,
                                 {"date": "2026-02-25"}, cfg)
            # the last goal of the game was Karakas's, so Aneborn is not flagged on it
            self.assertFalse(out[0]["title"].startswith("Fanny"))
            upto = [p for p in feed["Plays"]]
            last_aneborn = max(i for i, p in enumerate(upto) if p["Type"] == "Goal" and (p.get("Player") or {}).get("UniformNumber") == "7"
                               and (p.get("Player") or {}).get("Team") == "HomeTeam")
            feed2 = dict(feed, Plays=upto[: last_aneborn + 1])
            out = tracker.enrich([{"title": "Cortland goal! Cortland 3, Potsdam 1", "message": "x"}], feed2,
                                 {"date": "2026-02-25"}, cfg)
            self.assertTrue(out[0]["title"].startswith("Fanny Aneborn scores!"), out[0]["title"])
            self.assertEqual(out[0]["priority"], 5)
            self.assertEqual(out[0]["push"]["title"], "Cortland goal! Cortland 3, Potsdam 1")    # everyone: no call-out
        finally:
            tracker.live_odds = saved

    def test_her_penalty_alerts_once_and_not_on_restart(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        cfg = {"team_match": "cortland", "focus_player": "15"}         # Diem: high sticking in the 3rd
        pen = next(i for i, p in enumerate(feed["Plays"]) if p["Type"] == "Penalty"
                   and (p.get("Player") or {}).get("UniformNumber") == "15")
        before, after = dict(feed, Plays=feed["Plays"][:pen]), feed
        gs = {}
        self.assertEqual(tracker.focus_plays(before, cfg, gs), [])     # first look: nothing yet
        alerts = tracker.focus_plays(after, cfg, gs)
        self.assertEqual(len(alerts), 1)
        self.assertIn("penalty", alerts[0]["title"])
        self.assertIn("High Sticking", alerts[0]["message"])
        out = tracker.enrich(alerts, after, {"date": "2026-02-25"}, cfg)
        self.assertIs(out[0]["push"], False)                         # her penalty: your ntfy only
        self.assertEqual(tracker.focus_plays(after, cfg, gs), [])      # not again
        self.assertEqual(tracker.focus_plays(after, cfg, {}), [])       # joining late: old penalties stay quiet


class Cloud(unittest.TestCase):
    """cmd_cloud: follow a game whose window is open; resume if the job (not the game) ran out."""

    def run_cloud(self, start_in_min, final, max_minutes=340, status=None):
        import tempfile, types
        now = tracker.datetime.now(tracker.TZ)
        game = {"id": "g1", "start": (now + tracker.timedelta(minutes=start_in_min)).isoformat(), "tba": False,
                "date": now.date().isoformat(), "venue": "home", "opponent": "Potsdam", "status": status}
        calls = []

        def fake_follow(cfg, g, state, notifier, folder=None, deadline=None, state_path=None):
            calls.append(deadline)
            state["games"].setdefault(g["id"], {})["done"] = True
            return final
        saved = dict(load_schedule=tracker.load_schedule, follow_game=tracker.follow_game, STATE_PATH=tracker.STATE_PATH,
                     log=tracker.log, time=tracker.time)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                tracker.load_schedule = lambda cfg: [game]
                tracker.follow_game = fake_follow
                tracker.STATE_PATH = os.path.join(tmp, "state.json")
                tracker.log = lambda m: None
                tracker.time = types.SimpleNamespace(time=__import__("time").time, sleep=lambda s: None)
                args = types.SimpleNamespace(dry_run=True, lookahead=25, max_minutes=max_minutes)
                tracker.cmd_cloud({"ntfy_topic": "x"}, args)
                return calls, tracker.load_json(tracker.STATE_PATH, {})
            finally:
                for k, v in saved.items():
                    setattr(tracker, k, v)

    def test_doubleheader_game_two_ignores_game_one_final(self):
        g1 = {"id": "g1", "date": "2027-01-09"}
        g2 = {"id": "g2", "date": "2027-01-09"}
        feed = {"Game": {"IsComplete": True, "Period": 3, "HomeTeam": {"Score": 3}, "VisitingTeam": {"Score": 1}}}
        state = {"schedule": [g1, g2], "games": {"g1": {"done": True, "final_sig": tracker.final_sig(feed)}}}
        self.assertTrue(tracker.earlier_final(state, g2, feed, {}))
        live = {"Game": {"IsComplete": False, "Period": 1, "HomeTeam": {"Score": 0}, "VisitingTeam": {"Score": 0}}}
        self.assertFalse(tracker.earlier_final(state, g2, live, {}))
        self.assertFalse(tracker.earlier_final({"schedule": [g2], "games": {}}, g2, feed, {}))

    def test_postponed_game_is_left_alone(self):
        calls, _ = self.run_cloud(start_in_min=10, final=True, status="postponed")
        self.assertEqual(calls, [])

    def test_far_away_game_is_left_alone(self):
        calls, _ = self.run_cloud(start_in_min=120, final=True)
        self.assertEqual(calls, [])

    def test_game_about_to_start_is_followed(self):
        calls, state = self.run_cloud(start_in_min=30, final=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(state["games"]["g1"]["done"])

    def test_job_cutoff_mid_game_is_resumed_next_run(self):
        calls, state = self.run_cloud(start_in_min=-60, final=False, max_minutes=30)
        self.assertEqual(len(calls), 1)
        self.assertFalse(state["games"]["g1"]["done"])


class WebPushAlerts(unittest.TestCase):
    ENV = {"VAPID_PRIVATE_KEY": "pem", "SUPABASE_SECRET_KEY": "k", "SUPABASE_URL": "https://db.example"}
    SUBS = [{"endpoint": f"https://fcm.googleapis.com/x/{i}", "p256dh": "p", "auth": "a"} for i in range(3)]

    def make(self, codes, env=None, subs=None):
        calls, sent = [], []
        subs = self.SUBS if subs is None else subs

        def db(method, path, key, **kw):
            calls.append((method, path, key))
            if method != "GET":
                return None
            return [dict(x) for x in subs] if "offset=0" in path else []      # one page, then an empty one

        def send(sub, payload):
            sent.append((sub["endpoint"], json.loads(payload)))
            c = codes[sub["endpoint"]] if isinstance(codes, dict) else codes
            if isinstance(c, Exception):
                raise c
            return c
        t = [0.0]
        wp = tracker.WebPush(env=self.ENV if env is None else env, send=send, db=db, clock=lambda: t[0],
                             teams=["cortland", "Cortland"], flag=True)
        return wp, calls, sent, t

    def test_off_without_both_secrets(self):
        for env in ({}, {"VAPID_PRIVATE_KEY": "pem"}, {"SUPABASE_SECRET_KEY": "k", "SUPABASE_URL": "u"}):
            wp, calls, sent, _ = self.make(201, env=env)
            self.assertIsNone(wp.deliver({"title": "Goal", "message": "x"}))
            self.assertEqual((calls, sent), ([], []))

    def test_off_unless_the_build_switches_app_alerts_on(self):
        # both keys set, but the published season.json has no "push" (flags.json web_push is off): nothing goes out
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "season.json")
            json.dump({"games": []}, open(path, "w"))
            saved = os.environ.get("RDL_SEASON")
            os.environ["RDL_SEASON"] = path
            try:
                self.assertFalse(tracker.WebPush(env=self.ENV, teams=["cortland"]).on)
                json.dump({"games": [], "push": {"url": "u", "key": "k", "vapid_public_key": "B"}}, open(path, "w"))
                self.assertTrue(tracker.WebPush(env=self.ENV, teams=["cortland"]).on)
                self.assertFalse(tracker.WebPush(env=self.ENV, teams=[]).on)          # no team: nobody to send to
            finally:
                if saved is None:
                    os.environ.pop("RDL_SEASON", None)
                else:
                    os.environ["RDL_SEASON"] = saved

    def test_the_database_is_the_one_the_published_app_uses(self):
        # no deployment's database written into the workflow: the address comes from the published season.json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "season.json")
            saved = os.environ.get("RDL_SEASON"), os.environ.pop("SUPABASE_URL", None)
            os.environ["RDL_SEASON"] = path
            try:
                keys = {"VAPID_PRIVATE_KEY": "pem", "SUPABASE_SECRET_KEY": "k"}
                json.dump({"games": [], "push": {"url": "https://fan-db.example", "key": "k", "vapid_public_key": "B"}}, open(path, "w"))
                wp = tracker.WebPush(env=keys, teams=["cortland"])
                self.assertEqual((wp.url, wp.on), ("https://fan-db.example", True))
                self.assertEqual(tracker.push_db_url(), "https://fan-db.example")
                calls = []
                tracker.push_team_counts("k", db=lambda *a, **kw: calls.append(kw.get("url")) or [], url=wp.url)
                self.assertEqual(calls, ["https://fan-db.example"])
                # a setting wins; an address that isn't https, or none at all, leaves app alerts off
                self.assertEqual(tracker.WebPush(env=dict(keys, SUPABASE_URL="https://other.example"), teams=["x"]).url,
                                 "https://other.example")
                for push in ({"url": "http://fan-db.example", "key": "k", "vapid_public_key": "B"},
                             {"key": "k", "vapid_public_key": "B"}):
                    json.dump({"games": [], "push": push}, open(path, "w"))
                    wp = tracker.WebPush(env=keys, teams=["cortland"])
                    self.assertEqual((wp.url, wp.on), ("", False))
                json.dump([], open(path, "w"))
                self.assertEqual(tracker.push_db_url(), "")
            finally:
                if saved[0] is None:
                    os.environ.pop("RDL_SEASON", None)
                else:
                    os.environ["RDL_SEASON"] = saved[0]
                if saved[1] is not None:
                    os.environ["SUPABASE_URL"] = saved[1]

    def test_every_phone_gets_the_alert(self):
        wp, calls, sent, _ = self.make(201)
        self.assertEqual(wp.deliver({"title": "Cortland goal", "message": "1-0", "click": "https://site/#today"}), (3, 0, 0))
        self.assertEqual(len(sent), 3)
        # a tap opens the app's #today wherever the app lives (relative to it), not one fixed address
        self.assertEqual(sent[0][1], {"title": "Cortland goal", "body": "1-0", "url": "./#today"})
        self.assertEqual([c[0] for c in calls], ["GET", "GET"])          # the page, then the empty end
        # the team's id (what the app saves) and its name (phones that signed up before supabase/004)
        self.assertIn("team=in.(%22cortland%22,%22Cortland%22)", calls[0][1])

    def test_turned_off_phones_are_forgotten_and_failures_skipped(self):
        e = self.SUBS
        wp, calls, sent, _ = self.make({e[0]["endpoint"]: 410, e[1]["endpoint"]: RuntimeError("boom"), e[2]["endpoint"]: 201})
        self.assertEqual(wp.deliver({"title": "Goal", "message": ""}), (1, 1, 1))
        deletes = [c for c in calls if c[0] == "DELETE"]
        self.assertEqual(len(deletes), 1)
        self.assertIn("fcm.googleapis.com%2Fx%2F0", deletes[0][1])
        sent.clear()
        wp.deliver({"title": "Goal 2", "message": ""})          # the forgotten phone isn't tried again
        self.assertEqual(sorted(x[0] for x in sent), [e[1]["endpoint"], e[2]["endpoint"]])

    def test_addresses_are_reread_every_ten_minutes(self):
        wp, calls, _, t = self.make(201)
        wp.deliver({"title": "a", "message": ""})
        t[0] = 300
        wp.deliver({"title": "b", "message": ""})
        self.assertEqual(sum(c[0] == "GET" and "offset=0" in c[1] for c in calls), 1)
        t[0] = 700
        wp.deliver({"title": "c", "message": ""})
        self.assertEqual(sum(c[0] == "GET" and "offset=0" in c[1] for c in calls), 2)

    def test_a_failed_reread_keeps_sending_to_the_last_list(self):
        # a database hiccup at the 10-minute re-read must not cost every phone the next goal
        wp, calls, sent, t = self.make(201)
        self.assertEqual(wp.deliver({"title": "goal 1", "message": ""}), (3, 0, 0))
        good = wp.db
        wp.db = lambda method, path, key, **kw: (_ for _ in ()).throw(RuntimeError("HTTP 503"))
        t[0] = 700
        self.assertEqual(wp.deliver({"title": "goal 2", "message": ""}), (3, 0, 0))
        self.assertEqual([x[1]["title"] for x in sent].count("goal 2"), 3)
        wp.db = good
        n = sum(c[0] == "GET" and "offset=0" in c[1] for c in calls)
        t[0] = 730                                                  # under a minute later: not asked again yet
        wp.deliver({"title": "goal 3", "message": ""})
        self.assertEqual(sum(c[0] == "GET" and "offset=0" in c[1] for c in calls), n)
        t[0] = 761                                                  # a minute later: read again
        wp.deliver({"title": "goal 4", "message": ""})
        self.assertEqual(sum(c[0] == "GET" and "offset=0" in c[1] for c in calls), n + 1)

    def test_with_no_list_yet_a_failed_read_skips_the_alert(self):
        wp, calls, sent, t = self.make(201)
        wp.db = lambda method, path, key, **kw: (_ for _ in ()).throw(RuntimeError("HTTP 503"))
        self.assertIsNone(wp.deliver({"title": "goal", "message": ""}))
        self.assertEqual(sent, [])

    def test_every_page_of_phones_is_read(self):
        # the database answers at most 1,000 rows per read; 2,345 phones must all get the alert
        import re
        everyone = [{"endpoint": f"https://fcm.googleapis.com/x/{i:05d}", "p256dh": "p", "auth": "a"} for i in range(2345)]
        reads = []

        def db(method, path, key, **kw):
            if method != "GET":
                return None
            reads.append(path)
            lim, off = int(re.search(r"limit=(\d+)", path).group(1)), int(re.search(r"offset=(\d+)", path).group(1))
            self.assertIn("order=endpoint", path)
            return [dict(x) for x in everyone[off:off + min(lim, 1000)]]
        got = []
        wp = tracker.WebPush(env=self.ENV, send=lambda s, p: got.append(s["endpoint"]) or 201, db=db, teams=["cortland"], flag=True)
        self.assertEqual(wp.deliver({"title": "Goal", "message": ""}), (2345, 0, 0))
        self.assertEqual(len(reads), 4)                     # 3 pages, then an empty one
        self.assertEqual(sorted(got), [x["endpoint"] for x in everyone])

    def test_a_small_row_cap_and_a_mid_read_subscriber(self):
        # if the database caps reads below 1,000 rows, every phone is still read; a phone that subscribes
        # while the pages are being read (shifting the rows) gets the alert once, not twice
        import re
        rows = [{"endpoint": f"https://fcm.googleapis.com/x/{i:04d}", "p256dh": "p", "auth": "a"} for i in range(1, 600)]

        def db(method, path, key, **kw):
            if method != "GET":
                return None
            lim, off = int(re.search(r"limit=(\d+)", path).group(1)), int(re.search(r"offset=(\d+)", path).group(1))
            page = [dict(x) for x in rows[off:off + min(lim, 250)]]          # a 250-row cap
            if off == 250:                                                   # someone subscribes mid-read
                rows.insert(0, {"endpoint": "https://fcm.googleapis.com/x/0000", "p256dh": "p", "auth": "a"})
            return page
        got = []
        wp = tracker.WebPush(env=self.ENV, send=lambda s, p: got.append(s["endpoint"]) or 201, db=db, teams=["cortland"], flag=True)
        wp.deliver({"title": "Goal", "message": ""})
        self.assertEqual(len(got), len(set(got)))
        self.assertEqual(set(got), {f"https://fcm.googleapis.com/x/{i:04d}" for i in range(1, 600)})

    def test_only_the_public_version_goes_out(self):
        wp, calls, sent, _ = self.make(201)
        wp.deliver({"title": "Fanny Aneborn scores! Cortland goal", "message": "x\n#7 line",
                    "push": {"title": "Cortland goal", "message": "x"}})
        self.assertEqual({p["title"] for _, p in sent}, {"Cortland goal"})
        self.assertEqual({p["body"] for _, p in sent}, {"x"})
        sent.clear()
        self.assertIsNone(wp.deliver({"title": "#7 penalty", "message": "", "push": False}))
        self.assertEqual(sent, [])

    def test_a_database_problem_never_reaches_the_alert(self):
        def db(*a, **k):
            raise OSError("down")
        wp = tracker.WebPush(env=self.ENV, send=lambda s, p: 201, db=db, teams=["cortland"], flag=True)
        self.assertIsNone(wp.deliver({"title": "Goal", "message": ""}))
        sent = []
        n = tracker.Notifier({"ntfy_topic": "t"}, push=wp)
        orig = tracker.send_ntfy
        tracker.send_ntfy = lambda cfg, a: sent.append(a["title"])
        try:
            n.deliver({"title": "Goal", "message": ""})
        finally:
            tracker.send_ntfy = orig
        self.assertEqual(sent, ["Goal"])
        self.assertEqual(n.outbox, [])


# ---------------------------------------------------------------- game days that don't depend on GitHub's schedule

def et(s):
    """An Eastern wall-clock time like '2026-12-04T19:00' as an aware datetime."""
    return tracker.datetime.fromisoformat(s).replace(tzinfo=tracker.TZ)


def win(start):
    t = et(start)
    return (t - tracker.WINDOW_BEFORE, t + tracker.WINDOW_AFTER)


H = tracker.timedelta(hours=1)
M = tracker.timedelta(minutes=1)


class ChainPlan(unittest.TestCase):
    """plan_run / chain_decision: on a game day each run starts the next, never in a loop, never two at once."""

    def test_an_open_window_is_followed(self):
        now = et("2026-12-04T19:30")
        self.assertEqual(tracker.plan_run([win("2026-12-04T19:00")], now, now + 5 * H), ("follow", None))

    def test_a_later_game_that_fits_is_waited_for(self):
        now = et("2026-12-04T13:00")
        self.assertEqual(tracker.plan_run([win("2026-12-04T15:00")], now, now + 340 * M), ("wait", et("2026-12-04T14:40")))

    def test_a_game_that_wont_fit_gets_a_fresh_run_just_before_it(self):
        start = et("2026-12-04T13:00")
        end = start + 340 * M                                              # 18:40, the 7 PM game's window opens then
        self.assertEqual(tracker.plan_run([win("2026-12-04T19:00")], start, end), ("wait", et("2026-12-04T18:30")))
        step, why = tracker.plan_run([win("2026-12-04T19:00")], et("2026-12-04T18:30"), end)
        self.assertEqual(step, "chain")
        # the fresh run (from 18:30) has room for the whole game, so it waits instead of starting yet another
        fresh = et("2026-12-04T18:31")
        self.assertEqual(tracker.plan_run([win("2026-12-04T19:00")], fresh, fresh + 340 * M)[0], "wait")

    def test_time_up_mid_game_starts_the_next_run(self):
        now = et("2026-12-04T21:00")
        self.assertEqual(tracker.plan_run([win("2026-12-04T19:00")], now, now)[0], "chain")

    def test_the_morning_nudge_carries_the_day_to_an_evening_game(self):
        # the season job's 6:38 AM run nudges an alert run; a 7 PM game's window opens 12 hours later
        now = et("2026-12-04T06:40")
        end = now + 340 * M
        self.assertEqual(tracker.plan_run([win("2026-12-04T19:00")], now, end), ("wait", end))
        self.assertEqual(tracker.plan_run([win("2026-12-04T19:00")], end, end)[0], "chain")

    def test_nothing_left_today_stops(self):
        now = et("2026-12-04T23:30")
        self.assertEqual(tracker.plan_run([], now, now + 5 * H)[0], "stop")
        self.assertEqual(tracker.plan_run([win("2026-12-04T15:00")], now, now + 5 * H)[0], "stop")       # over
        self.assertEqual(tracker.plan_run([win("2026-12-05T16:00")], now, now + 5 * H)[0], "stop")       # tomorrow
        self.assertEqual(tracker.plan_run([win("2026-12-05T16:00")], now + H, now + H)[0], "stop")         # time up at 00:30
        # but a run whose time runs out early in the morning hands the day on (the 4 PM game is under 13 hours away)
        self.assertEqual(tracker.plan_run([win("2026-12-05T16:00")], now + 5 * H, now + 5 * H)[0], "chain")

    def test_short_runs_and_dry_runs_never_start_another(self):
        self.assertEqual(tracker.chain_decision("chain", "x", 30 * M), (True, "x"))
        self.assertFalse(tracker.chain_decision("chain", "x", 3 * M)[0])
        self.assertFalse(tracker.chain_decision("chain", "x", 30 * M, dry_run=True)[0])
        self.assertFalse(tracker.chain_decision("stop", "x", 300 * M)[0])

    def test_only_one_run_waits(self):
        runs = [{"databaseId": 5, "status": "in_progress"}, {"databaseId": 6, "status": "queued"},
                {"databaseId": 7, "status": "completed"}, {"databaseId": 8, "status": "pending"}]
        self.assertEqual([r["databaseId"] for r in tracker.other_active_runs(runs, "5")], [6, 8])
        self.assertEqual(tracker.other_active_runs(runs[:1] + runs[2:3], 5), [])
        import tempfile, types
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runs.json")
            json.dump(runs, open(path, "w"))
            self.assertEqual(tracker.cmd_chain_check(types.SimpleNamespace(runs=path, run_id="5")), 10)
            json.dump(runs[:1], open(path, "w"))
            self.assertEqual(tracker.cmd_chain_check(types.SimpleNamespace(runs=path, run_id="5")), 0)
            open(path, "w").write("gh: HTTP 502")                          # unreadable: start one anyway
            self.assertEqual(tracker.cmd_chain_check(types.SimpleNamespace(runs=path, run_id="5")), 0)

    def test_a_waiting_test_dry_or_check_run_is_not_cover(self):
        # those runs end without starting another, so a waiting one must not stop the game day's chain
        import tempfile, types
        for mode in ("test", "dry", "check"):
            runs = [{"databaseId": 5, "status": "in_progress", "displayTitle": "Game alerts (cloud)"},
                    {"databaseId": 6, "status": "queued", "displayTitle": f"Game alerts ({mode})"}]
            self.assertEqual(tracker.other_active_runs(runs, 5), [], mode)
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "runs.json")
                json.dump(runs, open(path, "w"))
                self.assertEqual(tracker.cmd_chain_check(types.SimpleNamespace(runs=path, run_id="5")), 0, mode)
        for title in ("Game alerts (Test)", "Game alerts ( dry ) "):          # however it came to be spelled
            self.assertEqual(tracker.other_active_runs([{"databaseId": 6, "status": "queued", "displayTitle": title}], 5), [])
        cloud = [{"databaseId": 6, "status": "queued", "displayTitle": "Game alerts (cloud)"},
                 {"databaseId": 7, "status": "queued", "displayTitle": "Game alerts"}]       # titled before the change
        self.assertEqual([r["databaseId"] for r in tracker.other_active_runs(cloud, 5)], [6, 7])


class CloudDay(unittest.TestCase):
    """cloud_day (cmd_cloud with TRACKER_CHAIN_FILE) on a simulated clock: no network, no waiting."""

    def day(self, games, start, max_minutes=340, dry=False, state=None, hub=None, game_length=2.5, schedule=None):
        import tempfile, types
        clock = [et(start)]
        follows = []

        def fake_follow(cfg, g, st, notifier, folder=None, deadline=None, state_path=None):
            follows.append((g["id"], clock[0]))
            final_at = tracker.datetime.fromisoformat(g["start"]) + tracker.timedelta(hours=game_length)
            st["games"].setdefault(g["id"], {})["done"] = True
            if final_at <= deadline:
                clock[0] = max(clock[0], final_at)
                return True
            clock[0] = deadline
            return False

        def sleep(s):
            clock[0] += tracker.timedelta(seconds=s)
        saved = dict(load_schedule=tracker.load_schedule, follow_game=tracker.follow_game, STATE_PATH=tracker.STATE_PATH,
                     log=tracker.log)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                tracker.load_schedule = (lambda cfg: [dict(g) for g in schedule(clock[0])]) if schedule else \
                    (lambda cfg: [dict(g) for g in games])
                tracker.follow_game = fake_follow
                tracker.STATE_PATH = os.path.join(tmp, "state.json")
                if state:
                    json.dump(state, open(tracker.STATE_PATH, "w"))
                tracker.log = lambda m: None
                chain_file = os.path.join(tmp, "chain.json")
                args = types.SimpleNamespace(dry_run=dry, lookahead=75, max_minutes=max_minutes)
                tracker.cloud_day({"ntfy_topic": "x", "team_name": "Testville"}, args, chain_file,
                                  now_fn=lambda: clock[0], sleep=sleep, hub=hub)
                return follows, tracker.load_json(chain_file, {}), tracker.load_json(tracker.STATE_PATH, {}), clock[0]
            finally:
                for k, v in saved.items():
                    setattr(tracker, k, v)

    @staticmethod
    def game(gid, start):
        return {"id": gid, "start": et(start).isoformat(), "date": start[:10], "tba": False, "venue": "home",
                "opponent": "Other", "status": None}

    def test_a_doubleheader_day_is_covered_by_runs_that_start_each_other(self):
        games = [self.game("g1", "2026-12-04T15:00"), self.game("g2", "2026-12-04T19:00")]
        follows, chain, state, end = self.day(games, "2026-12-04T13:00")
        self.assertEqual([f[0] for f in follows], ["g1"])                  # waited for game 1, followed it to the final
        self.assertEqual(follows[0][1], et("2026-12-04T14:40"))            # from its window's start
        self.assertTrue(chain["chain"], chain)                             # game 2 won't fit: a fresh run takes it
        self.assertEqual(end, et("2026-12-04T18:30"))
        follows, chain, state, _ = self.day(games, "2026-12-04T18:31", state=state)
        self.assertEqual([f[0] for f in follows], ["g2"])
        self.assertFalse(chain["chain"], chain)                            # nothing left today
        self.assertTrue(state["games"]["g2"]["done"])

    def test_time_up_mid_game_hands_over_and_resumes(self):
        games = [self.game("g1", "2026-12-04T19:00")]
        follows, chain, state, _ = self.day(games, "2026-12-04T19:30", max_minutes=60)
        self.assertTrue(chain["chain"], chain)
        self.assertFalse(state["games"]["g1"]["done"])                     # the run ran out, not the game
        follows, chain, state, _ = self.day(games, "2026-12-04T20:31", state=state)
        self.assertEqual([f[0] for f in follows], ["g1"])
        self.assertFalse(chain["chain"])

    def test_a_game_moved_earlier_while_a_run_waits_is_followed(self):
        # a run at noon waits for a 7 PM game; at 1 PM the game moves to 4 PM. The waiting run holds the
        # alert group (the Mac and the schedule can't step in), so it must see the change itself.
        at7, at4 = [self.game("g1", "2026-12-04T19:00")], [self.game("g1", "2026-12-04T16:00")]
        moved = lambda now: at7 if now < et("2026-12-04T13:00") else at4
        follows, chain, state, end = self.day(None, "2026-12-04T12:00", schedule=moved)
        self.assertTrue(chain["chain"], chain)                  # the 4 PM game won't fit in this run (ends 5:40)
        self.assertEqual(end, et("2026-12-04T15:30"))           # handed over 10 min before its window, not at 5:40
        follows, chain, state, _ = self.day(None, "2026-12-04T15:31", schedule=moved, state=state)
        self.assertEqual(follows, [("g1", et("2026-12-04T15:40"))])     # followed from its window's start
        # moved to start in 20 minutes (its window already open): the run notices within 10 minutes, not 30
        now = lambda now: at7 if now < et("2026-12-04T12:05") else [self.game("g1", "2026-12-04T12:25")]
        follows, _, _, _ = self.day(None, "2026-12-04T12:00", schedule=now)
        self.assertEqual(follows, [("g1", et("2026-12-04T12:10"))])
        self.assertLessEqual(tracker.DAY_REFRESH, tracker.timedelta(minutes=10))
        # moved to a time this run can cover: it follows it itself
        soon = lambda now: at7 if now < et("2026-12-04T13:00") else [self.game("g1", "2026-12-04T13:50")]
        follows, _, _, _ = self.day(None, "2026-12-04T12:00", schedule=soon)
        self.assertEqual(follows, [("g1", et("2026-12-04T13:30"))])

    def test_a_failed_schedule_reread_keeps_the_schedule(self):
        def flaky(now):
            if et("2026-12-04T12:20") < now < et("2026-12-04T14:00"):
                raise RuntimeError("athletics site down")
            return [self.game("g1", "2026-12-04T14:00")]
        follows, chain, _, _ = self.day(None, "2026-12-04T12:00", schedule=flaky)
        self.assertEqual(follows, [("g1", et("2026-12-04T13:40"))])

    def test_no_game_today_ends_without_starting_another(self):
        follows, chain, _, end = self.day([self.game("g1", "2026-12-06T19:00")], "2026-12-04T10:00")
        self.assertEqual((follows, chain["chain"]), ([], False))
        self.assertEqual(end, et("2026-12-04T10:00"))                      # no waiting around

    def test_a_dry_run_never_starts_another(self):
        _, chain, _, _ = self.day([self.game("g1", "2026-12-04T19:00")], "2026-12-04T19:30", max_minutes=60, dry=True)
        self.assertFalse(chain["chain"])

    def test_the_old_workflow_keeps_the_single_pass(self):
        # without TRACKER_CHAIN_FILE (an old alerts.yml), cmd_cloud is the one-pass job it always was
        self.assertIsNone(os.environ.get("TRACKER_CHAIN_FILE"))
        import inspect
        src = inspect.getsource(tracker.cmd_cloud)
        self.assertIn('if os.environ.get("TRACKER_CHAIN_FILE")', src)
        self.assertIn("soon = now + timedelta(minutes=args.lookahead)", src)

    def test_the_workflow_switch_reaches_the_day_loop(self):
        import types
        seen = []
        saved = tracker.cloud_day
        os.environ["TRACKER_CHAIN_FILE"] = "x.json"
        try:
            tracker.cloud_day = lambda cfg, args, path: seen.append(path)
            tracker.cmd_cloud({}, types.SimpleNamespace())
        finally:
            tracker.cloud_day = saved
            os.environ.pop("TRACKER_CHAIN_FILE")
        self.assertEqual(seen, ["x.json"])


# ---------------------------------------------------------------- app alerts for any team

BOARD = {
    "date": "2026-12-04",
    "games": [
        {"start": "2026-12-05T00:00:00Z", "home": "Williams", "away": "Cortland", "home_id": "williams", "away_id": "cortland",
         "home_name": "Williams", "away_name": "Cortland", "folder": "williams", "final": None, "playoff": False,
         "pre": {"us": 3.1, "them": 1.9, "usShots": 33.0, "themShots": 22.0}},
        {"start": "2026-12-04T23:00:00Z", "home": "Norwich", "away": "Castleton", "home_id": "norwich", "away_id": "castleton",
         "home_name": "Norwich", "away_name": "Castleton", "folder": "norwich", "final": None,
         "pre": {"us": 4.0, "them": 1.0, "usShots": 40.0, "themShots": 15.0}},
        {"start": "2026-12-04T23:00:00Z", "home": "Trinity", "away": "Conn College", "home_id": "trinity", "away_id": "conn-college",
         "home_name": "Trinity", "away_name": "Conn College", "folder": None, "final": None},              # no live feed
        {"start": "2026-12-04T17:00:00Z", "home": "Elmira", "away": "Utica", "home_id": "elmira", "away_id": "utica",
         "home_name": "Elmira", "away_name": "Utica", "folder": "elmira", "final": {"home": 3, "away": 1}},  # over
    ],
    "next": {"date": "2026-12-05", "games": [
        {"start": "2026-12-05T20:00:00Z", "home": "Norwich", "away": "Middlebury", "home_id": "norwich", "away_id": "middlebury",
         "home_name": "Norwich", "away_name": "Middlebury", "folder": "norwich", "final": None}]},
}
BUILD = ["cortland", "Cortland"]


class AppAlertPicks(unittest.TestCase):
    """pick_push_games: which games the tracker follows for app alerts, from who signed up."""

    def picks(self, counts, now="2026-12-04T17:00", until="2026-12-04T23:59"):
        return tracker.pick_push_games(BOARD, counts, et(now), et(until), BUILD)

    def test_only_teams_with_phones(self):
        self.assertEqual(self.picks({}), [])
        got = self.picks({"norwich": 3, "trinity": 9, "utica": 4, "middlebury": 2})
        # Trinity's game has no live feed, Utica's is over, Middlebury's is tomorrow (after `until`)
        self.assertEqual([(p["team"], p["folder"], p["date"]) for p in got], [("norwich", "norwich", "2026-12-04")])
        self.assertEqual(got[0]["venue"], "home")
        self.assertEqual(got[0]["window"], win("2026-12-04T18:00"))

    def test_the_config_teams_game_follows_only_the_other_side(self):
        got = self.picks({"cortland": 50, "williams": 2})
        self.assertEqual([p["team"] for p in got], ["williams"])       # Cortland's alerts come from the main follower
        self.assertEqual(got[0]["skip"], BUILD)                         # a phone with both teams gets Cortland's

    def test_a_phone_with_both_teams_gets_one_side(self):
        # always the home side's, whichever side has more phones (a count that changes mid-game can't switch it)
        for counts in ({"norwich": 2, "castleton": 7}, {"norwich": 7, "castleton": 2}, {"norwich": 2, "castleton": 2}):
            got = sorted((p["team"], p["skip"]) for p in self.picks(counts))
            self.assertEqual(got, [("castleton", ["norwich"]), ("norwich", [])], counts)
        self.assertEqual(self.picks({"norwich": 2, "castleton": 7})[0]["team"], "castleton")    # most phones first

    def test_the_away_side_sees_the_game_its_way(self):
        p = self.picks({"castleton": 1})[0]
        self.assertEqual((p["venue"], p["name"], p["opponent"]), ("away", "Castleton", "Norwich"))
        self.assertEqual(p["pre"], {"us": 1.0, "them": 4.0, "usShots": 15.0, "themShots": 40.0})
        self.assertIn("Castleton", p["us_names"])
        self.assertIn("Norwich", p["feed_names"])

    def test_the_tracker_follows_games_by_subscribers(self):
        started, followed = [], []

        def follow(cfg, game, st, notifier, folder=None, deadline=None, state_path="x", archive=True):
            followed.append((game["id"], cfg["team_name"], folder, notifier.ntfy, state_path, archive, notifier.push.skip))
            st["games"].setdefault(game["id"], {})["done"] = True
            return True
        state = {"push": {"2026-11-01|a|b|a": {"date": "2026-11-01", "games": {}}}}       # an old game: dropped
        hub = tracker.AppAlertGames({"team_name": "Cortland", "sport": "whockey"}, state, BOARD, et("2026-12-04T23:30"),
                                    counts=lambda: started.append(1) or {"castleton": 4, "williams": 1, "norwich": 1},
                                    push=lambda team, skip: tracker.WebPush(env={}, teams=[team], skip=skip), follow=follow, limit=1)
        hub.scan(et("2026-12-04T17:30"))                    # before any window: nothing starts
        self.assertEqual(hub.threads, {})
        self.assertEqual(len(hub.windows()), 3)             # but the run knows to stay for them
        hub.scan(et("2026-12-04T17:45"))                    # Norwich-Castleton's window opened at 17:40
        for t in hub.threads.values():
            t.join(5)
        self.assertEqual(len(started), 1)                   # who has phones is read once per 5 minutes
        self.assertEqual(followed, [("2026-12-04|norwich|castleton|castleton", "Castleton", "norwich", False, None, False,
                                     ["norwich"])])
        hub.scan(et("2026-12-04T17:46"))                    # limit=1: Norwich's side waited; now it starts
        for t in hub.threads.values():
            t.join(5)
        self.assertEqual([f[1] for f in followed], ["Castleton", "Norwich"])
        self.assertEqual(followed[1][-1], [])
        hub.finish(state)
        self.assertEqual(sorted(state["push"]), ["2026-12-04|norwich|castleton|castleton", "2026-12-04|norwich|castleton|norwich"])
        # the next run: those two are done, so only Williams's game is left, and nothing starts twice
        hub2 = tracker.AppAlertGames({"team_name": "Cortland", "sport": "whockey"}, state, BOARD, et("2026-12-05T02:00"),
                                     counts=lambda: {"castleton": 4, "williams": 1, "norwich": 1},
                                     push=lambda team, skip: tracker.WebPush(env={}, teams=[team], skip=skip), follow=follow)
        hub2.scan(et("2026-12-04T19:00"))
        for t in hub2.threads.values():
            t.join(5)
        self.assertEqual([f[1] for f in followed], ["Castleton", "Norwich", "Williams"])
        self.assertEqual(followed[2][-1], BUILD)

    def test_a_reread_scoreboard_moves_a_game_not_started_yet(self):
        # the run re-reads the scoreboard every 30 minutes (refresh_day); a game that moved takes its new time
        hub = tracker.AppAlertGames({"team_name": "Cortland", "sport": "whockey"}, {}, BOARD, et("2026-12-04T23:30"),
                                    counts=lambda: {"castleton": 4}, follow=lambda *a, **k: True,
                                    push=lambda team, skip: tracker.WebPush(env={}, teams=[team], skip=skip))
        hub.scan(et("2026-12-04T12:00"))
        self.assertEqual([w[0] for w in hub.windows()], [et("2026-12-04T17:40")])
        moved = copy.deepcopy(BOARD)
        moved["games"][1]["start"] = "2026-12-04T20:00:00Z"                 # 6 PM -> 3 PM
        hub.board = moved
        hub.scan(et("2026-12-04T12:30"))
        self.assertEqual([w[0] for w in hub.windows()], [et("2026-12-04T14:40")])
        gone = copy.deepcopy(BOARD)
        del gone["games"][1]                                                  # off the scoreboard (postponed)
        hub.board = gone
        hub.scan(et("2026-12-04T13:00"))
        self.assertEqual(hub.windows(), [])

    def test_refresh_day_rereads_the_schedule_and_the_scoreboard(self):
        import types
        hub = types.SimpleNamespace(board={"games": []})
        state = {"schedule": [{"id": "g1", "start": "2026-12-04T19:00:00-05:00"}]}
        saved = (tracker.load_schedule, tracker.load_board, tracker.log)
        try:
            tracker.load_schedule = lambda cfg: [{"id": "g1", "start": "2026-12-04T16:00:00-05:00"}]
            tracker.load_board = lambda fresh=False: {"games": [1]} if fresh else None
            tracker.log = lambda m: None
            tracker.refresh_day({}, state, hub)
            self.assertEqual(state["schedule"][0]["start"], "2026-12-04T16:00:00-05:00")
            self.assertEqual(hub.board, {"games": [1]})
            tracker.load_schedule = lambda cfg: (_ for _ in ()).throw(RuntimeError("down"))
            tracker.load_board = lambda fresh=False: None                     # unreadable: keep what the run has
            tracker.refresh_day({}, state, hub)
            self.assertEqual(state["schedule"][0]["start"], "2026-12-04T16:00:00-05:00")
            self.assertEqual(hub.board, {"games": [1]})
        finally:
            tracker.load_schedule, tracker.load_board, tracker.log = saved

    def test_a_job_that_runs_out_mid_game_resumes_it(self):
        def follow(cfg, game, st, notifier, folder=None, deadline=None, state_path=None, archive=True):
            st["games"].setdefault(game["id"], {})["done"] = True          # what follow_game does when time runs out
            return False
        state = {}
        hub = tracker.AppAlertGames({"team_name": "Cortland"}, state, BOARD, et("2026-12-04T19:00"),
                                    counts=lambda: {"norwich": 1}, push=lambda t, s: tracker.WebPush(env={}, teams=[t]), follow=follow)
        hub.scan(et("2026-12-04T18:30"))
        hub.finish(state)
        key = "2026-12-04|norwich|castleton|norwich"
        self.assertFalse(state["push"][key]["games"][key]["done"])


class AppAlertSide(unittest.TestCase):
    """A game followed for the visiting team reads the feed from that team's side."""

    def test_feed_side_from_names(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        self.assertEqual(tracker.feed_side(feed, ["Potsdam"], "away"), "VisitingTeam")
        self.assertEqual(tracker.feed_side(feed, ["Cortland"], "away"), "HomeTeam")        # names beat the schedule
        self.assertEqual(tracker.feed_side(feed, ["Unknown U"], "away"), "VisitingTeam")   # no match: the schedule
        self.assertFalse(tracker.same_team("Williams", "Roger Williams"))
        self.assertTrue(tracker.same_team("Williams", "Williams College"))

    def test_alerts_from_the_visitors_side(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        gs, t, out = {"side": "VisitingTeam"}, 1_000_000.0, []
        for snap in tracker.snapshots(feed):
            t += tracker.LIGHT_POLL
            tracker.note_activity(gs, snap, t)
            out += [a["title"] for a in tracker.process(snap, gs, "", t)]
        self.assertEqual(out[0], "Potsdam goal! Potsdam 1, Cortland 0")
        self.assertIn("Cortland goal: Potsdam 1, Cortland 1", out)

    def test_the_feed_check_takes_any_name_either_team_goes_by(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        self.assertTrue(tracker.feed_is_game(feed, "2026-02-25", ["Potsdam", "SUNY Potsdam"]))
        self.assertTrue(tracker.feed_is_game(feed, "2026-02-25", ["St. Potsdam College", "Cortland"]))
        self.assertFalse(tracker.feed_is_game(feed, "2026-02-26", ["Potsdam"]))
        self.assertFalse(tracker.feed_is_game(feed, "2026-02-25", ["Williams"]))

    def test_app_game_alerts_name_their_team(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        saved = tracker.push_odds
        try:
            tracker.push_odds = lambda f, side, pre, playoff=False: {"p": [0.2, 0.1, 0.7], "period": 2, "left": 600}
            game = {"date": "2026-02-25", "app_alerts": True, "side": "VisitingTeam", "pre": {"us": 2, "them": 3}}
            cfg = {"team_name": "Potsdam", "team_match": "potsdam", "focus_player": ""}
            out = tracker.enrich([{"title": "Potsdam goal! Potsdam 1, Cortland 0", "message": "Smith"},
                                  {"title": "End of 2nd: Potsdam 1, Cortland 3", "message": "Shots"}], feed, game, cfg)
        finally:
            tracker.push_odds = saved
        self.assertIn("Win chance: Potsdam 20% · tie 10% · Cortland 70% (2nd, 10:00 left)", out[0]["push"]["message"])
        self.assertNotIn("#", out[1]["message"])                           # no player lines for anyone's team
        if tracker.odds_js() and tracker.push_odds(feed, "VisitingTeam", {"us": 2.0, "them": 3.0}) is not None:
            home = tracker.push_odds(feed, "HomeTeam", {"us": 3.0, "them": 2.0})["p"]
            away = tracker.push_odds(feed, "VisitingTeam", {"us": 2.0, "them": 3.0})["p"]
            self.assertAlmostEqual(home[0], away[2], places=6)               # the same game from the other side


class AppAlertDelivery(unittest.TestCase):
    """WebPush for one team: its phones, once each, never twice, never to an address that isn't a push service."""
    ENV = {"VAPID_PRIVATE_KEY": "pem", "SUPABASE_SECRET_KEY": "k", "SUPABASE_URL": "https://db.example"}

    def make(self, rows, codes=201, skip=()):
        calls, sent = [], []

        def db(method, path, key, **kw):
            calls.append((method, path))
            if method != "GET" or "offset=0" not in path:
                return [] if method == "GET" else None
            team = urllib.parse.unquote(path.split("team=")[1].split("&")[0])
            return [dict(r) for r in rows if ('"%s"' % r["team"]) in team or team == "eq." + r["team"]]

        def send(sub, payload):
            sent.append(sub["endpoint"])
            c = codes(sub) if callable(codes) else codes
            if isinstance(c, Exception):
                raise c
            return c
        wp = tracker.WebPush(env=self.ENV, send=send, db=db, teams=["williams"], skip=skip, flag=True)
        return wp, calls, sent

    def row(self, n, team):
        return {"endpoint": f"https://fcm.googleapis.com/fcm/send/{n}", "p256dh": "p", "auth": "a", "team": team}

    def test_phones_with_both_teams_are_skipped_here(self):
        rows = [self.row(1, "williams"), self.row(2, "williams"), self.row(2, "cortland"), self.row(3, "cortland")]
        wp, calls, sent = self.make(rows, skip=["cortland", "Cortland"])
        self.assertEqual(wp.deliver({"title": "Williams goal!", "message": ""}), (1, 0, 0))
        self.assertEqual(sent, ["https://fcm.googleapis.com/fcm/send/1"])

    def test_an_alert_is_never_pushed_twice(self):
        wp, _, sent = self.make([self.row(1, "williams")])
        seen = []
        a = {"title": "Williams goal! Williams 1, Cortland 0", "message": "Smith", "push": {"title": "Williams goal! Williams 1, Cortland 0", "message": "Smith"}}
        self.assertEqual(wp.deliver(a, seen=seen), (1, 0, 0))
        self.assertEqual(wp.deliver(dict(a), seen=seen), (0, 0, 0))     # the same alert again (a resumed run): nothing
        self.assertEqual(len(sent), 1)
        self.assertEqual(wp.deliver({"title": "End of 1st", "message": ""}, seen=seen), (1, 0, 0))
        self.assertEqual(len(seen), 2)

    def test_retry_only_when_the_service_kept_nothing(self):
        tries = {}

        def codes(sub):
            n = tries[sub["endpoint"]] = tries.get(sub["endpoint"], 0) + 1
            if sub["endpoint"].endswith("/1"):
                return 503 if n == 1 else 201                   # "not now": one more try
            return RuntimeError("connection reset")           # may have reached the phone: never repeated
        saved = tracker.PUSH_RETRY_WAIT
        tracker.PUSH_RETRY_WAIT = 0
        try:
            wp, _, sent = self.make([self.row(1, "williams"), self.row(2, "williams")], codes=codes)
            self.assertEqual(wp.deliver({"title": "Goal", "message": ""}), (1, 0, 1))
        finally:
            tracker.PUSH_RETRY_WAIT = saved
        self.assertEqual(sorted(tries.values()), [1, 2])

    def test_gone_addresses_are_deleted_for_every_team(self):
        wp, calls, _ = self.make([self.row(1, "williams"), self.row(2, "williams")],
                                 codes=lambda s: 410 if s["endpoint"].endswith("/1") else 201)
        self.assertEqual(wp.deliver({"title": "Goal", "message": ""}), (1, 1, 0))
        deletes = [p for m, p in calls if m == "DELETE"]
        self.assertEqual(deletes, ["push_subscriptions?endpoint=eq.https%3A%2F%2Ffcm.googleapis.com%2Ffcm%2Fsend%2F1"])

    def test_only_real_push_services_are_contacted(self):
        rows = [self.row(1, "williams"), dict(self.row(2, "williams"), endpoint="https://evil.example/fcm.googleapis.com/x"),
                dict(self.row(3, "williams"), endpoint="http://fcm.googleapis.com/x"),
                dict(self.row(4, "williams"), endpoint="https://wns2-bl2p.notify.windows.com/w/?token=x")]
        wp, _, sent = self.make(rows)
        wp.deliver({"title": "Goal", "message": ""})
        self.assertEqual(sorted(sent), ["https://fcm.googleapis.com/fcm/send/1", "https://wns2-bl2p.notify.windows.com/w/?token=x"])

    def test_an_app_alert_game_sends_no_ntfy_and_logs_no_private_lines(self):
        sent, logged = [], []
        saved = (tracker.send_ntfy, tracker.log, tracker.CLOUD)
        tracker.send_ntfy, tracker.log, tracker.CLOUD = (lambda cfg, a: sent.append(a)), logged.append, True
        try:
            wp, _, pushed = self.make([self.row(1, "williams")])
            tracker.Notifier({"team_name": "Williams"}, push=wp, ntfy=False).deliver({"title": "Williams goal!", "message": "x"})
            n = tracker.Notifier({"ntfy_topic": "t"}, push=tracker.WebPush(env={}, teams=["x"]))
            n.deliver({"title": "Jo Smith scores! Cortland goal!", "message": "x\n#10 J. SMITH: 1G",
                       "push": {"title": "Cortland goal!", "message": "x"}})
            n.deliver({"title": "#10 Jo Smith: penalty", "message": "Tripping", "push": False, "private": True})
        finally:
            tracker.send_ntfy, tracker.log, tracker.CLOUD = saved
        self.assertEqual(len(pushed), 1)
        self.assertEqual([a["title"] for a in sent], ["Jo Smith scores! Cortland goal!", "#10 Jo Smith: penalty"])
        text = "\n".join(logged)
        self.assertNotIn("#10", text)                       # the repo's run logs are public
        self.assertNotIn("Jo Smith", text)
        self.assertIn("Cortland goal!", text)

    def test_team_counts_come_from_the_database_function(self):
        calls = []

        def db(method, path, key, body=None, **kw):
            calls.append((method, path, body))
            return [{"team": "williams", "phones": 3}, {"team": "norwich", "phones": "2"}, {"phones": 1}]
        self.assertEqual(tracker.push_team_counts("k", db=db), {"williams": 3, "norwich": 2})
        self.assertEqual(calls, [("POST", "rpc/push_team_counts", {})])


class BuildTeamId(unittest.TestCase):
    """The config team's push id is its league id (what the app saves and scoreboard.json uses), not its name's slug."""
    TEAMS = {"teams": [{"team": "Keene St", "slug": "keene-st"}, {"team": "Jwu", "slug": "jwu"},
                       {"team": "Cortland", "slug": "cortland"}, {"team": "Concordia Moorhead", "slug": "concordia-moorhead"},
                       {"team": "Concordia Wisconsin", "slug": "concordia-wisconsin"}],
             "display": {"Keene St": "Keene State", "Jwu": "Johnson & Wales", "Concordia Moorhead": "Concordia (Minn.)",
                         "Concordia Wisconsin": "Concordia (Wis.)"}}

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "teams.json")
        with open(self.path, "w") as f:
            json.dump(self.TEAMS, f)
        saved = os.environ.get("RDL_TEAMS")
        os.environ["RDL_TEAMS"] = self.path
        self.addCleanup(lambda: os.environ.__setitem__("RDL_TEAMS", saved) if saved is not None else os.environ.pop("RDL_TEAMS", None))

    def test_the_league_id_not_the_names_slug(self):
        self.assertEqual(tracker.build_teams({"team_name": "Keene State"}), ["keene-st", "Keene State"])
        self.assertEqual(tracker.build_teams({"team_name": "Johnson & Wales"}), ["jwu", "Johnson & Wales"])
        self.assertEqual(tracker.build_teams({"team_name": "Keene St"})[0], "keene-st")
        self.assertEqual(tracker.build_teams({"team_name": "Concordia (Wis.)"})[0], "concordia-wisconsin")
        self.assertEqual(tracker.build_teams({"team_name": "Cortland"}), ["cortland", "Cortland"])
        self.assertEqual(tracker.build_teams({"team_name": "Nowhere Tech"})[0], "nowhere-tech")     # not listed: its slug
        self.assertEqual(tracker.build_teams({"team_name": "Keene State", "team_id": "x-y"})[0], "x-y")

    def test_only_a_name_that_fits_exactly_one_team(self):
        # two league teams the app shows as "Saint Mary's": the id of neither is guessed; the name's slug, logged
        teams = {"teams": [{"team": "St Marys Mn", "slug": "st-marys-mn"}, {"team": "Saint Marys In", "slug": "saint-marys-in"}],
                 "display": {"St Marys Mn": "Saint Mary's", "Saint Marys In": "Saint Mary's"}}
        with open(self.path, "w") as f:
            json.dump(teams, f)
        said = []
        saved = tracker.log
        tracker.log = said.append
        try:
            tid = tracker.team_id_of("Saint Mary's")
            self.assertEqual(tid, tracker.slug("Saint Mary's"))
            self.assertNotIn(tid, ("st-marys-mn", "saint-marys-in"))
            self.assertTrue(any("2 teams match it" in m and "team_id" in m for m in said), said)
            self.assertEqual(tracker.team_id_of("St Marys Mn"), "st-marys-mn")      # its own name: one team
        finally:
            tracker.log = saved

    def test_a_name_not_in_the_team_list_is_logged(self):
        said = []
        saved = tracker.log
        tracker.log = said.append
        try:
            self.assertEqual(tracker.team_id_of("SUNY Cortland"), "suny-cortland")
            self.assertTrue(any("'suny-cortland'" in m and "isn't in the published team list" in m for m in said), said)
            said.clear()
            self.assertEqual(tracker.team_id_of("Keene State"), "keene-st")
            self.assertEqual(said, [])                                             # a clean match says nothing
        finally:
            tracker.log = saved


    def test_the_test_alert_and_the_main_follower_reach_the_teams_phones(self):
        cfg = {"team_name": "Keene State"}
        self.assertIn("keene-st", tracker.WebPush(env=WebPushAlerts.ENV, teams=tracker.build_teams(cfg), flag=True).teams)
        # its game isn't followed a second time as another team's app-alert game
        board = {"date": "2026-12-04", "games": [
            {"start": "2026-12-05T00:00:00Z", "home": "Keene St", "away": "Plymouth St", "home_id": "keene-st",
             "away_id": "plymouth-st", "folder": "keene", "final": None}]}
        picks = tracker.pick_push_games(board, {"keene-st": 4, "plymouth-st": 2}, et("2026-12-04T18:00"),
                                        et("2026-12-05T06:00"), tracker.build_teams(cfg))
        self.assertEqual([(p["team"], p["skip"]) for p in picks], [("plymouth-st", ["keene-st", "Keene State"])])


class SiteAddress(unittest.TestCase):
    """An alert's tap and the app-alert contact go to this deployment's own address, not one written in the code."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.makedirs(os.path.join(self.tmp.name, "site", "data"))
        keep = {k: os.environ.get(k) for k in ("RDL_SITE_URL", "RDL_SEASON", "GITHUB_REPOSITORY")}
        def restore():
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)
        for k in keep:
            os.environ.pop(k, None)
        os.environ["RDL_SEASON"] = os.path.join(self.tmp.name, "site", "data", "season.json")
        saved = tracker.RINK
        tracker.RINK = self.tmp.name                 # no brand.json, no git origin
        self.addCleanup(setattr, tracker, "RINK", saved)

    def write(self, rel, text):
        path = os.path.join(self.tmp.name, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def test_the_repositorys_pages_address_on_github(self):
        os.environ["GITHUB_REPOSITORY"] = "SomeFan/hockey-live"
        self.assertEqual(tracker.site_url(), "https://somefan.github.io/hockey-live/")

    def test_a_custom_domain_and_a_setting_come_first(self):
        os.environ["GITHUB_REPOSITORY"] = "SomeFan/hockey-live"
        self.write("site/CNAME", "scores.example.org\n")
        self.assertEqual(tracker.site_url(), "https://scores.example.org/")
        os.environ["RDL_SITE_URL"] = "https://elsewhere.example/app"
        self.assertEqual(tracker.site_url(), "https://elsewhere.example/app/")

    def test_on_the_mac_the_brand_files_address(self):
        self.write("design/brand.json", json.dumps({"legacy": {"url": "https://fan.github.io/old-name/"}, "targets": {"legacy": {}}}))
        self.assertEqual(tracker.site_url(), "https://fan.github.io/old-name/")
        self.write("design/brand.json", json.dumps({"legacy": {"url": "https://fan.github.io/old-name/"},
                                                    "targets": {"legacy": {"moved_to": "https://newname.example/"}}}))
        self.assertEqual(tracker.site_url(), "https://newname.example/")

    def test_last_the_git_origins_pages_address(self):
        # a copy on a Mac with no brand.json: the Pages address of the repository it was cloned from
        import shutil
        import subprocess
        git = shutil.which("git")
        if not git:
            self.skipTest("no git")
        subprocess.run([git, "init", "-q", self.tmp.name], check=True)
        self.assertEqual(tracker.site_url(), "")                            # no origin: nothing known
        subprocess.run([git, "-C", self.tmp.name, "remote", "add", "origin", "git@github.com:SomeFan/hockey-live.git"], check=True)
        self.assertEqual(tracker.site_url(), "https://somefan.github.io/hockey-live/")
        subprocess.run([git, "-C", self.tmp.name, "remote", "set-url", "origin", "https://github.com/SomeFan/hockey-live"], check=True)
        self.assertEqual(tracker.site_url(), "https://somefan.github.io/hockey-live/")
        self.write("design/brand.json", json.dumps({"legacy": {"url": "https://fan.github.io/old-name/"}}))
        self.assertEqual(tracker.site_url(), "https://fan.github.io/old-name/")     # brand.json comes first

    def tap(self):
        saved = tracker.live_odds
        tracker.live_odds = lambda *a: None
        try:
            return tracker.enrich([{"title": "Cortland goal! Cortland 1, Potsdam 1", "message": "x", "click": "https://stats"}],
                                  sample("cortland-potsdam-2026-02-25.json"), {"date": "2026-02-25"}, {"team_match": "cortland"})[0]
        finally:
            tracker.live_odds = saved

    def test_taps_and_the_contact_use_it(self):
        os.environ["RDL_SITE_URL"] = "https://scores.example.org/"
        self.assertEqual(self.tap()["click"], "https://scores.example.org/#today")
        seen = []
        saved = tracker.Vapid
        tracker.Vapid = lambda pem, contact: seen.append(contact)
        try:
            tracker.WebPush(env=WebPushAlerts.ENV, teams=["x"], flag=True)._sender()
        finally:
            tracker.Vapid = saved
        self.assertEqual(seen, ["https://scores.example.org"])
        with open(tracker.__file__, encoding="utf-8") as f:
            self.assertNotIn("red-dragons-live", f.read())                  # no deployment's address in the code
        os.environ.pop("RDL_SITE_URL")
        out = self.tap()
        self.assertNotIn("click", out)                                      # nowhere known: no tap rather than a wrong one
        self.assertEqual(out["actions"][0]["url"], "https://stats")


class FollowedPlayer(unittest.TestCase):
    """The followed player's number is a secret (FOCUS_PLAYER), never a default."""

    def test_no_player_lines_unless_one_is_set(self):
        feed = sample("cortland-potsdam-2026-02-25.json")
        saved = tracker.live_odds
        tracker.live_odds = lambda *a: None
        try:
            out = tracker.enrich([{"title": "FINAL: Cortland 4, Potsdam 1", "message": "Win"}], feed, {"date": "2026-02-25"},
                                 {"team_match": "cortland"})
        finally:
            tracker.live_odds = saved
        self.assertEqual(out[0]["message"], "Win")                  # not #10's line (the old default)

    def test_the_secret_sets_it(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            json.dump({"ntfy_topic": "t", "team_match": "x", "focus_player": "4"}, open(path, "w"))
            saved = (tracker.CONFIG_PATH, os.environ.get("FOCUS_PLAYER"))
            tracker.CONFIG_PATH = path
            try:
                os.environ["FOCUS_PLAYER"] = " 12 "
                self.assertEqual(tracker.load_config()["focus_player"], "12")
                os.environ["FOCUS_PLAYER"] = ""                       # an unset secret: the settings file's
                self.assertEqual(tracker.load_config()["focus_player"], "4")
            finally:
                tracker.CONFIG_PATH = saved[0]
                if saved[1] is None:
                    os.environ.pop("FOCUS_PLAYER", None)
                else:
                    os.environ["FOCUS_PLAYER"] = saved[1]

    def test_the_example_settings_name_no_player(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.example.json")) as f:
            self.assertEqual(json.load(f).get("focus_player", ""), "")
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "README.md")) as f:
            self.assertNotRegex(f.read(), r"(?i)default 10")


class Parsing(unittest.TestCase):
    def test_schedule_page(self):
        with open(os.path.join(SAMPLES, "cortland-schedule-2026-27.html"), encoding="utf-8") as f:
            games = tracker.parse_schedule(f.read())
        self.assertEqual(len(games), 34)
        first = games[0]
        self.assertEqual((first["start"], first["venue"], first["opponent"]),
                         ("2026-10-17T13:00:00-04:00", "away", "Nazareth (Exhibition)"))
        alvernia = next(g for g in games if g["opponent"] == "Alvernia")
        self.assertEqual((alvernia["start"], alvernia["venue"]), ("2026-10-30T15:00:00-04:00", "home"))
        # the page's JSON-LD is out of order; these went wrong when matched by position
        potsdam_away = next(g for g in games if g["opponent"] == "Potsdam" and g["venue"] == "away")
        self.assertEqual(potsdam_away["start"], "2026-11-13T15:00:00-05:00")
        mville = [g["start"] for g in games if g["opponent"] == "Manhattanville"]
        self.assertEqual(mville, ["2027-01-08T19:00:00-05:00", "2027-01-09T14:00:00-05:00"])
        self.assertEqual(len({g["start"] for g in games}), len(games))  # no two games share a start

    def test_row_with_no_time_span(self):
        # Oswego's page shows only the date in the row; the time comes from the page's event list
        page = ('<script type="application/ld+json">[{"@type": "SportsEvent", "name": "Arcadia vs Oswego", '
                '"startDate": "2026-10-30T18:00:00"}]</script>'
                '<li class="sidearm-schedule-game sidearm-schedule-away-game upcoming-game" data-game-id="9">'
                '<span class="sidearm-schedule-game-opponent-name"><a aria-label="Arcadia on October 30 6:00 PM" '
                'href="http://arcadiaknights.com/">Arcadia</a></span>'
                '<span class="sidearm-schedule-game-opponent-date flex-item-1"><span>Oct 30 (Fri)</span></span></li>')
        games = tracker.parse_schedule(page)
        self.assertEqual([(g["opponent"], g["start"], g["venue"]) for g in games],
                         [("Arcadia", "2026-10-30T18:00:00-04:00", "away")])

    def test_last_game_isnt_called_off_by_the_page_footer(self):
        # the season's last game used to come out "canceled": its row ran on into the page's own labels
        with open(os.path.join(SAMPLES, "cortland-schedule-2026-27.html"), encoding="utf-8") as f:
            games = tracker.parse_schedule(f.read())
        self.assertEqual([g["status"] for g in games if g["status"]], [])
        footer = '<div class="legend">Live Postponed Cancelled Final</div>'
        page = ('<li class="sidearm-schedule-game sidearm-schedule-home-game" data-game-id="1">'
                '<span class="sidearm-schedule-game-opponent-name">Utica</span>'
                '<span class="sidearm-schedule-game-opponent-date"><span>Dec 4 (Fri)</span><span>7:00 PM</span></span></li>' + footer)
        self.assertEqual([g["status"] for g in tracker.parse_schedule(page)], [None])

    def test_period_end_wording(self):
        self.assertTrue(tracker.is_period_end("Period END."))
        self.assertTrue(tracker.is_period_end("End of period."))
        self.assertTrue(tracker.is_period_end("End of 1st overtime period."))
        self.assertFalse(tracker.is_period_end("End of power play for POT."))
        self.assertFalse(tracker.is_period_end("Start of 2nd period."))


if __name__ == "__main__":
    unittest.main(verbosity=2)
