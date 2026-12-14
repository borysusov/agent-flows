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

    def test_no_tests_with_no_commit_is_no_problem_for_verify(self):
        # #514: whether existing tests cover the ticket, the flow checks with uncovered()
        answer = {"status": test_writer.NO_TESTS, "message": "covered already"}
        self.assertIsNone(test_writer.verify(self.record, self.before, answer))


SUM = "`sum(1, 2)` returns 3"


class Covered(unittest.TestCase):
    """#514: a no-tests answer names, for each criterion not by hand, the existing test files
    that cover it; the script checks each one is committed on the ticket's branch."""

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"test/sum.test.js": "it('sums')\n", "app.js": "x\n"}, "base")

    def problem(self, tests, needed=(SUM,)):
        answer = {
            "status": "no-tests",
            "message": "",
            "coveredBy": [{"criterion": SUM, "tests": tests}],
        }
        found = test_writer.covered(answer, list(needed))
        problem = test_writer.uncovered(self.wt, found)
        return problem and (problem.kind, str(problem))

    def test_a_committed_file_for_each_criterion_covers_the_ticket(self):
        self.assertIsNone(self.problem(["test/sum.test.js", "./test/sum.test.js"]))

    def test_an_untracked_file_or_a_folder_is_not_on_the_branch(self):
        (self.wt / "test" / "new.test.js").write_text("it('x')\n")
        for path in ("test/new.test.js", "test/*.test.js"):
            with self.subTest(path=path):
                self.assertEqual(
                    self.problem([path]),
                    (
                        "question",
                        f"the test writer said no-tests, naming tests not on the branch: {path}",
                    ),
                )

    def test_a_path_outside_the_repo_is_refused_before_git_reads_it(self):
        for path in ("../x.test.js", "/abs/sum.test.js", "test/../../x.test.js"):
            with self.subTest(path=path):
                self.assertEqual(
                    self.problem([path]),
                    (
                        "question",
                        f"the test writer said no-tests, naming tests outside the repo: {path}",
                    ),
                )

    def test_files_on_branch_are_the_committed_files_among_the_paths(self):
        (self.wt / "test" / "new.test.js").write_text("it('x')\n")
        paths = ["test/sum.test.js", "test/new.test.js", "test", "app.js", "gone.js"]
        self.assertEqual(nf.files_on_branch(self.wt, paths), ["test/sum.test.js", "app.js"])

    def test_a_file_that_isnt_a_test_doesnt_cover_a_criterion(self):
        # only test files count, by the one test-path rule
        self.assertEqual(
            self.problem(["test/sum.test.js", "app.js"]),
            ("question", "the test writer said no-tests, naming files that aren't tests: app.js"),
        )

    def test_a_criterion_the_answer_names_no_file_for_is_named(self):
        self.assertEqual(
            self.problem(["test/sum.test.js"], needed=(SUM, "the header shows it")),
            (
                "question",
                "the test writer said no-tests, naming no existing test for: the header shows it",
            ),
        )

    def test_a_criterion_the_ticket_doesnt_have_covers_nothing(self):
        answer = {"coveredBy": [{"criterion": "something else", "tests": ["test/sum.test.js"]}]}
        self.assertEqual(test_writer.covered(answer, [SUM]), [{"criterion": SUM, "tests": []}])

    def test_a_malformed_answer_covers_nothing(self):
        for said in (None, "x", ["x", {"criterion": SUM, "tests": "test/sum.test.js"}]):
            with self.subTest(said=said):
                found = test_writer.covered({"coveredBy": said}, [SUM])
                self.assertEqual(found, [{"criterion": SUM, "tests": []}])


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
