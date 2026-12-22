"""A ticket the owner labels again, over two nights of the new code: the second night starts it
from scratch, in place of what the first left on GitHub, and never over someone else's commit."""

import shutil
import unittest

import fake_faults as ff
from fake_outside import night_v2, ticket_prs
from fake_repo import git
from fake_team import FakeTeam, committed
from test_v2_label import STOPPED, TONIGHT, labels, next_night
from test_v2_resume import Crash, cut_when, start, starts

BRANCH = "night/2026-12-21"
SECOND = "night/2026-12-21-2"
# what the second night builds with the owner's answer: the same files within one second would be
# the same commit, with the first night's failed checks on it
ANSWERED = {1: {"src/t1.js": "export const t1 = () => 1 // metres\n"}}


def stopped_with_pr(test, team=None, **how):
    """A night that stops ticket 1 with its PR a draft (its CI stays red), then the owner's
    answer on the issue and the night's label put back. CI passes from then on."""

    def setup(world, top, fake):
        world.red.update(test=99)

    first = night_v2(test, tickets=(1,), team=team, setup=setup, **how)
    first.world.red.clear()
    first.fake.team = FakeTeam(code=ANSWERED)
    (pr,) = ticket_prs(first.world)
    test.assertTrue(pr["draft"], first.report)
    first.world.comment(first.world.issues[1], "Use metres.")
    again(first)
    return first


def again(first, n=1):
    first.world.issues[n]["labels"].append([TONIGHT, 0])


def pushed_by_someone(first):
    """Someone's commit on top of ticket 1's branch, pushed from a clone of their own; its sha."""
    theirs = first.root / "theirs"
    git("clone", "-q", "-b", "ticket/1", str(first.root / "origin"), str(theirs), cwd=first.root)
    committed(theirs, {"src/mine.js": "// by hand\n"}, "by hand")
    git("push", "-q", "origin", "HEAD:ticket/1", cwd=theirs)
    return git("rev-parse", "HEAD", cwd=theirs)


def readable(world, pr):
    """The files of `pr`'s last commit, as GitHub still shows them."""
    return world.origin.git("ls-tree", "-r", "--name-only", world.head_of(pr)).stdout.split()


class LabelledAgain(unittest.TestCase):
    def test_one_stopped_with_a_draft_pr_runs_from_scratch_and_merges(self):
        first = stopped_with_pr(self)
        world, (old,) = first.world, ticket_prs(first.world)
        head = world.origin.sha("ticket/1")
        second = next_night(first)
        self.assertIn("- #1 Ticket 1: merged", second.report)
        old, new = ticket_prs(world)
        self.assertEqual((old["state"], old["merged"]), ("CLOSED", None))
        self.assertIn(f"`{SECOND}`", old["comments"][-1])
        self.assertEqual(world.head_of(old), head)
        self.assertIn("src/t1.js", readable(world, old))
        self.assertEqual(new["base"], SECOND)
        self.assertNotIn("src/fix-1.js", readable(world, new))  # none of the old commits
        self.assertEqual(labels(world, 1), [])
        self.assertFalse((first.folder / "wt" / "1").exists())

    def test_the_owners_answer_on_the_issue_reaches_the_agents(self):
        first = stopped_with_pr(self)
        read = []

        class Reads(FakeTeam):
            def tests(self, asked):
                read.append((asked.worktree / ".night-flow" / "ticket.md").read_text())
                return super().tests(asked)

        first.fake.team = Reads(code=ANSWERED)
        next_night(first)
        self.assertIn("Use metres.", read[0])

    def test_one_stopped_between_its_push_and_its_pr_runs_from_scratch(self):
        def setup(world, top, fake):
            fault = world.fail("pr create", ff.BAD_GATEWAY, times=None)
            world.when("issue edit 1 --add-label", lambda: world.faults.remove(fault))

        first = night_v2(self, tickets=(1,), setup=setup)
        head = first.world.origin.sha("ticket/1")
        self.assertIsNotNone(head, first.report)
        self.assertEqual(ticket_prs(first.world), [])
        again(first)
        self.assertIn("- #1 Ticket 1: merged", next_night(first).report)
        said = first.world.issues[1]["comments"][-1]["body"]
        self.assertIn(f"`{SECOND}`", said)
        self.assertIn(head, said)  # no PR keeps the old commits: the issue links them

    def test_one_whose_branch_was_deleted_on_github_runs(self):
        first = stopped_with_pr(self)
        first.world.run(["pr", "close", "100"])
        first.world.origin.git("branch", "-D", "ticket/1")
        self.assertIn("- #1 Ticket 1: merged", next_night(first).report)

    def test_one_stopped_in_the_middle_of_a_rebase_runs_and_keeps_that_worktree(self):
        class Conflicts(FakeTeam):
            def build(self, asked):
                committed(asked.worktree, {"src/shared.js": f"// {asked.ticket}\n"}, "feat")
                return super().build(asked)

            def rebase(self, asked):
                return {"status": "question", "message": "which side?"}

        def setup(world, top, fake):  # the night branch moves under ticket 1's open PR
            def moves():
                theirs = top.parent / "theirs"
                git("clone", "-q", "-b", BRANCH, str(world.origin.path), str(theirs), cwd=top)
                committed(theirs, {"src/shared.js": "// other\n"}, "other")
                git("push", "-q", "origin", BRANCH, cwd=theirs)

            world.when("pr view", moves)

        first = night_v2(self, tickets=(1,), team=Conflicts(), setup=setup)
        self.assertIn("- #1 Ticket 1: stopped: which side?", first.report)
        first.fake.team = FakeTeam()
        again(first)
        self.assertIn("- #1 Ticket 1: merged", next_night(first).report)
        self.assertIn("<<<<", (first.folder / "wt" / "1" / "src" / "shared.js").read_text())

    def test_files_never_committed_stay_in_the_old_worktree(self):
        first = stopped_with_pr(self)
        left = first.folder / "wt" / "1" / "left.txt"
        left.write_text("half a fix\n")
        self.assertIn("- #1 Ticket 1: merged", next_night(first).report)
        self.assertEqual(left.read_text(), "half a fix\n")

    def test_a_pr_of_a_fork_with_the_same_branch_name_stays_open(self):
        first = stopped_with_pr(self)
        prs = first.world.prs
        prs[90] = {**prs[100], "number": 90, "fork": True, "draft": False, "comments": []}
        next_night(first)
        self.assertEqual((prs[90]["state"], prs[90]["comments"]), ("OPEN", []))

    def test_a_delete_of_the_branch_that_landed_and_errored_is_not_sent_again(self):
        first = stopped_with_pr(self)
        first.fake.fail("git push -q --force-with-lease=", "error: RPC failed", lands=True)
        self.assertIn("- #1 Ticket 1: merged", next_night(first).report)


