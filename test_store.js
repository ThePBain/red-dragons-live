// node test_store.js  — web/store.js: get/set never throw, follows, and the copy from the old rdl-* keys.
const assert = require("assert");
const path = require("path");
const FILE = path.join(__dirname, "web", "store.js");

// a Map-backed localStorage with the browser's interface (getItem/setItem/removeItem/key/length)
function shim(init) {
  const m = new Map(Object.entries(init || {}));
  return {
    _m: m,
    get length() { return m.size; },
    key(i) { return i < m.size ? [...m.keys()][i] : null; },
    getItem(k) { return m.has(k) ? m.get(k) : null; },
    setItem(k, v) { m.set(String(k), String(v)); },
    removeItem(k) { m.delete(k); },
    clear() { m.clear(); },
  };
}
// load store.js fresh (as a new page load would) against this storage; the page's
// <meta name="legacy-team"> says which team the old app was about (team = null: no such tag)
function load(storage, team) {
  if (team === undefined) team = "cortland";
  globalThis.document = { querySelector: (sel) => (sel === 'meta[name="legacy-team"]' && team !== null ? { content: team } : null) };
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get() { return storage; } });
  delete require.cache[FILE];
  return require(FILE);
}
const stKeys = (ls) => [...ls._m.keys()].filter((k) => k.startsWith("st:v1:")).sort();
const J = (ls, k) => JSON.parse(ls.getItem("st:v1:" + k));

// 1. new visitor: no follows, nothing migrated except the marker
{
  const ls = shim();
  const S = load(ls);
  assert.deepStrictEqual(S.follows(), []);
  assert.strictEqual(S.persp(), null);
  assert.deepStrictEqual(stKeys(ls), ["st:v1:migrated"]);
  assert.strictEqual(S.persistent, true);
}

// 2. legacy visitor: follows cortland, tab/sub/player/tip copied, rdl keys untouched
{
  const init = { "rdl-tab": "cortland", "rdl-player": "12", "rdl-sub-cortland": "players", "rdl-tip-refresh": "1",
    "rdl-look": "tide", "rdl-score-abc": "[]" };
  const ls = shim(init);
  const S = load(ls);
  assert.deepStrictEqual(S.follows(), ["cortland"]);
  assert.strictEqual(S.persp(), "cortland");
  assert.strictEqual(S.get("tab"), "cortland");
  assert.strictEqual(S.get("sub:cortland"), "players");
  assert.strictEqual(S.get("tip:refresh"), true);
  assert.strictEqual(J(ls, "legacy:player"), "12");
  assert.strictEqual(S.legacyTeam(), "cortland");
  assert.strictEqual(S.player("cortland", null), "12");
  assert.strictEqual(S.player("ithaca", "2026-27"), null);   // the old number belongs to the old app's team only
  for (const [k, v] of Object.entries(init)) assert.strictEqual(ls.getItem(k), v, k);
  assert.deepStrictEqual(stKeys(ls), ["st:v1:follows", "st:v1:legacy:player", "st:v1:migrated",
    "st:v1:sub:cortland", "st:v1:tab", "st:v1:tip:refresh"]);
  // the season arrives: the number moves to its seasonal key
  assert.strictEqual(S.player("cortland", "2026-27"), "12");
  assert.strictEqual(J(ls, "player:cortland:2026-27"), "12");
  assert.strictEqual(ls.getItem("st:v1:legacy:player"), null);
  assert.strictEqual(S.player("cortland", "2027-28"), null);

  // 3. idempotent: a second load changes nothing, and the user's later choices survive it
  S.set("tab", "today"); S.unfollow("cortland"); S.setPlayer("cortland", "2026-27", "7");
  const before = new Map(ls._m);
  const S2 = load(ls);
  assert.deepStrictEqual(new Map(ls._m), before);
  assert.deepStrictEqual(S2.migrate(), []);
  assert.deepStrictEqual(new Map(ls._m), before);
  assert.strictEqual(S2.get("tab"), "today");
  assert.deepStrictEqual(S2.follows(), []);
  assert.strictEqual(S2.player("cortland", "2026-27"), "7");

  // 7. rollback: the old app writes rdl-tab / rdl-player again; the next load copies the new values
  ls.setItem("rdl-tab", "standings"); ls.setItem("rdl-player", "28");
  const S3 = load(ls);
  assert.strictEqual(S3.get("tab"), "standings");
  assert.strictEqual(S3.player("cortland", "2026-27"), "28");
  assert.deepStrictEqual(S3.follows(), []);                 // follows are only set on the first move
  // ...and only once: the new app's own choice afterwards is not overwritten by the same old value
  S3.set("tab", "more");
  const S4 = load(ls);
  assert.strictEqual(S4.get("tab"), "more");
  assert.strictEqual(S4.player("cortland", "2026-27"), "28");
}

