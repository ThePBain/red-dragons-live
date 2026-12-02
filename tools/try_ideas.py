#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Honest tests of pregame-model ideas, each against the current model on every season we have
(predict each game from earlier games only; settings frozen as the app uses them).

  python3 tools/try_ideas.py 2025-26 2026-27 [2024-25]

Ideas (each a change to the games the ratings are fitted on, or to the final odds):
  recency tau      older games count less: weight exp(-age / tau days)
  blowout cap C    a goal margin beyond C counts as C (goal ratings only; shots unchanged)
  stretch k        rating differences times k (k < 1: odds pulled toward even; > 1: spread out)
Rule of thumb: keep an idea only if it improves log loss on EVERY season by a clear margin
(more than ~0.002), and pick its strength on one season, then check it on the others."""
import json
import math
import os
import sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import evaluate   # noqa: E402
import ratings    # noqa: E402

if "--stretch" in sys.argv:        # just the stretch, finer
    IDEAS = [("current model", {})] + [(f"stretch {k}", {"k": k}) for k in (1.08, 1.15, 1.22, 1.3, 1.4)]
else:
    IDEAS = [("current model", {})] + \
        [(f"recency {t} days", {"tau": t}) for t in (45, 90, 180)] + \
        [(f"blowout cap {c}", {"cap": c}) for c in (3, 4, 5)] + \
        [(f"stretch {k}", {"k": k}) for k in (0.92, 1.08)]

_fit = ratings.fit


def run(job):
    season, label, idea = job
    # last season's ratings (the starting point) are fitted the ordinary way for every idea, and not
    # cached from an earlier job in this worker: ideas change this season's games only
    ratings.fit = _fit
    evaluate._prev.clear()
    evaluate.prev_fit(season)

    def fit(games, key=("gh", "ga"), *a, **kw):
        if idea.get("tau") and any(g.get("date") for g in games):
            from datetime import date
            L = date.fromisoformat(max(g["date"] for g in games if g.get("date")))
            games = [dict(g, _w=math.exp(-(L - date.fromisoformat(g["date"])).days / idea["tau"])) if g.get("date") else g
                     for g in games]
        if idea.get("cap") and key == ("gh", "ga"):
            c = idea["cap"]
            out = []
            for g in games:
                gh, ga = g.get("gh"), g.get("ga")
                if gh is not None and ga is not None and abs(gh - ga) > c:
                    g = dict(g, gh=min(gh, ga + c), ga=min(ga, gh + c))
                out.append(g)
            games = out
        return _fit(games, key, *a, **kw)
    ratings.fit = fit
    games = evaluate.season_games(season)
    R = json.load(open(ratings.OUT))
    st = {k: R[k] for k in ("prior_sd", "few_games", "blend_goal_weight")}
    st["prior_scale"] = R.get("prior_scale") or [0, 0]
    recs = evaluate.walk(games, season, st, f"{season} {label}")
    if idea.get("k"):
        for r in recs:
            gm = math.sqrt(r["lh"] * r["la"])
            ratio = (r["lh"] / r["la"]) ** (idea["k"] / 2)
            r["lh"], r["la"] = gm * ratio, gm / ratio
            r["p"] = ratings.outcome_probs(r["lh"], r["la"])
    s = evaluate.score(recs)
    return season, label, s["log_loss"], s["brier"], s["games"]


if __name__ == "__main__":
    seasons = [a for a in sys.argv[1:] if not a.startswith("-")] or ["2025-26", "2026-27"]
    jobs = [(s, label, idea) for s in seasons for label, idea in IDEAS]
    with Pool(min(8, os.cpu_count() or 4), maxtasksperchild=1) as p:      # a fresh process per job
        res = p.map(run, jobs)
    base = {s: ll for s, label, ll, _, _ in res if label == "current model"}
    print(f"\n{'idea':22s} " + " ".join(f"{s:>20s}" for s in seasons))
    for label, _ in IDEAS:
        row = [r for r in res if r[1] == label]
        cells = []
        for s in seasons:
            r = next(x for x in row if x[0] == s)
            cells.append(f"{r[2]:.4f} ({r[2] - base[s]:+.4f})")
        print(f"{label:22s} " + " ".join(f"{c:>20s}" for c in cells))
    print("games: " + ", ".join(f"{s} {next(r[4] for r in res if r[0] == s)}" for s in seasons))
    json.dump([dict(zip(("season", "idea", "log_loss", "brier", "games"), r)) for r in res],
              open(os.path.join(HERE, "data", "ideas-test.json"), "w"), indent=1)
