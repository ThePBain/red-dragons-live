"use strict";
// The look (look.css): the new look is the default for everyone. The old look stays one switch away
// for a while: open the site once with ?look=old and it stays old on that phone (stored as
// rdl-look = "old"); ?look=new forgets that and goes back to the default. A value "tide" left over from
// the preview counts as the default. No storage (some private modes): the new look, unless this very
// URL asks for the old one. Loaded first in <head>, before the page draws, so it never flashes the
// wrong look. The page's theme-color tags (the phone's top bar) carry the new look's deep-water
// header; the old look puts its own colors back.
{
  const q = new URLSearchParams(location.search).get("look");
  let old = q === "old";
  try {
    if (q === "old") localStorage.setItem("rdl-look", "old");
    else if (q === "new") localStorage.removeItem("rdl-look");
    old = localStorage.getItem("rdl-look") === "old";
  } catch (e) { /* no storage: the default, or the old look for this visit if the URL asks */ }
  if (!old) document.documentElement.dataset.look = "tide";
  else {
    for (const m of document.querySelectorAll('meta[name="theme-color"]'))
      m.content = /dark/.test(m.getAttribute("media") || "") ? "#0C1621" : "#EAF0F5";
  }
}
