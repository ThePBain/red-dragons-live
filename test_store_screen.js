// Screen test only (test_screens.py serves it on /storemigrate.html and /storefresh.html, never in the
// site). Runs before every other script on the page.
//  - storemigrate.html: a phone that used the one-team app (its rdl-tab and rdl-player saved), opening
//    this version for the first time. ?num=<jersey> is the player it had picked. It lands on My teams
//    (following the old app's team); with #t/<team>/players its picked player is still the one shown.
//  - storefresh.html: a phone that has never opened the app.
// Once the app has drawn, it writes what the phone now remembers into <pre id="storeresult"> (JSON).
(() => {
  if (location.pathname.endsWith("/storemigrate.html")) {
    try {
      localStorage.setItem("rdl-tab", "cortland");
      localStorage.setItem("rdl-player", new URLSearchParams(location.search).get("num") || "1");
    } catch (e) {}
  }
  let tries = 0;
  const report = () => {
    const drawn = document.querySelector("#app section");
    if (!drawn && tries++ < 100) return setTimeout(report, 100);
    const St = window.Store, season = (document.querySelector("#rec small") || {}).textContent || "";
    const keys = [];
    try { for (let i = 0; i < localStorage.length; i++) keys.push(localStorage.key(i)); } catch (e) {}
    const out = {
      drawn: !!drawn, season, follows: St.follows(), persp: St.persp(), tab: St.get("tab", null),
      legacyTeam: St.legacyTeam(), pendingPlayer: St.get("legacy:player", null),
      keys: keys.sort(), migrated: St.get("migrated", null),
      players: Object.fromEntries(keys.filter((k) => k.startsWith("st:v1:player:")).map((k) => [k.slice(6), St.get(k.slice(6), null)])),
      pickedChip: ((document.querySelector("#player .chips .on") || {}).dataset || {}).num || null,
      oldKeysKept: { tab: localStorage.getItem("rdl-tab"), player: localStorage.getItem("rdl-player") },
    };
    const pre = document.createElement("pre");
    pre.id = "storeresult";
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  };
  window.addEventListener("load", () => setTimeout(report, 100));
})();
