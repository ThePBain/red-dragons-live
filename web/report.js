"use strict";
const S = window.RinkStats;
const $ = (id) => document.getElementById(id);
let data = null;
let selectedId = null;

const qs = new URLSearchParams(location.search);
if (qs.get("player")) $("player").value = qs.get("player");
const player = () => $("player").value.replace(/\D/g, "") || "10";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const secs = (s) => (s < 60 ? `${s.toFixed(1)}s` : S.mmss(s));
const signed = (n) => (n > 0 ? `+${n}` : `${n}`);
const n1 = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1));
const title = (s) => String(s || "").toLowerCase().replace(/(^|[\s.'-])(\p{L})/gu, (m, a, b) => a + b.toUpperCase());
const vs = (g) => (g.box && !g.box.home ? "at" : "vs");
const num = (v) => Number(String(v ?? "0").replace("+", "")) || 0;

async function load() {
  const r = await fetch(`/api/report?player=${player()}`);
  data = await r.json();
  if (data.error) throw new Error(data.error);
  for (const g of data.games) analyse(g);
  history.replaceState(null, "", `?player=${player()}${selectedId ? `&game=${selectedId}` : ""}`);
  render();
}

// Everything per game, computed with the same code the tagger uses.
function analyse(g) {
  g.clock = g.clockmap ? S.makeClock(g.clockmap.samples, g.clockmap.ot_len) : null;
  g.line = g.box?.line || null;
  if (g.tags && g.clock) {
    g.st = S.computeStats(g.tags.shifts, g.feed, g.clock, player());
    g.ps = S.computePossession(g.tags.touches || [], g.tags.shifts, g.feed, g.clock, player());
    g.warnings = g.st.checks.length + g.ps.outside.length + g.ps.shotsNoTouch.length +
      (g.tags.shifts.some((s) => s[1] == null) ? 1 : 0);
  }
  if (g.box) {
    const [us, them] = g.box.score;
    g.result = `${us > them ? "W" : us < them ? "L" : "T"} ${us}–${them}${g.box.ot ? " OT" : ""}`;
  }
  const d = g.date ? new Date(g.date + "T12:00:00") : null;
  g.short = d ? d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) : g.id;
}

function render() {
  const games = data.games;
  const tagged = games.filter((g) => g.st);
  const withLine = games.filter((g) => g.line);
  const name = title(withLine.at(-1)?.line?.Name);
  $("pname").textContent = name || (data.players.length ? `tagged: #${data.players.join(", #")}` : "");
  $("season-title").textContent = `Season · #${player()}${name ? " " + name : ""}`;

  // ---- season tiles ----
  const sum = (arr, f) => arr.reduce((n, g) => n + f(g), 0);
  const per = (arr, f) => (arr.length ? sum(arr, f) / arr.length : null);
  const toi = per(tagged, (g) => g.st.toi);
  const fed = tagged.filter((g) => g.feed);
  const cf = sum(tagged, (g) => g.st.cf), ca = sum(tagged, (g) => g.st.ca);
  const tiles = [
    [`${withLine.length}`, "games on the stat sheet", tagged.length ? `${tagged.length} tagged from video` : "none tagged from video yet"],
    [`${sum(withLine, (g) => num(g.line.Goals))}–${sum(withLine, (g) => num(g.line.Assists))}`, "goals – assists", `${sum(withLine, (g) => num(g.line.Points))} points`],
    [`${sum(withLine, (g) => num(g.line.Shots))}`, "shots on goal", `${sum(withLine, (g) => num(g.line.ShotAttempts))} attempts`],
    [signed(sum(withLine, (g) => num(g.line.PlusMinus))), "+/- (official)", `${sum(withLine, (g) => num(g.line.PenaltyMins))} PIM`],
    [toi == null ? "–" : S.mmss(toi), "ice time / game",
      toi == null ? "tag a game" : !fed.length ? "EV/PP/PK needs a stat sheet" :
        `EV ${S.mmss(per(fed, (g) => g.st.ev))} · PP ${S.mmss(per(fed, (g) => g.st.pp))} · PK ${S.mmss(per(fed, (g) => g.st.pk))}` +
        (fed.length < tagged.length ? ` (${fed.length} game${fed.length > 1 ? "s" : ""} with a sheet)` : "")],
    [tagged.length ? n1(sum(tagged, (g) => g.st.shifts) / tagged.length) : "–", "shifts / game",
      tagged.length ? `avg shift ${S.mmss(sum(tagged, (g) => g.st.toi) / Math.max(1, sum(tagged, (g) => g.st.shifts)))}` : ""],
    [tagged.length ? secs(per(tagged, (g) => g.ps.time)) : "–", "with the puck / game",
      tagged.length ? `${n1(sum(tagged, (g) => g.ps.count) / tagged.length)} touches` : ""],
    [cf + ca ? `${Math.round((100 * cf) / (cf + ca))}%` : "–", "shot attempts ours, while on", cf + ca ? `${cf} for, ${ca} against` : ""],
  ];
  $("tiles").innerHTML = tiles.map(([b, s, i]) => `<div class="tile"><b>${b}</b><small>${s}</small>${i ? `<i>${i}</i>` : ""}</div>`).join("");
  $("season-note").textContent = withLine.length < games.length
    ? "Some games have video but no saved stat sheet (the live feed only keeps the latest game)." : "";

  // ---- charts ----
  barChart($("chart-toi"), games, (g) => g.st?.toi, (v) => S.mmss(v), 60,
    (g) => `${esc(g.short)} ${vs(g)} ${esc(g.opponent)}<br><b>${S.mmss(g.st.toi)}</b> on ${g.st.shifts} shifts · EV ${S.mmss(g.st.ev)} PP ${S.mmss(g.st.pp)} PK ${S.mmss(g.st.pk)}`);
  barChart($("chart-poss"), games, (g) => g.ps?.time, (v) => (v === 0 || v >= 60 ? S.mmss(v) : `${Math.round(v)}s`), 10,
    (g) => `${esc(g.short)} ${vs(g)} ${esc(g.opponent)}<br><b>${secs(g.ps.time)}</b> over ${g.ps.count} touches · ${g.ps.byOutcome.pass} passes, ${g.ps.byOutcome.shot} shots, ${g.ps.byOutcome.lost} lost`);

  // ---- game log ----
  const cols = ["Date", "Opponent", "Result", "TOI", "Shifts", "G", "A", "SOG", "+/-", "On-ice GF–GA", "On-ice SOG ±", "Puck", "Touches", "Check"];
  const na = `<td class="na">–</td>`;
  $("log").innerHTML = `<thead><tr>${cols.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>` +
    [...games].reverse().map((g) => {
      const L = g.line;
      return `<tr data-id="${g.id}" class="${g.id === selectedId ? "sel" : ""}">
        <td>${esc(g.short)}</td><td>${esc(g.opponent)}</td>
        ${g.result ? `<td>${g.result}</td>` : na}
        ${g.st ? `<td>${S.mmss(g.st.toi)}</td><td>${g.st.shifts}</td>` : `${na}${na}`}
        ${L ? `<td>${num(L.Goals)}</td><td>${num(L.Assists)}</td><td>${num(L.Shots)}</td><td>${L.PlusMinus ?? 0}</td>` : na.repeat(4)}
        ${g.st && g.feed ? `<td>${g.st.gf}–${g.st.ga}</td><td>${g.st.sf}–${g.st.sa}</td>` : `${na}${na}`}
        ${g.ps ? `<td>${secs(g.ps.time)}</td><td>${g.ps.count}</td>` : `${na}${na}`}
        <td>${g.warnings ? `⚠ ${g.warnings}` : g.st ? "✓" : `<span class="na">${g.noVideo ? "no video" : "not tagged"}</span>`}</td></tr>`;
    }).join("") + `</tbody>`;
  const want = selectedId || qs.get("game") || tagged.at(-1)?.id || games.at(-1)?.id;
  if (want) showGame(want);
}

// Single-series bar chart; untagged games show as a muted baseline tick.
function barChart(el, games, value, fmt, step, tip) {
  const W = Math.max(280, el.clientWidth), H = 190, padL = 44, padB = 34, padT = 10;
  const vals = games.map(value);
  const max = Math.max(...vals.filter((v) => v != null), 0);
  if (!max) { el.innerHTML = `<p class="note">Tag a game in the shift tagger to see this.</p>`; return; }
  // round the axis up to a friendly step
  const unit = max > 600 ? 300 : max > 120 ? 60 : step;
  const top = Math.ceil(max / unit) * unit;
  const y = (v) => padT + (H - padT - padB) * (1 - v / top);
  const n = games.length, band = (W - padL) / n, bw = Math.min(42, band * 0.6);
  let svg = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img">`;
  for (let k = 0; k <= 4; k++) {
    const v = (top * k) / 4, yy = y(v);
    svg += `<line x1="${padL}" x2="${W}" y1="${yy}" y2="${yy}" stroke="var(--grid)" />
            <text x="${padL - 6}" y="${yy + 4}" text-anchor="end" font-size="11" fill="var(--muted)">${fmt(v)}</text>`;
  }
  games.forEach((g, i) => {
    const cx = padL + band * i + band / 2, v = vals[i];
    if (v != null) {
      const h = Math.max(2, y(0) - y(v)), x0 = cx - bw / 2, r = Math.min(4, h);
      svg += `<path d="M${x0},${y(0)} V${y(v) + r} Q${x0},${y(v)} ${x0 + r},${y(v)} H${x0 + bw - r} Q${x0 + bw},${y(v)} ${x0 + bw},${y(v) + r} V${y(0)} Z" fill="var(--red)"/>`;
    } else {
      svg += `<line x1="${cx - 6}" x2="${cx + 6}" y1="${y(0) - 1}" y2="${y(0) - 1}" stroke="var(--muted)" stroke-width="2"/>`;
    }
    svg += `<text x="${cx}" y="${H - padB + 16}" text-anchor="middle" font-size="11" fill="var(--dim)">${esc(g.short)}</text>
            <rect x="${cx - band / 2}" y="${padT}" width="${band}" height="${H - padT - padB + 22}" fill="transparent" data-i="${i}" style="cursor:pointer"/>`;
  });
  svg += `</svg><div class="tip"></div>`;
  el.innerHTML = svg;
  const tipEl = el.querySelector(".tip");
  el.querySelectorAll("rect[data-i]").forEach((r) => {
    const g = games[Number(r.dataset.i)];
    r.addEventListener("mouseenter", () => {
      tipEl.innerHTML = vals[r.dataset.i] != null ? tip(g) : `${esc(g.short)} ${vs(g)} ${esc(g.opponent)}<br>${g.noVideo ? "no Cortland replay (away)" : "not tagged yet"}`;
      const box = r.getBoundingClientRect(), host = el.getBoundingClientRect();
      tipEl.style.left = `${box.left - host.left + box.width / 2}px`;
      tipEl.style.top = `${Math.max(0, (vals[r.dataset.i] != null ? y(vals[r.dataset.i]) : y(0)) * (host.height / H) - 6)}px`;
      tipEl.classList.add("show");
    });
    r.addEventListener("mouseleave", () => tipEl.classList.remove("show"));
    r.addEventListener("click", () => showGame(g.id, true));
  });
}

// ---- one game ----
function showGame(id, scroll) {
  const g = data.games.find((x) => x.id === id);
  if (!g) return;
  selectedId = id;
  history.replaceState(null, "", `?player=${player()}&game=${id}`);
  document.querySelectorAll("#log tbody tr").forEach((tr) => tr.classList.toggle("sel", tr.dataset.id === id));
  const el = $("detail");
  el.hidden = false;
  const L = g.line, st = g.st, ps = g.ps;
  const tagLink = `/?game=${g.id}&player=${player()}`;
  let html = `<div class="detail-head"><h3>${esc(g.short)} ${vs(g)} ${esc(g.opponent)}${g.result ? ` · ${g.result}` : ""}</h3>
    ${g.noVideo ? `<span class="note">No Cortland replay (away game): official sheet only</span>` : `<a href="${tagLink}">${st ? "Edit tags" : "Tag this game"} in the shift tagger →</a>`}</div>`;
  if (st) html += `<div class="chart" id="shiftchart"></div>
    <div class="legend"><span style="--c:var(--red)">Her shift</span><span style="--c:var(--amber)">Puck touch</span>
    <span class="tri" style="--c:var(--for)">Goal for</span><span class="tri" style="--c:var(--against)">Goal against</span></div>`;
  html += `<div class="cols">`;
  if (L) html += `<div><h2>Official stat sheet</h2><table class="kv">
      <tr><td>Goals / assists</td><td>${num(L.Goals)} / ${num(L.Assists)}</td></tr>
      <tr><td>Shots on goal / attempts</td><td>${num(L.Shots)} / ${num(L.ShotAttempts)}</td></tr>
      <tr><td>+/-</td><td>${L.PlusMinus ?? 0}</td></tr>
      <tr><td>Blocks</td><td>${num(L.BlockShot)}</td></tr>
      <tr><td>Faceoffs</td><td>${num(L.FaceoffWon)}–${num(L.FaceoffLost)}</td></tr>
      <tr><td>Penalty minutes</td><td>${num(L.PenaltyMins)}</td></tr></table></div>`;
  else html += `<div><h2>Official stat sheet</h2><p class="note">Not saved for this game.</p></div>`;
  if (st) html += `<div><h2>Ice time</h2><table class="kv">
      <tr><td>Total</td><td>${S.mmss(st.toi)}</td></tr>
      ${g.clock.periods.map((p) => `<tr><td>${S.periodName(p)} period</td><td>${S.mmss(st.byPeriod[p] || 0)}</td></tr>`).join("")}
      ${g.feed ? `<tr><td>Even / PP / PK</td><td>${S.mmss(st.ev)} / ${S.mmss(st.pp)} / ${S.mmss(st.pk)}</td></tr>` : ""}
      <tr><td>Shifts</td><td>${st.shifts} · avg ${S.mmss(st.avg)} · longest ${S.mmss(st.longest)}</td></tr></table></div>`;
  if (st && g.feed) html += `<div><h2>While she's on the ice</h2><table class="kv">
      <tr><td>Goals for–against</td><td>${st.gf}–${st.ga}</td></tr>
      <tr><td>Shots on goal for–against</td><td>${st.sf}–${st.sa}</td></tr>
      <tr><td>Shot attempts for–against</td><td>${st.cf}–${st.ca}</td></tr>
      <tr><td>Attempt share</td><td>${st.cf + st.ca ? Math.round((100 * st.cf) / (st.cf + st.ca)) + "%" : "–"}</td></tr></table></div>`;
  if (ps) html += `<div><h2>Puck possession</h2><table class="kv">
      <tr><td>Time with the puck</td><td>${secs(ps.time)}</td></tr>
      <tr><td>Touches</td><td>${ps.count} · avg ${ps.avg.toFixed(1)}s</td></tr>
      <tr><td>Pass / shot / lost / dump</td><td>${ps.byOutcome.pass} / ${ps.byOutcome.shot} / ${ps.byOutcome.lost} / ${ps.byOutcome.dump}</td></tr>
      ${ps.byOutcome.none ? `<tr><td>Not labelled</td><td>${ps.byOutcome.none}</td></tr>` : ""}</table></div>`;
  html += `</div>`;
  if (g.warnings) html += `<p class="warn">⚠ ${g.warnings} thing${g.warnings > 1 ? "s" : ""} to double-check in the tagger (tags vs. the official sheet). <a href="${tagLink}">Open</a></p>`;
  const recap = recapText(g);
  if (recap) html += `<div class="recap"><p id="recap">${esc(recap)}</p><button id="copy">Copy</button></div>`;
  el.innerHTML = html;
  if (st) shiftChart($("shiftchart"), g);
  if (recap) $("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(recap); $("copy").textContent = "Copied"; } catch { $("copy").textContent = "Select & copy"; }
  };
  // (no glide for anyone who has asked the phone to reduce motion: a scroll started here ignores the CSS rule)
  if (scroll) el.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

function recapText(g) {
  const L = g.line, st = g.st, ps = g.ps;
  if (!L && !st) return "";
  const first = L?.Name ? title(L.Name) : `#${player()}`;
  const parts = [`${first} ${vs(g)} ${g.opponent}${g.result ? ` (${g.result})` : ""}:`];
  if (st) parts.push(`${S.mmss(st.toi)} TOI on ${st.shifts} shifts (avg ${S.mmss(st.avg)})` +
    (st.pk > 30 ? `, ${S.mmss(st.pk)} on the PK` : "") + (st.pp > 30 ? `, ${S.mmss(st.pp)} on the PP` : "") + ".");
  if (L) {
    const g_ = num(L.Goals), a = num(L.Assists);
    parts.push(`${g_ || a ? `${g_}G ${a}A, ` : ""}${num(L.Shots)} SOG (${num(L.ShotAttempts)} attempt${num(L.ShotAttempts) === 1 ? "" : "s"}), +/- ${L.PlusMinus ?? 0}.`);
  }
  if (st && g.feed) parts.push(`On ice for ${st.sf} shots on goal for, ${st.sa} against.`);
  if (ps && ps.count) parts.push(`With the puck ${secs(ps.time)} over ${ps.count} touches: ${ps.byOutcome.pass} passes, ${ps.byOutcome.shot} shots, ${ps.byOutcome.lost} lost.`);
  return parts.join(" ");
}

// Shift chart: one strip per period, game clock left (20:00) to right (0:00).
function shiftChart(el, g) {
  const periods = g.clock.periods, W = Math.max(300, el.clientWidth), rowH = 30, gap = 14, padL = 34, padT = 16;
  const H = padT + periods.length * (rowH + gap) + 4;
  const x = (p, elapsed) => padL + ((W - padL - 4) * elapsed) / g.clock.len(p);
  const rowY = (k) => padT + k * (rowH + gap);
  let svg = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="Shift chart">`;
  [0, 5, 10, 15, 20].forEach((m) => {
    const xx = padL + ((W - padL - 4) * m) / 20;
    svg += `<text x="${xx}" y="10" text-anchor="middle" font-size="10" fill="var(--muted)">${20 - m}:00</text>`;
  });
  const marks = [];
  periods.forEach((p, k) => {
    const y0 = rowY(k), start = g.clock.start(p);
    svg += `<rect x="${padL}" y="${y0}" width="${W - padL - 4}" height="${rowH}" rx="4" fill="var(--panel2)"/>
            <text x="0" y="${y0 + rowH / 2 + 4}" font-size="11" fill="var(--dim)">${S.periodName(p)}</text>`;
    // shifts (split at period edges via absolute time)
    g.st.rows.forEach((r, i) => {
      const a = Math.max(r.a0, start), b = Math.min(r.a1, start + g.clock.len(p));
      if (b <= a) return;
      const x0 = x(p, a - start), w = Math.max(2, x(p, b - start) - x0 - 2);
      svg += `<rect x="${x0 + 1}" y="${y0 + 6}" width="${w}" height="${rowH - 12}" rx="3" fill="var(--red)"/>`;
      marks.push({ x0, x1: x0 + w, y0, y1: y0 + rowH, html: `Shift ${i + 1}: ${S.periodName(p)} ${S.mmss(g.clock.len(p) - (a - start))} → ${S.mmss(g.clock.len(p) - (b - start))}<br><b>${S.mmss(r.toi)}</b>` });
    });
    // touches
    for (const t of g.ps.rows) {
      const gt = g.clock.gameTime(t.a);
      if (!gt || gt.period !== p) continue;
      const xx = x(p, gt.elapsed);
      svg += `<rect x="${xx - 1}" y="${y0 + 1}" width="2" height="5" fill="var(--amber)"/>`;
    }
    // goals
    if (g.feed) for (const e of g.feed.events) {
      if (e.type !== "Goal" || e.period !== p) continue;
      const xx = x(p, e.elapsed), col = e.team === "us" ? "var(--for)" : "var(--against)";
      svg += `<path d="M${xx - 5},${y0 - 7} L${xx + 5},${y0 - 7} L${xx},${y0 + 1} Z" fill="${col}"/>`;
      marks.push({ x0: xx - 7, x1: xx + 7, y0: y0 - 10, y1: y0 + 3, html: `${e.team === "us" ? "Goal for" : "Goal against"} · ${S.periodName(p)} ${S.mmss(g.clock.len(p) - e.elapsed)}<br>${esc(e.text.split(";")[0])}` });
    }
  });
  svg += `</svg><div class="tip"></div>`;
  el.innerHTML = svg;
  const tipEl = el.querySelector(".tip"), svgEl = el.querySelector("svg");
  svgEl.addEventListener("mousemove", (ev) => {
    const box = svgEl.getBoundingClientRect(), sx = W / box.width;
    const mx = (ev.clientX - box.left) * sx, my = (ev.clientY - box.top) * sx;
    const m = marks.filter((k) => mx >= k.x0 - 3 && mx <= k.x1 + 3 && my >= k.y0 && my <= k.y1).at(-1);
    if (!m) return tipEl.classList.remove("show");
    tipEl.innerHTML = m.html;
    tipEl.style.left = `${(m.x0 + m.x1) / 2 / sx}px`;
    tipEl.style.top = `${m.y0 / sx - 4}px`;
    tipEl.classList.add("show");
  });
  svgEl.addEventListener("mouseleave", () => tipEl.classList.remove("show"));
}

$("log").addEventListener("click", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) showGame(tr.dataset.id, true); });
$("player").addEventListener("change", () => { selectedId = null; load(); });
window.addEventListener("resize", () => data && render());
load().catch((e) => { $("tiles").innerHTML = `<p class="note">Couldn't load: ${esc(e.message)}. Is server.py running?</p>`; });
