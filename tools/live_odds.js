// Win odds for a live feed, for the goal-alert tracker (same model as the site).
// usage: node live_odds.js '<pre json>' [playoff] < feed.json   ->  {"p":[win,tie,loss],"shots":[us,them],"period":n}
const O = require("../web/odds.js");
const pre = JSON.parse(process.argv[2] || "{}");
const playoff = process.argv[3] === "playoff";
let buf = "";
process.stdin.on("data", (d) => (buf += d));
process.stdin.on("end", () => {
  const feed = JSON.parse(buf);
  const w = O.walk(feed, "cortland", pre, { playoff });
  const st = w.state;
  // the feed's own clock can be ahead of the last play
  const g = feed.Game || {};
  if (g.IsComplete) st.final = true;
  if (!st.final && g.Period >= st.period && g.ClockSeconds != null) {
    // headers count up on some feeds and down on others; only move time forward
    const plen = g.Period <= 3 ? 1200 : (playoff ? 1200 : 300);
    const played = Math.min(plen, O.headerElapsed(feed));
    const base = g.Period <= 3 ? (g.Period - 1) * 1200 : 3600 + (g.Period - 4) * plen;
    if (base + played >= st.elapsed) {
      st.period = g.Period;
      st.left = Math.max(0, plen - played);
      st.elapsed = base + played;
    }
  }
  process.stdout.write(JSON.stringify({ p: O.prob(pre, st), shots: [st.shots.us, st.shots.them], period: st.period,
                                        left: Math.round(st.left), final: st.final }));
});
