"""The new code's one list of notes per ticket: each agent reads the decisions, checks by hand
and partial notes so far and answers with the whole list after its work, the report shows the
last one, and an answer without a list keeps the one before it."""

import unittest

from fake_outside import night_v2
from fake_team import FakeTeam
from test_v2_briefs import listed
from test_v2_end import night_pr
from test_v2_resume import TICKETS, Crash, agent, costless, cut_and_resume, second
from test_v2_review import FOUND, Reviews

LIST = "owner-notes.md"
OPEN = {"kind": "by hand", "text": "open the page and see that t1 shows"}
SEE = {"kind": "by hand", "text": "look at t1 on the page"}
CHECK = {"kind": "by hand", "text": "check by eye that the page has t1"}
ZERO = {"kind": "decision", "text": "an empty value returns 0"}
HALF = {"kind": "partial", "text": "the CLI half is left for later"}
LINT = {"kind": "follow-up", "topic": "lint", "text": "lint skips src/"}


class Noting(Reviews):
    """The Reviews team, whose agents answer `notes` ({kind: [the notes of its first run, its
    second, ...]}; None, or a run past the last: an answer without notes) on ticket 1."""

    def __init__(self, notes, *findings):
        super().__init__(*findings)
        self.notes, self.prompts = notes, []

    def __call__(self, asked):
        self.prompts.append((asked.kind, asked.prompt))
        answer = super().__call__(asked)
        k = len(self.runs(asked.kind)) - 1
        given = self.notes.get(asked.kind, []) if asked.ticket == 1 else []
        return {**answer, "notes": given[k]} if k < len(given) and given[k] is not None else answer

    def fix(self, asked):
        return FakeTeam.fix(self, asked)


class Adding(FakeTeam):
    """The FakeTeam, whose every agent answers the list it read and one decision of its own."""

    def __call__(self, asked):
        path = asked.worktree / ".night-flow" / LIST
        lines = path.read_text().splitlines() if path.exists() else []
        kept = [x[2:].split(": ", 1) for x in lines if x.startswith("- ")]
        kept.append(("decision", f"the {asked.kind} agent chose this"))
        return {**super().__call__(asked), "notes": [{"kind": k, "text": t} for k, t in kept]}


def said(report):
    """The report's note lines under its tickets."""
    return [x[4:] for x in report.splitlines() if x.startswith("  - ")]


class OneListPerTicket(unittest.TestCase):
    def night(self, notes, *findings, **how):
        self.team = Noting(notes, *findings)
        night = night_v2(self, team=self.team, **how)
        self.assertEqual(night.code, 0, night.report)
        return night

    def test_the_report_shows_only_the_last_agents_list(self):
        notes = {"tests": [[OPEN]], "build": [[SEE, ZERO]], "review-fix": [[ZERO, CHECK]]}
        night = self.night(notes, [FOUND], [])
        self.assertEqual(
            said(night.report),
            [f"Decision: {ZERO['text']}", f"Check by hand: {CHECK['text']}"],
        )

    def test_each_later_agent_reads_the_list_so_far(self):
        def red(world, top, fake):
            world.red.update(test=2)  # the PR's first run and its re-run

        notes = {
            "tests": [[OPEN, LINT]],
            "build": [[OPEN, ZERO]],
            "ticket-review": [None, [SEE, ZERO], []],
            "review-fix": [[ZERO, CHECK]],
        }
        self.night(notes, [FOUND], [], setup=red)
        found = [(k, files.get(LIST)) for k, files in self.team.read]
        text = lambda *notes: "".join(f"- {x['kind']}: {x['text']}\n" for x in notes)  # noqa: E731
        lists = [(k, x and x.split("\n\n", 1)[1]) for k, x in found]
        self.assertEqual(
            lists,
            [
                ("tests", None),
                ("build", text(OPEN)),
                ("ticket-review", text(OPEN, ZERO)),
                ("review-fix", text(OPEN, ZERO)),
                ("ticket-review", text(ZERO, CHECK)),
                ("ci-fix", text(SEE, ZERO)),
                ("ticket-review", text(SEE, ZERO)),
                ("night-review", None),
            ],
        )
        for (kind, prompt), (_, x) in zip(self.team.prompts, lists):
            self.assertEqual(LIST in listed(prompt), x is not None, kind)

    def test_a_run_without_a_list_leaves_the_list_as_it_was(self):
        for given in (None, [LINT]):  # no notes at all, or a follow-up alone
            with self.subTest(given=given):
                notes = {"tests": [[OPEN]], "build": [given], "ticket-review": [given]}
                night = self.night(notes)
                self.assertEqual(said(night.report), [f"Check by hand: {OPEN['text']}"])
                self.assertEqual("- lint: lint skips src/ (#1)" in night.report, given == [LINT])

    def test_an_empty_list_drops_the_notes_the_work_made_moot(self):
        night = self.night({"tests": [[OPEN, HALF]], "build": [[]]})
        self.assertEqual(said(night.report), [])
        self.assertIn("Yes: CI is green", night.report)
        self.assertIn("\nCloses #1\n", night.report)

    def test_a_partial_note_makes_the_night_pr_part_of_the_issue_while_it_is_listed(self):
        kept = night_pr(self.night({"build": [[HALF]], "ticket-review": [[HALF, ZERO]]}))["body"]
        self.assertIn("\nPart of #1\n", kept)
        dropped = night_pr(self.night({"build": [[HALF]], "ticket-review": [[ZERO]]}))["body"]
        self.assertIn("\nCloses #1\n", dropped)
        self.assertNotIn("Part of #1", dropped)

    def test_a_partial_note_only_the_review_gave_keeps_the_issue_open_until_a_fix_drops_it(self):
        narrowed = {"tests": [[ZERO]], "build": [[ZERO]], "ticket-review": [[ZERO, HALF]]}
        night = self.night(narrowed)
        self.assertIn(f"Partial: {HALF['text']}", said(night.report))
        for text in (night.report, night_pr(night)["body"]):
            self.assertIn("\nPart of #1\n", text)
            self.assertNotIn("Closes #1", text)
        finished = night_pr(self.night({**narrowed, "review-fix": [[ZERO]]}, [FOUND], []))["body"]
        self.assertIn("\nCloses #1\n", finished)
        self.assertNotIn("Partial:", finished)

    def test_each_note_is_one_line(self):
        night = self.night({"build": [[{**ZERO, "text": "an empty value\n\n returns 0"}]]})
        self.assertEqual(said(night.report), ["Decision: an empty value returns 0"])


class ResumedLists(unittest.TestCase):
    def same(self, hit, red=0):
        """A night cut off at `hit` and resumed reports the notes of the same night uncut."""

        def setup(world, *_):
            world.red.update(test=red)

        uncut = night_v2(self, tickets=TICKETS, team=Adding(), setup=setup)
        resumed = cut_and_resume(self, hit, cut=Crash, after=True, team=Adding(), setup=setup)
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertEqual(costless(resumed.report), costless(uncut.report))

    def test_a_ticket_built_again_starts_its_list_again(self):
        self.same(agent("ticket-review", 2))

    def test_a_ci_fix_that_was_not_pushed_takes_its_list_with_it(self):
        self.same(second(agent("ticket-review", 1)), red=3)


if __name__ == "__main__":
    unittest.main()
