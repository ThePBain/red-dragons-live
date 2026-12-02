# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Where things live. On the Mac the alert tracker is ~/cortland-tracker; in the cloud job
(RDL_CLOUD=1) it's the copy published with the site (site/alerts), set by RDL_TRACKER_DIR.
Anywhere else (e.g. a fresh copy of the project) it falls back to that same site/alerts copy."""
import os

_HOME_TRACKER = os.path.expanduser("~/cortland-tracker")
_SITE_TRACKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site", "alerts")
TRACKER = os.environ.get("RDL_TRACKER_DIR") or (_HOME_TRACKER if os.path.isdir(_HOME_TRACKER) else _SITE_TRACKER)
CLOUD = bool(os.environ.get("RDL_CLOUD"))
