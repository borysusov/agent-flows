"""The night's label over whole nights: it comes off each ticket that ended and
stays on each the night never started, so a later night starts only what someone labelled for it."""

import types
import unittest

import fake_faults as ff
from fake_outside import night_v2
from fake_repo import commit, git
from fake_team import FakeTeam
from nf import night
from test_v2_resume import Crash, before_ticket, cut_and_resume, starts

TONIGHT = "night-flow:tonight"
STOPPED = "night-flow:stopped"
BRANCH = "night/2026-12-21"


def labels(world, n):
    return [x for x, _ in world.issues[n]["labels"]]


class Blocks(FakeTeam):
    """The FakeTeam, whose test agent is blocked on the tickets in `on`, each in its own words."""

    def __init__(self, *on):
        super().__init__()
        self.on = on

    def tests(self, asked):
        if asked.ticket in self.on:
            return {"status": "blocked", "message": f"which unit in {asked.ticket}?"}
        return super().tests(asked)


def next_night(first):
    """A second night of the same repo after `first` (night_v2's), its night PR still open and
    its merged ticket branches gone, as GitHub deletes them. Return its exit code, its report
    and its agent runs."""
    for pr in first.world.prs.values():
        if pr["merged"] and first.world.origin.sha(pr["head"]):
            first.world.origin.git("branch", "-D", pr["head"])
    asked = len(first.fake.asked)
    code = night.start(first.gate, first.top, ("2026-12-21", first.home), say=first.lines.append)
    report = (first.folder.parent / "v2-2026-12-21-2" / "report.md").read_text()
    return types.SimpleNamespace(code=code, report=report, asked=first.fake.asked[asked:])


class TheNextNight(unittest.TestCase):
    def test_it_starts_neither_the_merged_nor_the_stopped_ticket_of_the_night_before(self):
        first = night_v2(self, tickets=(1, 2), team=Blocks(2))
        self.assertIn("- #1 Ticket 1: merged", first.report)
        self.assertIn("- #2 Ticket 2: stopped: which unit in 2?", first.report)
        self.assertEqual([first.world.issues[n]["state"] for n in (1, 2)], ["OPEN", "OPEN"])
        second = next_night(first)
        self.assertEqual(second.asked, [])
        self.assertIn("No ticket was queued.", second.report)
        merged = [bool(p["merged"]) for p in first.world.prs.values()]
        self.assertEqual(merged, [True, False])  # ticket 1's PR, and the night PR still open

    def test_one_on_the_same_day_after_the_first_ones_branch_is_gone_gets_an_id_of_its_own(self):
        first = night_v2(self)
        origin = first.world.origin
        origin.git("update-ref", "refs/heads/main", origin.sha(BRANCH))  # its PR merged
        origin.git("branch", "-D", BRANCH)
        git("pull", "-q", "--ff-only", "origin", "main", cwd=first.top)
        commit(first.top, {"later.md": "later\n"}, "docs: later")
        git("push", "-q", "origin", "HEAD:main", cwd=first.top)
        self.assertIn("No ticket was queued.", next_night(first).report)
        self.assertEqual((first.folder / "report.md").read_text(), first.report)

    def test_a_stopped_ticket_labelled_again_by_hand_starts_again(self):
        first = night_v2(self, tickets=(1, 2), team=Blocks(2))
        first.fake.team = FakeTeam()
        self.assertTrue((first.folder / "wt" / "2").exists())
        first.world.issues[2]["labels"].append([TONIGHT, 0])
        self.assertIsNone(first.world.origin.sha("ticket/2"))
        second = next_night(first)
        self.assertEqual({a.ticket for a in second.asked}, {2, "night"}, second.report)
        self.assertIn("- #2 Ticket 2: merged", second.report)
        self.assertFalse((first.folder / "wt" / "2").exists())

    def test_a_ticket_branch_the_owner_has_checked_out_stays_the_owners(self):
        first = night_v2(self, tickets=(1,), team=Blocks(1))
        mine = first.root / "mine"
        first.gate.call("git", ["worktree", "add", "-f", str(mine), "ticket/1"], cwd=first.top)
        first.world.issues[1]["labels"].append([TONIGHT, 0])
        second = next_night(first)
        self.assertEqual(second.asked, [])
        self.assertIn("- #1 Ticket 1: stopped: fatal: 'ticket/1' is already", second.report)
        on = first.gate.call("git", ["rev-parse", "--abbrev-ref", "HEAD"], cwd=mine).strip()
        self.assertEqual(on, "ticket/1")


