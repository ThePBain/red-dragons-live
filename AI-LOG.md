# How AI was used to build Red Dragons Live

Tool: **Claude Code** (Anthropic), working in this folder on my Mac. Compiled Dec 2, 2026 from my
own messages in the Claude Code sessions (dates are Eastern time). From here on, every AI-assisted
change gets an entry at the bottom.

**What I did:** the idea and the goals; every feature request and product decision; deciding what
counts as "accurate" and insisting the rules be verified instead of assumed; testing at real games;
spotting problems (the clock running during stoppages, odds that looked off) and deciding what to
keep or drop.

**What Claude did:** most of the code (Python, JavaScript, HTML/CSS, GitHub Actions); the research
into data sources and league rules; the statistical testing; the code reviews.

## Timeline

| Date | What I asked for | What came out of it |
|---|---|---|
| Oct 11–16 | Explore whether in-game shots on goal predict hockey results better than Kalshi's live prices (a stats/CS project, no real money) | A separate analysis project and a small Streamlit app: where the live-odds idea started |
| Oct 18 | Better, faster coverage of D3 hockey: phone alerts for Cortland goals, period ends and finals | `~/cortland-tracker`: polls the official live-stats feed, sends ntfy alerts |
| Nov 28 | A tracker that uses the game stream for per-player stats (ice time, possession), built in small pieces | Feed stats, stream download, clock sync, the tagging tool, box-score converter. Automatic jersey-number reading (OCR) was tried and **didn't work**; replaced by a lineup review step |
| Nov 28 | Combine it with my odds idea; usable anywhere; updates itself | The odds model, the phone site on GitHub Pages, auto-publishing, cloud updates (GitHub Actions) |
| Nov 28 | A to-do list worked through one item at a time; add the NCAA bracket | Ratings from every D3 game, SUNYAC standings and bracket, NCAA tournament projection (rules checked against the NCAA's championship manual) |
| Nov 28 | "Why are they estimated to lose against Williams now?" | Explanation: ratings now start from last season |
| Nov 28 | Be able to look into any team; make the app easier to navigate | Team pages for all 79 teams, bottom tab bar |
| Nov 28 | Focus on accuracy instead of features; list everything that affects the prediction score | An honest test: each past game predicted only from earlier games. It showed the earlier 0.697 score was optimistic (honest: 0.749) |
| Dec 1 (first live game, at Williams) | "It seems that we don't account for pauses and it just keeps going" | Clock-stopped detection; found that some schools' clocks count down, others up |
| Dec 1 | Show other games that affect Cortland's odds; hold a finger on the chart to see earlier odds; make the app look better; no zoom or text selection on phones; tenths on the odds | "Tonight around D3", chart scrubbing, redesign, mobile changes |
| Dec 1 | "Odds haven't shifted that much: intended and accurate?" | Tested; the model was right to move slowly; no change |
| Dec 1–2 | Lists of 30 improvements (no new features), then a check-up, repeated until little was left | Two rounds of fixes; accuracy ideas tested and **rejected** (recency weighting, blowout cap, spreading the odds); an independent code review that found real bugs, which were fixed |
| Dec 2 | How does this compare with other apps? Get ready for CS50 | Comparison; this log, CLAUDE.md, README, DESIGN notes |

## Examples (for DESIGN.md)

1. **Rejected:** automatic jersey-number recognition from the video (OCR). It couldn't read numbers
   reliably, so I had Claude replace it with a quick lineup-review step and keep the code for later.
2. **Changed after I tested it:** at the first live game I noticed the app's clock kept running during
   stoppages. That led to the clock-stopped logic and the discovery that schools' clocks count in
   different directions.
3. **Kept, but checked:** when I asked for ways to make the odds more accurate, each idea was tested on
   past seasons first; most were rejected because they didn't help on every season (MODEL.md).

## Changes from here on

| Date | What I asked | What the AI did | Kept / changed / rejected |
|---|---|---|---|
| Dec 2 | Get the project ready for CS50 submission | Wrote CLAUDE.md, this log, the grader README, `tools/make_submission.py`; one-line AI notes at the top of every source file; a fresh copy now falls back to `site/alerts` and runs the bundled alert tests | (fill in) |