class NotLabelledAgain(unittest.TestCase):
    def test_a_stopped_ticket_whose_label_github_kept_does_not_start(self):
        def setup(world, top, fake):
            world.red.update(test=99)
            world.fail("issue edit 1 --remove-label", ff.BAD_GATEWAY, times=None)

        first = night_v2(self, tickets=(1,), setup=setup)
        self.assertEqual(labels(first.world, 1), [TONIGHT, STOPPED])
        first.world.faults.clear()
        second = next_night(first)
        self.assertEqual(second.asked, [])
        why = "#1 Ticket 1: not started: ticket/1 is on origin from the night 2026-12-21, which"
        self.assertIn(why, second.report)
        self.assertEqual(ticket_prs(first.world)[0]["state"], "OPEN")


class PartialLabelledAgain(unittest.TestCase):
    def runs(self, deleted):
        first = night_v2(self, tickets=(1,), files={"src/a.js": "a\n"})
        self.assertIn("- #1 Ticket 1: merged", first.report)
        self.assertIsNotNone(first.world.origin.sha("ticket/1"))
        again(first)
        first.fake.team = FakeTeam(code={1: {"src/rest.js": "// the rest\n"}})
        if deleted:
            first.world.origin.git("branch", "-D", "ticket/1")
        code, _ = start(self, first.top, first.home, first.fake, first.clock)
        report = (first.folder.parent / "v2-2026-12-21-2" / "report.md").read_text()
        self.assertEqual(code, 0, report)
        self.assertIn("- #1 Ticket 1: merged", report)
        old, new = ticket_prs(first.world)
        self.assertTrue(old["merged"] and new["merged"])
        self.assertEqual(old["comments"], [])  # merged work isn't replaced
        self.assertEqual(first.world.issues[1]["comments"], [])

    def test_its_merged_branch_still_on_github(self):
        self.runs(deleted=False)

    def test_its_merged_branch_deleted_by_github(self):
        self.runs(deleted=True)


