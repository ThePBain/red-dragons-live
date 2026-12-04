"use strict";
// The look (look.css): the new look is the default for everyone. The old look stays one switch away
// for a while: open the site once with ?look=old and it stays old on that phone (stored as
// rdl-look = "old"); ?look=new forgets that and goes back to the default. A value "tide" left over from
// the preview counts as the default. No storage (some private modes): the new look, unless this very
// URL asks for the old one. Loaded first in <head>, before the page draws, so it never flashes the
// wrong look. The page's theme-color tags (the phone's top bar) carry the new look's deep-water
// header; the old look puts its own colors back.
//
// Appearance (More > Settings): light, dark, or the phone's own setting (the default). The choice is
// store.js's "theme" key (st:v1:theme, JSON "light" or "dark"; "system" or absent: the phone's setting), read here
// directly because store.js loads after this file. It sets <html data-theme> before the page draws (the
// CSS has the hooks) and points both theme-color tags at the chosen theme's header color.
{
  const q = new URLSearchParams(location.search).get("look");
  let old = q === "old";
  try {
    if (q === "old") localStorage.setItem("rdl-look", "old");
    else if (q === "new") localStorage.removeItem("rdl-look");
    old = localStorage.getItem("rdl-look") === "old";
  } catch (e) { /* no storage: the default, or the old look for this visit if the URL asks */ }
  const root = document.documentElement;
  if (!old) root.dataset.look = "tide";
  // the phone's top bar for each theme (the new look's colors are the page's own tags)
  const metas = [...document.querySelectorAll('meta[name="theme-color"]')];
  const isDark = (m) => /dark/.test(m.getAttribute("media") || "");
  if (old) for (const m of metas) m.content = isDark(m) ? "#0C1621" : "#EAF0F5";
  const sys = new Map(metas.map((m) => [m, m.content]));      // each tag's own color, for the phone's setting
  const colorOf = (t) => { const m = metas.find((x) => isDark(x) === (t === "dark")); return m ? sys.get(m) : null; };
  // t: "light", "dark", or anything else for the phone's own setting; returns the theme now set (or null)
  const applyTheme = (t) => {
    const pick = t === "light" || t === "dark" ? t : null;
    if (pick) root.dataset.theme = pick; else delete root.dataset.theme;
    for (const m of metas) m.content = (pick && colorOf(pick)) || sys.get(m);
    return pick;
  };
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem("st:v1:theme") || "null"); } catch (e) { /* no storage, or not JSON */ }
  applyTheme(saved);
  window.RinkLook = { applyTheme };
}
