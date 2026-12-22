"""`night-flow start --v2 --resume` on the fake GitHub: a night cut off (Ctrl+C, a closed lid, a
crash) at one of several points, then resumed from GitHub and its own event log alone, ends as
the same night uncut would have."""

import json
import shutil
import tempfile
import types
import unittest
from pathlib import Path

from fake_night import world_of
from fake_outside import FakeOutside, night_v2, ticket_prs
from fake_team import FakeTeam
from nf import config, night, outside

TRIES = config.DEFAULTS["maxFixTries"]

TICKETS = (1, 2, 3)
NIGHT = "night/2026-12-21"


class Crash(BaseException):
    """The night's process ends at once, with no report: a closed lid, a kill. (An error in its
    own code is an Exception: test_v2_crash.py.)"""


def cut_when(fake, hit, cut=KeyboardInterrupt, after=False):
    """`fake` as the night's adapter, cut off by `cut` at the first call `hit(cmd)` names:
    before it is sent, or with `after`, once it has run."""
    done = []

    def run(cmd, **how):
        now = not done and hit(cmd)
        if now and not after:
            done.append(cmd)
            raise cut
        r = fake(cmd, **how)
        if now:
            done.append(cmd)
            raise cut
        return r

    return run


def starts(cmd, *words):
    return cmd[: len(words)] == list(words)


def before_ticket(n):
    """The night's first read of ticket `n`: whether it can start."""
    return lambda cmd: starts(cmd, "gh", "issue", "view", str(n))


def agent(skill, n):
    return lambda cmd: cmd[0] == "claude" and f"/night-flow:{skill} {n}" in " ".join(cmd)


def start(test, top, home, run, clock, resume=False):
    gate = outside.Outside(run, now=clock.now, sleep=clock.sleep)
    lines = []
    try:
        code = night.start(gate, top, ("2026-12-21", home), say=lines.append, resume=resume)
    except Crash:
        code = None
    return code, lines


def cut_and_resume(test, hit, cut=KeyboardInterrupt, after=False, team=None, **how):
    """A night of TICKETS cut off at `hit` (cut_when), then `start --v2 --resume`. `how`:
    `setup(world)` changes the world first, and `between(world)` after the cut; `wipe`, the
    night folder keeps only its event log in between. Return a namespace as night_v2's, and
    the cut-off run's exit code (`cut`)."""
    _, top, world = world_of(test, TICKETS)
    fake = FakeOutside(world, team)
    if how.get("setup"):
        how["setup"](world)
    home = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, home, ignore_errors=True)
    first, said = start(test, top, home, cut_when(fake, hit, cut, after), fake.clock)
    (folder,) = (home / ".night-flow").glob("*/v2-*")
    if how.get("wipe"):
        for path in folder.iterdir():
            if path.name != "events.jsonl":
                shutil.rmtree(path) if path.is_dir() else path.unlink()
    if how.get("between"):
        how["between"](world)
    asked = len(fake.asked)
    code, lines = start(test, top, home, fake, fake.clock, resume=True)
    return types.SimpleNamespace(
        cut=first,
        said=said,
        folder=folder,
        code=code,
        lines=lines,
        world=world,
        fake=fake,
        home=home,
        gate=outside.Outside(fake, now=fake.clock.now, sleep=fake.clock.sleep),
        resumed=fake.asked[asked:],
        folders=list((home / ".night-flow").glob("*/v2-*")),
        report=(folder / "report.md").read_text(),
        events=[json.loads(x) for x in (folder / "events.jsonl").read_text().splitlines()],
    )


def tree(world):
    return world.origin.git("ls-tree", "-r", "--name-only", NIGHT).stdout.split()


def costless(report):
    """`report` without its cost: a run cut off mid agent run pays for it again."""
    return "\n".join(x for x in report.splitlines() if not x.startswith("Cost: $"))


