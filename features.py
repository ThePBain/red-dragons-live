#!/usr/bin/env python3
"""Entitlements (DESIGN 12.7, owner requirement R-9): the named features that could one day be limited, and the one
check every gated place asks, allowed(name, ctx). web/features.js is the same check for the app; test_features.py
proves the two name lists (and answers) match.

The switches are flags.json "features" (separate from the ops flags there: web_push, brand_target, ...). A build
publishes them, every name filled in, as site/data/leagues.json app.features (export_site.write_index); the app and
the alert job read that published block, never flags.json. Defaults are today's public behaviour: everything on.
No payments: nothing here knows who anyone is.

A feature's value is true or false, or {"on": bool, "leagues": {<league id>: bool}, "teams": {<team id>: bool}}: a
team's own setting wins, then its league's, then "on" (team ids are unique across leagues: D3 women's bare,
the others "<code>--<slug>"). A name that isn't in FEATURES is a mistake in the caller: allowed() raises KeyError,
and a flags.json naming one fails the build (published()).

Standard library only and no other module of the project: the alert job runs a copy of this file next to its own
tracker.py (site/alerts/, export_site.sync_alerts).

  python3 features.py        the features, their defaults and what each covers
"""
import json

# name -> (default, private, what it covers). "private": the owner's own alert channel only (ntfy), never the public app.
FEATURES = {
    "alert.goal": (True, False, "goal alerts, and the score-update and score-correction alerts that follow a goal"),
    "alert.period": (True, False, "end-of-period alerts"),
    "alert.final": (True, False, "final-score alerts"),
    "alert.start": (True, False, "the game-under-way alert (joining a game already going) and the missing-feed warning"),
    "alert.player": (True, True, "alerts about the followed player (goals, assists, penalties and stat lines)"),
    "odds.live": (True, False, "the live win chance on game screens and the board"),
    "odds.in_alerts": (True, False, "the win chance line in alerts"),
    "stats.whatmatters": (True, False, "What matters (the games that move a team's NCAA chances)"),
    "stats.players": (True, False, "player stats (a team's Players screen)"),
}
NAMES = tuple(FEATURES)


def default(name):
    return FEATURES[name][0]


def private(name):
    return FEATURES[name][1]


def _check_value(name, v):
    if isinstance(v, bool):
        return
    if not isinstance(v, dict) or set(v) - {"on", "leagues", "teams"}:
        raise ValueError(f'features: "{name}" must be true, false or {{"on", "leagues", "teams"}}, not {v!r}')
    if "on" in v and not isinstance(v["on"], bool):
        raise ValueError(f'features: "{name}".on must be true or false')
    for k in ("leagues", "teams"):
        sub = v.get(k, {})
        if not isinstance(sub, dict) or not all(isinstance(x, str) and isinstance(b, bool) for x, b in sub.items()):
            raise ValueError(f'features: "{name}".{k} must map ids to true or false')


def published(flags_features=None):
    """The block a build publishes (leagues.json app.features): every feature, in FEATURES order, flags.json's value
    where it sets one, else the default. ValueError for a name that isn't a feature or a value of the wrong shape:
    a typo in flags.json must stop the build, not silently leave a feature on."""
    given = flags_features or {}
    if not isinstance(given, dict):
        raise ValueError('flags.json "features" must be an object')
    unknown = sorted(set(given) - set(FEATURES))
    if unknown:
        raise ValueError(f"flags.json features: no such feature {', '.join(unknown)} (features.py FEATURES)")
    out = {}
    for name in FEATURES:
        v = given.get(name, default(name))
        _check_value(name, v)
        out[name] = v
    return out


def allowed(name, ctx=None, block=None):
    """Is the feature on for this context (ctx: {"league": id, "team": id}, either may be missing)? block: the
    published features (leagues.json app.features); None, or a name it leaves out, means the default. KeyError for a
    name that isn't a feature."""
    if name not in FEATURES:
        raise KeyError(f"no feature {name!r} (features.py FEATURES)")
    v = (block or {}).get(name, default(name))
    if isinstance(v, bool):
        return v
    if not isinstance(v, dict):
        return default(name)
    ctx = ctx or {}
    team, lg = ctx.get("team"), ctx.get("league")
    teams, leagues = v.get("teams"), v.get("leagues")
    if team and isinstance(teams, dict) and team in teams:
        return bool(teams[team])
    if lg and isinstance(leagues, dict) and lg in leagues:
        return bool(leagues[lg])
    on = v.get("on")
    return on if isinstance(on, bool) else default(name)


def read(path):
    """The published block in a built leagues.json (app.features), or None when there's none to read (no file yet,
    unreadable, or no block): the caller then uses the defaults."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    block = (data.get("app") or {}).get("features") if isinstance(data, dict) else None
    return block if isinstance(block, dict) else None


if __name__ == "__main__":
    for n, (on, priv, what) in FEATURES.items():
        print(f"{n:18s} {'on ' if on else 'off'} {'private ' if priv else '        '}{what}")
