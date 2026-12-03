// Screen test for scorer mode (test_screens.py serves it on a copy of the page): taps through a game
// and writes what it saw into <pre id="result">. Never part of the site.
(function () {
  const out = [], wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const q = (s) => document.querySelector(s);
  const log = (k, v) => out.push(k + ": " + JSON.stringify(v));
  window.addEventListener("load", async () => {
    try {
      await wait(1500);
      location.hash = "#score"; await wait(800);
      const btn = (kind, nth) => document.querySelectorAll(`#scorer button[data-add="${kind}"]`)[nth];
      btn("goal", 0).click(); await wait(300);
      const f = () => q("#scForm");
      log("editor open after goal", !!f());
      f().elements.left.value = "12:34"; f().elements.player.value = "17";
      btn("shot", 0).click(); await wait(300);
      log("typed time kept after a shot tap", f() && f().elements.left.value);
      log("typed player kept", f() && f().elements.player.value);
      log("added line", q("#scOk") && q("#scOk").textContent);
      q('#scForm button[data-nudge="-10"]').click(); log("after -10 s", f().elements.left.value);
      q('#scForm button[data-nudge="10"]').click(); q('#scForm button[data-nudge="10"]').click();
      log("after +10 s twice", f().elements.left.value);
      btn("goal", 1).click(); await wait(300);
      const items = [...document.querySelectorAll("#scorer .scl li")].map((li) => li.textContent.replace(/\s+/g, " ").trim());
      log("entries after opening another goal", items);
      log("new editor is for the other team", f() && f().elements.team.selectedOptions[0].textContent);
      log("new editor's player is empty", f() && f().elements.player.value);
      f().elements.left.value = "9:00"; q("#scForm button[type=submit]").click(); await wait(300);
      log("saved second goal", [...document.querySelectorAll("#scorer .scl li")].map((li) => li.textContent.replace(/\s+/g, " ").trim())[0]);
      await wait(2800);
      log("added line cleared after 2.5 s", q("#scOk").textContent);
    } catch (e) { log("ERROR", String(e && e.stack || e)); }
    const pre = document.createElement("pre"); pre.id = "result"; pre.textContent = out.join("\n"); document.body.appendChild(pre);
  });
})();