class ResumeEndsLikeAnUncutNight(unittest.TestCase):
    def setUp(self):
        self.uncut = night_v2(self, tickets=TICKETS)

    def same(self, resumed):
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertEqual(len(resumed.folders), 1)  # the same night, not a new one
        self.assertEqual(costless(resumed.report), costless(self.uncut.report))
        self.assertEqual(tree(resumed.world), tree(self.uncut.world))
        for pr in ticket_prs(resumed.world):
            self.assertIsNotNone(pr["merged"])
            self.assertEqual(pr["comments"], [])
        heads = sorted(p["head"] for p in ticket_prs(resumed.world))
        self.assertEqual(heads, ["ticket/1", "ticket/2", "ticket/3"])  # no PR twice
        self.assertEqual(len(resumed.world.sent("pr merge")), 3)

    def test_ctrl_c_after_a_merge(self):
        resumed = cut_and_resume(self, lambda cmd: starts(cmd, "gh", "pr", "merge"), after=True)
        self.assertEqual(resumed.cut, night.INTERRUPTED)
        self.same(resumed)
        self.assertNotIn(1, [a.ticket for a in resumed.resumed])

    def test_ctrl_c_mid_ci_wait(self):
        resumed = cut_and_resume(self, lambda cmd: starts(cmd, "gh", "pr", "view"))
        self.same(resumed)
        self.assertEqual([a.kind for a in resumed.resumed if a.ticket == 1], [])

    def test_a_closed_lid_mid_ci_wait_with_only_the_event_log_left(self):
        resumed = cut_and_resume(
            self, lambda cmd: starts(cmd, "gh", "pr", "view"), cut=Crash, wipe=True
        )
        self.assertIsNone(resumed.cut)
        self.same(resumed)

    def test_a_crash_mid_agent_run_starts_that_ticket_again(self):
        resumed = cut_and_resume(self, agent("ticket", 2), cut=Crash, after=True)
        self.same(resumed)
        self.assertEqual(
            [a.kind for a in resumed.resumed if a.ticket == 2], ["tests", "build", "ticket-review"]
        )

    def test_ctrl_c_before_a_ticket_started(self):
        resumed = cut_and_resume(self, before_ticket(3))
        self.same(resumed)
        self.assertEqual({a.ticket for a in resumed.resumed}, {3, "night"})


class WhatACutLeaves(unittest.TestCase):
    def test_a_ticket_merged_as_the_night_was_cut_leaves_no_worktree_or_branch(self):
        for hit in (
            lambda cmd: starts(cmd, "gh", "pr", "merge"),
            lambda cmd: starts(cmd, "git", "worktree", "remove"),
        ):
            resumed = cut_and_resume(self, hit, cut=Crash, after=True)
            self.assertFalse((resumed.folder / "wt" / "1").exists())
            self.assertFalse((resumed.folder / "tmp" / "1").exists())
            self.assertIsNone(resumed.world.origin.sha("ticket/1"))

    def test_a_stop_not_marked_on_github_yet_is_marked_once(self):
        blocked = {"status": "blocked", "message": "the ticket says two things"}
        for words in (("gh", "issue", "comment"), ("gh", "issue", "edit", "1", "--add-label")):
            for after in (False, True):
                with self.subTest(words, after=after):
                    team = FakeTeam()
                    plain = team.job
                    team.job = lambda a, plain=plain: blocked if a.ticket == 1 else plain(a)
                    hit = lambda cmd, words=words: starts(cmd, *words)  # noqa: E731
                    resumed = cut_and_resume(self, hit, cut=Crash, after=after, team=team)
                    (said,) = resumed.world.issues[1]["comments"]
                    self.assertIn("the ticket says two things", said["body"])
                    labels = [x for x, _ in resumed.world.issues[1]["labels"]]
                    self.assertEqual(labels, ["night-flow:stopped"])


class BlockersAfterAResume(unittest.TestCase):
    """Ticket 1 is blocked by ticket 3, so the night runs 3, 1, 2."""

    def cut(self, hit, **how):
        def setup(world):
            world.issues[1]["blockedBy"] = [3]

        return cut_and_resume(self, hit, setup=setup, **how)

    def test_a_blocker_merged_before_the_cut_lets_its_ticket_start(self):
        resumed = self.cut(before_ticket(1))
        prs = [p["head"] for p in ticket_prs(resumed.world)]
        self.assertEqual(prs, ["ticket/3", "ticket/1", "ticket/2"])
        self.assertEqual({a.ticket for a in resumed.resumed}, {1, 2, "night"})
        self.assertEqual(resumed.code, 0)

    def test_a_blocker_whose_merge_the_cut_hid_from_the_events_does_too(self):
        merge = lambda cmd: starts(cmd, "gh", "pr", "merge")  # noqa: E731
        resumed = self.cut(merge, cut=Crash, after=True, wipe=True)
        prs = [p["head"] for p in ticket_prs(resumed.world)]
        self.assertEqual(prs, ["ticket/3", "ticket/1", "ticket/2"])
        self.assertEqual(resumed.code, 0)

    def test_a_blocker_that_stopped_before_the_cut_still_holds_it(self):
        team = FakeTeam()
        plain, blocked = team.job, {"status": "blocked", "message": "the ticket says two things"}
        team.job = lambda asked: blocked if asked.ticket == 3 else plain(asked)
        resumed = self.cut(before_ticket(1), team=team)
        self.assertEqual([p["head"] for p in ticket_prs(resumed.world)], ["ticket/2"])
        self.assertIn("- #1 Ticket 1: not started: blocked by #3\n", resumed.report)


