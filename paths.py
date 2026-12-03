"""Where things live. The goal-alert tracker is alerts/ in this repo (its config.json, which holds the
private alert channel, is never committed). In the cloud job (RDL_CLOUD=1) it's the copy published with
the site (site/alerts), set by RDL_TRACKER_DIR. A fresh clone uses alerts/ too (its settings come from
alerts/config.example.json until you make your own config.json)."""
import os

_HOME_TRACKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alerts")
_SITE_TRACKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site", "alerts")
TRACKER = os.environ.get("RDL_TRACKER_DIR") or (_HOME_TRACKER if os.path.exists(os.path.join(_HOME_TRACKER, "tracker.py")) else _SITE_TRACKER)
CLOUD = bool(os.environ.get("RDL_CLOUD"))