class SomeoneElsesCommit(unittest.TestCase):
    def kept(self, first, sha, report):
        self.assertIn(f"- #1 Ticket 1: not started: ticket/1 is on origin at {sha[:7]}, ", report)
        self.assertEqual(first.world.origin.sha("ticket/1"), sha)
        old = ticket_prs(first.world)[-1]
        self.assertEqual(old["state"], "OPEN")
        self.assertNotIn("again from scratch", "".join(old["comments"]))
        self.assertEqual(labels(first.world, 1), [STOPPED, TONIGHT])

    def test_on_the_branch_keeps_the_ticket_from_starting(self):
        first = stopped_with_pr(self)
        sha = pushed_by_someone(first)
        second = next_night(first)
        self.assertEqual(second.asked, [])
        self.kept(first, sha, second.report)

    def test_a_branch_no_night_here_made_is_kept(self):
        first = stopped_with_pr(self)
        sha = first.world.origin.sha("ticket/1")
        for lost in ("another computer", "a line cut off"):
            with self.subTest(lost):
                if lost == "another computer":
                    shutil.rmtree(first.folder)
                    first.folder.mkdir()
                else:
                    (first.folder / "events.jsonl").write_text('{"at": "2026')
                home = first.folder.parent / "v2-2026-12-21-2"
                next_night(first)
                newest = max(first.folder.parent.glob("v2-*"), key=lambda f: len(f.name))
                self.kept(first, sha, (newest / "report.md").read_text())
                shutil.rmtree(home, ignore_errors=True)
                first.world.origin.git("branch", "-D", SECOND)

    def test_one_a_resumed_night_took_along_is_still_theirs(self):
        first = night_v2_cut_in_ci(self)
        pushed_by_someone(first)
        first.world.red.update(test=99)
        code, _ = start(self, first.top, first.home, first.fake, first.clock, resume=True)
        self.assertEqual(code, 1)
        sha = first.world.origin.sha("ticket/1")  # their commit, night-flow's CI fixes on it
        first.world.red.clear()
        again(first)
        self.kept(first, sha, next_night(first).report)

    def test_pushed_while_the_branch_is_being_replaced_stays(self):
        first = stopped_with_pr(self)
        theirs = []
        first.world.when("pr close", lambda: theirs.append(pushed_by_someone(first)))
        second = next_night(first)
        self.assertEqual(second.asked, [])
        self.assertIn("- #1 Ticket 1: stopped: ", second.report)
        self.assertEqual(first.world.origin.sha("ticket/1"), theirs[0])


def night_v2_cut_in_ci(test):
    """A night of ticket 1 cut off in its CI wait, as night_v2 gives a whole one."""

    def cut(world, top, fake):
        def crash():
            raise KeyboardInterrupt

        world.when("pr view", crash)

    return night_v2(test, tickets=(1,), setup=cut)


class CutOffInTheMiddle(unittest.TestCase):
    """The second night is cut off before or after each call that replaces the old work."""

    CALLS = (
        ("gh", "pr", "comment"),
        ("gh", "pr", "close"),
        ("git", "push", "-q", "--force-with-lease=refs/heads/ticket/1:"),
        ("gh", "issue", "edit", "1", "--remove-label", STOPPED),
    )

    def cut(self, words, after):
        first = stopped_with_pr(self)
        old_head = first.world.origin.sha("ticket/1")

        def hit(cmd):
            return starts(cmd, *words[:-1]) and cmd[len(words) - 1].startswith(words[-1])

        run = cut_when(first.fake, hit, Crash, after)
        code, _ = start(self, first.top, first.home, run, first.clock)
        self.assertIsNone(code)
        code, _ = start(self, first.top, first.home, first.fake, first.clock, resume=True)
        report = (first.folder.parent / "v2-2026-12-21-2" / "report.md").read_text()
        self.assertEqual(code, 0, report)
        self.assertIn("- #1 Ticket 1: merged", report)
        old, new = ticket_prs(first.world)
        self.assertEqual((old["state"], first.world.head_of(old)), ("CLOSED", old_head))
        self.assertEqual(sum("from scratch" in c for c in old["comments"]), 1)
        self.assertTrue(new["merged"])
        self.assertEqual(labels(first.world, 1), [])

    def test_the_resumed_night_goes_on_with_it(self):
        for words in self.CALLS:
            for after in (False, True):
                with self.subTest(call=words, after=after):
                    self.cut(words, after)

    def test_someones_commit_pushed_before_the_resume_stays(self):
        first = stopped_with_pr(self)
        run = cut_when(first.fake, lambda cmd: starts(cmd, "gh", "pr", "close"), Crash)
        start(self, first.top, first.home, run, first.clock)
        sha = pushed_by_someone(first)
        start(self, first.top, first.home, first.fake, first.clock, resume=True)
        report = (first.folder.parent / "v2-2026-12-21-2" / "report.md").read_text()
        self.assertIn(f"- #1 Ticket 1: stopped: ticket/1 is on origin at {sha[:7]}, ", report)
        self.assertEqual(first.world.origin.sha("ticket/1"), sha)
        self.assertEqual(ticket_prs(first.world)[0]["state"], "OPEN")


if __name__ == "__main__":
    unittest.main()
