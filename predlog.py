#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""A real track record: every D3 women's game's odds, logged BEFORE it's played, then scored.

Each site build logs the pregame odds of every game in the next 2 days that isn't logged yet (the
first odds published for a game are the ones it's judged on). Finished games are scored against
the official result: win/tie/loss after overtime, shootouts count as ties.
  data/predlog.json  {"<date>|<home>|<away>": {"at", "p": [home win, tie, away win], "result"}}
"""
import json
import math
import os
import sys
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
LOG = os.path.join(HERE, "data", "predlog.json")


def update(played, remaining, R, today=None, days=2):
    import random
    import ncaa
    import teams
    from zoneinfo import ZoneInfo
    et = datetime.now(ZoneInfo("America/New_York"))          # the cloud runs on UTC
    today = today or et.date().isoformat()
    log = json.load(open(LOG)) if os.path.exists(LOG) else {}
    horizon = (date.fromisoformat(today) + timedelta(days=days)).isoformat()
    S = ncaa.Season(R, random.Random(0))
    now = datetime.now().isoformat(timespec="minutes")
    for g in remaining:
        # strictly before the game: games on later days, or today's before 10 AM (the cloud's morning run)
        early = et.hour < 10
        if (today < g["date"] or (g["date"] == today and early)) and g["date"] <= horizon:
            k = f'{g["date"]}|{g["home"]}|{g["away"]}'
            if k not in log and g["home"] in R["teams"] and g["away"] in R["teams"]:
                log[k] = {"at": now, "p": list(teams.odds(S, g["home"], g["away"], g.get("neutral")))}
    res = lambda g: 1 if g.get("so") or g["gh"] == g["ga"] else 0 if g["gh"] > g["ga"] else 2
    later = []
    for g in played:
        # the played copy can list home and away the other way round (neutral sites)
        k, flip = f'{g["date"]}|{g["home"]}|{g["away"]}', f'{g["date"]}|{g["away"]}|{g["home"]}'
        if k in log:
            log[k].setdefault("result", res(g))
        elif flip in log:
            log[flip].setdefault("result", 2 - res(g))
        else:
            later.append(g)
    # ...or a day off from the copy that was logged (two schools' pages disagreeing on the date): only
    # when the two teams play nothing else on the logged date, so a weekend series never swaps results
    on_day = {(g["date"], frozenset((g["home"], g["away"]))) for g in played + list(remaining)}
    for g in later:
        pair, d = frozenset((g["home"], g["away"])), date.fromisoformat(g["date"])
        for k, v in log.items():
            day, h, a = k.split("|")
            if ("result" not in v and frozenset((h, a)) == pair and (day, pair) not in on_day
                    and abs((date.fromisoformat(day) - d).days) == 1):
                v["result"] = res(g) if h == g["home"] else 2 - res(g)
                break
    with open(LOG, "w") as f:
        json.dump(log, f, indent=0, sort_keys=True)
    return summary(log)


def summary(log=None):
    log = log if log is not None else (json.load(open(LOG)) if os.path.exists(LOG) else {})
    done = [v for v in log.values() if "result" in v]
    if not done:
        return {"games": 0, "logged": len(log)}
    ll = sum(-math.log(max(1e-6, v["p"][v["result"]])) for v in done) / len(done)
    base = sum(-math.log({0: 0.45, 1: 0.14, 2: 0.41}[v["result"]]) for v in done) / len(done)   # league-average odds
    fav = sum(1 for v in done if max((0, 2), key=lambda k: v["p"][k]) == v["result"]) / len(done)
    return {"games": len(done), "logged": len(log), "log_loss": round(ll, 4), "baseline": round(base, 4),
            "favorite_won": round(fav, 3), "since": min(k.split("|")[0] for k, v in log.items() if "result" in v)}


if __name__ == "__main__":
    print(summary())