class TicketsTheNightNeverStarted(unittest.TestCase):
    def test_one_that_was_not_ready_keeps_its_label(self):
        def setup(world, top, fake):
            world.issue(5)
            world.issues[2]["blockedBy"] = [5]

        first = night_v2(self, tickets=(1, 2), setup=setup)
        self.assertIn("- #2 Ticket 2: not started: blocked by #5", first.report)
        self.assertEqual([labels(first.world, n) for n in (1, 2)], [[], [TONIGHT]])

    def test_one_the_night_stopped_before_keeps_its_label(self):
        team = FakeTeam(fails={"tests": {"status": "blocked", "message": "no spec"}})
        first = night_v2(self, tickets=(1, 2, 3), team=team)
        self.assertIn("- #3 Ticket 3: not started: the night stopped", first.report)
        found = [labels(first.world, n) for n in (1, 2, 3)]
        self.assertEqual(found, [[STOPPED], [STOPPED], [TONIGHT]])


def removal(cmd):
    return starts(cmd, "gh", "issue", "edit", "1", "--remove-label")


class CutOffAroundTheRemoval(unittest.TestCase):
    def merged_and_off(self, resumed):
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertNotIn(1, [a.ticket for a in resumed.resumed])
        self.assertIn("- #1 Ticket 1: merged", resumed.report)
        self.assertNotIn("Still labelled", resumed.report)
        self.assertEqual([labels(resumed.world, n) for n in (1, 2, 3)], [[], [], []])

    def test_just_before_it_the_resumed_night_takes_the_label_off(self):
        self.merged_and_off(cut_and_resume(self, removal, cut=Crash))

    def test_just_after_it_the_resumed_night_goes_on(self):
        self.merged_and_off(cut_and_resume(self, removal, cut=Crash, after=True))

    def test_a_stopped_ticket_keeps_its_end_and_loses_its_label(self):
        resumed = cut_and_resume(self, removal, cut=Crash, team=Blocks(1))
        self.assertNotIn(1, [a.ticket for a in resumed.resumed])
        self.assertIn("- #1 Ticket 1: stopped: which unit in 1?", resumed.report)
        self.assertEqual(labels(resumed.world, 1), [STOPPED])

    def test_a_ticket_the_owner_labelled_again_before_the_resume_keeps_the_label(self):
        def again(world):
            self.assertEqual(labels(world, 1), [STOPPED])
            world.issues[1]["labels"].append([TONIGHT, 0])

        resumed = cut_and_resume(self, before_ticket(2), team=Blocks(1), between=again)
        self.assertEqual(labels(resumed.world, 1), [STOPPED, TONIGHT])


class ALabelGitHubWontRemove(unittest.TestCase):
    def kept(self, team=None):
        def setup(world, top, fake):
            world.fail("issue edit 1 --remove-label", ff.BAD_GATEWAY, times=None)

        return night_v2(self, tickets=(1, 2), team=team, setup=setup)

    def test_a_merged_ticket_stays_merged_and_the_report_says_the_label_is_still_there(self):
        night_run = self.kept()
        self.assertEqual(night_run.code, 0, night_run.report)
        self.assertIn("- #1 Ticket 1: merged", night_run.report)
        self.assertIn(
            f"  - Still labelled {TONIGHT}, so the next night may start it again: take the label "
            f"off by hand. GitHub said: {ff.BAD_GATEWAY}",
            night_run.report,
        )
        self.assertIn("- #2 Ticket 2: merged", night_run.report)
        self.assertEqual([labels(night_run.world, n) for n in (1, 2)], [[TONIGHT], []])

    def test_a_stopped_ticket_keeps_its_own_words(self):
        night_run = self.kept(team=Blocks(1))
        self.assertIn("- #1 Ticket 1: stopped: which unit in 1?", night_run.report)
        self.assertEqual(night_run.report.count("Still labelled"), 1)
        self.assertIn("- #2 Ticket 2: merged", night_run.report)
        self.assertNotIn("The night stopped", night_run.report)


if __name__ == "__main__":
    unittest.main()
