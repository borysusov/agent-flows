"""Run: python3 -m unittest discover -s .github/scripts"""

import os
import subprocess
import sys
import unittest
from pathlib import Path

import check_pr_issue

SCRIPT = Path(__file__).with_name("check_pr_issue.py")


class NamesIssue(unittest.TestCase):
    def test_each_accepted_form_passes(self):
        for body in (
            "Closes #12",
            "Fixes #12",
            "Resolves #12",
            "Part of #12",
            "closes #12",
            "FIXES #12",
            "part of #12",
            "Fixed #3",
            "Closed #3",
            "Resolved #3",
            "Close #3",
            "Fix #3",
            "Resolve #3",
            "Closes: #12",
            "Part  of #12",
            "## What\n\nSome text.\n\nCloses #121\n\n🤖 footer",
        ):
            self.assertTrue(check_pr_issue.names_issue(body), body)

    def test_a_body_with_none_fails(self):
        for body in ("", None, "Just a change.", "Closes the gap in the docs", "Fixes it"):
            self.assertFalse(check_pr_issue.names_issue(body), body)

    def test_a_bare_issue_number_fails(self):
        for body in ("#12", "See #12", "Follow-up to #12", "Closes#12", "Prefixes #12"):
            self.assertFalse(check_pr_issue.names_issue(body), body)


class Main(unittest.TestCase):
    def run_with(self, body):
        env = {**os.environ, "PR_BODY": body}
        return subprocess.run(
            [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False
        )

    def test_a_named_issue_exits_0_silently(self):
        r = self.run_with("Closes #7")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_no_issue_exits_1_with_one_line(self):
        r = self.run_with("no ticket")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)
        self.assertIn("Closes #N", r.stdout)


if __name__ == "__main__":
    unittest.main()
