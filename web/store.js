// Per-user state in the browser: one small object (window.Store) so key names, versioning and the
// move from the old rdl-* keys live in one place (docs/data-contracts.md, section 8).
// Loaded in <head> right after look.js. A classic script; node tests require() it (test_store.js).
//
// Keys are "st:v1:<key>" with JSON values. Nothing here ever throws: when storage is blocked, full
// or holds bad JSON, reads give the fallback and writes are kept in memory for this page load
// (set() then returns false, so a caller can tell the value won't survive a reload).
//
// Migration (Store.migrate(), run once at load) COPIES the old rdl-* values and never deletes them,
// so the published app and a rollback still read them. Raw keys it never touches: rdl-look (look.js),
// rdl-tried-v, rdl-tried-boot, rdl-from-today and rdl-focus-search (sessionStorage), rdl-score-* (scorer),
// rdl-version (a meta tag).
// Any other rdl-* key in localStorage (rdl-look alone doesn't count) marks a legacy visitor.
//
// The legacy team: the old app was about one team only. Its id is not written in this file (the
// leak lint keeps team names out of the code); it comes from <meta name="legacy-team" content="<id>">
// in the page, stamped at build time, or from Store.adoptLegacy(id). Until it is known, a legacy
// visitor's follows are not set and the copied rdl-player waits under "legacy:player"; the marker
// remembers "legacy: true", and the team-dependent part runs on the first load (or adoptLegacy call)
// that knows the id: follows = [id] if no follows are stored yet.
//
// The player key: the doc's target is player:<team>:<season>, but the season (season.json) is not
// known when this runs in <head>. So rdl-player is copied to "legacy:player" and
// Store.player(<legacy team>, season) moves it to "player:<team>:<season>" the first time the app
// asks with a season.
//
// Rollback: if the old app runs again after the move, it writes rdl-tab / rdl-player again. The
// marker "st:v1:migrated" remembers the rdl-tab and rdl-player values last copied; on every load a
// value that differs from that is copied again (overwriting), because it is the user's latest
// choice. Other keys (sub, tip, follows) are only copied on the first migration.
(function (root) {
  "use strict";
  const PREFIX = "st:v1:";
  const ID = /^[a-z0-9][a-z0-9-]*$/;    // a team id; an unfilled build placeholder doesn't match
  const mem = Object.create(null);      // writes that storage refused, keyed by the full key
  const gone = Object.create(null);     // removes that storage refused

  function ls() {
    try { const s = root.localStorage; return s && typeof s.getItem === "function" ? s : null; } catch (e) { return null; }
  }
  function rawGet(full) {
    if (full in mem) return mem[full];
    if (full in gone) return null;
    const s = ls();
    if (!s) return null;
    try { const v = s.getItem(full); return v == null ? null : String(v); } catch (e) { return null; }
  }
  function rawSet(full, text) {
    delete gone[full];
    const s = ls();
    if (s) {
      try { s.setItem(full, text); delete mem[full]; return true; } catch (e) { /* full or blocked */ }
    }
    mem[full] = text;
    return false;
  }
  function rawRemove(full) {
    delete mem[full];
    const s = ls();
    if (s) {
      try { s.removeItem(full); delete gone[full]; return; } catch (e) { /* blocked */ }
    }
    gone[full] = true;
  }
  function rawKeys() {
    const out = [], s = ls();
    if (!s) return out;
    try { const n = s.length; for (let i = 0; i < n; i++) { const k = s.key(i); if (k != null) out.push(String(k)); } } catch (e) { /* blocked */ }
    return out;
  }
  function legacyRead(k) {                // an rdl-* value, read only (never written or removed here)
    const s = ls();
    if (!s) return null;
    try { const v = s.getItem(k); return v == null ? null : String(v); } catch (e) { return null; }
  }

  // ---- the core: get / set / remove ----
  function get(key, fallback) {
    const text = rawGet(PREFIX + key);
    if (text == null) return fallback;
    try { const v = JSON.parse(text); return v === undefined ? fallback : v; } catch (e) { return fallback; }
  }
  function set(key, value) {
    let text;
    try { text = JSON.stringify(value); } catch (e) { return false; }
    if (text === undefined) { remove(key); return true; }
    return rawSet(PREFIX + key, text);
  }
  function remove(key) { rawRemove(PREFIX + key); }
  function has(key) { return rawGet(PREFIX + key) != null; }

  // ---- teams the user follows (ids, in the order they chose; the first is their main team) ----
  // only real team ids (the ID pattern: lower case, digits, hyphens), once each; anything else is dropped
  function clean(list) {
    const out = [];
    if (Array.isArray(list)) for (const x of list) if (typeof x === "string" && ID.test(x) && out.indexOf(x) < 0) out.push(x);
    return out;
  }
  function follows() { return clean(get("follows", [])); }
  function setFollows(list) { return set("follows", clean(list)); }
  function isFollowing(id) { return follows().indexOf(id) >= 0; }
  function follow(id) {
    if (typeof id !== "string" || !ID.test(id)) return false;
    const f = follows();
    if (f.indexOf(id) >= 0) return true;
    f.push(id);
    return set("follows", f);
  }
  function unfollow(id) {
    const f = follows(), i = f.indexOf(id);
    if (i < 0) return true;
    f.splice(i, 1);
    return set("follows", f);
  }

  // ---- whose side the app takes: a team id, or null for neutral; unset -> follows[0] or null ----
  const UNSET = {};
  function persp() {
    const p = get("persp", UNSET);
    if (p === UNSET) return follows()[0] || null;
    return typeof p === "string" && p ? p : null;
  }
  function setPersp(id) { return set("persp", typeof id === "string" && id ? id : null); }

  // ---- the migration marker: {tab, player, legacy, team} ----
  function marker() {
    const m = get("migrated", null);
    return m && typeof m === "object" && !Array.isArray(m) ? m : null;
  }
  function legacyTeam() {
    const m = marker();
    return m && typeof m.team === "string" && ID.test(m.team) ? m.team : null;
  }

  // ---- the jersey number picked on a team's player screen, per season ----
  function player(team, season) {
    if (typeof team !== "string" || !team) return null;
    const pending = team === legacyTeam() ? get("legacy:player", null) : null;   // a copied rdl-player
    if (season) {
      const key = "player:" + team + ":" + season;
      if (pending != null && set(key, String(pending))) remove("legacy:player");
      const v = get(key, null);
      if (v != null) return String(v);
    }
    return pending != null ? String(pending) : null;
  }
  function setPlayer(team, season, num) {
    if (typeof team !== "string" || !team || !season) return false;
    const key = "player:" + team + ":" + season;
    const ok = num == null ? (remove(key), true) : set(key, String(num));
    if (ok && team === legacyTeam()) remove("legacy:player");
    return ok;
  }

  // ---- migration from the rdl-* keys ----
  function pageTeam() {                   // <meta name="legacy-team" content="<id>">, stamped by the build
    try {
      const d = root.document, el = d && d.querySelector && d.querySelector('meta[name="legacy-team"]');
      const v = el && typeof el.content === "string" ? el.content.trim() : "";
      return ID.test(v) ? v : null;
    } catch (e) { return null; }
  }
  // the team-dependent part, once the old app's team is known; returns the keys it wrote
  function adoptLegacy(id) {
    const m = marker();
    if (!m || !m.legacy || legacyTeam() || typeof id !== "string" || !ID.test(id)) return [];
    const written = [];
    if (!has("follows")) { set("follows", [id]); written.push("follows"); }
    m.team = id;
    set("migrated", m);
    return written;
  }
  function migrate() {
    const written = [];
    const put = (key, value, overwrite) => {
      if (!overwrite && has(key)) return;
      set(key, value);
      written.push(key);
    };
    const tab = legacyRead("rdl-tab"), pl = legacyRead("rdl-player");
    const prev = marker();
    if (prev) {
      // already moved: only copy again what a rollback to the old app may have changed since
      const mark = Object.assign({}, prev, { tab: prev.tab == null ? null : prev.tab, player: prev.player == null ? null : prev.player });
      let changed = false;
      if (tab != null && tab !== mark.tab) { put("tab", tab, true); mark.tab = tab; changed = true; }
      if (pl != null && pl !== mark.player) { put("legacy:player", pl, true); mark.player = pl; changed = true; }
      if (changed) set("migrated", mark);
    } else {
      let legacy = false;
      for (const k of rawKeys()) {
        if (k.indexOf("rdl-") !== 0 || k === "rdl-look") continue;
        legacy = true;
        const v = legacyRead(k);
        if (v == null) continue;
        if (k.indexOf("rdl-sub-") === 0 && k.length > 8) put("sub:" + k.slice(8), v);
        else if (k.indexOf("rdl-tip-") === 0 && k.length > 8) { if (v === "1") put("tip:" + k.slice(8), true); }
      }
      if (tab != null) put("tab", tab);
      if (pl != null) put("legacy:player", pl);
      set("migrated", { tab: tab, player: pl, legacy: legacy, team: null });
    }
    const t = pageTeam();
    if (t) for (const k of adoptLegacy(t)) written.push(k);
    return written;
  }

  // ---- the handoff: what this phone follows, carried in a link (#import=<code>) ----
  // For the address move (decision 0004: the old address links to the new one with this code) and for
  // putting your teams on another phone. The code is plain text, readable in the address:
  //   1;f=<id>,<id>;p=<team>:<season>:<num>,...;t=<theme>
  // version 1; f: the teams followed, in order (the first is the main team); p: the player picked on each
  // team's pages, per season; t: the appearance chosen (light or dark; absent: the phone's own setting).
  // Anything that isn't a team id, a season, a jersey number or a known theme is left out on both sides.
  const SEASON = /^\d{4}-\d{2}$/;
  const NUM = /^\d{1,3}$/;
  const LINK_TEAMS = 30;                // teams one link can bring (more than any phone follows): the rest are left out
  const THEMES = ["light", "dark"];
  // "system" (the phone's own setting) is stored too once picked, so a link's appearance never overrides it
  function theme() { const t = get("theme", null); return THEMES.indexOf(t) >= 0 ? t : null; }
  function setTheme(t) { return set("theme", THEMES.indexOf(t) >= 0 ? t : "system"); }
  function exportCode() {
    const parts = ["1"], f = follows();
    if (f.length) parts.push("f=" + f.join(","));
    const pl = [];
    for (const k of rawKeys()) {
      if (k.indexOf(PREFIX + "player:") !== 0) continue;
      const bits = k.slice(PREFIX.length + 7).split(":"), v = get(k.slice(PREFIX.length), null);
      if (bits.length === 2 && ID.test(bits[0]) && SEASON.test(bits[1]) && v != null && NUM.test(String(v))) pl.push(bits[0] + ":" + bits[1] + ":" + v);
    }
    if (pl.length) parts.push("p=" + pl.sort().join(","));
    const t = theme();
    if (t) parts.push("t=" + t);
    return parts.join(";");
  }
  function parseCode(code) {
    if (typeof code !== "string" || code.length > 2000) return null;
    const parts = code.split(";");
    if (parts[0] !== "1") return null;
    const out = { follows: [], players: [], theme: null };
    for (const part of parts.slice(1)) {
      const i = part.indexOf("="), k = part.slice(0, i), v = part.slice(i + 1);
      if (i < 1) continue;
      if (k === "f") out.follows = clean(v.split(",")).slice(0, LINK_TEAMS);
      else if (k === "p") {
        for (const x of v.split(",")) {
          const bits = x.split(":");
          if (bits.length === 3 && ID.test(bits[0]) && SEASON.test(bits[1]) && NUM.test(bits[2])) out.players.push({ team: bits[0], season: bits[1], num: bits[2] });
        }
      } else if (k === "t" && THEMES.indexOf(v) >= 0) out.theme = v;
    }
    return out;
  }
  // Bring in a code, once: a link opened again later (a bookmark, the move banner tapped twice) changes
  // nothing, so a team unfollowed since never comes back. Teams already followed stay first, in their
  // order; new ones go after them (a phone that followed nobody takes the code's order, main team first).
  // A player already picked, or an appearance already chosen (the phone's own setting too), stays. Returns what
  // changed (added: the teams newly followed; asked: how many the code named), or null when the code isn't one,
  // or was brought in before. Store.js can't tell a real team from a well-formed typo: the app unfollows added
  // ids that aren't in the league's team list once it has it (app.js dropUnknownImports).
  function importCode(code) {
    const c = parseCode(code);
    if (!c) return null;
    const done = get("imported", []), seen = Array.isArray(done) ? done : [];
    if (seen.indexOf(code) >= 0) return null;
    const f = follows(), added = c.follows.filter((id) => f.indexOf(id) < 0);
    if (added.length) set("follows", f.concat(added));
    let players = 0;
    for (const p of c.players) {
      const key = "player:" + p.team + ":" + p.season;
      if (!has(key)) { set(key, p.num); players++; }
    }
    const themed = !!(c.theme && !has("theme") && set("theme", c.theme));
    set("imported", seen.concat([code]).slice(-20));
    return { added: added, asked: c.follows.length, players: players, theme: themed ? c.theme : null };
  }
  // the code in this page's address (#import=<code>), brought in as the page loads; Store.imported says what came
  function importFromAddress() {
    try {
      const h = String((root.location && root.location.hash) || "");
      if (h.indexOf("#import=") !== 0) return null;
      // a link cut off inside a %-escape ("…%2"): what comes before it still counts
      let raw = h.slice(8), code;
      try { code = decodeURIComponent(raw); } catch (e) { raw = raw.replace(/%[0-9a-f]?$/i, ""); code = decodeURIComponent(raw); }
      return importCode(code);
    } catch (e) { return null; }
  }

  // does storage actually keep things? (false in some private modes; the app still works for this visit)
  function probe() {
    const s = ls();
    if (!s) return false;
    try { s.setItem(PREFIX + "probe", "1"); s.removeItem(PREFIX + "probe"); return true; } catch (e) { return false; }
  }

  const Store = {
    PREFIX: PREFIX, persistent: false,
    get: get, set: set, remove: remove, migrate: migrate, adoptLegacy: adoptLegacy, legacyTeam: legacyTeam,
    follows: follows, setFollows: setFollows, isFollowing: isFollowing, follow: follow, unfollow: unfollow,
    persp: persp, setPersp: setPersp, player: player, setPlayer: setPlayer,
    theme: theme, setTheme: setTheme, exportCode: exportCode, parseCode: parseCode, importCode: importCode, imported: null,
  };
  try { Store.persistent = probe(); } catch (e) { /* stays false */ }
  try { migrate(); } catch (e) { /* never break the page over a migration */ }
  // after the migration, so an old-app phone's own team is followed first and an imported list goes after it
  try { Store.imported = importFromAddress(); } catch (e) { /* a bad link never breaks the page */ }
  if (typeof module !== "undefined" && module.exports) module.exports = Store;
  else root.Store = Store;
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this);
