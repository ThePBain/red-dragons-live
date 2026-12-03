// Screen test only (test_screens.py serves it on /pushtest.html, never in the site): hands the app a
// season.json with a stand-in push key, so the Alerts page shows what a phone sees once alerts are on.
(() => {
  const real = window.fetch.bind(window);
  window.fetch = async (url, opts) => {
    const r = await real(url, opts);
    if (!String(url).includes("data/season.json")) return r;
    const s = await r.json();
    s.push = { url: "https://example.invalid", key: "sb_publishable_test", vapid_public_key: "BTestKeyOnly" };
    return new Response(JSON.stringify(s), { headers: { "Content-Type": "application/json" } });
  };
})();
