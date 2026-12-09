"""The night review step's verify: given the night branch's worktree, the state before and an
answer, the problem it reports, or none; and its work through run_step."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import commit, git, identity
from fakes import nf

night_review = nf.night_review

DONE = {"status": "done", "message": "# Review", "findings": [], "covered": []}


class NightReviewVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket("night", self.wt, None, None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", "snap.txt": "old\n"}, "base")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)

    def test_a_review_that_only_read_the_code_is_no_problem(self):
        self.assertIsNone(night_review.verify(self.ticket, self.before, DONE))

    def test_a_snapshot_its_test_run_rewrote_is_undone_whatever_it_answers(self):
        (self.wt / "snap.txt").write_text("new\n")
        problem = self.run_step({"status": "blocked", "message": "no diff"}).problem
        self.assertEqual(problem.kind, "review")
        self.assertEqual((self.wt / "snap.txt").read_text(), "old\n")

    def test_a_rewritten_snapshot_is_no_problem(self):
        (self.wt / "snap.txt").write_text("new\n")
        self.assertEqual(self.run_step(DONE), nf.Outcome(DONE, None))

    def test_a_review_that_commits_is_a_review_problem(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "review")
        problem = night_review.verify(self.ticket, self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            ("review", "the night review committed; it may only read the code"),
        )

    def test_its_brief_runs_the_review_skill_on_the_nights_date(self):
        self.assertEqual(
            night_review.brief(self.ticket, date="2026-12-05"),
            nf.Brief("review", "", {}, on="2026-12-05"),
        )

    def test_after_a_failed_setup_its_brief_says_so(self):
        brief = night_review.brief(self.ticket, date="2026-12-05", setup_failed="npm ci failed")
        self.assertEqual(brief.handoffs, {"setup-failed": "npm ci failed\n"})

    def run_step(self, answer):
        def ask(ticket, prompt, kind, schema=None):
            n = ticket.number
            self.assertEqual(n, "night")  # names its run file and its board line
            self.assertEqual((kind, schema), ("night-review", nf.NIGHT_REVIEW_SCHEMA))
            self.assertEqual(prompt.split("\n\n")[0], "/night-flow:review 2026-12-05")
            return answer

        return nf.run_step(ask, night_review, self.ticket, facts={"date": "2026-12-05"})

    def test_a_review_that_answers_is_its_answer(self):
        self.assertEqual(self.run_step(DONE), nf.Outcome(DONE, None))

    def test_a_review_that_stops_is_a_review_problem(self):
        problem = self.run_step({"status": "blocked", "message": "no diff"}).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("review", "the night review says blocked: no diff")
        )


if __name__ == "__main__":
    unittest.main()
