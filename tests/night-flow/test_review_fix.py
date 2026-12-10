"""The review fix step's verify: given a ticket's worktree, the state before and an answer,
the problem it reports, or none; and its work through run_step."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import GO_DJANGO_JEST_TEST_PATHS, NEW_TEST, OLD_TEST, commit, git, identity
from fakes import PLUGIN, nf

review_fix = nf.review_fix

TEST = "test/app.test.js"
DONE = {"status": "done", "message": "ok"}


class ReviewFixVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", TEST: OLD_TEST}, "base")
        start = git("rev-parse", "HEAD", cwd=self.wt)
        self.start = start  # where the ticket's (or the night's) own work starts
        commit(self.wt, {TEST: OLD_TEST + "\n" + NEW_TEST}, "test: acceptance tests for #1")
        self.tests = nf.added_lines(self.wt, start)
        self.before = git("rev-parse", "HEAD", cwd=self.wt)
        (self.wt / ".night-flow").mkdir()

    def test_a_fix_commit_is_no_problem(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "fix: review findings")
        self.assertIsNone(review_fix.verify(self.ticket, self.before, DONE))

    def test_no_commit_is_no_problem_either_the_second_review_decides(self):
        self.assertIsNone(review_fix.verify(self.ticket, self.before, DONE))

    def test_a_changed_existing_test_or_workflow_is_tests_changed(self):
        commit(self.wt, {TEST: OLD_TEST.replace("500", "5000")}, "fix")
        commit(self.wt, {".github/workflows/ci.yml": "on: push\n"}, "fix")
        problem = review_fix.verify(self.ticket, self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            (
                "tests-changed",
                f"the review fix agent changed existing tests or CI workflows: {TEST}, "
                ".github/workflows/ci.yml",
            ),
        )

    def test_a_changed_golden_snapshot_or_django_test_file_is_tests_changed(self):
        # #386: the guard reads the same test-path rule as the test writer's verify
        for path in GO_DJANGO_JEST_TEST_PATHS:
            with self.subTest(path=path):
                git("reset", "-q", "--hard", self.start, cwd=self.wt)
                commit(self.wt, {path: "old\n"}, "base")
                base = git("rev-parse", "HEAD", cwd=self.wt)  # the test was there before
                commit(self.wt, {path: "new\n"}, "fix")
                problem = review_fix.verify(self.ticket._replace(start=base), base, DONE)
                self.assertEqual(
                    (problem.kind, str(problem)),
                    (
                        "tests-changed",
                        f"the review fix agent changed existing tests or CI workflows: {path}",
                    ),
                )

    def test_a_new_test_file_is_no_problem(self):
        commit(self.wt, {"app.js": "x = 2\n", "test/more.test.js": NEW_TEST}, "fix")
        self.assertIsNone(review_fix.verify(self.ticket, self.before, DONE))

    def test_a_test_the_build_added_may_be_improved(self):
        # only a test that existed when the ticket started is out of bounds
        commit(self.wt, {"test/weak.test.js": "it('runs')\n"}, "build (#1)")
        before = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {"test/weak.test.js": NEW_TEST}, "fix: a real check")
        ticket = self.ticket._replace(start=self.start)
        self.assertIsNone(review_fix.verify(ticket, before, DONE))

    def test_lines_an_earlier_ticket_added_tonight_to_an_existing_test_may_change(self):
        # #437: an existing test's lines are those it had at the night's start (`start`)
        ticket = self.ticket._replace(start=self.start)
        commit(self.wt, {TEST: OLD_TEST + "\n" + NEW_TEST.replace("3)", "3.0)")}, "fix")
        self.assertIsNone(review_fix.verify(ticket, self.before, DONE))
        commit(self.wt, {TEST: OLD_TEST.replace("500", "5000")}, "fix")  # the start's lines
        self.assertEqual(review_fix.verify(ticket, self.before, DONE).kind, "tests-changed")

    def test_its_brief_names_the_findings_and_the_pr_body(self):
        brief = review_fix.brief(self.ticket, ["app.js:1 wrong"])
        handed = {"review-findings": nf.findings_md("#1", ["app.js:1 wrong"])}
        self.assertEqual((brief.skill, brief.handoffs), ("review-fix", handed))
        self.assertIn(nf.handoff("review-findings"), brief.line)
        self.assertIn(nf.handoff("pr"), brief.line)

    def test_its_skill_leaves_the_shared_rules_and_the_full_suite_to_others(self):
        text = (PLUGIN / "skills" / "review-fix" / "SKILL.md").read_text()
        self.assertIn("a second review decides", text)
        for repeated in ("followUps", "$TMPDIR", "already-failing.md", "full suite", "e2e"):
            self.assertNotIn(repeated, text)

    def run_step(self, edit=None, answer=None):
        def ask(ticket, prompt, kind, schema=None):
            wt = ticket.worktree
            self.assertEqual((kind, schema), ("review-fix", nf.STATUS_SCHEMA))
            self.assertTrue(prompt.startswith("/night-flow:review-fix 1\n\n"), prompt)
            if edit:
                edit(wt)
            return answer or DONE

        return nf.run_step(
            ask, review_fix, self.ticket, tests=self.tests, facts={"findings": ["a"]}
        )

    def test_a_fix_that_stops_is_a_review_problem(self):
        problem = self.run_step(answer={"status": "blocked", "message": "1 is wrong"}).problem
        self.assertEqual(
            (problem.kind, str(problem)),
            ("review", "the review fix agent says blocked: 1 is wrong"),
        )

    def test_a_deleted_test_writer_line_stops_naming_the_file(self):
        drop = NEW_TEST.replace("  expect(sum(1, 2)).toBe(3)\n", "")
        problem = self.run_step(
            lambda wt: commit(wt, {TEST: OLD_TEST + "\n" + drop}, "fix")
        ).problem
        self.assertEqual(problem.kind, "tests-changed")
        self.assertIn(f"the review fix agent changed the acceptance tests: {TEST}", str(problem))


if __name__ == "__main__":
    unittest.main()
