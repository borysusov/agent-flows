"""The night fix step's verify: given its branch's worktree, the state before and an answer,
the problem it reports, or none; and its work through run_step."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import NEW_TEST, OLD_TEST, commit, git, identity
from fakes import nf

night_fix = nf.night_fix

TEST = "test/app.test.js"
DONE = {"status": "done", "message": "fixed 1", "left": []}
FINDINGS = ["api.js:3 PATCH mutates before validating (#3)"]


class NightFixVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket("night", self.wt, "review-fix/2026-12-05-000000", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", TEST: OLD_TEST}, "base")
        start = git("rev-parse", "HEAD", cwd=self.wt)
        self.start = start  # where the ticket's (or the night's) own work starts
        commit(self.wt, {TEST: OLD_TEST + "\n" + NEW_TEST}, "test: acceptance tests for #1")
        self.tests = nf.added_lines(self.wt, start)
        self.before = git("rev-parse", "HEAD", cwd=self.wt)
        (self.wt / ".night-flow").mkdir()
        (self.wt / ".git" / "info" / "exclude").write_text(".night-flow/\n")  # as a night has it

    def test_a_fix_commit_is_no_problem(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "review fix 1")
        self.assertIsNone(night_fix.verify(self.ticket, self.before, DONE))

    def test_done_without_a_commit_is_a_question(self):
        problem = night_fix.verify(self.ticket, self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            ("question", "the night fix agent said done but made no commits"),
        )

    def test_done_without_a_commit_that_leaves_every_finding_to_the_owner_is_no_problem(self):
        # 512: it found the change was the owner's call; left_all() checks it left them all
        left = {**DONE, "left": [{"finding": 1, "why": "the owner's call"}], "danger": "d"}
        self.assertIsNone(night_fix.verify(self.ticket, self.before, left))
        self.assertIsNone(night_fix.left_all(self.ticket, self.before, left, FINDINGS))
        self.assertEqual(night_fix.owner_reason(left), "the owner's call (danger: d)")

    def test_done_without_a_commit_that_leaves_only_some_findings_is_a_question(self):
        left = {**DONE, "left": [{"finding": 1, "why": "the owner's call"}]}
        problem = night_fix.left_all(self.ticket, self.before, left, [*FINDINGS, "b.js:1 x"])
        self.assertEqual(
            (problem.kind, str(problem)),
            ("question", "the night fix agent said done but made no commits"),
        )

    def test_a_fix_that_leaves_findings_but_commits_goes_on_to_merge(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "review fix 1")
        left = {**DONE, "left": [{"finding": 2, "why": "the owner's call"}]}
        self.assertIsNone(night_fix.verify(self.ticket, self.before, left))
        self.assertIsNone(night_fix.left_all(self.ticket, self.before, left, [*FINDINGS, "b"]))

    def test_leaving_findings_with_a_change_left_uncommitted_is_no_change(self):
        (self.wt / "app.js").write_text("x = 3\n")
        left = {**DONE, "left": [{"finding": 1, "why": "the owner's call"}]}
        problem = night_fix.verify(self.ticket, self.before, left)
        self.assertEqual(problem.kind, "no-change")

    def test_a_head_moved_back_over_existing_tests_is_tests_changed_not_no_commits(self):
        git("reset", "-q", "--hard", "HEAD~1", cwd=self.wt)  # no commit of its own
        problem = night_fix.verify(self.ticket._replace(start=self.start), self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            (
                "tests-changed",
                f"the night fix agent changed existing tests or CI workflows: {TEST}",
            ),
        )

    def test_leaving_findings_with_a_head_moved_back_over_existing_tests_is_tests_changed(self):
        git("reset", "-q", "--hard", "HEAD~1", cwd=self.wt)
        left = {**DONE, "left": [{"finding": 1, "why": "the owner's call"}]}
        problem = night_fix.verify(self.ticket._replace(start=self.start), self.before, left)
        self.assertEqual(problem.kind, "tests-changed")

    def test_a_changed_existing_test_or_workflow_is_tests_changed(self):
        commit(self.wt, {TEST: OLD_TEST.replace("500", "5000")}, "fix")
        commit(self.wt, {".github/workflows/ci.yml": "on: push\n"}, "fix")
        problem = night_fix.verify(self.ticket, self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            (
                "tests-changed",
                f"the night fix agent changed existing tests or CI workflows: {TEST}, "
                ".github/workflows/ci.yml",
            ),
        )

    def test_a_new_test_file_is_no_problem(self):
        commit(self.wt, {"app.js": "x = 2\n", "test/more.test.js": NEW_TEST}, "fix")
        self.assertIsNone(night_fix.verify(self.ticket, self.before, DONE))

    def test_a_test_a_ticket_added_tonight_may_be_edited(self):
        # the night's own tests are those after the night start tag
        git("tag", "night-start-2026-12-05", self.start, cwd=self.wt)
        commit(self.wt, {"test/sum.test.js": NEW_TEST}, "Sum (#2)")
        before = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {"test/sum.test.js": NEW_TEST + "// more\n", "app.js": "x = 2\n"}, "fix")
        ticket = self.ticket._replace(start="night-start-2026-12-05")
        self.assertIsNone(night_fix.verify(ticket, before, DONE))

    def test_its_brief_runs_the_fix_skill_on_the_numbered_findings(self):
        brief = night_fix.brief(
            self.ticket, date="2026-12-05", base="night/2026-12-05", findings=FINDINGS
        )
        self.assertEqual((brief.skill, brief.line, brief.on), ("fix", "", "2026-12-05"))
        self.assertEqual(list(brief.handoffs), ["findings"])
        self.assertIn(f"1. {FINDINGS[0]}\n", brief.handoffs["findings"])

    def run_step(self, edit=None, answer=None):
        def ask(ticket, prompt, kind, schema=None):
            n, wt = ticket.number, ticket.worktree
            self.assertEqual((n, kind, schema), ("night", "night-fix", nf.FIX_SCHEMA))
            self.assertEqual(prompt.split("\n\n")[0], "/night-flow:fix 2026-12-05")
            self.assertIn(FINDINGS[0], (wt / nf.handoff("findings")).read_text())
            if edit:
                edit(wt)
            return answer or DONE

        facts = {"date": "2026-12-05", "base": "night/2026-12-05", "findings": FINDINGS}
        return nf.run_step(ask, night_fix, self.ticket, tests=self.tests, facts=facts)

    def test_a_fix_that_stops_is_a_question(self):
        problem = self.run_step(answer={"status": "blocked", "message": "tests don't run"}).problem
        self.assertEqual(
            (problem.kind, str(problem)),
            ("question", "the night fix agent says blocked: tests don't run"),
        )

    def test_a_deleted_test_writer_line_stops_naming_the_file(self):
        drop = NEW_TEST.replace("  expect(sum(1, 2)).toBe(3)\n", "")
        problem = self.run_step(
            lambda wt: commit(wt, {TEST: OLD_TEST + "\n" + drop}, "review fix 1")
        ).problem
        self.assertEqual(problem.kind, "tests-changed")
        self.assertIn(f"the night fix agent changed the acceptance tests: {TEST}", str(problem))


if __name__ == "__main__":
    unittest.main()
