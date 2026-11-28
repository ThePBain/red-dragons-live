"""Where things live. On the Mac the alert tracker is ~/cortland-tracker; in the cloud job
(RDL_CLOUD=1) it's the copy published with the site (site/alerts), set by RDL_TRACKER_DIR."""
import os

TRACKER = os.environ.get("RDL_TRACKER_DIR") or os.path.expanduser("~/cortland-tracker")
CLOUD = bool(os.environ.get("RDL_CLOUD"))