// 4. corrupt JSON in a st:v1 key -> the fallback, no throw
{
  const ls = shim({ "st:v1:follows": "[not json", "st:v1:tab": "{", "st:v1:persp": "nope", "st:v1:migrated": "%%" });
  const S = load(ls);
  assert.deepStrictEqual(S.follows(), []);
  assert.strictEqual(S.get("tab", "today"), "today");
  assert.strictEqual(S.get("persp", "x"), "x");
  assert.strictEqual(S.persp(), null);
  assert.ok(S.follow("ithaca"));
  assert.deepStrictEqual(S.follows(), ["ithaca"]);
  ls.setItem("st:v1:follows", JSON.stringify({ a: 1 }));     // valid JSON, wrong shape
  assert.deepStrictEqual(S.follows(), []);
  ls.setItem("st:v1:follows", JSON.stringify(["a", "a", 3, "", "b"]));
  assert.deepStrictEqual(S.follows(), ["a", "b"]);
  // only team ids (lower case, digits, hyphens): anything else stored by hand or by a bug is dropped, never shown
  ls.setItem("st:v1:follows", JSON.stringify(["Ithaca", "a b", '"><img src=x>', "-x", "%TEAM%", "st-olaf", "rit2"]));
  assert.deepStrictEqual(S.follows(), ["st-olaf", "rit2"]);
  assert.strictEqual(S.isFollowing("Ithaca"), false);
  assert.strictEqual(S.follow("<b>"), false);
  assert.strictEqual(S.follow("Elmira"), false);
  assert.ok(S.setFollows(["ok", "NOPE", "ok"]));
  assert.deepStrictEqual(J(ls, "follows"), ["ok"]);
}

// 5. storage that throws on every access -> works in memory for this load, no throw
{
  const boom = () => { throw new Error("SecurityError"); };
  const bad = { get length() { boom(); }, key: boom, getItem: boom, setItem: boom, removeItem: boom };
  const S = load(bad);
  assert.strictEqual(S.persistent, false);
  assert.deepStrictEqual(S.follows(), []);
  assert.strictEqual(S.set("tab", "teams"), false);
  assert.strictEqual(S.get("tab"), "teams");
  assert.strictEqual(S.follow("cortland"), false);
  assert.deepStrictEqual(S.follows(), ["cortland"]);
  S.remove("tab");
  assert.strictEqual(S.get("tab", "today"), "today");
  // the localStorage getter itself throwing (some blocked-cookie modes)
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get: boom });
  delete require.cache[FILE];
  const S2 = require(FILE);
  assert.strictEqual(S2.get("x", 1), 1);
  assert.strictEqual(S2.set("x", 2), false);
  assert.strictEqual(S2.get("x", 1), 2);
  assert.deepStrictEqual(S2.migrate(), []);
  // full storage (quota): reads work, writes stay in memory and report false
  const full = shim({ "st:v1:tab": '"cortland"' });
  full.setItem = () => { throw new Error("QuotaExceededError"); };
  const S3 = load(full);
  assert.strictEqual(S3.get("tab"), "cortland");
  assert.strictEqual(S3.set("tab", "today"), false);
  assert.strictEqual(S3.get("tab"), "today");
}

// 6. follow / unfollow round trip, no duplicates, order kept
{
  const ls = shim();
  const S = load(ls);
  assert.ok(S.follow("cortland")); assert.ok(S.follow("ithaca")); assert.ok(S.follow("cortland"));
  assert.deepStrictEqual(S.follows(), ["cortland", "ithaca"]);
  assert.ok(S.isFollowing("ithaca")); assert.ok(!S.isFollowing("oswego"));
  assert.ok(S.unfollow("cortland")); assert.ok(S.unfollow("cortland"));
  assert.deepStrictEqual(S.follows(), ["ithaca"]);
  assert.strictEqual(S.persp(), "ithaca");
  assert.ok(S.setPersp(null)); assert.strictEqual(S.persp(), null);
  assert.ok(S.setPersp("oswego")); assert.strictEqual(S.persp(), "oswego");
  assert.ok(S.unfollow("ithaca"));
  assert.deepStrictEqual(S.follows(), []);
  assert.deepStrictEqual(J(ls, "follows"), []);
  assert.ok(S.setFollows(["a", "b", "a"]));
  assert.deepStrictEqual(S.follows(), ["a", "b"]);
  assert.strictEqual(S.follow(""), false);
  // the returned list is a copy
  S.follows().push("zzz");
  assert.deepStrictEqual(S.follows(), ["a", "b"]);
}

