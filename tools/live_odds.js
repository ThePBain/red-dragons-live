// Win odds for a live feed, for the goal-alert tracker (same model as the site).
// usage: node live_odds.js '<pre json>' [playoff] < feed.json   ->  {"p":[win,tie,loss],"shots":[us,them],"period":n}
const O = require("../web/odds.js");
const pre = JSON.parse(process.argv[2] || "{}");
const playoff = process.argv[3] === "playoff";
let buf = "";
process.stdin.on("data", (d) => (buf += d));
process.stdin.on("end", () => {
  const feed = JSON.parse(buf);
  // who's in net (same adjustment as the app), from the season data the alerts already read
  let goalies = null, us = "Cortland", them = null;
  try {
    const S = JSON.parse(require("fs").readFileSync(process.env.RDL_SEASON || require("path").join(__dirname, "..", "site", "data", "season.json")));
    goalies = S.goalies; us = S.team || us;
    const g = (S.games || []).find((x) => feed.Game && x.date && feed.Game.Date && new Date(x.date + "T12:00").toLocaleDateString("en-US") === feed.Game.Date);
    them = g ? g.team : null;
  } catch (e) { /* no season data: plain odds */ }
  let ppTable = null;
  try { ppTable = JSON.parse(require("fs").readFileSync(process.env.RDL_SEASON || require("path").join(__dirname, "..", "site", "data", "season.json"))).pp; } catch (e) {}
  const pre2 = them ? O.withPP(O.goalieAdjust(pre, feed, O.side(feed, "cortland"), us, them, goalies), us, them, ppTable) : pre;
  const w = O.walk(feed, "cortland", pre2, { playoff });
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
  process.stdout.write(JSON.stringify({ p: O.prob(pre2, st), shots: [st.shots.us, st.shots.them], period: st.period,
                                        left: Math.round(st.left), final: st.final }));
});
