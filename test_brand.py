#!/usr/bin/env python3
"""The app's name comes from one place (design/brand.json targets.<target>), and the build fails closed.
   python3 test_brand.py        (no network; a second or two)

  renamed         change the targets' names in a copy of the repo's design/ and the built page, service
                  worker and manifest all carry the new name and none of the old ones
  fail closed     no target, no name, an empty name, an unreadable brand.json: the build stops (it never
                  falls back to brand.json's top-level "name"), and nothing is written
  placeholders    no %BRAND_ left in what's published; one the build can't fill stops it
  manifest        id / start_url / scope stay "./" and the icon list is kept
  no literals     web/app.html, every web/*.js, web/manifest.json and export_site.py spell out no name;
                  the app reads its name from the page (<meta name="application-name">)
  publish safety  a build that will be published stops while brand.json's status says the name isn't
                  cleared, unless the owner approved that target (targets.<t>.approved_by_owner: true) or the
                  target keeps the site's current public names exactly (brand.json "legacy"); a mix of old and
                  new names never publishes; previews (--web-only) still build
  two targets     the public address (targets.legacy) keeps "legacy"'s names with the new look until the owner
                  approves a new name, in one edit (targets.preview's names plus approved_by_owner); previews
                  build targets.preview, the working name, with no old name left anywhere in what they publish
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import brand          # noqa: E402
import export_site    # noqa: E402

NEW = "Placeholder Name"


def repo_brand():
    with open(os.path.join(HERE, "design", "brand.json"), encoding="utf-8") as f:
        return json.load(f)


def known_names():
    """Every name the app has had or might ship under, read from brand.json (so a rename keeps this honest)."""
    b = repo_brand()
    names = {b["name"], b["legacy"]["name"]}
    for t in b.get("targets", {}).values():
        names.update(t.get(k) for k in ("name", "short_name", "apple_title") if t.get(k))
    return sorted(n for n in names if n)


class Repo(unittest.TestCase):
    """A scratch copy of the repo's web/ and design/ to build from (the real ones are never touched)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="brand-test-")
        self.root = os.path.join(self.tmp, "repo")
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(self.root)
        shutil.copytree(os.path.join(HERE, "web"), os.path.join(self.root, "web"),
                        ignore=shutil.ignore_patterns("vendor"))
        os.makedirs(os.path.join(self.root, "design"))
        for f in ("brand.json", "tokens.json"):
            shutil.copy(os.path.join(HERE, "design", f), os.path.join(self.root, "design", f))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit_brand(self, fn):
        p = os.path.join(self.root, "design", "brand.json")
        with open(p, encoding="utf-8") as f:
            b = json.load(f)
        fn(b)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(b, f)

    def rename(self, name=NEW):
        """Every target named `name` (whichever one a build uses)."""
        def fn(b):
            for t in b["targets"].values():
                t.update(name=name, short_name=name, apple_title=name, wordmark=name.lower())
        self.edit_brand(fn)

    def switch(self, fields=None, approve=None):
        """targets.legacy takes `fields` (default: targets.preview's four names: the owner's switch), and
        approved_by_owner `approve` (None: left out)."""
        def fn(b):
            t = b["targets"]["legacy"]
            t.update(fields or {k: b["targets"]["preview"][k] for k in brand.TARGET_FIELDS})
            t.pop("approved_by_owner", None)
            if approve is not None:
                t["approved_by_owner"] = approve
        self.edit_brand(fn)

    def built(self, f):
        with open(os.path.join(self.out, f), encoding="utf-8") as fh:
            return fh.read()


