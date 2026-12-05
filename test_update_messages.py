#!/usr/bin/env python3
"""The Mac's messages to the owner (update.py) name the app as design/brand.json does and the folder this
copy is in, never a name or folder written into the code. No network.
    python3 test_update_messages.py
"""
import os
import re
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import update    # noqa: E402


class Messages(unittest.TestCase):
    def test_no_app_name_or_home_folder_in_the_messages(self):
        with open(os.path.join(HERE, "update.py")) as f:
            code = f.read()
        titles = re.findall(r'(?:streak|notify)\([^)]*?"([^"]*:[^"]*)"', code)
        self.assertTrue(titles)
        for t in titles:
            self.assertNotIn("Red Dragons", t)
        # the one folder name left is where the weekly copies already are (changing it would strand them)
        self.assertNotIn("~/rink-tracker", code)

    def test_app_name_from_the_brand_and_a_safe_fallback(self):
        import brand
        self.assertEqual(update.app_name(), brand.load()["name"])
        with mock.patch.object(brand, "load", side_effect=brand.BrandError("no name")):
            self.assertEqual(update.app_name(), "The app")

    def test_paths_as_the_owner_types_them(self):
        home = os.path.expanduser("~")
        self.assertEqual(update.home_path(os.path.join(home, "some-copy", "update.log")), "~/some-copy/update.log")
        self.assertEqual(update.home_path("/opt/x/update.log"), "/opt/x/update.log")
        self.assertEqual(update.home_path(home + "x/y"), home + "x/y")       # a neighbor of the home folder isn't in it

    def test_a_streak_message_names_this_copys_log(self):
        import tempfile
        sent = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(update, "notify", lambda t, m: sent.append((t, m))), \
                mock.patch.object(update, "BACKUP_STATE", os.path.join(tmp, "state.json")):
            for _ in range(3):
                update._backup_result("/x/repo", False)
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0][0].endswith(": Mac backup failing"))
        self.assertIn(update.home_path(update.LOG), sent[0][1])


if __name__ == "__main__":
    unittest.main()
