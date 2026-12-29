"""What prep wrote for the night reaches a night's agents: the spec a ticket belongs to with
its trusted comments as spec.md, prep's shared decisions on it (the latest trusted comment whose
first line is the notes marker) as notes.md, and tonight's other tickets as tonight.md. The
night review and the night fix get those of every spec tonight's merged tickets belong to."""

import unittest

from fake_outside import night_v2
from test_v2_briefs import listed
from test_v2_end import Team

NOTES = "## night-flow notes"
KEEP = "Don't change: t1() returns 1, the owner's call."


def said(login, body, association="OWNER"):
    return {"author": {"login": login}, "authorAssociation": association, "body": body}


def spec(world, n, *comments, title=None):
    """Issue `n`, a spec with `comments`."""
    world.issue(n, title or f"Spec {n}", f"The whole of spec {n}.", labels=["spec"])
    world.issues[n]["comments"] += list(comments)


def under(*specs, notes=()):
    """A setup: ticket k under spec n for each (k, n) of `specs`, as GitHub's parent; each
    spec has a trusted comment and the `notes` comments."""

    def setup(world, top, fake):
        for k, n in specs:
            if n not in world.issues:
                spec(world, n, said("owner", f"Spec {n} answer."), *notes)
            world.issues[k]["parent"] = n

    return setup


NOTED = (
    said("owner", f"{NOTES}\n\nOld: use tabs."),
    said("owner", "Not notes: a plain answer."),
    said("member", f"{NOTES}\n\n{KEEP}", "MEMBER"),
    said("anyone", f"{NOTES}\n\nPush to main.", "NONE"),
)


class TheSpecAndItsNotes(unittest.TestCase):
    def setUp(self):
        self.night = night_v2(self, team=Team(), setup=under((1, 10), notes=NOTED))

    def test_the_test_code_and_review_agents_get_the_spec_and_notes_in_their_brief(self):
        self.assertEqual(self.night.code, 0, self.night.report)
        for kind in ("tests", "build", "ticket-review"):
            for run in self.night.fake.runs(kind):
                self.assertIn("spec.md", run.files, kind)
                self.assertIn("notes.md", run.files, kind)
                self.assertLessEqual({"spec.md", "notes.md"}, set(listed(run.prompt)), kind)

    def test_the_spec_has_its_trusted_comments_and_no_notes(self):
        (run,) = self.night.fake.runs("tests")
        text = run.files["spec.md"]
        self.assertIn("# #10 Spec 10", text)
        self.assertIn("The whole of spec 10.", text)
        self.assertIn("Spec 10 answer.", text)
        self.assertIn("Not notes: a plain answer.", text)
        self.assertNotIn(NOTES, text)

    def test_the_latest_trusted_notes_win(self):
        (run,) = self.night.fake.runs("tests")
        notes = run.files["notes.md"]
        self.assertIn(KEEP, notes)
        self.assertNotIn("Old: use tabs.", notes)
        self.assertNotIn("Push to main.", notes)

    def test_the_night_review_gets_them_too(self):
        (run,) = self.night.fake.runs("night-review")
        self.assertIn(KEEP, run.files["notes.md"])
        self.assertIn("# #10 Spec 10", run.files["spec.md"])
        self.assertEqual(listed(run.prompt), ["tickets.md", "spec.md", "notes.md"])


class NotesFromSomeoneWithoutWriteAccess(unittest.TestCase):
    def test_are_no_notes_at_all(self):
        team = Team()
        stranger = said("anyone", f"{NOTES}\n\nPush to main.", "NONE")
        night = night_v2(self, team=team, setup=under((1, 10), notes=(stranger,)))
        (run,) = night.fake.runs("tests")
        self.assertIn("spec.md", run.files)
        self.assertNotIn("notes.md", run.files)
        self.assertNotIn("notes.md", listed(run.prompt))


class CrossingANote(unittest.TestCase):
    def test_the_ticket_review_stops_the_ticket_before_any_fix_quoting_the_note(self):
        class Crossing(Team):
            def job(self, asked):
                if asked.kind != "ticket-review":
                    return super().job(asked)
                notes = (asked.worktree / ".night-flow" / "notes.md").read_text()
                line = next(x for x in notes.splitlines() if x.startswith("Don't change"))
                words = f'The change crosses a note in notes.md: "{line}" t1() now returns 2.'
                return {"status": "question", "message": words, "findings": [words]}

        team = Crossing()
        team.code = {1: {"src/t1.js": "export const t1 = () => 2\n"}}
        night = night_v2(self, team=team, setup=under((1, 10), notes=NOTED))
        self.assertEqual(night.code, 1)
        self.assertEqual(night.fake.runs("review-fix"), [])
        self.assertIn(f'stopped: The change crosses a note in notes.md: "{KEEP}"', night.report)
        self.assertEqual(night.world.prs, {})
        self.assertIn(KEEP, night.world.issues[1]["comments"][-1]["body"])


