"""The tests' real git repo: a clone of a bare origin, its first commit pushed."""

import os
import subprocess
import time
import unittest

import fakes  # noqa: F401  # every night-flow test imports it, with its guard
from fake_repo import cloned, git


class Cloned(unittest.TestCase):
    def test_a_clone_has_its_base_commit_on_each_pushed_branch_and_is_the_cwd(self):
        here = os.getcwd()
        root, origin, top = cloned(self, {"app.js": "x = 1\n"}, push=("main", "night/x"))
        self.assertEqual(os.getcwd(), str(top.resolve()))
        self.assertEqual((top / "app.js").read_text(), "x = 1\n")
        self.assertEqual(origin.parent, root)
        heads = git("ls-remote", "--heads", "origin", cwd=top).splitlines()
        self.assertEqual(
            [h.split("\t")[1] for h in heads], ["refs/heads/main", "refs/heads/night/x"]
        )
        self.assertEqual(git("log", "--format=%s", cwd=top), "base")
        self.doCleanups()
        self.assertEqual(os.getcwd(), here)

    def test_a_clone_can_stay_out_of_the_cwd_and_use_another_default_branch(self):
        here = os.getcwd()
        _, origin, top = cloned(self, {"a": "1\n"}, push=("master",), default="master", chdir=False)
        self.assertEqual(os.getcwd(), here)
        self.assertEqual(git("symbolic-ref", "HEAD", cwd=origin), "refs/heads/master")
        self.assertEqual(top.name, "top")


class NoRealRemote(unittest.TestCase):
    """No test reaches a real remote: a night's push or branch delete that runs outside its
    test's repo fails at once instead of using the owner's credentials."""

    def test_git_over_the_network_fails_at_once(self):
        for url in ("https://github.com/o/app.git", "git@github.com:o/app.git"):
            start = time.monotonic()
            r = subprocess.run(
                ["git", "ls-remote", url], capture_output=True, text=True, check=False
            )
            self.assertNotEqual(r.returncode, 0, url)
            self.assertIn("not allowed", r.stderr, url)
            self.assertLess(time.monotonic() - start, 5, url)

    def test_a_local_origin_still_works(self):
        _, origin, top = cloned(self, {"a": "1\n"}, push=("main",), chdir=False)
        self.assertIn("refs/heads/main", git("ls-remote", str(origin), cwd=top))


if __name__ == "__main__":
    unittest.main()
