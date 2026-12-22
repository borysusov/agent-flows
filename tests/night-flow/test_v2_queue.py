"""The new code's whole queue: every ticket labelled for tonight, one at a time in queue order,
each from the night branch the one before left."""

import re
import unittest
from pathlib import Path

from fake_outside import night_v2, ticket_prs
from fake_team import FakeTeam


class TheQueueInOrder(unittest.TestCase):
    def test_each_ticket_merges_in_order_from_the_night_branch_before_it(self):
        night = night_v2(self, tickets=(1, 2, 3))
        self.assertEqual(night.code, 0)
        prs = sorted(ticket_prs(night.world), key=lambda p: p["number"])
        self.assertEqual([p["head"] for p in prs], ["ticket/1", "ticket/2", "ticket/3"])
        origin = night.world.origin
        for k, pr in enumerate(prs):  # ticket k+1's branch holds every ticket merged before it
            head = pr["merged"][0]
            have = origin.git("ls-tree", "-r", "--name-only", head).stdout.split()
            self.assertEqual(
                [f"src/t{n}.js" in have for n in (1, 2, 3)], [n <= k + 1 for n in (1, 2, 3)]
            )
        files = origin.git("ls-tree", "-r", "--name-only", "night/2026-12-21").stdout.split()
        self.assertTrue({"src/t1.js", "src/t2.js", "src/t3.js"} <= set(files))
        for n in (1, 2, 3):
            self.assertIn(
                f"- #{n} Ticket {n}: merged, https://github.com/o/app/pull/", night.report
            )


TONIGHT = "night-flow:tonight"


def during_ticket_1(change):
    """A setup that does `change(world)` while ticket 1 runs: after the night read its queue."""
    return lambda world, top, fake: world.when("pr create", lambda: change(world))


def closed(world):
    world.issues[2]["state"] = "CLOSED"


def unlabelled(world):
    world.issues[2]["labels"] = []


def spec_label(world, top, fake):
    world.issues[2]["labels"].append(["spec", 0])


def sub_issues(world, top, fake):
    world.issues[2]["subIssues"] = 2


def open_blocker(world, top, fake):
    world.issue(5)
    world.issues[2]["blockedBy"] = [5]


def assigned_elsewhere(world, top, fake):
    world.issues[2]["assignees"] = ["someone"]


def branch_from_before(world, top, fake):
    world.origin.git("branch", "ticket/2", "main")


class NotReadyTicketsDontStart(unittest.TestCase):
    def not_started(self, setup, why):
        night = night_v2(self, tickets=(1, 2, 3), setup=setup)
        self.assertNotIn(2, [a.ticket for a in night.fake.asked])
        self.assertEqual(
            sorted(p["head"] for p in ticket_prs(night.world)), ["ticket/1", "ticket/3"]
        )
        self.assertIn(f"- #2 Ticket 2: not started: {why}", night.report)
        self.assertEqual(night.code, 0)

    def test_a_ticket_closed_during_the_night(self):
        self.not_started(during_ticket_1(closed), "closed")

    def test_a_ticket_no_longer_labelled(self):
        self.not_started(during_ticket_1(unlabelled), f"no longer labelled {TONIGHT}")

    def test_a_spec_by_its_label(self):
        self.not_started(spec_label, "a spec (the spec label or sub-issues), not a ticket")

    def test_a_spec_by_its_sub_issues(self):
        self.not_started(sub_issues, "a spec (the spec label or sub-issues), not a ticket")

    def test_an_open_blocker(self):
        self.not_started(open_blocker, "blocked by #5")

    def test_someone_elses_ticket(self):
        self.not_started(assigned_elsewhere, "assigned to someone")

    def test_a_ticket_branch_from_an_earlier_run(self):
        self.not_started(branch_from_before, "ticket/2 is on origin from an earlier run")


