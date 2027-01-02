"""Where things live. The goal-alert tracker is alerts/ in this repo (its config.json, which holds the
private alert channel, is never committed). In the cloud job (RDL_CLOUD=1) it's the copy published with
the site (site/alerts), set by RDL_TRACKER_DIR. A fresh clone uses alerts/ too (its settings come from
alerts/config.example.json until you make your own config.json)."""
import os

_HOME_TRACKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alerts")
_SITE_TRACKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site", "alerts")
TRACKER = os.environ.get("RDL_TRACKER_DIR") or (_HOME_TRACKER if os.path.exists(os.path.join(_HOME_TRACKER, "tracker.py")) else _SITE_TRACKER)
CLOUD = bool(os.environ.get("RDL_CLOUD"))

# ------------------------------------------------------------------ league data (DESIGN 3.3, 12.1)
# The one place that knows where a league's files live. D3 women's keeps every path it ever had (its
# league.json data_root is "data": data/ratings.json, data/pbp/, ... and site/data/...); every other league
# has its own folders, data/leagues/<league>/ in the repo and data/<league>/ in the built site, with the same
# file names inside. Everything is a function of the caller's own folder (its HERE, or the site folder it
# writes), called each time, so a test that points a module's HERE elsewhere moves its files with it.
# lint.py counts "data" path literals anywhere else (a ratchet): new code builds its paths here.
DATA = "data"
CACHE = "cache"           # data/cache: the pages the build reads (untracked; shared, keys qualified per league)


def _league(lg=None):
    import league
    if lg is None:
        return league.current()
    return league.load(lg) if isinstance(lg, str) else lg


def repo_root(lg=None):
    """A league's tracked-data folder under the repo, "/"-separated: "data" for D3 women's (league.json
    data_root), "data/leagues/<league>" for every other league."""
    L = _league(lg)
    if legacy(L):
        return L.get("data_root") or DATA
    return own_root(L.id)         # never league.json's data_root: only D3 women's may name data/


def own_root(league_id):
    """The tracked-data folder every league but D3 women's has, "/"-separated: "data/leagues/<league>"."""
    return "/".join((DATA, "leagues", league_id))


def legacy(lg=None):
    """Does the league keep the original layout (D3 women's): bare ids, unqualified cache keys, its data at
    the top of data/ and site/data/? Decided by the id (league.DEFAULT), never by a value in a league.json, so a
    new league's file can't claim D3 women's folders."""
    import league
    return _league(lg).id == league.DEFAULT


def site_root(lg=None):
    """A league's folder in the built site, "/"-separated: "data" for D3 women's, "data/<league>" otherwise."""
    L = _league(lg)
    return DATA if legacy(L) else "/".join((DATA, L.id))


STAGE_ENV = "RDL_LEAGUE_STAGE"    # build_league.py only: "<league id>=<folder>", the build's staging copy


def stage_dir(lg=None):
    """The staging folder build_league.py is building a league's tracked data in (RDL_LEAGUE_STAGE names the league
    and the folder), or None. Never for D3 women's, and never for a league the variable doesn't name."""
    L = _league(lg)
    lid, sep, folder = (os.environ.get(STAGE_ENV) or "").partition("=")
    return folder if sep and folder and lid == L.id and not legacy(L) else None


def repo_data(here, *parts, league=None):
    """A path in a league's tracked data under the repo folder `here` (D3 women's: here/data/...;
    others: here/data/leagues/<league>/..., or, while build_league.py builds that league, its staging copy:
    stage_dir). league: a League, a league id, or None (this process's)."""
    stage = stage_dir(league)
    if stage:
        return os.path.join(stage, *parts)
    return os.path.join(here, *repo_root(league).split("/"), *parts)


def site_data(site, *parts, league=None):
    """A path in a league's data in the built site folder `site` (D3 women's: site/data/...; others:
    site/data/<league>/...)."""
    return os.path.join(site, *site_root(league).split("/"), *parts)


def site_rel(*parts, league=None):
    """A league's site path relative to the site's top, "/"-separated ("data/season.json",
    "data/<league>/teams.json"): what the app requests and what check_site's budgets are keyed by."""
    return "/".join((site_root(league),) + parts)


def shared_data(here, *parts):
    """A path in the repo's data/ shared by every league (data/cache, the pages the build reads; data/supabase,
    the owner's backup): never a league's own file."""
    return os.path.join(here, DATA, *parts)


def cache_dir(here):
    """data/cache under the repo folder `here`: one folder for every league; the names in it are
    qualified per league (cache_key)."""
    return shared_data(here, CACHE)


def cache_key(name, lg=None):
    """A page's name in data/cache: D3 women's keeps its names; another league's gain its id
    ("d3-mens-hockey--sched-....html"), so two leagues' pages of one school never share a copy."""
    L = _league(lg)
    return name if legacy(L) else f"{L.id}--{name}"


def league_cache(here, *parts, league=None):
    """Where a league keeps its big raw data (DESIGN 12.5 storage DEFAULT: play-by-play, past seasons' crawls): D3 women's
    where it always has (here/data/pbp, data/pbp-<season>, data/boxscores-<season>.json: tracked); every other league in
    its untracked cache folder, here/data/leagues/<league>/cache/... (gitignored; linked, never copied, into a build's
    staging folder), so none of it is ever committed to the public repo."""
    L = _league(league)
    return repo_data(here, *parts, league=L) if legacy(L) else repo_data(here, CACHE, *parts, league=L)


def fixture(here, kind, *parts, league=None):
    """A league's file among the repo's test and backtest fixtures (here/fixtures/<kind>/...): D3 women's keeps its
    paths (fixtures/ncaa/2025-26-added.json); another league's are in a folder of its own (fixtures/ncaa/<league>/...),
    so one league never reads another's."""
    L = _league(league)
    if legacy(L):
        return os.path.join(here, "fixtures", kind, *parts)
    return os.path.join(here, "fixtures", kind, L.id, *parts)
