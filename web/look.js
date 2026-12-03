"use strict";
// The new look (the redesign in progress, styled by look.css), switched on one phone at a time:
// open the site once with ?look=new and it stays on there; ?look=old turns it back off. Everyone
// else keeps the current look. Loaded in <head>, before the page draws, so it never flashes the old look.
{
  try {
    const q = new URLSearchParams(location.search).get("look");
    if (q === "new") localStorage.setItem("rdl-look", "tide");
    else if (q === "old") localStorage.removeItem("rdl-look");
    if (localStorage.getItem("rdl-look") === "tide") {
      document.documentElement.dataset.look = "tide";
      // the phone's top bar matches the deep-water header
      for (const m of document.querySelectorAll('meta[name="theme-color"]')) m.content = "#0B3B40";
    }
  } catch (e) { /* no storage (some private modes): the current look */ }
}