class ReadyTicketsStart(unittest.TestCase):
    def test_a_closed_blocker_and_my_own_assignment_dont_hold_it(self):
        def setup(world, top, fake):
            world.issue(5, state="CLOSED")
            world.issues[2]["blockedBy"] = [5]
            world.issues[2]["assignees"] = [world.login]

        night = night_v2(self, tickets=(1, 2), setup=setup)
        self.assertEqual(night.code, 0)
        self.assertEqual(len(ticket_prs(night.world)), 2)


def blocked(by):
    """A setup that links the tickets' blockers: `by` is {ticket: the issues that block it}."""

    def setup(world, top, fake):
        for n, blockers in by.items():
            world.issues[n]["blockedBy"] = blockers

    return setup


def heads(night):
    """The ticket branches whose PRs the night opened, in the order it opened them."""
    return [p["head"] for p in ticket_prs(night.world)]


class ABlockerThatMergedTonightIsDone(unittest.TestCase):
    def test_the_ticket_it_blocked_starts_on_a_branch_with_its_work(self):
        night = night_v2(self, tickets=(1, 2), setup=blocked({2: [1]}))
        self.assertEqual(night.world.issues[1]["state"], "OPEN")  # the owner's merge closes it
        self.assertIn("- #2 Ticket 2: merged", night.report)
        head = ticket_prs(night.world)[1]["merged"][0]
        files = night.world.origin.git("ls-tree", "-r", "--name-only", head).stdout.split()
        self.assertTrue({"src/t1.js", "src/t2.js"} <= set(files))
        self.assertEqual(night.code, 0)

    def test_a_blocker_runs_before_the_tickets_it_blocks_whatever_their_numbers(self):
        night = night_v2(self, tickets=(1, 2, 3, 4), setup=blocked({1: [3], 3: [4]}))
        self.assertEqual(heads(night), ["ticket/4", "ticket/3", "ticket/1", "ticket/2"])
        self.assertEqual(night.code, 0)
        self.assertEqual(len(night.world.sent("issue list")), 1)  # one read orders the queue

    def test_a_cycle_starts_none_of_its_tickets_and_the_night_goes_on(self):
        night = night_v2(self, tickets=(1, 2, 3, 4), setup=blocked({1: [2], 2: [1], 3: [1]}))
        self.assertEqual(heads(night), ["ticket/4"])
        for n, by in ((1, 2), (2, 1), (3, 1)):
            self.assertIn(f"- #{n} Ticket {n}: not started: blocked by #{by}\n", night.report)
        self.assertEqual(night.code, 0)

    def test_a_blocker_that_stopped_or_didnt_start_holds_the_ticket_and_is_named(self):
        def setup(world, top, fake):
            world.issue(9)
            blocked({3: [2], 4: [5], 5: [9]})(world, top, fake)

        night = night_v2(self, tickets=(1, 2, 3, 4, 5), setup=setup, team=AsksOn2())
        self.assertEqual(heads(night), ["ticket/1"])
        self.assertIn("- #2 Ticket 2: stopped: Which unit, ms or s?", night.report)
        for n, by in ((3, 2), (4, 5), (5, 9)):
            self.assertIn(f"- #{n} Ticket {n}: not started: blocked by #{by}\n", night.report)

    def test_only_the_blockers_still_open_and_unmerged_are_named(self):
        def setup(world, top, fake):
            world.issue(9)
            blocked({2: [1, 9]})(world, top, fake)

        night = night_v2(self, tickets=(1, 2), setup=setup)
        self.assertIn("- #2 Ticket 2: not started: blocked by #9\n", night.report)

    def test_another_repos_blocker_with_a_merged_tickets_number_still_holds_it(self):
        night = night_v2(self, tickets=(1, 2), setup=blocked({2: ["o/lib#1"]}))
        self.assertEqual(heads(night), ["ticket/1"])
        self.assertIn("- #2 Ticket 2: not started: blocked by o/lib#1\n", night.report)


STOPPED = "night-flow:stopped"


def red_on_ticket_2(world, top, fake):
    """CI stays red on every run of ticket 2's, and only its."""
    world.when("pr create --head ticket/2", lambda: world.red.update({"test": 99}))
    world.when("pr create --head ticket/3", world.red.clear)


