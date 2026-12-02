// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
// What the odds model reads from a feed, for test_feeds.py.  usage: node feed_summary.js <feed.json> <team>
const O = require("../web/odds.js");
const feed = require(require("path").resolve(process.argv[2]));
const w = O.walk(feed, process.argv[3] || "cortland", { us: 2.5, them: 2.5 });
process.stdout.write(JSON.stringify({
  side: w.side, us: w.state.us, them: w.state.them, final: w.state.final,
  shots: w.state.shots, goals: w.events.filter((e) => e.kind === "goal").map((e) => e.team),
}));
