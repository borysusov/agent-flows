"""The ticket review step's verify: given a ticket's worktree, the state before and an answer,
the problem it reports, or none; and its work through run_step."""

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
        def ask(ticket, prompt, kind, schema=None):
            (ticket.worktree / "snap.txt").write_text("new\n")
            return DONE

        self.assertEqual(nf.run_step(ask, ticket_review, self.ticket), nf.Outcome(DONE, None))
        self.assertEqual((self.wt / "snap.txt").read_text(), "old\n")

    def test_only_done_is_done_for_a_review_so_no_tests_stops_it_as_a_review(self):
        no_tests = {"status": nf.test_writer.NO_TESTS, "message": "nothing to test"}
        problem = nf.run_step(lambda *a, **k: no_tests, ticket_review, self.ticket).problem
        self.assertEqual(
            (problem.kind, str(problem)),
            ("review", "the ticket review says no-tests: nothing to test"),
        )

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

    def test_only_a_pointer_that_looks_like_a_file_is_checked(self):
        # a time, a port or a ratio is no file: the finding stays (#320)
        findings = [
            "the job runs at 12:30 and fails",
            "it calls localhost:3000 in the test",
            "the ratio 16:9 is hard-coded",
            "it posts to example.com:443 with no timeout",
            "the client dials api.internal:8080 by hand",
            "gone.js:1 names no file here, so it is no claim",
        ]
        self.assertEqual(ticket_review.located(self.wt, findings), (findings, []))

    def test_a_bare_file_name_is_the_one_tracked_file_with_that_name(self):
        # `sum.js:3` for src/sum.js; a name two tracked files share points nowhere (#320)
        identity(self)
        (self.wt / "lib").mkdir()
        (self.wt / "lib" / "util.js").write_text("a\n")
        (self.wt / "src" / "util.js").write_text("a\n")
        git("init", "-q", cwd=self.wt)
        git("add", ".", cwd=self.wt)
        found = ["sum.js:3 spec: an empty list throws"]
        self.assertEqual(ticket_review.located(self.wt, found), (found, []))
        past = ["sum.js:4 spec: past its end"]
        self.assertEqual(ticket_review.located(self.wt, past), ([], [("sum.js:4", past[0])]))
        # a name two tracked files share names no one file: no claim to check
        shared = ["util.js:1 standards: two files"]
        self.assertEqual(ticket_review.located(self.wt, shared), (shared, []))


class Skill(unittest.TestCase):
    SKILL = Path(__file__).parent.parent / "skills" / "ticket-review" / "SKILL.md"
    SMELLS = (
        "Mysterious Name",
        "Duplicated Code",
        "Feature Envy",
        "Data Clumps",
        "Primitive Obsession",
        "Repeated Switches",
        "Shotgun Surgery",
        "Divergent Change",
        "Speculative Generality",
        "Message Chains",
        "Middle Man",
        "Refused Bequest",
    )

    def test_it_leaves_an_empty_diff_to_the_script(self):
        # #322: the build's verify stops a change with no file (no-change) before the review
        text = self.SKILL.read_text()
        self.assertNotIn("the diff is empty", text)
        self.assertIn("an empty diff never reaches you", text)

    def test_it_says_a_finding_with_no_real_line_still_counts(self):
        # #320: it only stays out of the fix's input
        self.assertIn("stays out of the fix but still stops the ticket", self.SKILL.read_text())

    def test_its_standards_axis_carries_code_review_s_smell_list_with_credit(self):
        # #374: copied in, since a night run can't use code-review itself
        text = self.SKILL.read_text()
        for smell in self.SMELLS:
            self.assertIn(f"**{smell}**", text)
        self.assertIn("Matt Pocock's `code-review` skill", text)
        self.assertIn("documented rules win", text)

    def test_it_keeps_none_of_code_review_s_questions_fetches_or_subagents(self):
        # #374: nobody answers a night run, and it reads the ticket from its handoff file
        text = self.SKILL.read_text().lower()
        for interactive in ("ask the user", "gh issue", "subagent", "sub-agent", "setup-matt"):
            self.assertNotIn(interactive, text)

    def test_a_smell_alone_goes_in_the_message_not_the_findings(self):
        # findings stop the ticket, and a smell is a judgement call, not a broken rule
        text = self.SKILL.read_text()
        self.assertIn("never a finding on its own", text)
        self.assertIn("a possible smell goes in `message`", text)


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
