"""The ticket review step's verify: given a ticket's worktree, the state before and an answer,
the problem it reports, or none; and its work through run_step."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import commit, git, identity
from fakes import PLUGIN, nf

ticket_review = nf.ticket_review

DONE = {"status": "done", "message": "ok", "findings": []}


DIFF = {"diff": "+x = 2"}  # the facts a ticket review's brief takes


class TicketReviewVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", "snap.txt": "old\n"}, "base")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)
        (self.wt / ".night-flow").mkdir()

    def test_a_review_that_only_read_the_code_is_no_problem(self):
        self.assertIsNone(ticket_review.verify(self.ticket, self.before, DONE))

    def test_a_review_whose_test_run_rewrites_a_snapshot_passes_and_is_undone(self):
        def ask(ticket, prompt, kind, schema=None):
            (ticket.worktree / "snap.txt").write_text("new\n")
            return DONE

        self.assertEqual(
            nf.run_step(ask, ticket_review, self.ticket, facts=DIFF), nf.Outcome(DONE, None)
        )
        self.assertEqual((self.wt / "snap.txt").read_text(), "old\n")

    def test_only_done_is_done_for_a_review_so_no_tests_stops_it_as_a_review(self):
        no_tests = {"status": nf.test_writer.NO_TESTS, "message": "nothing to test"}
        problem = nf.run_step(
            lambda *a, **k: no_tests, ticket_review, self.ticket, facts=DIFF
        ).problem
        self.assertEqual(
            (problem.kind, str(problem)),
            ("review", "the ticket review says no-tests: nothing to test"),
        )

    def test_a_review_that_commits_is_a_review_problem(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "review")
        problem = ticket_review.verify(self.ticket, self.before, DONE)
        self.assertEqual(problem.kind, "review")
        self.assertEqual(str(problem), "the ticket review committed; it may only read the code")

    def test_its_brief_hands_over_the_diff_and_clears_what_this_look_must_not_read(self):
        brief = ticket_review.brief(self.ticket, "+x = 2")
        self.assertEqual(brief.skill, "ticket-review")
        self.assertEqual(
            brief.handoffs,
            {
                "diff": "+x = 2\n",
                "stale-docs": None,
                "partial": None,
                "review-findings": None,
                "red-flags": None,
                "checks": None,
            },
        )

    def test_its_first_look_reads_the_partial_claim_its_second_the_findings(self):
        first = ticket_review.brief(
            self.ticket, "+x", stale="- README.md:3 names x\n", partial="only the parser"
        )
        self.assertEqual(first.handoffs["stale-docs"], "- README.md:3 names x\n")
        self.assertEqual(
            first.handoffs["partial"],
            "The implementer says the ticket is only partly done: only the parser\n",
        )
        second = ticket_review.brief(self.ticket, "+x", findings=["app.js:1 wrong"])
        self.assertEqual(
            second.handoffs["review-findings"], nf.findings_md("#1", ["app.js:1 wrong"])
        )
        self.assertIsNone(second.handoffs["partial"])

    def test_a_review_that_stops_is_a_review_problem(self):
        def ask(ticket, prompt, kind, schema=None):
            self.assertEqual((kind, schema), ("ticket-review", nf.REVIEW_SCHEMA))
            return {"status": "blocked", "message": "empty diff"}

        problem = nf.run_step(ask, ticket_review, self.ticket, facts=DIFF).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("review", "the ticket review says blocked: empty diff")
        )

    def test_a_question_stops_the_ticket_as_a_review_naming_the_note_it_crossed(self):
        # #515: the script's stop decision, as for any answer but done: no fix try
        msg = "crosses notes.md: 'the 25 ms threshold is the owner's call'; 25 -> 25.5; options"
        problem = nf.run_step(
            lambda *a, **k: {"status": "question", "message": msg, "findings": []},
            ticket_review,
            self.ticket,
            facts=DIFF,
        ).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("review", f"the ticket review says question: {msg}")
        )


class RedFlags(unittest.TestCase):
    """#420: the review gets the script's red flags and must explain each one."""

    def test_its_brief_hands_over_the_red_flags_numbered(self):
        diff = "diff --git a/a.ts b/a.ts\n--- a/a.ts\n+++ b/a.ts\n@@ -0,0 +1 @@\n+// @ts-ignore"
        brief = ticket_review.brief(None, diff)
        self.assertIn("1. `a.ts`: adds `// @ts-ignore`\n", brief.handoffs["red-flags"])

    def test_its_schema_offers_red_flags_with_why(self):
        props = nf.REVIEW_SCHEMA["properties"]["redFlags"]["items"]
        self.assertEqual(props["required"], ["flag", "why"])
        self.assertNotIn("redFlags", nf.REVIEW_SCHEMA["required"])

    def test_a_flag_the_answer_leaves_out_or_blank_is_unexplained(self):
        flags = ["`a`: x", "`b`: y", "`c`: z"]
        answer = {"redFlags": [{"flag": 1, "why": "the ticket asks"}, {"flag": 3, "why": " "}]}
        self.assertEqual(ticket_review.unexplained(flags, answer), ["`b`: y", "`c`: z"])
        self.assertEqual(ticket_review.unexplained([], {}), [])
        self.assertEqual(ticket_review.unexplained(["`a`: x"], {}), ["`a`: x"])

    def test_a_flag_answered_with_a_finding_is_not_accepted(self):
        """#484 L6: "finding 2" makes the flag a finding, not a risk the review accepted."""
        whys = [
            "finding 2",
            "Finding: 1, the ticket doesn't ask for it",
            "findings 2, 3",
            "see finding 2",
            "a finding #2: the ticket keeps the old rule",
            "finding",
            "findings so far show the ticket asks for it",
            "the ticket asks for it (no finding)",
        ]
        flags = [f"`{i}`: x" for i in range(len(whys))]
        answer = {"redFlags": [{"flag": i, "why": w} for i, w in enumerate(whys, 1)]}
        self.assertEqual(ticket_review.unexplained(flags, answer), [])
        self.assertEqual(
            [x["why"] for x in ticket_review.accepted(flags, answer)],
            ["findings so far show the ticket asks for it", "the ticket asks for it (no finding)"],
        )


