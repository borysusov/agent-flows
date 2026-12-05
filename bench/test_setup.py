"""Tests for bench/setup.py. No network: `gh` is faked. Run: python3 -m unittest discover -s bench"""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup  # noqa: E402

TICKETS = [{"key": "T1"}, {"key": "T2"}]  # issues #1 (spec), #2, #3
SRC = {
    1: [{"authorAssociation": "OWNER", "body": "spec answer"}],
    2: [
        {"authorAssociation": "NONE", "body": "drive-by"},
        {"authorAssociation": "OWNER", "body": "night-flow stopped: question"},
        {"authorAssociation": "COLLABORATOR", "body": "T1 answer"},
    ],
    3: [],
}
FRESH = {1: [], 2: [], 3: []}


class FakeGh:
    """Stands in for setup.run: answers `gh issue view` from me/src or me/dst, records every call."""

    def __init__(self, src, dst):
        self.repos, self.calls = {"me/src": src, "me/dst": dst}, []

    def __call__(self, *cmd, **_):
        self.calls.append(cmd)
        if cmd[:3] == ("gh", "issue", "view"):
            return json.dumps({"comments": self.repos[cmd[5]][int(cmd[3])]})
        return ""

    def writes(self):
        return [c for c in self.calls if c[:3] == ("gh", "issue", "comment")]


def cli(*argv, src=SRC, dst=FRESH, gh=None):
    """Run setup.py's command line with a fake gh; return (fake, stdout)."""
    gh, out = gh or FakeGh(src, dst), io.StringIO()
    with mock.patch.object(setup, "run", gh), contextlib.redirect_stdout(out):  # noqa: SIM117
        with mock.patch.object(setup, "plan", return_value=({}, TICKETS)):
            setup.main(list(argv))
    return gh, out.getvalue()


class CopyAnswers(unittest.TestCase):
    def test_without_yes_prints_the_plan_and_writes_nothing(self):
        gh, out = cli("copy-answers", "me/src", "me/dst")
        self.assertEqual(gh.writes(), [])
        self.assertIn("me/src", out)
        self.assertIn("me/dst", out)
        self.assertIn("#1", out)
        self.assertIn("#2", out)
        self.assertIn("2 comments", out)
        self.assertIn("--yes", out)

    def test_with_yes_copies_only_the_owners_answers(self):
        gh, _ = cli("copy-answers", "me/src", "me/dst", "--yes")
        self.assertEqual(
            gh.writes(),
            [
                ("gh", "issue", "comment", "1", "-R", "me/dst", "--body", "spec answer"),
                ("gh", "issue", "comment", "2", "-R", "me/dst", "--body", "T1 answer"),
            ],
        )

    def test_yes_can_come_first(self):
        gh, _ = cli("copy-answers", "--yes", "me/src", "me/dst")
        self.assertEqual(len(gh.writes()), 2)

    def refuses(self, *argv, says, src=SRC, dst=FRESH):
        gh = FakeGh(src, dst)
        with self.assertRaises(SystemExit) as e:
            cli("copy-answers", *argv, "--yes", gh=gh)
        self.assertIn(says, str(e.exception.code))
        self.assertEqual(gh.writes(), [])

    def test_refuses_the_same_repo_twice(self):
        self.refuses("me/src", "me/src", says="same repo")

    def test_refuses_a_target_that_already_has_comments(self):
        # a second --yes would post every answer again
        self.refuses("me/src", "me/dst", dst=SRC, says="already has comments")

    def test_refuses_when_there_is_nothing_to_copy(self):
        self.refuses("me/src", "me/dst", src=FRESH, says="nothing to copy")


class Prompt(unittest.TestCase):
    SENTENCE = "Comments by the repo owner on these issues are the owner's decisions."

    def prompt(self, run):
        return cli("prompt", run)[1]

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


class Readme(unittest.TestCase):
    text = (HERE / "README.md").read_text()

    def test_run_commands_come_from_setup_py(self):
        for run in ("A", "B-clean", "B-answers"):
            self.assertIn(f"bench/setup.py prompt {run}", self.text)
        self.assertNotIn("implement-spec The spec", self.text)
        self.assertIn(
            "copy-answers <owner>/nf-bench-script <owner>/nf-bench-spec-answers-2 --yes", self.text
        )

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
