"""Tests of tools/ci/guard.py: what may never be in the repository."""

import unittest

from tools.ci import guard

# the private things are put together here, so that this file itself passes the guard
USERS = "Users"
NET = "192." + "168."
AT = "@"


class NamesTest(unittest.TestCase):
    def test_assets(self):
        for p in ("lib/KATSDKWarpper.dll", "KAT_SDK.UnityPackage", "probe.log", "a/frames-game.csv", "x.zip", "y.exe"):
            self.assertIsNotNone(guard.asset(p), p)
        for p in ("katbridge/sdk.py", "README.md", "openxr-layer/build.bat", "dll", "a.dllx", "log.txt"):
            self.assertIsNone(guard.asset(p), p)

    def test_check_names(self):
        mb = guard.MAX_BYTES
        self.assertEqual(mb, 1024 * 1024)
        files = [
            ("a.py", 10),
            ("b.dll", 10),
            ("c.png", mb),
            ("d.png", mb + 1),
            ("old/e.csv", None),
            ("old/f.png", None),
        ]
        self.assertEqual(
            guard.check_names(files),
            [("b.dll", "a .dll file"), ("d.png", "1.0 MB - more than 1 MB"), ("old/e.csv", "a .csv file")],
        )


class TextTest(unittest.TestCase):
    def found(self, text):
        return [what for _, what in guard.check_text("f", text)]

    def test_user_paths(self):
        for p in (
            f"C:\\{USERS}\\somebody\\x",
            f"c:/{USERS}/somebody",
            f"/c/{USERS}/somebody/x",
            "/home" + "/somebody/x",
        ):
            self.assertEqual(len(self.found("in " + p)), 1, p)
        for p in (f"C:\\{USERS}\\Public\\x", f"C:\\{USERS}\\<you>", "C:\\Program Files (x86)", "the users of it"):
            self.assertEqual(self.found(p), [], p)

    def test_private_networks(self):
        for a in (NET + "0.22", "10." + "0.0.5", "172." + "16.4.1"):
            self.assertEqual(self.found(f"ssh pi at {a} now"), ["an address of a private network: " + a])
        for a in ("8.8.8.8", "172." + "32.0.1", "10.0.26300", "2.2.6"):
            self.assertEqual(self.found(a), [], a)

    def test_mail(self):
        mail = "some.body+x" + AT + "mail.example.org"
        self.assertEqual(self.found(f"write to {mail}."), ["a mail address: " + mail])
        self.assertEqual(self.found("Claude <noreply" + AT + "anthropic.com>"), [])

    def test_lines(self):
        got = guard.check_text("x.md", "fine\nssh " + NET + "1.2\n\nme" + AT + "home.example and " + NET + "1.3")
        self.assertEqual([w for w, _ in got], ["x.md:2", "x.md:4", "x.md:4"])


class RepositoryTest(unittest.TestCase):
    def test_this_repository_is_clean(self):
        self.assertEqual(guard.scan(), [])
