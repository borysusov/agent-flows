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
        def ask(ticket, prompt, kind, schema=None):
            self.assertEqual((kind, schema), ("ticket-review", nf.REVIEW_SCHEMA))
            return {"status": "blocked", "message": "empty diff"}

        problem = nf.run_step(ask, ticket_review, self.ticket).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("review", "the ticket review says blocked: empty diff")
        )


class LocatedFindings(unittest.TestCase):
    """A finding's `file:line` must be a real line in the worktree before a fix reads it."""

    def setUp(self):
        self.wt = Path(tempfile.mkdtemp())
        (self.wt / "src").mkdir()
        (self.wt / "src" / "sum.js").write_text("a\nb\nc\n")

    def test_real_lines_and_no_lines_are_kept_the_rest_dropped_with_their_pointer(self):
        findings = [
            "src/sum.js:3 spec: an empty list throws",
            "`src/sum.js:2-3` standards: a magic number",
            "no line named: the README is stale",
            "see https://example.com:8080/x, the docs",
            "src/sum.js:4 spec: past its end",
            "src/sum.js:0 spec: before its start",
            "src/gone.js:1 spec: no such file",
            "src/sum.js:1 and src/gone.js:2 together",
        ]
        kept, dropped = ticket_review.located(self.wt, findings)
        self.assertEqual(kept, findings[:4])
        self.assertEqual(
            [p for p, _ in dropped],
            ["src/sum.js:4", "src/sum.js:0", "src/gone.js:1", "src/gone.js:2"],
        )
        self.assertEqual([f for _, f in dropped], findings[4:])


class PartialClaim(unittest.TestCase):
    """The build's partial claim, as the script keeps it after the ticket review answers it."""

    def test_rejected_drops_it_confirmed_or_no_answer_keeps_it(self):
        why = "only the parser"
        self.assertEqual(ticket_review.partial(why, {"partial": "rejected"}), "")
        self.assertEqual(ticket_review.partial(why, {"partial": "confirmed"}), why)
        self.assertEqual(ticket_review.partial(why, {}), why)
        self.assertEqual(ticket_review.partial("", {"partial": "confirmed"}), "")


if __name__ == "__main__":
    unittest.main()