class Renamed(Repo):
    def setUp(self):
        super().setUp()
        self.rename()
        export_site.publish_web(self.out, root=self.root)

    def test_new_name_everywhere_old_names_nowhere(self):
        for f in ("index.html", "sw.js", "manifest.json"):
            text = self.built(f)
            self.assertIn(NEW, text, f)
            for old in known_names() + ["Tidesway", "Red Dragons Live"]:
                self.assertNotIn(old, text, f"{f} still says {old!r}")

    def test_page_reads_the_name(self):
        page = self.built("index.html")
        self.assertIn(f"<title>{NEW}</title>", page)
        self.assertIn(f'<meta name="application-name" content="{NEW}">', page)
        self.assertIn(f'<meta name="apple-mobile-web-app-title" content="{NEW}">', page)
        self.assertRegex(page, r'<h1[^>]*><svg class="mark"[^>]*>.*?</svg>%s</h1>' % NEW.lower())

    def test_no_placeholder_left(self):
        for f in os.listdir(self.out):
            p = os.path.join(self.out, f)
            if os.path.isfile(p) and f.endswith((".html", ".js", ".json", ".css", ".svg")):
                with open(p, encoding="utf-8") as fh:
                    self.assertNotIn("%BRAND_", fh.read(), f)

    def test_manifest(self):
        with open(os.path.join(self.root, "web", "manifest.json"), encoding="utf-8") as f:
            template = json.load(f)
        m = json.loads(self.built("manifest.json"))
        self.assertEqual((m["id"], m["start_url"], m["scope"]), ("./", "./", "./"))
        self.assertEqual(m["icons"], template["icons"])
        self.assertEqual(m["display"], template["display"])
        b = brand.load(root=self.root)
        self.assertEqual((m["name"], m["short_name"]), (NEW, NEW))
        self.assertEqual(m["description"], b["description"])
        self.assertEqual(m["theme_color"], b["theme_color"])
        self.assertEqual(m["background_color"], b["background_color"])
        with open(os.path.join(self.root, "design", "tokens.json"), encoding="utf-8") as f:
            self.assertEqual(m["theme_color"], json.load(f)["color"]["light"]["board"])

    def test_scripts_icons_fonts_published(self):
        for f in export_site.SCRIPTS + ["look.css", "icons/icon-192.png"]:
            self.assertTrue(os.path.exists(os.path.join(self.out, f)), f)
        self.assertTrue(os.listdir(os.path.join(self.out, "fonts")))
        with open(os.path.join(self.root, "web", "look.css"), encoding="utf-8") as f:
            self.assertEqual(self.built("look.css"), f.read())


class Escaping(Repo):
    def test_name_is_escaped_for_html_and_js(self):
        self.rename('Tom & "Jerry"')
        export_site.publish_web(self.out, root=self.root)
        self.assertIn("<title>Tom &amp; &quot;Jerry&quot;</title>", self.built("index.html"))
        self.assertIn('m.title || "Tom & \\"Jerry\\""', self.built("sw.js"))
        self.assertEqual(json.loads(self.built("manifest.json"))["name"], 'Tom & "Jerry"')


class FailsClosed(Repo):
    # both builds: a preview (targets.preview) and a publish (targets.legacy)
    BUILDS = (("preview", False), ("legacy", True))

    def assert_refuses(self, msg=None, publish=False):
        with self.assertRaises(brand.BrandError) as cm:
            export_site.publish_web(self.out, root=self.root, publish=publish)
        self.assertFalse(os.path.exists(self.out), "wrote files before refusing")
        if msg:
            self.assertIn(msg, str(cm.exception))
        return cm.exception

    def test_no_targets(self):
        self.edit_brand(lambda b: b.pop("targets"))
        self.assert_refuses("targets.legacy")

    def test_missing_target(self):
        with self.assertRaises(brand.BrandError):
            brand.load("nowhere", root=self.root)

    def test_missing_name_does_not_fall_back_to_the_top_level_name(self):
        for t, publish in self.BUILDS:
            def fn(b, t=t):
                b["name"] = "Top Level Name"
                b["targets"][t].pop("name")
            self.edit_brand(fn)
            e = self.assert_refuses(f"targets.{t}.name", publish)
            self.assertNotIn("Top Level Name", str(e))

    def test_empty_name(self):
        for t, publish in self.BUILDS:
            self.edit_brand(lambda b, t=t: b["targets"][t].update(name="  "))
            self.assert_refuses(f"targets.{t}.name", publish)

    def test_every_target_field_is_required(self):
        for k in brand.TARGET_FIELDS:
            for t, publish in self.BUILDS:
                with self.subTest(k, target=t):
                    self.tearDown()
                    self.setUp()
                    self.edit_brand(lambda b, t=t: b["targets"][t].update({k: ""}))
                    self.assert_refuses(f"targets.{t}.{k}", publish)

    def test_unreadable_brand_or_tokens(self):
        for f in ("brand.json", "tokens.json"):
            with self.subTest(f):
                self.tearDown()
                self.setUp()
                with open(os.path.join(self.root, "design", f), "w") as fh:
                    fh.write("{not json")
                self.assert_refuses(f)
                os.remove(os.path.join(self.root, "design", f))
                self.assert_refuses(f)

    def test_flags_pick_the_target(self):
        def fn(b):
            b["targets"]["other"] = dict(b["targets"]["legacy"], name="Other Name")
        self.edit_brand(fn)
        # no flags.json: a publish builds legacy, a preview builds preview
        self.assertEqual(brand.load(root=self.root)["target"], "legacy")
        self.assertEqual(brand.preview_target(self.root), "preview")
        with open(os.path.join(self.root, "flags.json"), "w") as f:
            json.dump({"web_push": False}, f)                                # flags without a target: the same
        self.assertEqual((brand.default_target(self.root), brand.preview_target(self.root)), ("legacy", "preview"))
        with open(os.path.join(self.root, "flags.json"), "w") as f:
            json.dump({"brand_target": "other"}, f)                          # a chosen target: both builds
        self.assertEqual(brand.load(root=self.root)["name"], "Other Name")
        self.assertEqual(brand.preview_target(self.root), "other")
        with open(os.path.join(self.root, "flags.json"), "w") as f:
            json.dump({"brand_target": "gone"}, f)
        self.assert_refuses("targets.gone")
        self.edit_brand(lambda b: b["targets"].pop("preview"))              # no preview target: legacy's name
        os.remove(os.path.join(self.root, "flags.json"))
        self.assertEqual(brand.preview_target(self.root), "legacy")

    def test_leftover_placeholder(self):
        p = os.path.join(self.root, "web", "app.html")
        with open(p, encoding="utf-8") as f:
            page = f.read()
        with open(p, "w", encoding="utf-8") as f:
            f.write(page.replace("<title>", "<title>%BRAND_NOT_A_FIELD% "))
        self.assert_refuses("index.html")


