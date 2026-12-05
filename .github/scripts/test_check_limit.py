"""Run: python3 -m unittest discover -s .github/scripts"""

import unittest
from pathlib import Path

import check_limit

ROOT = Path(__file__).resolve().parents[2]


class Unlimited(unittest.TestCase):
    def test_markdown_without_limit_is_flagged(self):
        text = "1. `gh issue list --label x --json number`\n"
        self.assertEqual(check_limit.unlimited(text), [1])

    def test_markdown_with_limit_passes(self):
        text = "`gh pr list --state open --limit 200`\n"
        self.assertEqual(check_limit.unlimited(text), [])

    def test_python_call_with_limit_on_next_line_passes(self):
        text = 'x = gh_json("issue", "list", "--state", "open",\n            "--limit", "500")\n'
        self.assertEqual(check_limit.unlimited(text), [])

    def test_python_call_without_limit_is_flagged(self):
        text = 'ok = 1\nx = gh_json("issue", "list", "--state", "all",\n            "--json", "number")\n'
        self.assertEqual(check_limit.unlimited(text), [2])

    def test_other_gh_commands_are_ignored(self):
        text = "`gh issue view 3` and `gh pr create` and `gh issue close 4`\n"
        self.assertEqual(check_limit.unlimited(text), [])

    def test_limit_belongs_to_its_own_command(self):
        text = "`gh issue list --json n` then `gh pr list --limit 5`\n"
        self.assertEqual(check_limit.unlimited(text), [1])


class RealRepo(unittest.TestCase):
    def test_plugins_have_no_unlimited_lists(self):
        self.assertEqual(check_limit.scan(ROOT / "plugins"), [])


if __name__ == "__main__":
    unittest.main()
