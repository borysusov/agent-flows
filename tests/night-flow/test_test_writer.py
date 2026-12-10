"""The test writer step's verify: given a ticket's worktree, the state before and an answer,
the problem it reports, or none."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import GO_DJANGO_JEST_TEST_PATHS, commit, git, identity
from fakes import nf

test_writer = nf.test_writer

BY_HAND = "## Acceptance criteria\n\n- [ ] Checked by hand: the page looks right\n"
TESTABLE = "## Acceptance criteria\n\n- [ ] sum(1, 2) is 3\n"


class TestWriterVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.record = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        (self.wt / ".git" / "info" / "exclude").write_text(".night-flow/\n")  # as a night has it
        commit(self.wt, {"app.js": "x = 1\n"}, "base")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)

    def ticket(self, text):
        (self.wt / nf.handoff("ticket")).parent.mkdir(exist_ok=True)
        (self.wt / nf.handoff("ticket")).write_text(text)

    def test_done_with_committed_tests_is_no_problem(self):
        commit(self.wt, {"test/sum.test.js": "it('sums')\n"}, "test: acceptance tests")
        answer = {"status": "done", "message": "one test"}
        self.assertIsNone(test_writer.verify(self.record, self.before, answer))

    def test_test_support_files_are_test_files(self):
        support = {
            "conftest.py": "import pytest\n",
            "playwright.config.ts": "export default {}\n",
            "cypress/support/e2e.js": "\n",
            "fixtures/users.json": "[]\n",
            "src/__mocks__/api.js": "\n",
        }
        commit(self.wt, {"test/sum.test.js": "it('sums')\n", **support}, "test: acceptance")
        answer = {"status": "done", "message": "one test"}
        self.assertIsNone(test_writer.verify(self.record, self.before, answer))

    def test_golden_snapshot_and_django_test_files_are_test_files(self):
        # #386: Go's testdata/, Django's tests.py, Jest's snapshots
        for path in GO_DJANGO_JEST_TEST_PATHS:
            with self.subTest(path=path):
                git("reset", "-q", "--hard", self.before, cwd=self.wt)
                commit(self.wt, {"test/sum.test.js": "it('sums')\n", path: "x\n"}, "test")
                answer = {"status": "done", "message": "one test"}
                self.assertIsNone(test_writer.verify(self.record, self.before, answer))

    def test_done_without_a_commit_is_a_no_change_problem(self):
        problem = test_writer.verify(self.record, self.before, {"status": "done", "message": "ok"})
        self.assertEqual(problem.kind, "no-change")
        self.assertEqual(str(problem), "the test writer said done but made no commits")

    def test_changes_left_uncommitted_are_a_no_change_problem_whatever_it_answers(self):
        self.ticket(BY_HAND)
        commit(self.wt, {"test/sum.test.js": "it('sums')\n"}, "test: acceptance tests")
        (self.wt / "app.js").write_text("x = 9\n")
        for status in ("done", test_writer.NO_TESTS):
            problem = test_writer.verify(
                self.record, self.before, {"status": status, "message": ""}
            )
            self.assertEqual(problem.kind, "no-change")
            self.assertIn("the test writer left changes it didn't commit", str(problem))
            self.assertIn("app.js", str(problem))

    def test_a_commit_outside_test_files_is_tests_changed_naming_the_files(self):
        # #321: a stub or a source edit would become protected and stop the build
        commit(
            self.wt,
            {"test/sum.test.js": "it('sums')\n", "app.js": "x = 2\n", "src/sum.js": "stub\n"},
            "test: acceptance tests",
        )
        problem = test_writer.verify(self.record, self.before, {"status": "done", "message": ""})
        self.assertEqual(problem.kind, "tests-changed")
        self.assertEqual(
            str(problem), "the test writer committed files that aren't tests: app.js, src/sum.js"
        )

    def test_no_tests_with_a_commit_is_tests_changed(self):
        self.ticket(BY_HAND)
        commit(self.wt, {"test/sum.test.js": "it('sums')\n"}, "test: acceptance tests")
        answer = {"status": test_writer.NO_TESTS, "message": "every criterion is by hand"}
        problem = test_writer.verify(self.record, self.before, answer)
        self.assertEqual(problem.kind, "tests-changed")
        self.assertEqual(
            str(problem), "the test writer said no-tests but committed: test/sum.test.js"
        )

    def test_no_tests_is_a_question_whatever_the_ticket_file_says(self):
        # #321: the script runs no test writer on an all-by-hand ticket, so a ticket file
        # that says so now was rewritten in the worktree, which proves nothing
        for text in (TESTABLE, BY_HAND):
            self.ticket(text)
            answer = {"status": test_writer.NO_TESTS, "message": "nothing to test"}
            problem = test_writer.verify(self.record, self.before, answer)
            self.assertEqual(problem.kind, "question")
            self.assertEqual(
                str(problem),
                "the test writer says blocked: it found nothing to test, but not every acceptance "
                "criterion is marked by hand: nothing to test",
            )


SEAM = {"path": "scripts/frames.mjs", "export": "recorded", "why": "it lives in a plain script"}


class Seams(unittest.TestCase):
    """#445: a criterion whose logic has no importable seam yet: the test writer tests a new
    module or export it names, and says so in its answer."""

    def test_its_answer_may_name_seams_with_a_path_an_export_and_why(self):
        seams = test_writer.SCHEMA["properties"]["seams"]
        self.assertEqual(seams["items"]["required"], ["path", "export", "why"])
        self.assertNotIn("seams", test_writer.SCHEMA["required"])

    def test_seams_keeps_only_whole_ones(self):
        answer = {"seams": [SEAM, {"path": "a.js"}, {**SEAM, "export": " "}, "x"]}
        self.assertEqual(test_writer.seams(answer), [SEAM])
        self.assertEqual(test_writer.seams({"seams": "none"}), [])
        self.assertEqual(test_writer.seams({}), [])


if __name__ == "__main__":
    unittest.main()