class Moved(Repo):
    """When the app moves (targets.<t>.moved_to), the build for the old address names the new one in
    <meta name="moved-to">, which web/app.js reads to show the move note and the link that brings the teams."""

    def test_no_move_no_meta(self):
        export_site.publish_web(self.out, root=self.root, publish=True)
        self.assertNotIn('name="moved-to"', self.built("index.html"))

    def test_the_new_address_is_stamped(self):
        self.edit_brand(lambda b: b["targets"]["legacy"].update(moved_to="https://new.example/app/"))
        export_site.publish_web(self.out, root=self.root, publish=True)
        page = self.built("index.html")
        self.assertEqual(page.count('<meta name="moved-to" content="https://new.example/app/">'), 1)
        self.assertLess(page.index('name="moved-to"'), page.index("<script"))

    def test_a_bad_address_stops_the_build(self):
        for bad in ("http://new.example/", "new.example", 'https://x.example/"><script>', 7):
            self.edit_brand(lambda b, v=bad: b["targets"]["legacy"].update(moved_to=v))
            with self.assertRaises(brand.BrandError, msg=repr(bad)):
                export_site.publish_web(self.out, root=self.root, publish=True)
            self.assertFalse(os.path.exists(self.out))


class NoLiterals(unittest.TestCase):
    def test_no_name_spelled_out(self):
        names = known_names() + ["Tidesway", "Red Dragons Live"]
        scripts = sorted("web/" + f for f in os.listdir(os.path.join(HERE, "web")) if f.endswith(".js"))
        self.assertIn("web/app.js", scripts)
        self.assertIn("web/sw.js", scripts)
        for rel in ["web/app.html", "web/manifest.json", "export_site.py"] + scripts:
            with open(os.path.join(HERE, rel), encoding="utf-8") as f:
                text = f.read().lower()
            for n in names:
                self.assertNotIn(n.lower(), text, f"{rel} spells out {n!r}: it comes from design/brand.json")

    def test_the_app_reads_its_name_from_the_page(self):
        # page titles (document.title) use the name the build put in the page, not one written in app.js
        with open(os.path.join(HERE, "web", "app.js"), encoding="utf-8") as f:
            app = f.read()
        self.assertIn("meta[name=\"application-name\"]", app)
        self.assertRegex(app, r"const SITE = \(document\.querySelector\('meta\[name=\"application-name\"\]'\)")

    def test_templates_have_the_placeholders(self):
        with open(os.path.join(HERE, "web", "app.html"), encoding="utf-8") as f:
            page = f.read()
        for p in ("<title>%BRAND_NAME%</title>", 'name="application-name" content="%BRAND_NAME%"',
                  'name="apple-mobile-web-app-title" content="%BRAND_APPLE_TITLE%"', "%BRAND_WORDMARK%</h1>"):
            self.assertIn(p, page)
        with open(os.path.join(HERE, "web", "sw.js"), encoding="utf-8") as f:
            self.assertIn('m.title || "%BRAND_NAME%"', f.read())

    def test_repo_brand_resolves(self):
        b = brand.load()
        for k in brand.TARGET_FIELDS + brand.SHARED_FIELDS:
            self.assertTrue(b[k].strip(), k)


