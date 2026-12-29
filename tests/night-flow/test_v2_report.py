"""report.md from a night's events alone (report.text): each ticket's line and notes, the
answer to "Can you merge?", the follow-ups, and the issues the night PR closes."""

import unittest

from fakes import ev
from nf import report

PR = "https://github.com/o/app/pull/7"
FOUND = "src/t1.js:1 spec: t1 must say why it returns 1"
GAP = "src/t1.js:1 standards: t1 has no doc comment"
OPEN = {"kind": "by hand", "text": "open the page and see that t1 shows"}
ZERO = {"kind": "decision", "text": "an empty value returns 0"}
HALF = {"kind": "partial", "text": "the CLI half is left for later"}
LINT = {"kind": "follow-up", "topic": "lint", "text": "lint skips src/"}
REVIEWED = {
    "status": "done",
    "found": 0,
    "head": "abc1234",
    "findings": [],
    "cost": 0.1,
}  # a review's facts
GREEN = [
    ev("night", "night review agent done", findings=[], cost=0.1),
    ev("night", "night PR green", head="abc1234"),
]


def built(n, *notes, words="built"):
    """Ticket `n`'s code agent run, which gives `notes` as its list when there are any."""
    given = {"notes": list(notes)} if notes else {}
    return ev(n, "code agent done", words=words, cost=0.1, **given)


def fixed(given, left, **notes):
    """Ticket 1's review fix of the findings `given`, which leaves `left`."""
    left = [{"finding": f, "why": "too big"} for f in left]
    return ev(1, "review fix done", findings=given, left=left, cost=0.1, **notes)


def merged(n, *steps):
    """Ticket `n` queued, started, its `steps` (a code agent run unless given), merged."""
    begun = [ev(n, "queued", title=f"t{n}"), ev(n, "started")]
    return [*begun, *(steps or [built(n)]), ev(n, "merged", pr=PR)]


def answer(evs):
    return report.text(evs).split("## Can you merge?\n\n")[1].split("\n")[0]


def notes(evs):
    """The report's lines under its tickets."""
    return [x[4:] for x in report.text(evs).splitlines() if x.startswith("  - ")]