// 8. rdl-look alone (and the raw session keys) do not make a legacy visitor
{
  const ls = shim({ "rdl-look": "tide" });
  const S = load(ls);
  assert.deepStrictEqual(S.follows(), []);
  assert.deepStrictEqual(stKeys(ls), ["st:v1:migrated"]);
  assert.strictEqual(ls.getItem("rdl-look"), "tide");
}

// 9. a legacy visitor who already has follows keeps them; set(undefined) removes
{
  const ls = shim({ "rdl-tab": "teams", "st:v1:follows": '["ithaca"]', "st:v1:tab": '"today"' });
  const S = load(ls);
  assert.deepStrictEqual(S.follows(), ["ithaca"]);
  assert.strictEqual(S.get("tab"), "today");               // existing target not overwritten on first move
  S.set("tab", undefined);
  assert.strictEqual(ls.getItem("st:v1:tab"), null);
}

// 10. the page doesn't say which team the old app was about: nothing team-specific is guessed;
// adoptLegacy(id) (or a later load whose page has the tag) finishes the move, once
{
  const ls = shim({ "rdl-tab": "cortland", "rdl-player": "9" });
  const S = load(ls, null);
  assert.deepStrictEqual(S.follows(), []);
  assert.strictEqual(S.legacyTeam(), null);
  assert.strictEqual(S.get("tab"), "cortland");
  assert.strictEqual(S.player("cortland", "2026-27"), null);
  const S2 = load(ls, "%LEGACY_TEAM%");                       // an unfilled build placeholder is not an id
  assert.deepStrictEqual(S2.follows(), []);
  assert.deepStrictEqual(S2.adoptLegacy("cortland"), ["follows"]);
  assert.deepStrictEqual(S2.follows(), ["cortland"]);
  assert.deepStrictEqual(S2.adoptLegacy("ithaca"), []);         // only once
  assert.strictEqual(S2.player("cortland", "2026-27"), "9");
  const before = new Map(ls._m);
  load(ls, "cortland");
  assert.deepStrictEqual(new Map(ls._m), before);
  // a new visitor is never adopted
  const ls2 = shim({ "rdl-look": "tide" });
  const S3 = load(ls2, null);
  assert.deepStrictEqual(S3.adoptLegacy("cortland"), []);
  assert.deepStrictEqual(S3.follows(), []);
}

// 11. the address move: an old-app phone's link to the new address carries its teams and player pick; the new
// address brings them in once, before the app starts (store.js reads #import=<code> as the page loads)
function loadAt(storage, hash, team) {
  globalThis.location = { hash: hash || "" };
  try { return load(storage, team); } finally { delete globalThis.location; }
}
{
  // the old address: a phone that used the one-team app, its player moved to this season's key
  const old = shim({ "rdl-tab": "cortland", "rdl-player": "12" });
  const O = loadAt(old, "");
  assert.strictEqual(O.player("cortland", "2026-27"), "12");
  assert.ok(O.follow("williams"));
  assert.ok(O.setTheme("dark"));
  const code = O.exportCode();
  assert.strictEqual(code, "1;f=cortland,williams;p=cortland:2026-27:12;t=dark");
  assert.deepStrictEqual(O.parseCode(code), { follows: ["cortland", "williams"],
    players: [{ team: "cortland", season: "2026-27", num: "12" }], theme: "dark" });
  // the new address: nothing stored there yet (a browser's storage belongs to one address)
  const ls = shim();
  const N = loadAt(ls, "#import=" + encodeURIComponent(code), null);
  assert.deepStrictEqual(N.follows(), ["cortland", "williams"]);
  assert.strictEqual(N.persp(), "cortland");                 // the main team comes along first
  assert.strictEqual(N.player("cortland", "2026-27"), "12");
  assert.strictEqual(N.theme(), "dark");
  assert.deepStrictEqual(N.imported, { added: ["cortland", "williams"], asked: 2, players: 1, theme: "dark" });
  // once: the same link opened again later changes nothing, even after the phone unfollowed a team
  assert.ok(N.unfollow("williams"));
  const N2 = loadAt(ls, "#import=" + encodeURIComponent(code), null);
  assert.strictEqual(N2.imported, null);
  assert.deepStrictEqual(N2.follows(), ["cortland"]);
  // the code also works unescaped (typed or pasted as is)
  const ls2 = shim();
  assert.deepStrictEqual(loadAt(ls2, "#import=" + code, null).follows(), ["cortland", "williams"]);
}

