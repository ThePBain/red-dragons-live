// Screen test only (test_screens.py serves it on /oldtab.html, never in the site): a phone that saved a
// tab the app no longer has (a renamed tab) must still open: on My teams, since any old rdl-* key means it
// used the one-team app and now follows that team (store.js).
try { localStorage.setItem("rdl-tab", "no-such-tab"); } catch (e) {}
