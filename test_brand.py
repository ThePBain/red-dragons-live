#!/usr/bin/env python3
"""The app's name comes from one place (design/brand.json targets.<target>), and the build fails closed.
   python3 test_brand.py        (no network; a second or two)

  renamed         change targets.legacy.name in a copy of the repo's design/ and the built page, service
                  worker and manifest all carry the new name and none of the old ones
  fail closed     no target, no name, an empty name, an unreadable brand.json: the build stops (it never
                  falls back to brand.json's top-level "name"), and nothing is written
  placeholders    no %BRAND_ left in what's published; one the build can't fill stops it
  manifest        id / start_url / scope stay "./" and the icon list is kept
  no literals     web/app.html, every web/*.js, web/manifest.json and export_site.py spell out no name;
                  the app reads its name from the page (<meta name="application-name">)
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
        def fn(b):
            b["targets"]["legacy"].update(name=name, short_name=name, apple_title=name, wordmark=name.lower())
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
    def assert_refuses(self, msg=None):
        with self.assertRaises(brand.BrandError) as cm:
            export_site.publish_web(self.out, root=self.root)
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
        def fn(b):
            b["name"] = "Top Level Name"
            b["targets"]["legacy"].pop("name")
        self.edit_brand(fn)
        e = self.assert_refuses("targets.legacy.name")
        self.assertNotIn("Top Level Name", str(e))

    def test_empty_name(self):
        self.edit_brand(lambda b: b["targets"]["legacy"].update(name="  "))
        self.assert_refuses("targets.legacy.name")

    def test_every_target_field_is_required(self):
        for k in brand.TARGET_FIELDS:
            with self.subTest(k):
                self.tearDown()
                self.setUp()
                self.edit_brand(lambda b: b["targets"]["legacy"].update({k: ""}))
                self.assert_refuses(f"targets.legacy.{k}")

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
        self.assertEqual(brand.load(root=self.root)["target"], "legacy")      # no flags.json: legacy
        with open(os.path.join(self.root, "flags.json"), "w") as f:
            json.dump({"brand_target": "other"}, f)
        self.assertEqual(brand.load(root=self.root)["name"], "Other Name")
        with open(os.path.join(self.root, "flags.json"), "w") as f:
            json.dump({"brand_target": "gone"}, f)
        self.assert_refuses("targets.gone")

    def test_leftover_placeholder(self):
        p = os.path.join(self.root, "web", "app.html")
        with open(p, encoding="utf-8") as f:
            page = f.read()
        with open(p, "w", encoding="utf-8") as f:
            f.write(page.replace("<title>", "<title>%BRAND_NOT_A_FIELD% "))
        self.assert_refuses("index.html")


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
