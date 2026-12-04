"""Replays real feeds from samples/ through the alert logic.  Run: python3 test_tracker.py"""

import copy
import json
import os
import unittest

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
        self.assertEqual(out[0]["click"], tracker.SITE_URL + "#today")
        self.assertEqual(out[1]["click"], tracker.SITE_URL + "#today")
        self.assertEqual(out[0]["actions"][0]["url"], "https://stats")
        self.assertIn("#7 F. ANEBORN: 3G 0A", out[1]["message"])
        # the app's alerts (everyone) leave the followed player out; the rest is the same
        self.assertNotIn("ANEBORN: 3G", out[1]["push"]["message"])
        self.assertTrue(out[1]["push"]["message"].startswith("Shots"))
        self.assertEqual(out[1]["push"]["title"], out[1]["title"])
        if tracker.live_odds(feed, "2026-02-25") is not None:
            self.assertIn("Win odds: Cortland", out[0]["push"]["message"])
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
        wp = tracker.WebPush(env=self.ENV if env is None else env, send=send, db=db, clock=lambda: t[0])
        return wp, calls, sent, t

    def test_off_without_both_secrets(self):
        for env in ({}, {"VAPID_PRIVATE_KEY": "pem"}, {"SUPABASE_SECRET_KEY": "k", "SUPABASE_URL": "u"}):
            wp, calls, sent, _ = self.make(201, env=env)
            self.assertIsNone(wp.deliver({"title": "Goal", "message": "x"}))
            self.assertEqual((calls, sent), ([], []))

    def test_every_phone_gets_the_alert(self):
        wp, calls, sent, _ = self.make(201)
        self.assertEqual(wp.deliver({"title": "Cortland goal", "message": "1-0", "click": "https://site/#today"}), (3, 0, 0))
        self.assertEqual(len(sent), 3)
        self.assertEqual(sent[0][1], {"title": "Cortland goal", "body": "1-0", "url": "https://site/#today"})
        self.assertEqual([c[0] for c in calls], ["GET", "GET"])          # the page, then the empty end
        self.assertIn("team=eq.Cortland", calls[0][1])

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
        wp = tracker.WebPush(env=self.ENV, send=lambda s, p: got.append(s["endpoint"]) or 201, db=db)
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
        wp = tracker.WebPush(env=self.ENV, send=lambda s, p: got.append(s["endpoint"]) or 201, db=db)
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
        wp = tracker.WebPush(env=self.ENV, send=lambda s, p: 201, db=db)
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
