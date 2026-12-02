#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Honest test of the pregame model on a season it never saw.

Every game is predicted from only (a) the season before it and (b) that season's games played
before that date, with the model settings FROZEN as they are in data/ratings.json (they were chosen
on a different season). Then: log loss, Brier score, calibration, ties, goal/shot totals, and the
same broken down by month, region and game type, against simpler baselines.

  python3 tools/evaluate.py 2025-26            # needs data/boxscores-2025-26.json (tools/past_season.py)
  python3 tools/evaluate.py 2025-26 --json     # also writes data/evaluation-2025-26.json
"""
import json
import math
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import ncaa      # noqa: E402
import ratings   # noqa: E402

class _Prev(dict):
    def __getitem__(self, s):
        return ratings.prev_season(s)


PREV = _Prev()


def season_games(season):
    """Unique games with goals and shots for a season's box scores (this season: the live cache)."""
    path = ratings.CACHE if season == ratings.SEASON else os.path.join(HERE, "data", f"boxscores-{season}.json")
    return ratings.unique_games(json.load(open(path)))


_prev = {}


def prev_fit(season):
    """The previous season's goal ratings, fitted exactly as ratings.last_season() does."""
    if season not in _prev:
        games = json.load(open(os.path.join(HERE, "data", "ncaa-fixtures", f"{PREV[season]}.json")))
        _prev[season] = ratings.fit(games, ("gh", "ga"), 1.0, iters=80, few=0)
    return _prev[season]


def prior_from(season, scale):
    """Prior means from the previous season's results (goals only, as the live model does)."""
    if not scale:
        return None
    _, _, a, d = prev_fit(season)
    return ({t: v * scale for t, v in a.items()}, {t: v * scale for t, v in d.items()})


def result60(g):
    """0 home win, 1 tie after 60 minutes, 2 away win (an overtime winner was tied after 60)."""
    if g["ot"] or g.get("so") or g["gh"] == g["ga"]:
        return 1
    return 0 if g["gh"] > g["ga"] else 2


def walk(games, season, settings, label):
    """Predict every game from earlier games only. Returns one record per game."""
    sd, few, w = settings["prior_sd"], settings["few_games"], settings["blend_goal_weight"]
    gscale, sscale = settings["prior_scale"]
    pg, ps = prior_from(season, gscale), prior_from(season, sscale)
    saved, ratings.FEW_GAMES = ratings.FEW_GAMES, few
    out = []
    try:
        for d in sorted({g["date"] for g in games}):
            past = [g for g in games if g["date"] < d]
            today = [g for g in games if g["date"] == d]
            if settings.get("mode") == "none" or (not past and not (pg or ps)):
                avg = (sum(g["gh"] + g["ga"] for g in past) / (2 * len(past))) if past else 1.6
                for g in today:
                    out.append(dict(g=g, lh=avg * 1.02, la=avg / 1.02, sh=None, sa=None))
                continue
            if settings.get("mode") == "prior_only":      # last season's goal ratings, never updated
                pm = prev_fit(season)
                for g in today:
                    hf, af = (0.5, 0.5) if g.get("neutral") else (1.0, 0.0)
                    out.append(dict(g=g, lh=ratings.expect(pm, g["home"], g["away"], hf),
                                    la=ratings.expect(pm, g["away"], g["home"], af), sh=None, sa=None))
                continue
            usable = past
            gm = ratings.fit(usable or [dict(home="__x", away="__y", gh=1, ga=1)], ("gh", "ga"), sd, iters=60, mean=pg)
            sm = ratings.fit([g for g in usable if g.get("sh") is not None] or [dict(home="__x", away="__y", sh=30, sa=30)],
                             ("sh", "sa"), sd, iters=60, mean=ps)
            if not usable:            # first day of the season: last season's levels
                pm = prev_fit(season)
                gm = (pm[0], pm[1], pg[0] if pg else {}, pg[1] if pg else {})
                sm = (math.log(28.0), pm[1], ps[0] if ps else {}, ps[1] if ps else {})
            tot_g = sum(g["gh"] + g["ga"] for g in past if g.get("sh") is not None)
            tot_s = sum(g["sh"] + g["sa"] for g in past if g.get("sh") is not None)
            pct = tot_g / tot_s if tot_s > 200 else 0.085
            for g in today:
                hf, af = (0.5, 0.5) if g.get("neutral") else (1.0, 0.0)
                lh = ratings.blended(gm, sm, pct, w, g["home"], g["away"], hf)
                la = ratings.blended(gm, sm, pct, w, g["away"], g["home"], af)
                out.append(dict(g=g, lh=lh, la=la, sh=ratings.expect(sm, g["home"], g["away"], hf),
                                sa=ratings.expect(sm, g["away"], g["home"], af)))
    finally:
        ratings.FEW_GAMES = saved
    for r in out:
        r["p"] = ratings.outcome_probs(r["lh"], r["la"])
        r["y"] = result60(r["g"])
    print(f"  {label}: {len(out)} games predicted", file=sys.stderr)
    return out


