"""Run: python3 -m unittest discover -s .github/scripts"""

import tempfile
import unittest
from pathlib import Path

import check_limit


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
        text = (
            'ok = 1\nx = gh_json("issue", "list", "--state", "all",\n'
            '            "--json", "number")\n'
        )
        self.assertEqual(check_limit.unlimited(text), [2])

    def test_other_gh_commands_are_ignored(self):
        text = "`gh issue view 3` and `gh pr create` and `gh issue close 4`\n"
        self.assertEqual(check_limit.unlimited(text), [])

    def test_short_flag_L_counts(self):
        self.assertEqual(check_limit.unlimited("`gh issue list -L 5`\n"), [])

    def test_parens_inside_the_command_are_fine(self):
        text = "`gh issue list --jq '.[]|select(.a)' --limit 5`\n"
        self.assertEqual(check_limit.unlimited(text), [])

    def test_a_later_limit_on_another_line_does_not_count(self):
        text = "`gh issue list --state open` is bad\nbut `gh pr list --limit 5` is ok\n"
        self.assertEqual(check_limit.unlimited(text), [1])

    def test_shell_line_continuation_is_one_command(self):
        text = "gh issue list \\\n  --limit 5\n"
        self.assertEqual(check_limit.unlimited(text), [])

    def test_fenced_block_checks_each_line_on_its_own(self):
        text = "```\ngh issue list --json a\ngh pr list --limit 5\n```\n"
        self.assertEqual(check_limit.unlimited(text), [2])

    def test_subprocess_list_shape(self):
        text = 'subprocess.run(["gh", "issue", "list", "--json", "number"])\n'
        self.assertEqual(check_limit.unlimited(text), [1])

    def test_scan_reports_file_and_line(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.md").write_text("ok\n`gh pr list`\n")
            (Path(d) / "b.md").write_text("`gh pr list --limit 3`\n")
            self.assertEqual(check_limit.scan(d), [f"{d}/a.md:2"])

    def test_scan_covers_every_root_given(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            (Path(a) / "x.md").write_text("`gh pr list`\n")
            (Path(b) / "y.py").write_text('gh_json("issue", "list")\n')
            self.assertEqual(check_limit.scan(a, b), [f"{a}/x.md:1", f"{b}/y.py:1"])

    def test_ls_alias_is_flagged(self):
        self.assertEqual(check_limit.unlimited("`gh issue ls`\n"), [1])
        self.assertEqual(check_limit.unlimited('gh_json("pr", "ls")\n'), [1])

    def test_scan_reads_any_file_type(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "run.sh").write_text("gh pr list --json number\n")
            self.assertEqual(check_limit.scan(d), [f"{d}/run.sh:1"])

    def test_limit_belongs_to_its_own_command(self):
        text = "`gh issue list --json n` then `gh pr list --limit 5`\n"
        self.assertEqual(check_limit.unlimited(text), [1])


if __name__ == "__main__":
    unittest.main()
