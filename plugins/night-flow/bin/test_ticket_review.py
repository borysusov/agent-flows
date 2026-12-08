"""The ticket review step's verify: given a ticket's worktree, the state before and an answer,
the problem it reports, or none; and its work through the shared runner."""

import tempfile
import unittest
from pathlib import Path

from fakes import commit, git, identity, nf

ticket_review = nf.ticket_review

DONE = {"status": "done", "message": "ok", "findings": []}


class TicketReviewVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", "snap.txt": "old\n"}, "base")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)

    def test_a_review_that_only_read_the_code_is_no_problem(self):
        self.assertIsNone(ticket_review.verify(self.ticket, self.before, DONE))

    def test_a_review_whose_test_run_rewrites_a_snapshot_passes_and_is_undone(self):
        (self.wt / "snap.txt").write_text("new\n")
        ticket_review.tidy(self.ticket)
        self.assertIsNone(ticket_review.verify(self.ticket, self.before, DONE))
        self.assertEqual((self.wt / "snap.txt").read_text(), "old\n")

    def test_a_review_that_commits_is_a_review_problem(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "review")
        problem = ticket_review.verify(self.ticket, self.before, DONE)
        self.assertEqual(problem.kind, "review")
        self.assertEqual(str(problem), "the ticket review committed; it may only read the code")

    def test_its_brief_runs_the_ticket_review_skill(self):
        self.assertEqual(ticket_review.brief(self.ticket), nf.Brief("ticket-review", "", {}))

    def test_a_review_that_stops_is_a_review_problem(self):
        def ask(n, wt, prompt, kind, schema=None, cfg=None):
            self.assertEqual((kind, schema), ("ticket-review", nf.REVIEW_SCHEMA))
            return {"status": "blocked", "message": "empty diff"}

        problem = nf.run_step(ask, ticket_review, self.ticket).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("review", "the ticket review says blocked: empty diff")
        )


if __name__ == "__main__":
    unittest.main()
