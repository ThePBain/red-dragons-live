// Screen test only (test_screens.py serves it on /oldtab.html, never in the site): a phone that saved a
// tab the app no longer has (a renamed tab) must still open, on Today.
try { localStorage.setItem("rdl-tab", "no-such-tab"); } catch (e) {}