class PublishSafety(Repo):
    """The owner decides the name at publish: an uncleared name builds for a preview, never for a publish."""

    def assert_publish_refused(self, why="isn't cleared"):
        with self.assertRaises(brand.BrandError) as cm:
            export_site.publish_web(self.out, root=self.root, publish=True)
        self.assertFalse(os.path.exists(self.out), "wrote files before refusing")
        self.assertIn(why, str(cm.exception))
        return str(cm.exception)

    def test_uncleared_and_unapproved_is_refused(self):
        self.edit_brand(lambda b: b.update(status="working name: not cleared"))
        self.switch()                                   # the public address on the working name, not approved
        e = self.assert_publish_refused()
        self.assertIn("approved_by_owner", e)
        for v in (False, "true", 1, "yes"):           # only a real true approves
            self.switch(approve=v)
            self.assert_publish_refused()

    def test_no_status_is_not_cleared(self):
        self.edit_brand(lambda b: b.pop("status", None))
        self.switch()
        self.assert_publish_refused()

    def test_a_preview_still_builds(self):
        self.edit_brand(lambda b: b.update(status="working name: not cleared"))
        export_site.publish_web(self.out, root=self.root)
        self.assertIn(f"<title>{repo_brand()['targets']['preview']['name']}</title>", self.built("index.html"))

    def test_the_owners_approval_for_that_target_publishes(self):
        def fn(b):
            b["status"] = "working name: not cleared"
            b["targets"]["other"] = dict(b["targets"]["preview"], approved_by_owner=False)
        self.edit_brand(fn)
        self.switch(approve=True)
        export_site.publish_web(self.out, root=self.root, publish=True)
        self.assertIn(f"<title>{repo_brand()['targets']['preview']['name']}</title>", self.built("index.html"))
        with self.assertRaises(brand.BrandError):     # approval is per target
            brand.load("other", root=self.root, publish=True)

    def test_the_sites_current_names_publish_exactly_and_nothing_like_them(self):
        # the public address keeps the names it has published, field for field: that needs no clearance. A part
        # of one ("Red", "Live", "e"), another spelling ("red dragons live") or a mix with a new name doesn't
        self.edit_brand(lambda b: b.update(status="working name: not cleared"))
        old = brand.public_names(repo_brand())
        self.assertEqual(set(old), set(brand.TARGET_FIELDS))
        self.switch(dict(old))
        export_site.publish_web(self.out, root=self.root, publish=True)
        self.assertIn(f"<title>{old['name']}</title>", self.built("index.html"))
        shutil.rmtree(self.out)
        near = ["e", "Live", "Red", "Red Dragons", old["name"].lower(), old["name"].upper(), old["name"] + "!", NEW]
        for k in brand.TARGET_FIELDS:
            for v in near:
                if v == old[k]:
                    continue
                with self.subTest(k, v=v):
                    self.switch({k2: (v if k2 == k else old[k2]) for k2 in brand.TARGET_FIELDS})
                    with open(os.path.join(self.root, "design", "brand.json"), encoding="utf-8") as f:
                        b = json.load(f)
                    self.assertFalse(brand.already_public(b, b["targets"]["legacy"]))
                    self.assert_publish_refused("mixes")          # a part of the old name and the old name: a mix
        for v in near:                                            # every field a part of it: still not the old name
            with self.subTest("all", v=v):
                self.switch({k: v for k in brand.TARGET_FIELDS})
                self.assert_publish_refused("isn't published")

    def test_the_refusal_says_how_to_keep_the_current_name(self):
        self.edit_brand(lambda b: b.update(status="working name: not cleared"))
        self.switch()
        e = self.assert_publish_refused()
        for k, v in brand.public_names(repo_brand()).items():
            self.assertIn(f'{k} "{v}"', e)

    def test_a_half_done_switch_never_publishes(self):
        # the switch sets all four names: one left on the old name is refused even with the owner's approval
        # (or a cleared name), and the message names the fields on each side
        new = {k: repo_brand()["targets"]["preview"][k] for k in brand.TARGET_FIELDS}
        old = brand.public_names(repo_brand())
        for status in ("working name: not cleared", "cleared: written opinion on file"):
            self.edit_brand(lambda b, st=status: b.update(status=st))
            self.switch(dict(old, name=new["name"]), approve=True)
            e = self.assert_publish_refused("mixes")
            self.assertIn("short_name, apple_title, wordmark", e)
            self.switch(dict(new, wordmark=old["wordmark"]), approve=True)
            self.assert_publish_refused("mixes")

    def test_the_owners_one_switch(self):
        # RUNBOOK's switch: targets.legacy takes targets.preview's names and approved_by_owner true, in one edit.
        # The public build then carries the new name and none of the old ones
        self.switch(approve=True)
        export_site.publish_web(self.out, root=self.root, publish=True)
        name = repo_brand()["targets"]["preview"]["name"]
        for f in ("index.html", "sw.js", "manifest.json"):
            text = self.built(f)
            self.assertIn(name, text, f)
            for v in brand.public_names(repo_brand()).values():
                self.assertNotIn(v, text, f"{f} still says {v!r}")

    def test_a_cleared_name_publishes(self):
        self.edit_brand(lambda b: b.update(status="cleared: written opinion on file"))
        self.switch()
        export_site.publish_web(self.out, root=self.root, publish=True)
        self.assertTrue(os.path.exists(os.path.join(self.out, "index.html")))

    def test_the_full_build_asks_before_anything_else(self):
        # export_site.build (every publish runs it) checks the name first, before reading ratings or the network
        from unittest import mock
        calls = []

        def refuse(*a, **k):
            calls.append(k)
            raise brand.BrandError("refused")
        with mock.patch.object(export_site.brand, "load", refuse), \
                mock.patch.object(export_site, "load", side_effect=AssertionError("read data before the name check")):
            with self.assertRaises(brand.BrandError):
                export_site.build(self.out)
        self.assertEqual(calls, [{"publish": True}])
        self.assertFalse(os.path.exists(self.out))


