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
        self.assertNotIn("~/rink-tracker", code)
        self.assertNotIn("Red Dragons", code)

    def test_weekly_copies_stay_where_they_are_and_new_macs_use_the_apps_name(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "design"))
            icloud = os.path.join(tmp, "icloud")
            with open(os.path.join(tmp, "design", "brand.json"), "w") as f:
                json.dump({"name": "Newname", "legacy": {"name": "Oldname"}}, f)
            self.assertEqual(update.offsite_dir(tmp, icloud), os.path.join(icloud, "Newname backups"))   # a new Mac
            os.makedirs(os.path.join(icloud, "Oldname backups"))                                       # this Mac's copies
            self.assertEqual(update.offsite_dir(tmp, icloud), os.path.join(icloud, "Oldname backups"))
            self.assertEqual(update.offsite_dir(os.path.join(tmp, "nothing"), icloud), os.path.join(icloud, "App backups"))
        # the family's Mac: the folder its weekly copies are already in
        legacy = json.load(open(os.path.join(HERE, "design", "brand.json")))["legacy"]["name"]
        self.assertEqual(os.path.basename(update.offsite_dir(HERE, os.path.join(os.sep, "nowhere"))),
                         json.load(open(os.path.join(HERE, "design", "brand.json")))["name"] + " backups")
        self.assertTrue(legacy)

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


    def test_any_name_goes_out_as_written(self):
        # an app or team name outside plain ASCII used to make the message fail (a header can't carry it)
        import json
        import urllib.request
        sent = []

        class Resp:
            def read(self):
                return b"{}"
        title = "Caf\u00e9 \u0141\u00f3d\u017a\u2019s app: publishing failed"
        with mock.patch.object(update, "ops_topic", lambda: "fake-topic"), \
                mock.patch.object(urllib.request, "urlopen", lambda req, timeout=None: sent.append(req) or Resp()), \
                mock.patch.object(update, "log", lambda m: self.fail(m)):
            update.notify(title, "3 in a row")
        body = json.loads(sent[0].data.decode("utf-8"))
        self.assertEqual((body["topic"], body["title"], body["message"], body["priority"]), ("fake-topic", title, "3 in a row", 4))
        for _k, v in sent[0].header_items():
            v.encode("ascii")

    def test_a_plain_title_goes_to_the_channels_own_address(self):
        # as it always has (test_tools.OpsChannel reads the address): headers, the message as the body
        import urllib.request
        sent = []

        class Resp:
            def read(self):
                return b"{}"
        with mock.patch.object(update, "ops_topic", lambda: "fake-topic"), \
                mock.patch.object(urllib.request, "urlopen", lambda req, timeout=None: sent.append(req) or Resp()), \
                mock.patch.object(update, "log", lambda m: self.fail(m)):
            update.notify("Rinkside: Mac can't publish", "3 in a row")
        self.assertEqual(sent[0].full_url, "https://ntfy.sh/fake-topic")
        self.assertEqual((sent[0].get_header("Title"), sent[0].get_header("Priority"), sent[0].data),
                         ("Rinkside: Mac can't publish", "4", b"3 in a row"))


if __name__ == "__main__":
    unittest.main()
