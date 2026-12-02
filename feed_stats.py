#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Piece 1: one player's game from the Sidearm live-stats feed.

The feed already records goals, assists, shots, +/-, blocks, faceoffs and PIM per player,
plus a timestamped play-by-play. This pulls one player's line and every event she was part
of. Video pieces later add ice time and possession on top of this timeline.

  python3 feed_stats.py SOURCE --team cortland --number 7 [--json out.json]

SOURCE is a saved game.json path or a Sidearm folder name (e.g. "cortland", "potsdam"),
which fetches that school's current/latest game. Stdlib only.
"""
import argparse
import json
import re
import sys
import urllib.request

FEED = "https://sidearmstats.com/{folder}/whockey/game.json?detail=full"
PERIOD_SECONDS = 20 * 60


def load_feed(source):
    if source.endswith(".json"):
        with open(source) as f:
            return json.load(f)
    req = urllib.request.Request(FEED.format(folder=source), headers={"User-Agent": "rink-tracker/0.1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def clock(period, elapsed):
    """Feed clocks count up within a period; show it the way the scoreboard does (time left)."""
    left = max(PERIOD_SECONDS - elapsed, 0)
    label = f"P{period}" if period <= 3 else ("OT" if period == 4 else f"{period - 3}OT")
    return f"{label} {left // 60:2d}:{left % 60:02d}"


def pick_side(feed, team):
    team = team.lower()
    for side in ("HomeTeam", "VisitingTeam"):
        t = feed["Game"][side]
        if team in (t.get("Name") or "").lower() or team in (t.get("Url") or "").lower():
            return side
    sys.exit(f"No team matching '{team}': home is {feed['Game']['HomeTeam']['Name']}, "
             f"visitor is {feed['Game']['VisitingTeam']['Name']}")


def player_line(feed, side, number):
    groups = feed["Stats"][side]["PlayerGroups"]
    for group in ("Skaters", "Goalies"):
        for row in groups[group]["Values"]:
            if row["Uni"] == str(number):
                return group, row
    return None, None


def on_ice(narrative, abbrev_side):
    """'On ice for COR: 30, 7, 13; On ice for POT: ...' -> {'COR': ['30','7','13'], ...}"""
    return {m.group(1): [n.strip() for n in m.group(2).split(",")]
            for m in re.finditer(r"On ice for (\w+): ([\d, ]+)", narrative)}


def player_events(feed, side, number):
    number = str(number)
    events = []
    for p in feed["Plays"]:
        who = p.get("Player") or {}
        involved = p.get("InvolvedPlayers") or []
        mine = who.get("Team") == side and who.get("UniformNumber") == number
        if p["Type"] == "Goal":   # only credited assisters (InvolvedPlayers can include the goalie)
            m = re.search(r"Assist by ([^;]*)", p["Narrative"])
            involved = [x for x in involved if x.get("LastName") and m and x["LastName"] in m.group(1)]
        helped = any(x.get("Team") == side and x.get("UniformNumber") == number for x in involved)
        kind = p["Type"]
        tag = None
        if kind == "Goal":
            ice = on_ice(p["Narrative"], side)
            scoring_side = who.get("Team")
            mine_on_ice = any(number in nums for nums in _side_lists(ice, feed, side))
            if mine:
                tag = "GOAL"
            elif helped:
                tag = "ASSIST"
            elif mine_on_ice:
                tag = "on ice, goal for" if scoring_side == side else "on ice, goal against"
        elif mine:
            tag = {"Shot": "shot", "Penalty": "penalty", "Faceoff": "faceoff"}.get(kind, kind.lower())
            if kind == "Faceoff":
                tag = "faceoff won" if p.get("Team") == side else "faceoff lost"
        elif helped:
            tag = {"Shot": "save" if "save " in p["Narrative"] else "blocked shot",
                   "Faceoff": None}.get(kind, f"involved: {kind.lower()}")
            if kind == "Faceoff":
                tag = "faceoff won" if p.get("Team") == side else "faceoff lost"
        if tag:
            events.append({"period": p["Period"], "elapsed": p["ClockSeconds"],
                           "clock": clock(p["Period"], p["ClockSeconds"]),
                           "tag": tag, "narrative": p["Narrative"]})
    return events


def _side_lists(ice, feed, side):
    # The narrative uses a team abbreviation we can't read from Game reliably, so match by
    # which abbreviation appears in this team's own shot/penalty narratives ("by COR ...").
    abbrev = _abbrev(feed, side)
    return [ice[abbrev]] if abbrev in ice else []


def _abbrev(feed, side):
    for p in feed["Plays"]:
        if (p.get("Player") or {}).get("Team") == side:
            m = re.search(r"(?:by|on \S+) ([A-Z]{2,5})\b", p["Narrative"])
            if m:
                return m.group(1)
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--team", default="cortland")
    ap.add_argument("--number", required=True)
    ap.add_argument("--json", help="write the player's line + events here for later pieces")
    a = ap.parse_args()

    feed = load_feed(a.source)
    g = feed["Game"]
    side = pick_side(feed, a.team)
    group, line = player_line(feed, side, a.number)
    if not line:
        sys.exit(f"#{a.number} isn't on {g[side]['Name']}'s sheet for this game")
    events = player_events(feed, side, a.number)

    print(f"{g['VisitingTeam']['Name']} {g['VisitingTeam']['Score']} @ "
          f"{g['HomeTeam']['Name']} {g['HomeTeam']['Score']}  ({g['Date']})")
    print(f"#{line['Uni']} {line['Name']}  [{group[:-1].lower()}]")
    if group == "Skaters":
        print(f"  G {line['Goals']}  A {line['Assists']}  PTS {line['Points']}  "
              f"SOG {line['Shots']}/{line['ShotAttempts']} att  +/- {line['PlusMinus']}  "
              f"BLK {line['BlockShot']}  FO {line['FaceoffWon']}-{line['FaceoffLost']}  PIM {line['PenaltyMins']}")
    else:
        print(f"  SV {line['Saves']}  GA {line['GoalsAllowed']}  SV% {line['SavePercentage']}")
    print("  TOI / shifts / possession: not in the feed yet (video pieces)")
    print()
    for e in events:
        print(f"  {e['clock']}  {e['tag']:<22} {e['narrative'][:90]}")

    if a.json:
        with open(a.json, "w") as f:
            json.dump({"game": {"date": g["Date"], "home": g["HomeTeam"]["Name"],
                                "visitor": g["VisitingTeam"]["Name"]},
                       "team": g[side]["Name"], "group": group, "line": line, "events": events}, f, indent=2)
        print(f"\nwrote {a.json}")


if __name__ == "__main__":
    main()
