"use strict";
// The More tab: the model's record, past-season tests, and the ratings.
// Loaded after app.js (its helpers and shared state); every script on the page shares the same names.

// ---------- scorecard: how the opening win chances have held up ----------
// Two records, each saying what it covers. Every team's games: the league's track record (S.track_record), one
// total over every game whose win chances were logged before it was played (no per-team split); a league-wide
// percentage on a handful of games says nothing, so under LEAGUE_MIN logged games it isn't shown. One team's
// games, graded one by one: grading a game needs the chances the model gave before it, and those are kept only
// for the build team's games (season.json preThen). A phone whose main team is the build team gets that list
// first, as the page always had it; anyone else gets every team's record first and the one-team list folded,
// named for what it is.
const LEAGUE_MIN = 20;
const pctOf = (ll) => Math.round(Math.exp(-ll) * 100);      // an average log loss as "the chance it gave"
const leagueEnough = (TR) => !!(TR && whole(TR.games) >= LEAGUE_MIN);
const tooFew = (TR) => `Too few games logged yet for league-wide numbers (${whole(TR && TR.games)} so far; they're shown from ${LEAGUE_MIN}).`;
function leagueRecord(TR, withFavorites = true) {
  if (!leagueEnough(TR)) return "";
  const n = whole(TR.games);
  return `<div class="stat"><b>${pctOf(TR.log_loss)}%</b><small>average chance the win chances gave what actually happened, all ${n} league games logged before they were played${TR.baseline != null ? ` (league-average chances: ${pctOf(TR.baseline)}%)` : ""}</small></div>
    ${withFavorites && TR.favorite_won != null ? `<div class="stat"><b>${Math.round(TR.favorite_won * 100)}%</b><small>favorites that won, all teams (a tie counts as a miss)</small></div>` : ""}`;
}
// the build team's graded games: {stats (its three numbers), rows (newest first), n}; null when none yet
function gradedGames() {
  const done = S.games.filter((g) => g.final && g.preThen);
  if (!done.length) return null;
  // the bar to beat: league-average chances (last season's home win / tie / away win shares), from the team's side
  const bp = (S.track_record && S.track_record.base_p) || null;
  const baseFor = (g) => !bp ? null : g.venue === "home" ? bp : g.venue === "away" ? [bp[2], bp[1], bp[0]]
    : [(bp[0] + bp[2]) / 2, bp[1], (bp[0] + bp[2]) / 2];
  let ll = 0, base = 0, favWins = 0, favGames = 0;
  const rows = done.map((g) => {
    const p = pregameThen(g), f = g.final;
    const res = f.us > f.them ? 0 : f.us < f.them ? 2 : 1;
    ll -= Math.log(Math.max(1e-6, p[res]));
    if (bp) base -= Math.log(baseFor(g)[res]);
    const fav = p[0] >= p[2] ? 0 : 2;
    if (Math.max(p[0], p[2]) >= 0.55) { favGames++; if (res === fav) favWins++; }
    const called = res === fav;
    return `<div class="game"><span class="d">${esc(dateTxt(g.date, { month: "short", day: "numeric" }))}</span>
      <span class="o">${vs(g)} ${esc(g.opponent)}<small>said ${esc(persp.name)} ${pct(p[0])}, ${esc(g.preThenSource || "")}</small></span>
      <span class="r ${resCls(f)}">${resultTxt(f)}<small>${called ? "called it" : "upset"}</small></span></div>`;
  });
  const n = done.length;
  return { n, rows: rows.reverse().join(""), stats: `<div class="stat"><b>${favWins}/${favGames}</b><small>favorites (55%+) that won</small></div>
      <div class="stat"><b>${Math.round(Math.exp(-ll / n) * 100)}%</b><small>chance the win chances gave what actually happened, on average${bp ? ` (league-average chances: ${Math.round(Math.exp(-base / n) * 100)}%)` : ""}</small></div>` };
}
const gradedNote = () => `${esc(persp.name)}'s games, each graded on the win chances the model gave before it was played: the ones actually published, or, for games before the site existed, rebuilt from only the games played before that date.`;
function renderScorecard() {
  const el = $("#scorecard");
  const v = viewId(), TR = S.track_record && S.track_record.games ? S.track_record : null;
  const head = (meta) => `<div class="between"><h2>How the win chances have done</h2>${meta ? `<span class="meta">${meta}</span>` : ""}</div>`;
  const G = gradedGames();
  if (v && v === focusId()) {                // the build team's own phone: its games first, as the page always had them
    if (!G) { el.innerHTML = `${head("")}<p class="empty">Graded after each game.</p>`; return; }
    el.innerHTML = `${head(`${esc(persp.name)} · ${G.n} game${G.n > 1 ? "s" : ""}`)}
      <div class="stats3">${G.stats}${leagueRecord(TR, false)}</div>
      ${TR && !leagueEnough(TR) ? `<p class="meta">${tooFew(TR)}</p>` : ""}
      <div class="games">${G.rows}</div>
      <p class="note">${gradedNote()}${leagueEnough(TR) ? " The league-wide numbers count every team's games." : ""}</p>`;
    return;
  }
  // anyone else: every team's games first, then the one team graded game by game, said plainly
  const n = TR ? whole(TR.games) : 0;
  const since = TR && /^\d{4}-\d{2}-\d{2}$/.test(TR.since || "") ? ` since ${esc(dateTxt(TR.since, { month: "short", day: "numeric", year: "numeric" }))}` : "";
  const own = v ? ` so ${esc(nameOf(v))}'s own games aren't graded here yet` : "";
  const league = !TR ? `<p class="empty">Graded after each game.</p>`
    : leagueEnough(TR) ? `<div class="stats3">${leagueRecord(TR)}</div>` : `<p class="empty">${tooFew(TR)}</p>`;
  el.innerHTML = `${head(TR ? `${n} game${n === 1 ? "" : "s"} · all teams` : "")}
    ${league}
    <p class="note">Every team's games count here: the win chances published before each game${since}, graded once it's been played.</p>
    ${G ? `<details class="how"><summary>One team graded game by game: ${esc(persp.name)}, ${G.n} game${G.n > 1 ? "s" : ""}</summary>
      <div class="stats3">${G.stats}</div><div class="games">${G.rows}</div>
      <p class="note">${gradedNote()} Game-by-game grades are kept only for ${esc(persp.name)}'s games so far${own ? "," + own : ""}.</p></details>`
      : v ? `<p class="note">Game-by-game grades aren't kept for ${esc(nameOf(v))}'s games yet.</p>` : ""}`;
}

// ---------- the honest tests on past seasons: every league game predicted only from games before it ----------
function renderTested() {
  const el = $("#tested"), T = S.tested;
  if (!el) return;
  if (!T || !T.calibration) { el.remove(); return; }
  const chance = (ll) => Math.round(Math.exp(-ll) * 100);
  const W = 330, H = 300, L = 58, B = 40, R = 14, Tp = 10;
  const sx = (v) => L + v * (W - L - R), sy = (v) => H - B - v * (H - B - Tp);
  const maxN = Math.max(...T.calibration.map((c) => c.n));
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const grid = ticks.map((t) => `<line x1="${sx(0)}" x2="${sx(1)}" y1="${sy(t)}" y2="${sy(t)}" stroke="var(--line)" stroke-width="1"/>
    <text x="${L - 6}" y="${sy(t) + 4}" text-anchor="end" fill="var(--muted)" font-size="11">${t * 100}%</text>
    <text x="${sx(t)}" y="${H - B + 16}" text-anchor="middle" fill="var(--muted)" font-size="11">${t * 100}%</text>`).join("");
  const dots = T.calibration.map((c) => `<circle cx="${sx(c.predicted).toFixed(1)}" cy="${sy(c.actual).toFixed(1)}" r="${(4 + 6 * Math.sqrt(c.n / maxN)).toFixed(1)}"
    fill="var(--accent)" stroke="var(--panel)" stroke-width="2"><title>Win chance of ${Math.round(c.predicted * 100)}% on average: it happened ${Math.round(c.actual * 100)}% of the time (${c.n} chances)</title></circle>`).join("");
  const nc = T.ncaa && T.ncaa[0], first = nc && nc.dates[0];
  const seasons = T.seasons.length;
  el.innerHTML = `<div class="between"><h2>Tested on past seasons</h2><span class="meta">${T.games.toLocaleString()} games · ${seasons} season${seasons > 1 ? "s" : ""}</span></div>
    <div class="stats3">
      <div class="stat"><b>${chance(T.log_loss)}%</b><small>average chance the opening win chances gave what happened after 60 minutes (no ratings: ${chance(T.no_ratings)}%)</small></div>
      ${T.puck_drop ? `<div class="stat"><b>${chance(T.puck_drop.log_loss)}%</b><small>same for the published win chances, overtime included, ${T.puck_drop.games.toLocaleString()} games (league-average chances: ${chance(T.puck_drop.league_average)}%)</small></div>` : ""}
      ${first ? `<div class="stat"><b>${first.in_field} of 13</b><small>of the real NCAA field were among the 13 likeliest on ${esc(dateTxt(first.cut, { month: "short", day: "numeric" }))}, ${esc(nc.season)}</small></div>` : ""}
    </div>
    <svg class="relchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Win chances against how often it happened, ${T.games} past games: ${T.calibration.map((c) => `${Math.round(c.predicted * 100)}% happened ${Math.round(c.actual * 100)}%`).join(", ")}">
      ${grid}
      <line x1="${sx(0)}" y1="${sy(0)}" x2="${sx(1)}" y2="${sy(1)}" stroke="var(--tie)" stroke-width="1.5" stroke-dasharray="4 4"/>
      ${dots}
      <text x="${(L + W - R) / 2}" y="${H - 6}" text-anchor="middle" fill="var(--muted)" font-size="12">Win chance the model gave</text>
      <text transform="translate(12 ${(Tp + H - B) / 2}) rotate(-90)" text-anchor="middle" fill="var(--muted)" font-size="12">How often it happened</text>
    </svg>
    <p class="note">Each dot is a band of win chances (each team's chance to win in 60 minutes); bigger dots, more games. On the dashed line the chances meant what they said. Underdogs given 10–20% won ${Math.round(T.calibration[1].actual * 100)}% of the time, a little less than the chances said; correcting that was tested and made one season worse, so it's left alone.</p>
    <details class="how"><summary>As a table</summary><div class="tbl"><table><thead><tr><th scope="col">Win chance</th><th scope="col">How many</th><th scope="col">Average</th><th scope="col">Happened</th></tr></thead><tbody>
      ${T.calibration.map((c) => `<tr><td>${esc(c.range)}</td><td>${c.n}</td><td>${Math.round(c.predicted * 100)}%</td><td>${Math.round(c.actual * 100)}%</td></tr>`).join("")}</tbody></table></div></details>`;
}

// ---------- ratings ----------
// Every team with 3+ games, plus the perspective team and the teams you follow (and, for the build team, its
// opponents). With a perspective team, its own line comes first; with none, the table alone, league-wide.
function renderRatings() {
  const el = $("#ratings");
  const R = S.ratings, v = viewId(), own = !!v && v === focusId();
  const opps = new Set(own ? S.games.map((g) => g.team) : []);
  const rows = Object.entries(R.teams).filter(([t, r]) => r.gp >= 3 || opps.has(t) || isFollowed(t))
    .sort((a, b) => (b[1].gf60 - b[1].ga60) - (a[1].gf60 - a[1].ga60));
  const vt = v ? viewTeam() : null, mineR = vt && R.teams[vt];
  const rank = mineR ? rows.findIndex(([t]) => t === vt) + 1 : 0;
  const mineLine = mineR ? `<div class="stats3">
      <div class="stat"><b>${signed(+(mineR.gf60 - mineR.ga60).toFixed(2))}</b><small>${esc(disp(vt))}'s net goals per 60${rank ? `, ${ordinal(rank)} of ${rows.length} teams` : ""}</small></div>
      <div class="stat"><b>${mineR.gf60.toFixed(2)}</b><small>goals for per 60</small></div>
      <div class="stat"><b>${mineR.ga60.toFixed(2)}</b><small>goals against per 60</small></div>
    </div>` : "";
  // this season's score for the one setting the published chances use (fixed in advance), never the best of several after the fact
  const bt = R.backtest, mine = bt.by_weight[R.blend_goal_weight] ?? bt.by_weight[String(R.blend_goal_weight)];
  el.innerHTML = `<div class="between"><h2>Team ratings</h2><span class="meta">${R.games} games · updated ${esc(dateTxt(R.updated, { month: "short", day: "numeric" }))}</span></div>
    ${mineLine}
    <div class="tbl"><table><thead><tr><th scope="col">Team</th><th scope="col">Record</th><th scope="col">Goals for /60</th><th scope="col">against /60</th><th scope="col">Net</th></tr></thead><tbody>
    ${rows.map(([t, r]) => `<tr class="${followClass(t)}"><td>${tlink(t)}${followMark(t)}</td><td>${esc(r.record)}</td><td>${r.gf60.toFixed(2)}</td><td>${r.ga60.toFixed(2)}</td><td>${signed(+(r.gf60 - r.ga60).toFixed(2))}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note">How many goals each team would score and allow in a game against an average team on neutral ice, from this season's box scores and last season's results.</p>
    ${bt.validation ? `<p class="note">Tested honestly on all ${bt.validation.games} games of last season, each predicted using only the games before it: the win chances gave the real result ${Math.round(Math.exp(-bt.validation.log_loss) * 100)}% on average, against ${Math.round(Math.exp(-bt.validation.no_ratings) * 100)}% with no ratings, and the favored team won in regulation ${Math.round(bt.validation.favorite_wins * 100)}% of the time (ties count as misses). ${mine != null ? `This season so far, with the same fixed settings: ${Math.round(Math.exp(-mine) * 100)}% on ${bt.games} games (no ratings: ${Math.round(Math.exp(-bt.no_ratings) * 100)}%).` : ""} (In model-speak: log loss ${bt.validation.log_loss.toFixed(3)}.)</p>` : ""}`;
}

function modelNote() {
  const R = S.ratings;
  const carry = R.prior_scale && (R.prior_scale[0] || R.prior_scale[1]);
  return `<p class="note" style="margin-top:6px">Before a game, each team gets a scoring rate: how many goals it would be expected to score against this opponent. It comes from ${carry ? "last season's results, updated by" : ""} every game of this season (goals and shots, from the box scores), plus a little for home ice. From the two rates, the model works out how likely each final score is, and so the chance of a win, a tie or a loss.</p>
    <p class="note">During a game, the same calculation runs on the time that's left, starting from the current score. The rates move with what's happening: a team out-shooting what was expected is pressing and scores more often; a power play, a 5-on-3 or a pulled goalie changes both teams' rates while it lasts. Regular-season games tied after 60 minutes play 5 minutes of 3-on-3 and can end in a tie; playoff overtime goes until someone scores.</p>
    <p class="note">The numbers behind it, for the curious: ${Math.round((1 - R.blend_goal_weight) * 100)}% of each rating from shots (at the ${(R.shooting_pct * 100).toFixed(1)}% average shooting rate) and ${Math.round(R.blend_goal_weight * 100)}% from goals; home ice ×${R.home_goal_factor.toFixed(2)} goals; power play ×2.2 for and ×0.3 against (×3.6 on a 5-on-3); pulled goalie ×2.5 for the attacking team and ×2 against; the team leading in the 3rd ×1.1. Every setting was chosen by how well it predicted real games it hadn't seen: the pregame win chances on all 942 games of last season, and the live win chances every 2 minutes through 941 of last season's games, where they beat chances that use only the score and the clock.</p>
    <p class="note">How exact: every chance is shown in whole points. The bigger uncertainty isn't arithmetic but the teams themselves: ratings built from a dozen or so games could be off by enough to move a game's win chances several points either way. Season, conference and NCAA chances come from ${(S.ncaa && S.ncaa.sims || 6000).toLocaleString()} simulated seasons, which adds about a point of noise on top.</p>
    <p class="note">These are a model's estimates for following the season, not predictions to bet on: hockey is random, and a 70% favorite loses 3 times in 10. Data: each school's official live stats and box scores (Sidearm Stats), schedules from the schools' athletics sites, and NCAA.com's scoreboard for games those don't have. An independent project: not affiliated with any school, conference or the NCAA.</p>`;
}

// ---------- settings (#more/settings): appearance, your teams on another phone, goal alerts ----------
// Appearance writes store.js's "theme" and look.js puts it on the page at once (and before the first paint on
// every later visit). The link with your teams is store.js's handoff code (#import=…), the same one the old
// address's move banner uses; opening it elsewhere adds these teams there, once. On this phone it would change
// nothing, so it's shown to copy or share, not as a link to tap.
const THEME_OPTS = [["system", "Same as this phone"], ["light", "Light"], ["dark", "Dark"]];
function renderSettings() {
  const el = $("#settings");
  if (!el) return;
  const cur = (ST.theme && ST.theme()) || "system";
  const f = ST.follows();
  const link = `${location.origin}${location.pathname}#import=${encodeURIComponent(ST.exportCode ? ST.exportCode() : "1")}`;
  el.innerHTML = `<h2>Settings</h2>
    <h3 id="appearh">Appearance</h3>
    <div class="chips" role="radiogroup" aria-labelledby="appearh">${THEME_OPTS.map(([k, label]) =>
      `<button type="button" role="radio" data-theme-pick="${k}" aria-checked="${k === cur}" class="${k === cur ? "on" : ""}" tabindex="${k === cur ? 0 : -1}">${esc(label)}</button>`).join("")}</div>
    <h3>Your teams</h3>
    <p class="meta">${f.length ? `${f.map((id) => esc(nameOf(id))).join(", ")}. The first is your main team: the app takes its side.` : "You don't follow any teams yet."}</p>
    <div class="row"><button type="button" class="followbtn" data-picker aria-haspopup="dialog">${f.length ? "Edit teams" : "Choose teams"}</button></div>
    ${f.length ? `<h3>On another phone</h3>
    <p class="meta">Open this link on another phone or browser to follow the same teams there. Teams already followed there stay.</p>
    <p class="meta" id="teamlink" style="overflow-wrap:anywhere;user-select:all">${esc(link)}</p>
    <div class="row"><button type="button" class="sm" id="copylink">Copy link</button>${navigator.share ? ` <button type="button" class="sm" id="sharelink">Share link</button>` : ""}</div>
    <p class="meta" id="copied" role="status"></p>` : ""}
    <h3>Goal alerts</h3>
    <p class="meta">${esc(alertsStatus())}</p>
    <a class="more" href="#alerts">Goal alerts and adding the app to your home screen</a>`;
  const pick = (k, focus) => {
    if (ST.setTheme) ST.setTheme(k);
    if (window.RinkLook) window.RinkLook.applyTheme(k);
    el.querySelectorAll("[data-theme-pick]").forEach((b) => {
      const on = b.dataset.themePick === k;
      b.setAttribute("aria-checked", String(on)); b.classList.toggle("on", on); b.tabIndex = on ? 0 : -1;
      if (on && focus) b.focus();
    });
    announce(`Appearance: ${(THEME_OPTS.find((o) => o[0] === k) || [])[1] || ""}.`);
  };
  el.querySelectorAll("[data-theme-pick]").forEach((b) => {
    b.onclick = () => pick(b.dataset.themePick, false);
    b.onkeydown = (e) => {                       // a radio group: the arrow keys move the choice
      const i = THEME_OPTS.findIndex((o) => o[0] === b.dataset.themePick);
      const d = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
      if (!d) return;
      e.preventDefault();
      pick(THEME_OPTS[(i + d + THEME_OPTS.length) % THEME_OPTS.length][0], true);
    };
  });
  const copy = el.querySelector("#copylink");
  if (copy) copy.onclick = async () => {
    const out = el.querySelector("#copied");
    try { await navigator.clipboard.writeText(link); if (out) out.textContent = "Copied. Paste it on the other phone."; }
    catch (e) { if (out) out.textContent = "Couldn't copy here. Press and hold the link above to copy it."; }
  };
  const share = el.querySelector("#sharelink");
  if (share) share.onclick = () => { navigator.share({ title: SITE, url: link }).catch(() => {}); };
}