class TheReport(unittest.TestCase):
    def test_the_last_fix_given_a_finding_has_the_last_word_on_it(self):
        for steps, left in (
            ([fixed([FOUND, GAP], [GAP]), fixed([GAP], [])], []),
            ([fixed([GAP], [GAP]), fixed([FOUND], [])], [GAP]),
            ([fixed([GAP], [GAP]), ev(1, "started"), built(1)], []),  # a ticket started again
        ):
            with self.subTest(steps=steps):
                evs = [*merged(1, built(1), *steps), *GREEN]
                self.assertEqual(notes(evs), [f"Left unfixed: {x}: too big" for x in left])
                ask = f"No: a finding left unfixed needs your decision (#1): {GAP}."
                self.assertEqual(answer(evs).startswith("Yes: "), not left)
                self.assertEqual(answer(evs) == ask, bool(left))

    def test_the_notes_are_the_last_list_given_since_the_ticket_started(self):
        two_lines = {**ZERO, "text": "an empty value\n\n returns 0"}
        for steps, said in (
            ([built(1, OPEN), fixed([FOUND], [])], [f"Check by hand: {OPEN['text']}"]),
            (
                [built(1, OPEN), fixed([FOUND], [], notes=[LINT])],
                [f"Check by hand: {OPEN['text']}"],
            ),
            ([built(1, OPEN, HALF), fixed([FOUND], [], notes=[])], []),
            ([built(1, two_lines)], [f"Decision: {ZERO['text']}"]),
            ([built(1, OPEN), ev(1, "started"), built(1)], []),
        ):
            with self.subTest(steps=steps):
                self.assertEqual(notes([*merged(1, *steps), *GREEN]), said)

    def test_a_body_cut_to_fit_keeps_its_closes_lines(self):
        evs = [*merged(1, built(1, words="w" * report.MAX_BODY)), *merged(2), *GREEN]
        body = report.text(evs, body=True)
        self.assertLess(len(body), report.MAX_BODY)
        self.assertIn("\n\n(cut: the whole report is report.md)\n", body)
        self.assertTrue(body.endswith("\nCloses #1\nCloses #2\n"), body[-200:])
        self.assertGreater(len(report.text(evs)), report.MAX_BODY)

    def test_can_you_merge_gives_each_reason_in_order(self):
        reasons = [
            ev("night", "stopped", words="no spec"),
            ev("night", "night review agent question", words="0 or an error?", cost=0.1),
            ev("night", "night review stopped", words="no diff"),
            ev("night", "night fix agent done", left=[{"finding": FOUND, "why": "big"}], cost=0.1),
            ev("night", "night fix stopped", words="not committed"),
            ev("night", "night PR stopped", words="CI is still red"),
        ]
        evs = [*merged(1, built(1), fixed([GAP], [GAP])), *reasons]
        said = [
            "the night stopped: no spec",
            "the night review asks you, above",
            "the night fix stopped: not committed; the findings below are not fixed",
            "CI on the night PR stopped: CI is still red",
            f"a finding left unfixed needs your decision: {FOUND}",
            f"a finding left unfixed needs your decision (#1): {GAP}",
        ]
        self.assertEqual(answer(evs), f"No: {'; '.join(said)}.")
        stop, again = ev("night", "stopped", words="later"), ev("night", "review again")
        yes = "Yes: CI is green on the night PR, and the night review left nothing to fix."
        for night, said in (
            ([], "No: CI on the night PR hasn't passed."),
            ([stop], "No: the night stopped: later; CI on the night PR hasn't passed."),
            ([stop, again, *GREEN], yes),
            ([stop, again, *GREEN, stop], "No: the night stopped: later."),
        ):
            with self.subTest(night=night):
                self.assertEqual(answer([*merged(1), *night]), said)
        nothing = [ev(1, "queued", title="t1"), ev(1, "started"), ev(1, "stopped", words="x")]
        self.assertEqual(answer(nothing), "No: no ticket merged, so there is nothing to merge.")

    def test_a_partial_note_on_the_list_makes_it_part_of_the_issue(self):
        for steps, closes in (
            ([built(1, HALF)], "Part of #1"),
            ([built(1, HALF), fixed([FOUND], [], notes=[ZERO])], "Closes #1"),
            ([built(1, ZERO), ev(1, "reviewed", **REVIEWED, notes=[ZERO, HALF])], "Part of #1"),
        ):
            with self.subTest(steps=steps):
                text = report.text([*merged(1, *steps), *merged(2), *GREEN])
                self.assertTrue(text.endswith(f"\n{closes}\nCloses #2\n"), text)

    def test_the_follow_ups_are_the_merged_tickets_and_the_nights_once_per_topic(self):
        again = {**LINT, "topic": " Lint.", "text": "lint skips src/ again"}
        docs = {"kind": "follow-up", "text": "the README says nothing of t1"}
        stopped = [ev(2, "queued", title="t2"), ev(2, "started"), built(2, docs)]
        night = ev("night", "night review agent done", findings=[], cost=0.1, notes=[docs])
        evs = [*merged(1, built(1, LINT), fixed([FOUND], [], notes=[again]))]
        evs += [*stopped, ev(2, "stopped", words="no spec"), night]
        follow = report.text(evs).split("## Follow-ups\n\n")[1].split("\n\n")[0]
        self.assertEqual(follow, f"- lint: lint skips src/ (#1)\n- {docs['text']} (the night)")

    def test_each_tickets_words_are_quieted_whatever_another_ticket_said(self):
        first = merged(1, built(1, words="it keeps a stray ` in t1"))
        second = [ev(2, "queued", title="t2"), ev(2, "started")]
        second.append(ev(2, "stopped", words="fixes #9 as @someone asked"))
        third = merged(3, built(3, words="and t3 keeps one ` too"))
        text = report.text([*first, *second, *third])
        self.assertIn(f"- #1 t1: merged, {PR}: it keeps a stray ` in t1\n", text)
        self.assertIn("- #2 t2: stopped: fixes issue #9 as `@someone` asked\n", text)


if __name__ == "__main__":
    unittest.main()
