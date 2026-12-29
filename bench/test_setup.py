"""Tests for bench/setup.py. No network: `gh` is faked. Run: python3 -m unittest discover -s bench"""

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup  # noqa: E402


def cli(*argv):
    """Run setup.py's command line; return stdout."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        setup.main(list(argv))
    return out.getvalue()


class Prompt(unittest.TestCase):
    SENTENCE = "Comments by the repo owner on these issues are the owner's decisions."

    def prompt(self, run):
        return cli("prompt", run)

    def test_b_clean_carries_no_hint_about_answers(self):
        p = self.prompt("B-clean")
        self.assertIn("cd ~/bench/nf-bench-spec-clean ", p)
        self.assertIn("/mattpocock-skills:implement-spec", p)
        self.assertNotIn("owner", p.lower())
        self.assertNotIn("comment", p.lower())

    def test_b_answers_is_b_clean_plus_the_answers_sentence(self):
        answers = self.prompt("B-answers")
        self.assertIn(self.SENTENCE, answers)
        as_clean = (
            answers.replace(" " + self.SENTENCE, "")
            .replace("nf-bench-spec-answers-2", "nf-bench-spec-clean")
            .replace("b-answers-run.json", "b-clean-run.json")
        )
        self.assertEqual(as_clean, self.prompt("B-clean"))

    def test_a_starts_the_evening_prep(self):
        p = self.prompt("A")
        self.assertIn("cd ~/bench/nf-bench-script ", p)
        self.assertIn("/night-flow:prep", p)
        self.assertIn("--model claude-opus-5-5", p)

    def test_unknown_run_exits_with_usage(self):
        with self.assertRaises(SystemExit) as e:
            cli("prompt", "C")
        self.assertIn("prompt", str(e.exception.code))


class Cleanup(unittest.TestCase):
    """Every folder is a temp dir and every gh call is fake: nothing real is deleted."""

    def setUp(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home)
        self.clones, self.state = home / "bench", home / ".night-flow"
        self.archive = self.clones / "archive" / "night-flow-state"
        night = self.state / "me-nf-x" / "2026-12-06"
        (night / "wt" / "3" / "node_modules").mkdir(parents=True)
        (night / "report.md").write_text("the report")
        (self.clones / "nf-x").mkdir(parents=True)
        self.gh = []
        for name, path in (
            ("CLONES", self.clones),
            ("STATE", self.state),
            ("ARCHIVE", self.archive),
        ):
            patcher = mock.patch.object(setup, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)

    def cli(self, *argv, scopes="Token scopes: 'delete_repo', 'repo'"):
        def run(*cmd, **_):
            self.gh.append(cmd)
            if cmd[:3] == ("gh", "repo", "delete"):  # the repo goes last, once the rest is gone
                self.assertTrue((self.archive / "me-nf-x" / "2026-12-06" / "report.md").exists())
                self.assertFalse((self.state / "me-nf-x").exists())
                self.assertFalse((self.clones / "nf-x").exists())
            return ""

        def probe(*cmd):
            return (True, scopes) if cmd[:3] == ("gh", "auth", "status") else (True, "")

        out = io.StringIO()
        with (
            mock.patch.object(setup, "run", run),
            mock.patch.object(setup, "probe", probe),
            contextlib.redirect_stdout(out),
        ):
            setup.main(list(argv))
        return out.getvalue()

    def deletes(self):
        return [c for c in self.gh if c[:3] == ("gh", "repo", "delete")]

    def test_archives_the_state_without_worktrees_then_deletes_everything(self):
        self.cli("cleanup", "me/nf-x", "--yes")
        night = self.archive / "me-nf-x" / "2026-12-06"
        self.assertEqual((night / "report.md").read_text(), "the report")
        self.assertFalse((night / "wt").exists())
        self.assertFalse((self.state / "me-nf-x").exists())
        self.assertFalse((self.clones / "nf-x").exists())
        self.assertEqual(self.deletes(), [("gh", "repo", "delete", "me/nf-x", "--yes")])

    def test_a_failed_archive_deletes_nothing(self):
        with (
            mock.patch.object(setup.shutil, "copytree", side_effect=OSError("disk full")),
            self.assertRaises(SystemExit) as e,
        ):
            self.cli("cleanup", "me/nf-x", "--yes")
        self.assertIn("Nothing deleted", str(e.exception.code))
        self.assertTrue((self.state / "me-nf-x" / "2026-12-06" / "report.md").exists())
        self.assertTrue((self.clones / "nf-x").exists())
        self.assertEqual(self.deletes(), [])

    def test_refuses_a_repo_not_named_nf(self):
        (self.state / "me-real").mkdir()
        with self.assertRaises(SystemExit) as e:
            self.cli("cleanup", "me/real", "--yes")
        self.assertIn("nf-", str(e.exception.code))
        self.assertTrue((self.state / "me-real").exists())
        self.assertEqual(self.gh, [])

    def test_without_yes_lists_the_plan_and_deletes_nothing(self):
        out = self.cli("cleanup", "me/nf-x")
        for line in (
            "archive",
            "delete the GitHub repo me/nf-x",
            str(self.clones / "nf-x"),
            "--yes",
        ):
            self.assertIn(line, out)
        self.assertTrue((self.state / "me-nf-x" / "2026-12-06" / "report.md").exists())
        self.assertTrue((self.clones / "nf-x").exists())
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.gh, [])

    def test_without_the_delete_repo_scope_says_so_and_deletes_nothing(self):
        with self.assertRaises(SystemExit) as e:
            self.cli("cleanup", "me/nf-x", "--yes", scopes="Token scopes: 'repo'")
        self.assertIn("gh auth refresh -h github.com -s delete_repo", str(e.exception.code))
        self.assertTrue((self.clones / "nf-x").exists())
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.deletes(), [])


class Readme(unittest.TestCase):
    text = (HERE / "README.md").read_text()

    def test_run_commands_come_from_setup_py(self):
        for run in ("A", "B-clean", "B-answers"):
            self.assertIn(f"bench/setup.py prompt {run}", self.text)
        self.assertNotIn("implement-spec The spec", self.text)

    def test_opens_with_the_real_user_flow(self):
        head = self.text[: self.text.index("## What's here")]
        for step in (
            "gh repo clone",
            "claude plugin install night-flow@agent-flows",
            "/night-flow:prep",
            "night-flow start",
        ):
            self.assertIn(step, head)


if __name__ == "__main__":
    unittest.main()