class Stopped(unittest.TestCase):
    def test_a_stopped_ticket_stays_stopped_and_is_not_marked_twice(self):
        team = FakeTeam()
        blocked = {"status": "blocked", "message": "the ticket says two things"}
        plain = team.job
        team.job = lambda asked: blocked if asked.ticket == 1 else plain(asked)
        resumed = cut_and_resume(self, before_ticket(2), team=team)
        self.assertNotIn(1, [a.ticket for a in resumed.resumed])
        self.assertEqual(len(resumed.world.issues[1]["comments"]), 1)
        self.assertIn("- #1 Ticket 1: stopped: the ticket says two things", resumed.report)
        self.assertIn("- #2 Ticket 2: merged", resumed.report)
        self.assertEqual(resumed.code, 1)

    def test_the_same_stop_words_before_and_after_the_cut_stop_the_night(self):
        team = FakeTeam(fails={"tests": {"status": "blocked", "message": "no spec"}})
        resumed = cut_and_resume(self, before_ticket(2), team=team)
        stop = "The night stopped: two tickets in a row stopped with: no spec"
        self.assertIn(stop, resumed.report)
        self.assertIn("- #3 Ticket 3: not started: the night stopped", resumed.report)
        self.assertNotIn("Ctrl+C", resumed.report)


def second(hit):
    """A hit on the second call `hit` names."""
    seen = []

    def hits(cmd):
        seen.extend([cmd] if hit(cmd) else [])
        return len(seen) == 2

    return hits


class Landing(unittest.TestCase):
    def test_fix_tries_taken_before_the_cut_count_after_it(self):
        def red(world):
            world.red.update(test=99)

        team = FakeTeam()
        resumed = cut_and_resume(
            self, second(agent("ticket-review", 1)), cut=Crash, team=team, setup=red
        )
        ci_fixes = [a for a in resumed.fake.asked if a.kind == "ci-fix" and a.ticket == 1]
        self.assertEqual(len(ci_fixes), TRIES)
        self.assertIn(f"after {TRIES} CI fix tries", resumed.report)

    def test_a_pr_someone_made_a_draft_stays_stopped(self):
        def drafted(world):
            world.prs[100]["draft"] = True

        hit = lambda cmd: starts(cmd, "gh", "pr", "view")  # noqa: E731
        resumed = cut_and_resume(self, hit, between=drafted)
        self.assertIsNone(resumed.world.prs[100]["merged"])
        self.assertEqual(resumed.world.prs[100]["comments"], [])
        draft = "- #1 Ticket 1: stopped: https://github.com/o/app/pull/100 is a draft"
        self.assertIn(draft, resumed.report)
        self.assertIn("- #2 Ticket 2: merged", resumed.report)


class WhatResumes(unittest.TestCase):
    def test_with_no_night_it_says_so(self):
        _, top, world = world_of(self, (1,))
        fake = FakeOutside(world)
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        code, lines = start(self, top, home, fake, fake.clock, resume=True)
        self.assertEqual(code, 1)
        self.assertIn(
            "night-flow can't resume the night: o/app has no night of the new code", lines[-1]
        )
        self.assertEqual(world.prs, {})

    def test_a_night_that_ended_is_not_resumed(self):
        _, top, world = world_of(self, (1,))
        fake = FakeOutside(world)
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        self.assertEqual(start(self, top, home, fake, fake.clock)[0], 0)
        asked = len(fake.asked)
        code, lines = start(self, top, home, fake, fake.clock, resume=True)
        self.assertEqual(code, 1)
        self.assertIn("the latest night, 2026-12-21, ended", lines[-1])
        self.assertEqual(len(fake.asked), asked)

    def test_it_takes_the_latest_night(self):
        _, top, world = world_of(self, (1, 2))
        fake = FakeOutside(world)
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        self.assertEqual(start(self, top, home, fake, fake.clock)[0], 0)
        world.issue(3, "Ticket 3", "Make t3.\n", labels=["night-flow:tonight"])
        cut = cut_when(fake, agent("tests", 3), cut=Crash)
        start(self, top, home, cut, fake.clock)
        code, _ = start(self, top, home, fake, fake.clock, resume=True)
        self.assertEqual(code, 0)
        second = home / ".night-flow" / "o-app" / "v2-2026-12-21-2"
        self.assertIn("- #3 Ticket 3: merged", (second / "report.md").read_text())


if __name__ == "__main__":
    unittest.main()
