#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""What a new build changes, in odds people would notice: Cortland's chance in each coming game,
every team's NCAA tournament chance, the SUNYAC race. Big swings with no new games behind them
usually mean a bug, so update.py logs them on every publish and `update.py --dry-run` prints them
before anything goes out.   python3 diff_site.py old/season.json new/season.json"""
import json
import sys

import ratings

BIG = 0.10          # a move of 10 points or more is worth a look


def win_chance(pre):
    """Cortland's chance to win (overtime winners split by scoring rate), from expected goals."""
    us, them = pre["us"], pre["them"]
    w, t, _ = ratings.outcome_probs(us, them)
    return w + t * us / (us + them)


def compare(old, new, big=BIG):
    """Lines describing the notable differences between two season.json builds."""
    out = []
    played = lambda s: sum(1 for g in s.get("games", []) if g.get("final"))
    n_old, n_new = ((o.get("ncaa") or {}).get("games_played", 0) for o in (old, new))
    if n_new != n_old or played(new) != played(old):
        out.append(f"games: {n_old} -> {n_new} D3 games in the projection, Cortland {played(old)} -> {played(new)} played")
    newly_final = played(new) > played(old) or n_new > n_old
    og = {g["id"]: g for g in old.get("games", [])}
    for g in new.get("games", []):
        o = og.get(g["id"])
        if g.get("final") or not g.get("pre") or not o or not o.get("pre"):
            continue
        a, b = win_chance(o["pre"]), win_chance(g["pre"])
        if abs(b - a) >= big:
            out.append(f"Cortland vs {g['opponent']} ({g['date']}): {a:.0%} -> {b:.0%}")
    for label, key, fields in (("NCAA", "ncaa", ("field", "champion")), ("SUNYAC", "standings", ("top4", "first"))):
        ot = {r["team"]: r for r in (old.get(key) or {}).get("table", [])}
        for r in (new.get(key) or {}).get("table", []):
            o = ot.get(r["team"])
            if not o:
                continue
            for f in fields:
                a, b = o.get(f), r.get(f)
                if isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(b - a) >= big:
                    out.append(f"{label} {r['team']} {f}: {a:.0%} -> {b:.0%}")
    if out and not newly_final and len(out) > 1:
        out.append("note: odds moved with no new games played; check the last code change")
    return out


if __name__ == "__main__":
    a, b = (json.load(open(p)) for p in sys.argv[1:3])
    print("\n".join(compare(a, b)) or "no big changes")
