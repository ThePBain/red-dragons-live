# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""The team the app is about (focus.json). Everything team-specific on the data side reads these,
so pointing the app at another team means editing that file and rebuilding. The app's wording
still names Cortland in places; see focus.json's neighbours in README for the list."""
import json
import os

_F = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "focus.json")))
TEAM = _F["team"]                 # canonical name, as ratings.canon() writes it
SHORT = _F["short"]
NICKNAME = _F["nickname"]
CONFERENCE = _F["conference"]
SITE = _F["site"]                 # the school's athletics site (Sidearm)
FEED_MATCH = _F["feed_match"]     # text that identifies the team in a live-stats feed
HUDL_SITE = _F.get("hudl_site")
ALL = _F
