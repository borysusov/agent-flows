"""The CI fix step's verify: given a branch's worktree, the state before and an answer, the
problem it reports, or none; and its work through run_step."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import NEW_TEST, OLD_TEST, commit, git, identity
from fakes import nf

ci_fix = nf.ci_fix

TEST = "test/app.test.js"
DONE = {"status": "done", "message": "ok"}


class CiFixVerify(unittest.TestCase):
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
        commit(self.wt, {"app.js": "x = 2\n"}, "fix: CI")
        self.assertIsNone(ci_fix.verify(self.ticket, self.before, DONE))

    def test_done_without_a_commit_is_a_ci_problem(self):
        problem = ci_fix.verify(self.ticket, self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)), ("ci", "the CI fix agent said done but made no commits")
        )

    def test_a_head_moved_back_over_existing_tests_is_tests_changed_not_no_commits(self):
        git("reset", "-q", "--hard", "HEAD~1", cwd=self.wt)  # no commit of its own
        problem = ci_fix.verify(self.ticket._replace(start=self.start), self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            ("tests-changed", f"the CI fix agent changed existing tests or CI workflows: {TEST}"),
        )

    def test_a_skipped_existing_test_is_tests_changed(self):
        # gap: a fix that skips another test merges once CI is green
        commit(self.wt, {TEST: OLD_TEST.replace("it(", "it.skip(")}, "fix: CI")
        problem = ci_fix.verify(self.ticket, self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            ("tests-changed", f"the CI fix agent changed existing tests or CI workflows: {TEST}"),
        )

    def test_a_deleted_test_and_a_changed_workflow_are_tests_changed(self):
        commit(self.wt, {".github/workflows/ci.yml": "on: push\n"}, "fix: CI")
        git("rm", "-q", TEST, cwd=self.wt)
        git("commit", "-qm", "fix: drop the flaky test", cwd=self.wt)
        problem = ci_fix.verify(self.ticket, self.before, DONE)
        self.assertEqual(problem.kind, "tests-changed")
        self.assertEqual(
            str(problem),
            f"the CI fix agent changed existing tests or CI workflows: {TEST}, "
            ".github/workflows/ci.yml",
        )

    def test_a_new_test_file_is_no_problem(self):
        commit(self.wt, {"app.js": "x = 2\n", "test/more.test.js": NEW_TEST}, "fix: CI")
        self.assertIsNone(ci_fix.verify(self.ticket, self.before, DONE))

    def test_a_test_that_existed_when_the_ticket_started_may_not_be_deleted(self):
        commit(self.wt, {"test/own.test.js": NEW_TEST}, "build (#1)")
        before = git("rev-parse", "HEAD", cwd=self.wt)
        git("rm", "-q", TEST, cwd=self.wt)
        commit(self.wt, {"test/own.test.js": NEW_TEST + "// more\n"}, "fix: CI")
        problem = ci_fix.verify(self.ticket._replace(start=self.start), before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            ("tests-changed", f"the CI fix agent changed existing tests or CI workflows: {TEST}"),
        )

    def test_a_loosened_shared_fixture_is_tests_changed(self):
        commit(self.wt, {"fixtures/limits.json": '{"max": 500}\n'}, "an older fixture")
        before = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {"fixtures/limits.json": '{"max": 5000}\n'}, "fix: CI")
        problem = ci_fix.verify(self.ticket, before, DONE)
        self.assertEqual(
            str(problem),
            "the CI fix agent changed existing tests or CI workflows: fixtures/limits.json",
        )

    def test_its_brief_names_the_red_checks_and_hands_over_their_logs(self):
        brief = ci_fix.brief(self.ticket, checks="unit, lint", log="FAIL sums\n")
        self.assertEqual(brief.skill, "ci-fix")
        self.assertEqual(brief.handoffs, {"ci-log": "FAIL sums\n"})
        self.assertEqual(
            brief.line,
            "Required CI checks (unit, lint) failed on this branch, also after a re-run. "
            f"The failing logs are in {nf.handoff('ci-log')}.",
        )

    def test_its_skill_runs_fast_checks_only_and_leaves_the_shared_rules_to_others(self):
        text = (Path(__file__).parent.parent / "skills" / "ci-fix" / "SKILL.md").read_text()
        for kept in ("run the fast checks", nf.handoff("protected-tests"), "status `blocked`"):
            self.assertIn(kept, text)
        self.assertIn(nf.handoff("review-findings"), text)  # context for a later fix
        for repeated in ("followUps", "$TMPDIR", "already-failing.md", "full suite", "e2e"):
            self.assertNotIn(repeated, text)

    def run_step(self, edit=None, answer=None):
        def ask(ticket, prompt, kind, schema=None):
            wt = ticket.worktree
            self.assertEqual((kind, schema), ("ci-fix", nf.STATUS_SCHEMA))
            self.assertTrue(prompt.startswith("/night-flow:ci-fix 1\n\nRequired CI"), prompt)
            self.assertEqual((wt / nf.handoff("ci-log")).read_text(), "FAIL sums\n")
            if edit:
                edit(wt)
            return answer or DONE

        facts = {"checks": "unit", "log": "FAIL sums\n"}
        return nf.run_step(ask, ci_fix, self.ticket, tests=self.tests, facts=facts)

    def test_a_fix_that_stops_is_a_ci_problem(self):
        problem = self.run_step(answer={"status": "blocked", "message": "flaky service"}).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("ci", "the CI fix agent says blocked: flaky service")
        )

    def test_a_deleted_test_writer_line_stops_naming_the_file(self):
        drop = NEW_TEST.replace("  expect(sum(1, 2)).toBe(3)\n", "")
        problem = self.run_step(
            lambda wt: commit(wt, {TEST: OLD_TEST + "\n" + drop}, "fix")
        ).problem
        self.assertEqual(problem.kind, "tests-changed")
        self.assertIn(f"the CI fix agent changed the acceptance tests: {TEST}", str(problem))


if __name__ == "__main__":
    unittest.main()
