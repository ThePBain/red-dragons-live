// Entitlements (owner requirement R-9): the named features that could one day be limited, and the one check every
// gated section asks, Features.allowed(name, {league, team}). features.py is the same check for the build and the
// alert job; test_features.py proves the two name lists (and answers) match. Defaults are today's public behaviour:
// everything on. No payments: nothing here knows who anyone is.
//
// The switches the app obeys are the published block, leagues.json app.features (the build fills in every name from
// flags.json "features"); Features.use(block) hands it over once leagues.json is loaded. Until then, and for a name
// the block leaves out, the default. A feature's value is true or false, or {on, leagues: {<league id>: bool},
// teams: {<team id>: bool}}: a team's own setting wins, then its league's, then "on". A name that isn't a feature
// throws (a typo in the caller, caught by the tests), never quietly answers.
//
// Not loaded by the page yet: the screens call it from R4 on (docs/data-contracts.md, "Features").
(function (root) {
  "use strict";
  // name -> [default, private]; private: the owner's own alert channel only, never the public app
  const FEATURES = {
    "alert.goal": [true, false],
    "alert.period": [true, false],
    "alert.final": [true, false],
    "alert.start": [true, false],
    "alert.player": [true, true],
    "odds.live": [true, false],
    "odds.in_alerts": [true, false],
    "stats.whatmatters": [true, false],
    "stats.players": [true, false],
  };
  let published = null;

  function use(block) {
    published = block && typeof block === "object" ? block : null;
    return published;
  }

  function allowed(name, ctx, block) {
    if (!Object.prototype.hasOwnProperty.call(FEATURES, name)) throw new Error("no feature " + name);
    const def = FEATURES[name][0];
    const b = block === undefined ? published : block;
    const v = b && Object.prototype.hasOwnProperty.call(b, name) ? b[name] : def;
    if (typeof v === "boolean") return v;
    if (!v || typeof v !== "object") return def;
    const c = ctx || {}, own = (m, k) => !!(k && m && typeof m === "object" && Object.prototype.hasOwnProperty.call(m, k));
    if (own(v.teams, c.team)) return !!v.teams[c.team];
    if (own(v.leagues, c.league)) return !!v.leagues[c.league];
    return typeof v.on === "boolean" ? v.on : def;
  }

  const api = {
    NAMES: Object.keys(FEATURES),
    defaults: () => Object.fromEntries(Object.keys(FEATURES).map((n) => [n, FEATURES[n][0]])),
    isPrivate: (name) => !!(FEATURES[name] && FEATURES[name][1]),
    use: use,
    allowed: allowed,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Features = api;
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this);