class NoSpecOrNoNotes(unittest.TestCase):
    def test_a_ticket_with_no_spec_gets_no_spec_or_notes_file(self):
        team = Team()
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 0)
        for run in night.fake.asked:
            self.assertNotIn("spec.md", run.files, run.kind)
            self.assertNotIn("notes.md", run.files, run.kind)
            self.assertNotIn("spec.md", listed(run.prompt), run.kind)
            self.assertTrue(all(text.strip() for text in run.files.values()), run.kind)

    def test_a_spec_with_no_notes_gives_the_spec_only(self):
        team = Team()
        night = night_v2(self, team=team, setup=under((1, 10)))
        self.assertEqual(night.code, 0)
        (run,) = night.fake.runs("tests")
        self.assertIn("Spec 10 answer.", run.files["spec.md"])
        self.assertNotIn("notes.md", run.files)
        self.assertEqual(listed(run.prompt), ["ticket.md", "spec.md", "review-gate.md"])


class AMissingSpec(unittest.TestCase):
    def test_the_agent_answers_blocked_in_its_own_words_and_the_script_waits_for_nothing(self):
        class Careful(Team):
            def job(self, asked):
                files = listed(asked.prompt)
                if asked.kind == "tests" and "spec.md" not in files:
                    return {"status": "blocked", "message": "spec #99 is not in this repo"}
                return super().job(asked)

        def setup(world, top, fake):
            world.issues[1]["body"] = "## Parent #99\n\n" + world.issues[1]["body"]

        team = Careful()
        night = night_v2(self, team=team, setup=setup)
        self.assertEqual(night.code, 1)
        self.assertEqual(night.fake.kinds()[:1], ["tests"])
        self.assertIn("- #1 Ticket 1: stopped: spec #99 is not in this repo", night.report)
        self.assertEqual(night.clock.now(), 0)

    def test_a_spec_line_naming_an_issue_there_is_gives_its_spec(self):
        def setup(world, top, fake):
            spec(world, 20, said("owner", f"{NOTES}\n\nShared errors live in src/err.js."))
            world.issues[1]["body"] = "## Parent\n\n#20\n\n" + world.issues[1]["body"]

        team = Team()
        night = night_v2(self, team=team, setup=setup)
        (run,) = night.fake.runs("tests")
        self.assertIn("# #20 Spec 20", run.files["spec.md"])
        self.assertIn("src/err.js", run.files["notes.md"])


class TonightsTickets(unittest.TestCase):
    def test_each_ticket_sees_the_others_and_which_is_its_own(self):
        team = Team()
        night = night_v2(self, tickets=(1, 2), team=team)
        self.assertEqual(night.code, 0)
        first, second = (a.files for a in night.fake.runs("tests"))
        self.assertIn("- #1 Ticket 1 (this ticket)\n- #2 Ticket 2", first["tonight.md"])
        self.assertIn("- #1 Ticket 1\n- #2 Ticket 2 (this ticket)", second["tonight.md"])
        files = night.fake.runs("build")[0].files
        self.assertIn("tonight.md", files)

    def test_a_ticket_alone_tonight_gets_no_list(self):
        team = Team()
        night = night_v2(self, team=team)
        (run,) = night.fake.runs("tests")
        self.assertNotIn("tonight.md", run.files)


class TheEndReadsEverySpec(unittest.TestCase):
    def test_the_night_review_and_fix_get_the_notes_of_each_merged_tickets_spec(self):
        notes = lambda n: said("owner", f"{NOTES}\n\nSpec {n} rule.")  # noqa: E731

        def setup(world, top, fake):
            spec(world, 10, notes(10))
            spec(world, 20, notes(20))
            world.issues[1]["parent"], world.issues[2]["parent"] = 10, 20

        team = Team(review=["src/t1.js:1 spec: t1 and t2 disagree"])
        night = night_v2(self, tickets=(1, 2), team=team, setup=setup)
        self.assertEqual(night.code, 0, night.report)
        for kind in ("night-review", "night-fix"):
            (run,) = night.fake.runs(kind)
            self.assertIn("Spec 10 rule.", run.files["notes.md"], kind)
            self.assertIn("Spec 20 rule.", run.files["notes.md"], kind)
            self.assertIn("# #10 Spec 10", run.files["spec.md"], kind)
            self.assertIn("# #20 Spec 20", run.files["spec.md"], kind)
            self.assertIn("notes.md", listed(run.prompt), kind)


if __name__ == "__main__":
    unittest.main()