def labels(issue):
    return [x for x, _ in issue["labels"]]


class AsksOn2(FakeTeam):
    """The FakeTeam, whose test agent asks the owner a question on ticket 2."""

    def tests(self, asked):
        if asked.ticket == 2:
            return {"status": "question", "message": "Which unit, ms or s?"}
        return super().tests(asked)


class AStopStopsOnlyItsTicket(unittest.TestCase):
    def test_a_stop_after_its_pr_keeps_the_pr_as_a_draft_with_the_words_and_the_label(self):
        night = night_v2(self, tickets=(1, 2, 3), setup=red_on_ticket_2)
        self.assertEqual(night.code, 1)
        pr = next(p for p in ticket_prs(night.world) if p["head"] == "ticket/2")
        self.assertEqual((pr["state"], pr["draft"], pr["merged"]), ("OPEN", True, None))
        self.assertIn("CI is still red on", pr["comments"][-1])
        self.assertIn(STOPPED, pr["labels"])
        self.assertIn(STOPPED, labels(night.world.issues[2]))
        self.assertIsNotNone(night.world.origin.sha("ticket/2"))
        self.assertIn("- #2 Ticket 2: stopped: CI is still red on", night.report)
        self.assertIn("- #3 Ticket 3: merged", night.report)

    def test_a_stop_before_any_pr_comments_on_the_issue(self):
        night = night_v2(self, tickets=(1, 2, 3), team=AsksOn2())
        self.assertEqual(night.code, 1)
        issue = night.world.issues[2]
        self.assertIn("Which unit, ms or s?", issue["comments"][-1]["body"])
        self.assertIn(STOPPED, labels(issue))
        self.assertNotIn("ticket/2", [p["head"] for p in ticket_prs(night.world)])
        self.assertIn("- #2 Ticket 2: stopped: Which unit, ms or s?", night.report)
        self.assertIn("- #3 Ticket 3: merged", night.report)
        self.assertNotIn(STOPPED, labels(night.world.issues[3]))


class Blocks(FakeTeam):
    """The FakeTeam, whose test agent is blocked on the tickets in `words` with their words."""

    def __init__(self, words):
        super().__init__()
        self.words = words

    def tests(self, asked):
        if asked.ticket in self.words:
            return {"status": "blocked", "message": self.words[asked.ticket]}
        return super().tests(asked)


class TheSameWordsTwiceStopTheNight(unittest.TestCase):
    def test_two_tickets_in_a_row_with_the_same_words_stop_the_night(self):
        same = "npm: command not found"
        night = night_v2(self, tickets=(1, 2, 3), team=Blocks({1: same, 2: same}))
        self.assertEqual(night.code, 1)
        self.assertNotIn(3, [a.ticket for a in night.fake.asked])
        self.assertIn(f"The night stopped: two tickets in a row stopped with: {same}", night.report)
        self.assertIn("- #3 Ticket 3: not started: the night stopped", night.report)

    def test_different_words_dont(self):
        team = Blocks({1: "which unit?", 2: "which color?"})
        night = night_v2(self, tickets=(1, 2, 3), team=team)
        self.assertIn("- #3 Ticket 3: merged", night.report)
        self.assertNotIn("The night stopped", night.report)

    def test_the_same_words_with_a_merge_between_dont(self):
        same = "npm: command not found"
        night = night_v2(self, tickets=(1, 2, 3, 4), team=Blocks({1: same, 3: same}))
        self.assertIn("- #4 Ticket 4: merged", night.report)
        self.assertNotIn("The night stopped", night.report)


class NoScheduler(unittest.TestCase):
    def test_the_new_code_has_no_lanes_cap_or_solo(self):
        nf = Path(__file__).resolve().parents[2] / "plugins/night-flow/bin/nf"
        for path in nf.glob("*.py"):
            words = set(re.findall(r"[a-z]+", path.read_text().lower()))
            self.assertFalse(words & {"lane", "lanes", "cap", "solo"}, path.name)


if __name__ == "__main__":
    unittest.main()