def score(recs):
    n = len(recs)
    if not n:
        return None
    ll = sum(-math.log(max(1e-6, r["p"][r["y"]])) for r in recs) / n
    brier = sum(sum((r["p"][k] - (1 if r["y"] == k else 0)) ** 2 for k in range(3)) for r in recs) / n
    fav_right = sum(1 for r in recs if max(range(3), key=lambda k: r["p"][k] if k != 1 else -1) == r["y"]) / n
    ties_pred = sum(r["p"][1] for r in recs) / n
    ties_real = sum(1 for r in recs if r["y"] == 1) / n
    gerr = [r["lh"] + r["la"] - (r["g"]["gh"] + r["g"]["ga"] - (1 if r["g"]["ot"] and not r["g"].get("so") else 0)) for r in recs]
    serr = [(r["sh"] + r["sa"]) - (r["g"]["sh"] + r["g"]["sa"]) for r in recs if r["sh"] is not None and r["g"].get("sh") is not None]
    return {"games": n, "log_loss": round(ll, 4), "brier": round(brier, 4), "favorite_wins": round(fav_right, 3),
            "ties_predicted": round(ties_pred, 3), "ties_actual": round(ties_real, 3),
            "goals_bias": round(sum(gerr) / n, 2), "goals_mae": round(sum(map(abs, gerr)) / n, 2),
            "shots_bias": round(sum(serr) / len(serr), 1) if serr else None,
            "shots_mae": round(sum(map(abs, serr)) / len(serr), 1) if serr else None}


def calibration(recs, bins=(0, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1.0001)):
    """Each side's regulation-win chance vs how often it happened."""
    rows = defaultdict(lambda: [0, 0.0, 0])
    for r in recs:
        for side, k in ((0, 0), (1, 2)):
            p = r["p"][k]
            b = next(i for i in range(len(bins) - 1) if bins[i] <= p < bins[i + 1])
            rows[b][0] += 1
            rows[b][1] += p
            rows[b][2] += 1 if r["y"] == k else 0
    return [{"range": f"{int(bins[b] * 100)}-{int(min(1, bins[b + 1]) * 100)}%", "games": c,
             "predicted": round(sp / c, 3), "actual": round(hit / c, 3)} for b, (c, sp, hit) in sorted(rows.items())]


def region(t):
    return "West" if ncaa.CONF.get(t) in ncaa.WEST else "East"


def breakdown(recs):
    groups = defaultdict(list)
    for r in recs:
        g = r["g"]
        groups["month " + g["date"][:7]].append(r)
        cross = region(g["home"]) != region(g["away"])
        groups["East vs West" if cross else "same region"].append(r)
        same_conf = ncaa.CONF.get(g["home"]) == ncaa.CONF.get(g["away"]) and g["home"] in ncaa.CONF
        groups["conference" if same_conf else "non-conference"].append(r)
        if g.get("post"):
            groups["postseason"].append(r)
    return {k: score(v) for k, v in sorted(groups.items())}