// 12. a phone that already follows teams merges: its own teams stay first, its own picks stay
{
  const ls = shim({ "st:v1:follows": '["norwich"]', "st:v1:player:cortland:2026-27": '"7"', "st:v1:theme": '"light"' });
  const S = loadAt(ls, "#import=1;f=cortland,norwich,williams;p=cortland:2026-27:12,williams:2026-27:3;t=dark", null);
  assert.deepStrictEqual(S.follows(), ["norwich", "cortland", "williams"]);
  assert.strictEqual(S.persp(), "norwich");
  assert.strictEqual(S.player("cortland", "2026-27"), "7");
  assert.strictEqual(S.player("williams", "2026-27"), "3");
  assert.strictEqual(S.theme(), "light");
  assert.deepStrictEqual(S.imported, { added: ["cortland", "williams"], asked: 3, players: 1, theme: null });
}

// 13. a broken or hostile link changes nothing it shouldn't, and never throws
{
  for (const bad of ["", "#import=", "#import=2;f=cortland", "#import=%E0%A4%A", "#import=f=cortland", "#import=1;" + "x".repeat(3000)]) {
    const ls = shim();
    const S = loadAt(ls, bad, null);
    assert.deepStrictEqual(S.follows(), [], bad);
    assert.strictEqual(S.imported, null, bad);
  }
  const ls = shim();
  const S = loadAt(ls, "#import=" + encodeURIComponent('1;f=Cortland,"><img src=x>,st-olaf;p=st-olaf:2026-27:<b>,st-olaf:x:1,a:2026-27:9:9;t=neon'), null);
  assert.deepStrictEqual(S.follows(), ["st-olaf"]);
  assert.deepStrictEqual(S.imported, { added: ["st-olaf"], asked: 1, players: 0, theme: null });
  assert.strictEqual(S.theme(), null);
  // the appearance: light, dark, or the phone's own setting (anything else is the phone's setting); the phone's
  // setting, once picked, is kept as a choice like the others (a link's appearance never overrides it)
  assert.ok(S.setTheme("dark")); assert.strictEqual(S.theme(), "dark");
  assert.ok(S.setTheme("system")); assert.strictEqual(S.theme(), null);
  assert.strictEqual(ls.getItem("st:v1:theme"), '"system"');
  assert.strictEqual(S.exportCode(), "1;f=st-olaf");
}

// 14. links that went wrong on the way: cut off inside a %-escape (what came before it still counts), far too
// many teams (30 at most), and a phone that picked "Same as this phone" keeps it whatever the link says
{
  const code = encodeURIComponent("1;f=williams,middlebury;t=dark");
  const ls = shim();
  const S = loadAt(ls, "#import=" + code.slice(0, code.indexOf("%3Bt")) + "%3", null);
  assert.deepStrictEqual(S.follows(), ["williams", "middlebury"]);
  assert.deepStrictEqual(S.imported, { added: ["williams", "middlebury"], asked: 2, players: 0, theme: null });
  const many = Array.from({ length: 50 }, (_, i) => "team-" + i);
  const ls2 = shim();
  const M = loadAt(ls2, "#import=1;f=" + many.join(","), null);
  assert.strictEqual(M.follows().length, 30);
  const ls3 = shim({ "st:v1:theme": '"system"' });
  const P = loadAt(ls3, "#import=1;f=williams;t=dark", null);
  assert.strictEqual(P.theme(), null);
  assert.strictEqual(ls3.getItem("st:v1:theme"), '"system"');
  assert.deepStrictEqual(P.imported, { added: ["williams"], asked: 1, players: 0, theme: null });
  // a link from a phone that followed nobody names no teams (the app then shows no note)
  const ls4 = shim();
  assert.deepStrictEqual(loadAt(ls4, "#import=1", null).imported, { added: [], asked: 0, players: 0, theme: null });
}

console.log("store ok");
