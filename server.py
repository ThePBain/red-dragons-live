#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Local server for the shift tagger (piece 3). Stdlib only.

  python3 server.py            # then open http://localhost:4600

GET  /api/games                  replays on Hudl + what's ready locally
GET  /api/game/<id>              stream URLs, clock map, feed events, saved shifts
GET  /api/report?player=10       every game with local data, for the report page
PUT  /api/game/<id>/shifts       save {"player": "10", "shifts": [[on, off], ...], ...}
"""
import argparse
import json
import os
import re
import time
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import feeds
import hudl

HERE = os.path.dirname(os.path.abspath(__file__))
GAMES = os.path.join(HERE, "games")
STATIC = os.path.join(HERE, "web")
TEAM = "cortland"


def feed_events(feed):
    """Plays we care about, in feed terms, with the team side reduced to us/them."""
    g = feed["Game"]
    us = "HomeTeam" if TEAM in (g["HomeTeam"].get("Name", "") + g["HomeTeam"].get("Url", "")).lower() \
        else "VisitingTeam"
    abbrevs = {}
    for p in feed["Plays"]:
        side = (p.get("Player") or {}).get("Team")
        m = re.match(r"(?:Shot|Goal|Penalty on \S+) (?:by )?([A-Z]{2,5})\b", p["Narrative"])
        m = m or re.search(r"\b([A-Z]{2,5})\b for ", p["Narrative"])
        if side and m:
            abbrevs.setdefault(side, m.group(1))
    us_abbr = abbrevs.get(us, "COR")
    out = []
    for p in feed["Plays"]:
        t, nar = p["Type"], p["Narrative"]
        who = p.get("Player") or {}
        side = who.get("Team")
        ev = {"type": t, "period": p["Period"], "elapsed": p["ClockSeconds"], "text": nar,
              "num": who.get("UniformNumber")}
        if t == "Shot":
            ev["team"] = "us" if side == us else "them"
            ev["result"] = "blocked" if "BLOCKED" in nar else "saved" if "save " in nar else "missed"
        elif t == "Goal":
            ev["team"] = "us" if side == us else "them"
            ev["assists"] = [x.get("UniformNumber") for x in assisters(p) if x.get("Team") == us]
            m = re.search(rf"On ice for {us_abbr}: ([\d, ]+)", nar)
            ev["onIce"] = [n.strip() for n in m.group(1).split(",")] if m else None
            ev["strength"] = (re.search(r"\((POWER-PLAY|SHORT-HANDED|EVEN STRENGTH|EMPTY NET)", nar) or [None, None])[1]
        elif t == "Penalty":
            ev["team"] = "us" if side == us else "them"
        elif t == "Faceoff":
            # the two centres; ours is whichever is on our team
            people = [who] + list(p.get("InvolvedPlayers") or [])
            ev["nums"] = [x.get("UniformNumber") for x in people if x.get("Team") == us]
            ev["team"] = "us" if p.get("Team") == us else "them"     # who won it
        elif t == "Period" and "power play for" in nar:
            # "Start of power play for COR" (can be doubled up for a 5-on-3)
            for m in re.finditer(r"(Start|End) of power play for (\w+)", nar):
                out.append({"type": "PP", "edge": m.group(1).lower(),
                            "team": "us" if m.group(2) == us_abbr else "them",
                            "period": p["Period"], "elapsed": p["ClockSeconds"], "text": nar})
            continue
        else:
            continue
        out.append(ev)
    roster = [{"num": r["Uni"], "name": r["Name"]}
              for r in feed["Stats"][us]["PlayerGroups"]["Skaters"]["Values"]]
    them = "VisitingTeam" if us == "HomeTeam" else "HomeTeam"
    return {"us": g[us]["Name"], "them": g[them]["Name"], "date": g["Date"],
            "rules": g.get("Rules", {}), "roster": roster, "events": out}


def assisters(play):
    """InvolvedPlayers can include players the narrative doesn't credit (seen: the goalie),
    so keep only names that appear in the 'Assist by ...' clause."""
    m = re.search(r"Assist by ([^;]*)", play["Narrative"])
    clause = m.group(1) if m else ""
    return [x for x in play.get("InvolvedPlayers") or [] if x.get("LastName") and x["LastName"] in clause]


def _et_date(iso):
    """Hudl's UTC timestamp -> Eastern calendar date (the schedule's date)."""
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso).astimezone(feeds.ET).date().isoformat()
    except ValueError:
        return None


def load(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC, **kw)

    def log_message(self, fmt, *args):
        if "/api/" in self.path:
            super().log_message(fmt, *args)

    def end_headers(self):
        # page files change as the tool evolves; make browsers revalidate instead of using stale JS
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            if self.path == "/api/games":
                return self.send_json(self.games())
            m = re.fullmatch(r"/api/report\?player=(\d+)", self.path)
            if m:
                return self.send_json(self.report(m.group(1)))
            m = re.fullmatch(r"/api/game/(\d+)", self.path)
            if m:
                return self.send_json(self.game(m.group(1)))
        except Exception as e:                       # surface errors to the page
            return self.send_json({"error": str(e)}, 500)
        return super().do_GET()

    def do_PUT(self):
        m = re.fullmatch(r"/api/game/(\d+)/shifts", self.path)
        if not m:
            return self.send_json({"error": "not found"}, 404)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        player = re.sub(r"\D", "", str(body.get("player", "")))
        if not player:
            return self.send_json({"error": "player number required"}, 400)
        body["saved"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        d = os.path.join(GAMES, m.group(1))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"shifts-{player}.json")
        with open(path + ".tmp", "w") as f:
            json.dump(body, f, indent=1)
        os.replace(path + ".tmp", path)
        self.send_json({"ok": True, "saved": body["saved"]})

    def games(self):
        try:
            remote = hudl.list_games()
        except Exception:
            remote = []
        local = {d for d in os.listdir(GAMES) if os.path.isdir(os.path.join(GAMES, d))} \
            if os.path.isdir(GAMES) else set()
        seen = {g["id"] for g in remote}
        remote += [{"id": d, "date": "", "title": f"broadcast {d}", "seconds": 0}
                   for d in sorted(local - seen)]
        for g in remote:
            gd = os.path.join(GAMES, g["id"])
            g["clockmap"] = os.path.exists(os.path.join(gd, "clockmap.json"))
            g["feed"] = bool(feeds.feed_path(g["id"], _et_date(g["date"])))
            g["tagged"] = sorted(f[7:-5] for f in os.listdir(gd) if f.startswith("shifts-")
                                 and (load(os.path.join(gd, f)) or {}).get("shifts")) \
                if os.path.isdir(gd) else []
        return remote

    def game(self, bid):
        gd = os.path.join(GAMES, bid)
        cm = load(os.path.join(gd, "clockmap.json"))
        feed = feeds.load_feed(bid)
        shifts = {f[7:-5]: load(os.path.join(gd, f))
                  for f in (os.listdir(gd) if os.path.isdir(gd) else []) if f.startswith("shifts-")}
        return {"id": bid, "streams": hudl.streams(bid),
                "clockmap": cm and {"samples": cm["samples"], "ot_len": cm.get("ot_len", 300)},
                "feed": feed and feed_events(feed), "shifts": shifts}


def box_line(feed, number):
    """The player's official line from the feed, plus the game result."""
    g = feed["Game"]
    us = "HomeTeam" if TEAM in (g["HomeTeam"].get("Name", "") + g["HomeTeam"].get("Url", "")).lower() \
        else "VisitingTeam"
    them = "VisitingTeam" if us == "HomeTeam" else "HomeTeam"
    line = next((r for grp in ("Skaters", "Goalies")
                 for r in feed["Stats"][us]["PlayerGroups"][grp]["Values"] if r["Uni"] == str(number)), None)
    return {"line": line, "home": us == "HomeTeam",
            "score": [int(g[us]["Score"] or 0), int(g[them]["Score"] or 0)],
            "ot": max((p["Period"] for p in feed["Plays"]), default=3) > 3}