class Skill(unittest.TestCase):
    SKILL = PLUGIN / "skills" / "ticket-review" / "SKILL.md"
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

    def test_it_handles_each_red_flag(self):
        text = self.SKILL.read_text()
        self.assertIn(f"`{nf.handoff('red-flags')}`", text)
        self.assertIn("`redFlags`", text)

    def test_it_reads_the_check_record_and_leaves_heavy_checks_to_ci(self):
        # #424: the implementer's checks are not run twice
        text = self.SKILL.read_text()
        self.assertIn(f"`{nf.handoff('checks')}`", text)
        self.assertIn("Leave heavy checks (e2e, the full suite, a long script) to the CI run", text)
        self.assertNotIn("Otherwise, run the fast checks", text)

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

    def test_it_checks_the_change_against_prep_s_notes_for_the_ticket(self):
        # #515: prep's notes (notes.md, and the ticket's text and trusted comments in
        # ticket.md, where prep posts the owner's answers) are part of the review, and a
        # finding they apply to names its note
        text = self.SKILL.read_text()
        self.assertIn(f"`{nf.handoff('notes')}`", text)
        self.assertIn(f"the ticket's text and trusted comments in `{nf.handoff('ticket')}`", text)
        self.assertIn(f"`{nf.COMMENT}<login>`", text)
        self.assertIn(f"`{nf.TICKET_NOTES}`", text)
        self.assertIn("only a decision a note leaves to the owner is a line", text)
        self.assertIn("Check the change against prep's notes for the ticket", text)
        self.assertIn("A finding a note applies to names that note", text)

    def test_a_change_across_an_owner_line_in_the_notes_stops_as_a_question(self):
        # #515: a change that crosses a "don't change / owner's call / stop and ask" line is
        # the owner's decision, not the fix agent's: no fix try, a question with the options
        text = self.SKILL.read_text()
        self.assertIn('"don\'t change", "owner\'s call" or "stop and ask"', text)
        self.assertIn("return `question`", text)
        self.assertIn("quoting the note it crosses", text)
        self.assertIn("the numbers", text)
        self.assertIn("the options", text)
        self.assertIn("in about 3 short lines (the note, the numbers, the options)", text)

    def test_its_second_look_also_stops_on_a_line_the_fix_crossed(self):
        # #515: a fix try may cross a note's line too
        self.assertIn(
            "return `question` as step 5 says if the fix crossed a line of prep's notes",
            self.SKILL.read_text(),
        )

    def test_a_smell_alone_goes_in_the_message_not_the_findings(self):
        # findings stop the ticket, and a smell is a judgement call, not a broken rule
        text = self.SKILL.read_text()
        self.assertIn("never a finding on its own", text)
        self.assertIn("a possible smell goes in `message`", text)


if __name__ == "__main__":
    unittest.main()