def main(season, write=False):
    games = season_games(season)
    R = json.load(open(ratings.OUT))
    frozen = {k: R[k] for k in ("prior_sd", "few_games", "blend_goal_weight")}
    frozen["prior_scale"] = R.get("prior_scale") or [0, 0]
    print(f"{season}: {len(games)} games with box scores; frozen settings {frozen}", file=sys.stderr)
    models = {
        "no ratings (league average + home ice)": dict(frozen, mode="none"),
        "last season only (never updated)": dict(frozen, mode="prior_only"),
        "this season only (the old model)": dict(frozen, prior_scale=[0, 0]),
        "current model (frozen settings)": frozen,
    }
    results = {}
    recs_by = {}
    for label, st in models.items():
        recs = walk(games, season, st, label)
        recs_by[label] = recs
        results[label] = score(recs)
    cur = recs_by["current model (frozen settings)"]
    out = {"season": season, "frozen_settings": frozen, "models": results,
           "calibration": calibration(cur), "breakdown": breakdown(cur)}
    if write:
        with open(os.path.join(HERE, "data", f"evaluation-{season}.json"), "w") as f:
            json.dump(out, f, indent=1)
    return out


def show(out):
    print(f"\n== {out['season']}: every game predicted from earlier games only, settings frozen ==")
    print(f"{'model':42s} {'games':>5s} {'logloss':>8s} {'brier':>6s} {'fav':>5s} {'ties p/a':>11s} {'goals b/mae':>12s} {'shots b/mae':>12s}")
    for k, s in out["models"].items():
        print(f"{k:42s} {s['games']:5d} {s['log_loss']:8.4f} {s['brier']:6.3f} {s['favorite_wins']:5.0%} "
              f"{s['ties_predicted']:5.0%}/{s['ties_actual']:<5.0%} {s['goals_bias']:+5.2f}/{s['goals_mae']:<5.2f} "
              f"{(s['shots_bias'] if s['shots_bias'] is not None else float('nan')):+5.1f}/{(s['shots_mae'] or float('nan')):<5.1f}")
    print("\ncalibration (each side's regulation-win chance):")
    for c in out["calibration"]:
        print(f"  {c['range']:>8s}  {c['games']:4d}  predicted {c['predicted']:.0%}  actual {c['actual']:.0%}")
    print("\nbreakdown (current model):")
    for k, s in out["breakdown"].items():
        if s:
            print(f"  {k:18s} {s['games']:4d} games  logloss {s['log_loss']:.3f}  ties {s['ties_predicted']:.0%}/{s['ties_actual']:.0%}  goals bias {s['goals_bias']:+.2f}")


def tune(season):
    """Which settings would THIS season have picked? (Compare with the frozen ones: if they differ
    a lot, the frozen settings are overfit to the season they were chosen on.)"""
    games = season_games(season)
    R = json.load(open(ratings.OUT))
    rows = []
    for sd in (0.5, 0.7, 1.0, 1.4):
        for gs in (0, 0.5, 0.75, 1.0):
            for ss in (0, 0.5, 1.0):
                for w in (0.25, 0.5, 0.75):
                    st = {"prior_sd": sd, "few_games": R["few_games"], "blend_goal_weight": w, "prior_scale": [gs, ss]}
                    s = score(walk(games, season, st, f"sd {sd} scale {gs}/{ss} w {w}"))
                    rows.append((s["log_loss"], sd, gs, ss, w))
    rows.sort()
    print(f"\n== {season}: best settings by log loss ==")
    for ll, sd, gs, ss, w in rows[:10]:
        print(f"  {ll:.4f}  prior_sd {sd}  last season {gs:.0%} goals / {ss:.0%} shots  goal weight {w}")
    return rows


if __name__ == "__main__":
    season = next((a for a in sys.argv[1:] if not a.startswith("-")), "2025-26")
    if "--tune" in sys.argv:
        tune(season)
    else:
        show(main(season, write="--json" in sys.argv))