def _report(self, player):
    try:
        titles = {g["id"]: g for g in hudl.list_games(per_page=60)}
    except Exception:
        titles = {}
    out, players, used = [], set(), set()
    for bid in sorted(d for d in os.listdir(GAMES) if os.path.isdir(os.path.join(GAMES, d))):
        gd = os.path.join(GAMES, bid)
        cm = load(os.path.join(gd, "clockmap.json"))
        meta = titles.get(bid, {})
        fp = feeds.feed_path(bid, _et_date(meta.get("date")))
        feed = load(fp) if fp else None
        if feed or cm:
            used.add(_et_date(meta.get("date")))
        for f in os.listdir(gd):
            if f.startswith("shifts-") and (load(os.path.join(gd, f)) or {}).get("shifts"):
                players.add(f[7:-5])
        tags = load(os.path.join(gd, f"shifts-{player}.json"))
        if not (cm or feed):
            continue
        ev = feed_events(feed) if feed else None
        out.append({"id": bid, "date": _et_date(meta.get("date")) or "",
                    "title": meta.get("title", f"broadcast {bid}"),
                    "opponent": ev["them"] if ev else re.sub(r".*\bvs\.?\s*(#[\d/]+\s*)?", "", meta.get("title", "")).strip(),
                    "clockmap": cm and {"samples": cm["samples"], "ot_len": cm.get("ot_len", 300)},
                    "feed": ev, "box": feed and box_line(feed, player),
                    "tags": tags if tags and tags.get("shifts") else None})
    # stat sheets with no Cortland replay (away games): official line only
    for date, fp in sorted(feeds.all_sheets().items()):
        if date in used:
            continue
        feed = load(fp)
        if not feed or "Stats" not in feed:
            continue
        ev = feed_events(feed)
        out.append({"id": "sheet-" + os.path.basename(fp)[:-5], "date": os.path.basename(fp)[:10],
                    "title": f"{ev['us']} vs {ev['them']}", "opponent": ev["them"], "clockmap": None,
                    "feed": ev, "box": box_line(feed, player), "tags": None, "noVideo": True})
    out.sort(key=lambda g: g["date"])
    return {"player": player, "players": sorted(players, key=int), "games": out}


Handler.report = _report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=4600)
    a = ap.parse_args()
    print(f"shift tagger on http://localhost:{a.port}")
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
