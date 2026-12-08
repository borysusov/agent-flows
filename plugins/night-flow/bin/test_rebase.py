"""The rebase step's verify: given a branch's worktree, the state before and an answer, the
problem it reports, or none; and its work through the shared runner."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from fakes import NEW_TEST, OLD_TEST, commit, git, identity, nf

rebase = nf.rebase

TEST = "test/app.test.js"
DONE = {"status": "done", "message": "ok"}


class RebaseVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", TEST: OLD_TEST}, "base")
        start = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {TEST: OLD_TEST + "\n" + NEW_TEST}, "test: acceptance tests for #1")
        self.tests = nf.added_lines(self.wt, start)
        git("switch", "-qc", "other", "HEAD~1", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 3\n"}, "other")
        git("switch", "-q", "-", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 2\n"}, "mine")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)

    def test_its_answer_has_nothing_more_to_check(self):
        # whether the branch now sits on the night branch decides another try, in the ship
        self.assertIsNone(rebase.verify(self.ticket, self.before, DONE))

    def test_its_brief_names_the_branch_and_what_it_goes_onto(self):
        brief = rebase.brief(nf.Ticket(4, self.wt, "ticket/4-x", None), onto="origin/night/x")
        self.assertEqual(
            brief, nf.Brief("rebase", "Rebase this branch (ticket/4-x) onto origin/night/x.", {})
        )

    def test_its_skill_runs_fast_checks_only_and_leaves_the_shared_rules_to_others(self):
        text = (Path(__file__).parent.parent / "skills" / "rebase" / "SKILL.md").read_text()
        for kept in ("keeping the intent of both sides", "run the fast checks", "--abort"):
            self.assertIn(kept, text)
        self.assertIn(nf.handoff("review-findings"), text)  # context for a later rebase
        for repeated in ("followUps", "$TMPDIR", "already-failing.md", "full suite", "e2e"):
            self.assertNotIn(repeated, text)

    def run_step(self, edit=None, answer=None):
        def ask(ticket, prompt, kind, schema=None):
            wt = ticket.worktree
            self.assertEqual((kind, schema), ("rebase", nf.STATUS_SCHEMA))
            self.assertTrue(prompt.startswith("/night-flow:rebase 1\n\nRebase this"), prompt)
            if edit:
                edit(wt)
            return answer or DONE

        facts = {"onto": "other"}
        return nf.run_step(ask, rebase, self.ticket, tests=self.tests, facts=facts)

    def conflict(self, wt):
        subprocess.run(["git", "rebase", "other"], cwd=wt, capture_output=True, check=False)

    def test_a_rebase_left_unfinished_is_aborted(self):
        # moved from the old per-step tests
        problem = self.run_step(self.conflict, {"status": "blocked", "message": "no"}).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("rebase", "the rebase agent says blocked: no")
        )
        self.assertFalse((self.wt / ".git" / "rebase-merge").exists())
        self.assertFalse((self.wt / ".git" / "rebase-apply").exists())
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.wt), self.before)

    def test_done_on_an_unfinished_rebase_is_aborted_too(self):
        self.assertIsNone(self.run_step(self.conflict).problem)
        self.assertFalse((self.wt / ".git" / "rebase-merge").exists())

    def test_a_deleted_test_writer_line_stops_naming_the_file(self):
        drop = NEW_TEST.replace("  expect(sum(1, 2)).toBe(3)\n", "")
        problem = self.run_step(
            lambda wt: commit(wt, {TEST: OLD_TEST + "\n" + drop}, "rebase")
        ).problem
        self.assertEqual(problem.kind, "tests-changed")
        self.assertIn(f"the rebase agent changed the acceptance tests: {TEST}", str(problem))


if __name__ == "__main__":
    unittest.main()
