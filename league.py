#!/usr/bin/env python3
"""Leagues: registry/<league>/league.json, read in one place (DESIGN 3.1, 3.2).

One process builds one league: the one RDL_LEAGUE names, else D3 women's ("d3-womens-hockey"). Each module
with league constants (ids, ratings, ncaa, standings, teams, livehost, rosters, scoreboard, predlog, pbp,
boxscore, export_site) asks current() once, when it's imported, and copies what it needs into its old names
(ncaa.CONF_RULES, ratings.PATHS, ...): the code reads those names when it runs, so a test that changes one
changes what the code does. D3 women's league.json holds exactly the values the code had (R1a).

A league id that isn't a folder of registry/ with a league.json is refused (UnknownLeague), never guessed.

Tests only: RDL_TEST_REGISTRY names a folder of made-up leagues (fixtures/league-fence/registry: <id>/league.json
and teams.json), read only when the gate's network block is on (RDL_TEST_OFFLINE=1) and only for ids starting
"test-". A real build never sets either (update.py and test.py's suites drop RDL_TEST_REGISTRY), and a made-up
league never shadows a real one.

Values by season ("seasons": {"2026-27": {...}}): a carry-over value (season_keys.carry_over: the NCAA field,
NPI dials, formats, membership) holds until a later season replaces it, labelled "inferred: carried over from
<season>"; a season before the first listed uses the first listed one. A never-carry value (finals host,
dates, selection day, venues) is only its own season's, else not recorded (None).

  python3 league.py            the leagues, and which one this process would build
"""
import copy
import json
import os
import posixpath
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = "d3-womens-hockey"
ENV = "RDL_LEAGUE"
TEST_ENV = "RDL_TEST_REGISTRY"      # tests only (see above)
TEST_PREFIX = "test-"
NOT_RECORDED = "not recorded"

_cache = {}


class UnknownLeague(ValueError):
    """A league id with no registry/<id>/league.json."""


def registry_dir():
    return os.path.join(HERE, "registry")


def test_registry_dir():
    """The made-up leagues' folder (RDL_TEST_REGISTRY), or None: honoured only under the gate's network block."""
    d = os.environ.get(TEST_ENV)
    return d if d and os.environ.get("RDL_TEST_OFFLINE") == "1" and os.path.isdir(d) else None


def folder_of(league_id):
    """The registry folder holding a league's league.json and teams.json, or None if there's no such league."""
    if os.path.isfile(os.path.join(registry_dir(), league_id, "league.json")):
        return os.path.join(registry_dir(), league_id)
    t = test_registry_dir()
    if t and league_id.startswith(TEST_PREFIX) and os.path.isfile(os.path.join(t, league_id, "league.json")):
        return os.path.join(t, league_id)
    return None


def leagues():
    """Every league id: the folders of registry/ that have a league.json, sorted."""
    root = registry_dir()
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return sorted(n for n in names if os.path.isfile(os.path.join(root, n, "league.json")))


class League:
    """One league's league.json. Every value it hands out is a fresh copy, so a module (or a test) that
    changes its own copy never changes another module's or the file's."""

    def __init__(self, data, folder=None):
        self._data = data
        self.id = data["id"]
        self.folder = folder or os.path.join(registry_dir(), data["id"])     # its registry folder

    def __repr__(self):
        return f"League({self.id!r})"

    def get(self, key, default=None):
        """A top-level value of league.json (a copy)."""
        return copy.deepcopy(self._data.get(key, default))

    def __getattr__(self, key):
        if key.startswith("_"):
            raise AttributeError(key)
        try:
            return copy.deepcopy(self._data[key])
        except KeyError:
            raise AttributeError(f"league.json of {self._data.get('id')} has no {key!r}") from None

    # -- seasons
    def seasons(self):
        """The seasons league.json has values for, in order."""
        return sorted(self._data.get("seasons", {}))

    def carries(self, key):
        keys = self._data.get("season_keys", {})
        if key in keys.get("carry_over", []):
            return True
        if key in keys.get("never_carry", []):
            return False
        raise KeyError(f"{key!r} is in neither season_keys list of {self.id}'s league.json")

    def season_entry(self, key, season):
        """(value, from season, label) of a per-season value for `season`: its own ("recorded"), carried
        over from an earlier season ("inferred: carried over from <season>"), or none (None, None,
        "not recorded"). A carry-over value asked for before the first season that has one is that
        first season's (as ncaa.field_rules does), labelled as carried from it."""
        blocks = self._data.get("seasons", {})
        have = sorted(s for s, b in blocks.items() if key in b)
        if season in have:
            return copy.deepcopy(blocks[season][key]), season, "recorded"
        if not self.carries(key) or not have:
            return None, None, NOT_RECORDED
        earlier = [s for s in have if s <= season]
        src = earlier[-1] if earlier else have[0]
        return copy.deepcopy(blocks[src][key]), src, f"inferred: carried over from {src}"

    def season_value(self, key, season):
        """A per-season value for `season` (season_entry's value)."""
        return self.season_entry(key, season)[0]

    def by_season(self, key):
        """{season: value} for every season with its own value of `key`, in season order."""
        blocks = self._data.get("seasons", {})
        return {s: copy.deepcopy(blocks[s][key]) for s in sorted(blocks) if key in blocks[s]}

    # -- paths: a league's data paths are paths.py's (repo_data, site_data, ...), per call from the calling module's folder
    def registry_path(self, *parts):
        """A file in this league's registry folder (teams.json)."""
        return os.path.join(self.folder, *parts)


def load(league_id):
    """The League for an id (read once); UnknownLeague if registry/ has no such league."""
    folder = folder_of(league_id) if isinstance(league_id, str) and league_id else None
    key = (league_id, folder)
    if key not in _cache:
        if not folder:
            known = leagues()
            raise UnknownLeague(f"no league {league_id!r} (registry/<league>/league.json); the leagues are: "
                                + (", ".join(known) or "none"))
        with open(os.path.join(folder, "league.json"), encoding="utf-8") as f:
            data = json.load(f)
        if data.get("id") != league_id:
            raise UnknownLeague(f"registry/{league_id}/league.json says it's {data.get('id')!r}")
        import paths
        if league_id != DEFAULT and "data_root" in data and \
                posixpath.normpath(str(data["data_root"])) != paths.own_root(league_id):
            raise UnknownLeague(f"registry/{league_id}/league.json sets data_root {data['data_root']!r}: only "
                                f"{DEFAULT} keeps its data elsewhere than data/leagues/{league_id}")
        _cache[key] = League(data, folder)
    return _cache[key]


def current_id():
    """The league this process builds: RDL_LEAGUE, else D3 women's (unset or empty)."""
    return os.environ.get(ENV) or DEFAULT


def current():
    """The League this process builds (RDL_LEAGUE, default d3-womens-hockey); UnknownLeague for an unknown id."""
    return load(current_id())


if __name__ == "__main__":
    for lid in leagues():
        L = load(lid)
        print(f"{lid:20s} {L.code:4s} {L.name}" + ("   <- this process" if lid == current_id() else ""))
    if current_id() not in leagues():
        print(f"{ENV}={current_id()!r} names no league", file=sys.stderr)
        sys.exit(1)
