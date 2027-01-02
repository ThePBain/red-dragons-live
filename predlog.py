#!/usr/bin/env python3
"""A real track record: every D3 women's game's odds, logged BEFORE it's played, then scored.

Each site build logs the pregame odds of every game in the next 2 days that isn't logged yet (the
first odds published for a game are the ones it's judged on). Finished games are scored against
the official result: win/tie/loss after overtime, shootouts count as ties.
  data/predlog.json  {"<date>|<home>|<away>": {"at", "p": [home win, tie, away win], "r": {"home", "away",
                     "homeShots", "awayShots"}, "result"}}
"r" is the pregame rates the same build published for the game (teams.game_records "pre", ratings.pre_rates):
once the game is final, its record keeps them (pre_source "published"), so every team's finals get a
puck-drop chance and a chart, as the build team's do from data/predictions.json. Logged with "p", or on
the next build still before the game for an entry logged before "r" existed (Dec 4, 2026).
"""
import json
import math
import os
import sys
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import league  # noqa: E402
import paths  # noqa: E402
_L = league.current()               # read once, here
LOG = paths.repo_data(HERE, "predlog.json", league=_L)


def rates(R, g):
    """The pregame rates a game record publishes (teams.game_records "pre"), from the home team's side."""
    import ratings
    p = ratings.pre_rates(R, g["home"], g["away"], 0.5 if g.get("neutral") else 1.0)
    return {"home": p["us"], "away": p["them"], "homeShots": p["usShots"], "awayShots": p["themShots"]}


def logged_rates(log=None):
    """{(date, home, away): the rates published before the game} from the log (rates), for teams.game_records."""
    if log is None:
        try:
            with open(LOG) as f:
                log = json.load(f)
        except (OSError, ValueError):
            return {}
    out = {}
    for k, v in log.items():
        if isinstance(v, dict) and isinstance(v.get("r"), dict):
            day, h, a = k.split("|")
            out[(day, h, a)] = v["r"]
    return out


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
            if g["home"] in R["teams"] and g["away"] in R["teams"]:
                if k not in log:
                    log[k] = {"at": now, "p": list(teams.odds(S, g["home"], g["away"], g.get("neutral")))}
                if "r" not in log[k]:
                    log[k]["r"] = rates(R, g)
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


def base_rates(season=None):
    """League-average odds [home win, tie, away win]: how often each happened last season (NCAA.com's
    results, neutral sites left out; a shootout is a tie). What anyone would say knowing nothing about
    the two teams, so it's the bar the model has to beat. None if last season's file is missing."""
    import ratings
    path = paths.repo_data(HERE, "ncaa-fixtures", f"{ratings.prev_season(season or ratings.SEASON)}.json", league=_L)
    try:
        games = [g for g in json.load(open(path)) if not g.get("neutral")]
    except (OSError, ValueError):
        return None
    if len(games) < 100:
        return None
    n = len(games)
    tie = sum(1 for g in games if g.get("so") or g["gh"] == g["ga"]) / n
    home = sum(1 for g in games if not g.get("so") and g["gh"] > g["ga"]) / n
    return [round(home, 3), round(tie, 3), round(1 - home - tie, 3)]


def summary(log=None):
    log = log if log is not None else (json.load(open(LOG)) if os.path.exists(LOG) else {})
    done = [v for v in log.values() if "result" in v]
    if not done:
        return {"games": 0, "logged": len(log), "base_p": base_rates()}
    ll = sum(-math.log(max(1e-6, v["p"][v["result"]])) for v in done) / len(done)
    bp = base_rates()
    base = sum(-math.log(bp[v["result"]]) for v in done) / len(done) if bp else None
    fav = sum(1 for v in done if max((0, 2), key=lambda k: v["p"][k]) == v["result"]) / len(done)
    return {"games": len(done), "logged": len(log), "log_loss": round(ll, 4),
            "baseline": round(base, 4) if base is not None else None, "base_p": bp,
            "favorite_won": round(fav, 3), "since": min(k.split("|")[0] for k, v in log.items() if "result" in v)}


if __name__ == "__main__":
    print(summary())
