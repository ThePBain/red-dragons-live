"""Reading a game feed (Sidearm's live-stats JSON, or a box score converted to the same shape by
boxscore.py): the small things every reader needs, in one place: which side a team is on, the game's
date, a team's short code in the play text, and numbers that may come as "+2" or "".

The odds model has its own JavaScript version (web/odds.js: side, abbrOf), and the goal-alert tracker
(alerts/tracker.py) keeps its own copy on purpose, so it can run on its own in the cloud.
"""
import re

SIDES = ("HomeTeam", "VisitingTeam")


def other(side):
    return "VisitingTeam" if side == "HomeTeam" else "HomeTeam"


def to_int(v):
    """A stat as a number: "+2" -> 2, "" or None -> 0."""
    try:
        return int(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return 0


def date_of(feed):
    """The game's date as YYYY-MM-DD ("" if it has none): the converter's own note first, else the
    feed's "M/D/YYYY"."""
    d = (feed.get("Meta") or {}).get("date")
    if d:
        return d
    m = re.match(r"(\d+)/(\d+)/(\d{4})", str((feed.get("Game") or {}).get("Date") or ""))
    return f"{m[3]}-{int(m[1]):02d}-{int(m[2]):02d}" if m else ""


def side_of(feed, team, loose=False):
    """"HomeTeam" or "VisitingTeam" for a team, else None. By the canonical D3 name (ratings.canon);
    loose=True instead matches any part of the feed's team name or web address, lower case
    ("cortland" in "SUNY Cortland")."""
    g = feed["Game"]
    if loose:
        team = team.lower()
        for s in SIDES:
            if team in (g[s].get("Name") or "").lower() or team in (g[s].get("Url") or "").lower():
                return s
        return None
    import ratings
    for s in SIDES:
        if team is not None and ratings.resolve(g[s]["Name"], context_of(feed)) == team:      # None: no registry team's
            return s
    return None


def context_of(feed):
    """The team ids a feed's names are placed with (ratings.resolve context: a short code two teams share, DESIGN 3.4):
    the ones the crawl placed its box score by (Meta "context", pbp.py: the school whose site it came from); None for
    a feed without them (D3 women's, a live feed)."""
    return (feed.get("Meta") or {}).get("context") or None


def teams(feed):
    """{side: canonical team name}."""
    import ratings
    return {s: ratings.resolve(feed["Game"][s]["Name"], context_of(feed)) for s in SIDES}


def ids(feed):
    """{the feed's team code (Id): canonical team name}."""
    import ratings
    return {feed["Game"][s].get("Id"): ratings.resolve(feed["Game"][s]["Name"], context_of(feed)) for s in SIDES}


def abbrev(feed, side):
    """The short code the play text uses for a side ("GOAL by COR"), from the plays themselves."""
    for p in feed.get("Plays") or []:
        if (p.get("Player") or {}).get("Team") == side:
            m = re.search(r"(?:by|on \S+) ([A-Z]{2,5})\b", p.get("Narrative") or "")
            if m:
                return m.group(1)
    return None
