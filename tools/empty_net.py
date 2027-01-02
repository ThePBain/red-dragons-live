#!/usr/bin/env python3
"""How a pulled goalie really plays out in D3 women's hockey, from every play-by-play we have:
how long the extra attacker stays on, and how fast each side scores meanwhile compared with normal
play. Checks the live model's enFor / enAgainst settings (web/odds.js).
  python3 tools/empty_net.py                       (all seasons with play-by-play)"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def team_of(feed, abbr):
    for side in ("HomeTeam", "VisitingTeam"):
        if (feed["Game"][side].get("Id") or "").upper() == abbr.upper():
            return side
    return None


def analyse(paths):
    pulls = []                 # (seconds the extra attacker was on, goals by puller, goals against puller)
    norm_goals = norm_secs = 0
    for p in paths:
        try:
            f = json.load(open(p))
        except (OSError, ValueError):
            continue
        plays = f.get("Plays") or []
        if len(plays) < 20:
            continue
        score = {"HomeTeam": 0, "VisitingTeam": 0}
        pulled = {}            # side -> elapsed when pulled
        open_ = []
        end = max(((pl["Period"] - 1) * 1200 + (pl.get("ClockSeconds") or 0)) for pl in plays if pl["Period"] <= 3)
        # normal-play scoring: goals in the first two periods (no pulls, few late-game effects)
        for pl in plays:
            n = pl.get("Narrative") or ""
            t = (pl["Period"] - 1) * 1200 + (pl.get("ClockSeconds") or 0)
            if pl["Period"] > 3:
                break
            if pl["Type"] == "Goal" and pl["Period"] <= 2 and "shootout" not in n.lower():
                norm_goals += 1
            m = re.search(r"EMPTY NET at goalie for (\w+)", n)
            if m:
                side = team_of(f, m.group(1))
                other = "VisitingTeam" if side == "HomeTeam" else "HomeTeam"
                # same rule as the app: late in the 3rd and not ahead = extra attacker
                if side and pl["Period"] == 3 and 1200 - (pl.get("ClockSeconds") or 0) <= 420 and score[side] <= score[other]:
                    pulled[side] = t
                continue
            m = re.search(r" at goalie for (\w+)", n)
            if pl["Type"] == "Sub" and m and "no longer" not in n:
                side = team_of(f, m.group(1))
                if side in pulled:
                    open_.append([pulled.pop(side), t, side, 0, 0])
                continue
            if pl["Type"] == "Goal" and "shootout" not in n.lower():
                scorer = (pl.get("Player") or {}).get("Team")
                if scorer in score:
                    score[scorer] += 1
                for side, t0 in list(pulled.items()):
                    rec = [t0, t, side, 1 if scorer == side else 0, 0 if scorer == side else 1]
                    open_.append(rec)
                    pulled.pop(side)
        for side, t0 in pulled.items():               # still pulled at the end
            open_.append([t0, max(end, 3600), side, 0, 0])
        norm_secs += 2 * 2400                          # two teams x 40 minutes
        pulls += [(b - a, gf, ga) for a, b, side, gf, ga in open_ if b > a]
    return pulls, norm_goals, norm_secs


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    import paths as league_paths      # this process's league (RDL_LEAGUE; D3 women's: data/pbp, data/pbp-<season>)
    paths = glob.glob(league_paths.league_cache(HERE, "pbp", "*.json")) + glob.glob(league_paths.league_cache(HERE, "pbp-*", "*.json"))
    pulls, ng, ns = analyse(paths)
    base = ng / ns                              # one team's goals per second, normal play
    secs = sum(p[0] for p in pulls)
    gf, ga = sum(p[1] for p in pulls), sum(p[2] for p in pulls)
    print(f"{len(paths)} games, {len(pulls)} pulled-goalie stretches, {secs / 60:.0f} minutes in all")
    print(f"  average stretch {secs / max(1, len(pulls)):.0f} s; median {sorted(p[0] for p in pulls)[len(pulls) // 2] if pulls else 0} s")
    print(f"  normal scoring: {base * 3600:.2f} goals per team per 60")
    print(f"  team that pulled: {gf} goals -> {gf / secs / base:.2f}x normal  (app: enFor 2.5)")
    print(f"  other team:       {ga} goals -> {ga / secs / base:.2f}x normal  (app: enAgainst 2)")
    print(f"  pulls that ended in a goal for: {sum(1 for p in pulls if p[1]) / max(1, len(pulls)):.0%}, against: {sum(1 for p in pulls if p[2]) / max(1, len(pulls)):.0%}")
