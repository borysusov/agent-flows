"""Tests for bench/setup.py. No gh, no network: `run` is replaced by a fake.

python3 -m unittest discover bench
"""

import contextlib
import importlib.util
import io
import json
import re
import unittest
from pathlib import Path

BENCH = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("bench_setup", BENCH / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

OWNER_SENTENCE = "Comments by the repo owner on these issues are the owner's decisions."


def comment(body, assoc="OWNER"):
    return {"body": body, "authorAssociation": assoc}


class FakeGh:
    """Stands in for setup.run. Canned comments per issue number; records every write."""

    def __init__(self, comments, dst=None):
        self.comments = comments  # {issue number: [comment, ...]} on me/src
        self.dst = dst or {}  # the same, on me/dst (empty = a fresh repo)
        self.calls = []

    def __call__(self, *cmd, **kw):
        self.calls.append(cmd)
        if cmd[:3] == ("gh", "issue", "view"):
            canned = self.dst if "me/dst" in cmd else self.comments
            return json.dumps({"comments": canned.get(int(cmd[3]), [])})
        return ""

    @property
    def writes(self):
        return [c for c in self.calls if c[:3] == ("gh", "issue", "comment")]


def call(*argv, gh=None):
    """Run setup.main(argv) with a fake gh; return (exit code, stdout, fake)."""
    gh = gh or FakeGh({})
    setup.run, original = gh, setup.run
    out = io.StringIO()
    code = 0
    try:
        with contextlib.redirect_stdout(out):
            setup.main(list(argv))
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
        out.write(str(e.code) if isinstance(e.code, str) else "")
    finally:
        setup.run = original
    return code, out.getvalue(), gh


ANSWERS = {
    1: [comment("spec answer"), comment("a stranger", "NONE")],
    11: [
        comment("reject duplicates"),
        comment("night-flow stopped this"),
        comment("Merged into night/x"),
    ],
}


class CopyAnswers(unittest.TestCase):
    def test_without_yes_writes_nothing_and_prints_the_plan(self):
        code, out, gh = call("copy-answers", "me/src", "me/dst", gh=FakeGh(ANSWERS))
        self.assertEqual(code, 0)
        self.assertEqual(gh.writes, [])
        self.assertIn("me/src", out)
        self.assertIn("me/dst", out)
        self.assertIn("#1", out)
        self.assertIn("#11", out)
        self.assertIn("--yes", out)
        self.assertIn("nothing written", out)

    def test_with_yes_copies_only_owner_answers(self):
        code, _, gh = call("copy-answers", "me/src", "me/dst", "--yes", gh=FakeGh(ANSWERS))
        self.assertEqual(code, 0)
        bodies = sorted(c[c.index("--body") + 1] for c in gh.writes)
        self.assertEqual(bodies, ["reject duplicates", "spec answer"])
        self.assertTrue(all("me/dst" in c for c in gh.writes))

    def test_yes_can_come_first(self):
        _, _, gh = call("copy-answers", "--yes", "me/src", "me/dst", gh=FakeGh(ANSWERS))
        self.assertEqual(len(gh.writes), 2)

    def test_same_repo_is_refused(self):
        code, _, gh = call("copy-answers", "me/src", "me/src", "--yes", gh=FakeGh(ANSWERS))
        self.assertNotEqual(code, 0)
        self.assertEqual(gh.writes, [])

    def test_destination_with_comments_is_refused_even_for_the_plan(self):
        for args in (
            ("copy-answers", "me/src", "me/dst"),
            ("copy-answers", "me/src", "me/dst", "--yes"),
        ):
            gh = FakeGh(ANSWERS, dst={3: [comment("already here")]})
            code, out, _ = call(*args, gh=gh)
            self.assertNotEqual(code, 0)
            self.assertIn("already has", out)
            self.assertEqual(gh.writes, [])

    def test_nothing_to_copy_is_an_error_with_yes(self):
        code, _, gh = call("copy-answers", "me/src", "me/dst", "--yes", gh=FakeGh({}))
        self.assertNotEqual(code, 0)
        self.assertEqual(gh.writes, [])


class Prompt(unittest.TestCase):
    def prompt(self, run):
        code, out, _ = call("prompt", run)
        self.assertEqual(code, 0, out)
        return out.strip()

    def test_clean_run_has_no_owner_sentence_and_answers_run_has_it(self):
        clean, answers = self.prompt("B-clean"), self.prompt("B-answers")
        self.assertNotIn(OWNER_SENTENCE, clean)
        self.assertIn(OWNER_SENTENCE, answers)

    def test_b_runs_differ_only_in_repo_json_and_that_sentence(self):
        clean, answers = self.prompt("B-clean"), self.prompt("B-answers")

        def norm(s, repo, js):
            return s.replace(repo, "REPO").replace(js, "JSON").replace(" " + OWNER_SENTENCE, "")

        self.assertEqual(
            norm(clean, "nf-bench-spec-clean", "b-clean-run.json"),
            norm(answers, "nf-bench-spec-answers-2", "b-answers-run.json"),
        )
        self.assertIn("~/bench/nf-bench-spec-clean", clean)
        self.assertIn("~/bench/b-answers-run.json", answers)

    def test_b_prompt_is_the_unattended_command(self):
        for run in ("B-clean", "B-answers"):
            p = self.prompt(run)
            self.assertIn("/mattpocock-skills:implement-spec", p)
            self.assertIn(
                "--model claude-opus-5-5 --permission-mode auto --permission-prompts none", p
            )

    def test_a_prints_the_prep_session_command(self):
        p = self.prompt("A")
        self.assertIn("cd ~/bench/nf-bench-script && claude --model claude-opus-5-5", p)
        self.assertIn("/night-flow:prep", p)

    def test_unknown_run_fails(self):
        code, out, _ = call("prompt", "C")
        self.assertNotEqual(code, 0)
        self.assertIn("A", out)

    def test_prompt_never_calls_gh(self):
        _, _, gh = call("prompt", "B-clean")
        self.assertEqual(gh.calls, [])


class Readme(unittest.TestCase):
    text = (BENCH / "README.md").read_text()

    def test_opens_with_the_real_user_flow(self):
        first = re.findall(r"^## .*", self.text, re.M)[0]
        self.assertIn("user flow", first.lower())

    def test_run_commands_come_from_setup_prompt(self):
        self.assertNotIn('claude -p "/mattpocock-skills', self.text)
        for run in ("A", "B-clean", "B-answers"):
            self.assertIn(f"bench/setup.py prompt {run}", self.text)

    def test_copy_answers_step_uses_yes(self):
        self.assertTrue(re.search(r"setup\.py copy-answers .* --yes", self.text))


if __name__ == "__main__":
    unittest.main()