class TwoTargets(unittest.TestCase):
    """design/brand.json as it stands: next can merge without stopping the family's site. The public address
    publishes, under the site's current names until the owner approves a new one; previews show the working name."""

    def test_the_public_build_publishes(self):
        b = repo_brand()
        self.assertEqual(brand.default_target(), "legacy")
        self.assertIsNone(brand.publish_problem(b, "legacy"))
        got = brand.load(publish=True)
        if b["targets"]["legacy"].get("approved_by_owner") is True or brand.cleared(b):
            return                                     # the owner switched: any name they chose
        self.assertEqual({k: got[k] for k in brand.TARGET_FIELDS}, brand.public_names(b))
        self.assertEqual(got["name"], b["legacy"]["name"])

    def test_previews_build_the_working_name(self):
        b = repo_brand()
        self.assertEqual(brand.preview_target(), "preview")
        self.assertEqual(brand.load(brand.preview_target())["name"], b["name"])
        self.assertNotIn(b["name"], brand.public_names(b).values())

    def test_a_preview_has_no_old_name_anywhere(self):
        # every file a preview build publishes (page, scripts, style, worker, manifest): none of the names the
        # site has published, nor the team nickname they come from, in any case
        old = {v.lower() for v in brand.public_names(repo_brand()).values()} | {"red dragons"}
        tmp = tempfile.mkdtemp(prefix="brand-preview-")
        try:
            b = export_site.publish_web(tmp)
            self.assertEqual(b["target"], "preview")
            seen = 0
            for rel in export_site.site_files(tmp):
                if not rel.endswith((".html", ".js", ".css", ".json", ".svg", ".md")):
                    continue
                with open(os.path.join(tmp, rel), encoding="utf-8") as f:
                    text = f.read().lower()
                seen += 1
                for n in old:
                    self.assertNotIn(n, text, f"{rel} says {n!r}")
            self.assertGreater(seen, 10)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class WebOnly(unittest.TestCase):
    def test_web_only_writes_just_the_app(self):
        tmp = tempfile.mkdtemp(prefix="brand-webonly-")
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, "export_site.py"), "--web-only", "--out", tmp],
                               cwd=HERE, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            got = set(os.listdir(tmp))
            self.assertNotIn("data", got)
            self.assertNotIn("alerts", got)
            for f in ("index.html", "sw.js", "manifest.json", "version.json"):
                self.assertIn(f, got)
            with open(os.path.join(tmp, "index.html"), encoding="utf-8") as f:
                page = f.read()
            self.assertRegex(page, r'<meta name="rdl-version" content="[0-9a-f]{12}">')
            self.assertNotIn("%BRAND_", page)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
