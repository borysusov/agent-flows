"""Kept work (#448): a ticket stopped as GitHub down keeps its branch and open PR at the night's
end, and the next night picks it up from there; one stopped for its own reasons is undone."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fake_faults as ff
from fake_github import FakeGitHub
from fake_launch import FakeClock
from fake_night import patched, world_of
from fake_repo import cloned, commit, git
from fake_world import behind_gh
from fakes import fix_night, issue, nf, night_state

DOWN = {"status": "stopped", "kind": "github-down", "reason": "network error", "branch": "t/4"}
PR = {"url": "https://pr/9", "statusCheckRollup": []}
CHECK = {"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "workflowName": "ci"}
GREEN = [{**CHECK, "conclusion": "SUCCESS"}]
RED = [{**CHECK, "conclusion": "FAILURE"}]
PENDING = [{**CHECK, "status": "IN_PROGRESS"}]


class KeepAtTheEnd(unittest.TestCase):
    def night(self, results, pr=None, pushed=False):
        github = mock.Mock()
        github.json = lambda *a, **k: {"state": "OPEN"}
        n = fix_night(state=Path(tempfile.mkdtemp()) / "2026-12-06", results=results, github=github)
        n.ticket_branch.open_pr_of = lambda branch: pr
        n.ticket_branch.pushed = lambda branch: pushed
        n.state = n.folder.path
        (n.state / "wt" / "4").mkdir(parents=True)
        self.git = mock.Mock()
        p = mock.patch.object(nf.process, "try_run", self.git)
        p.start()
        self.addCleanup(p.stop)
        return n

    def test_an_open_pr_stays_open_and_its_branch_on_github(self):
        n = self.night({"4": dict(DOWN)}, pr=PR, pushed=True)
        n.cleanup.clean_stopped()
        calls = [c.args for c in n.github.try_gh.call_args_list]
        self.assertNotIn(("pr", "close", "https://pr/9"), calls)
        self.assertNotIn(
            mock.call("git", "push", "--no-verify", "origin", "--delete", "t/4"),
            self.git.mock_calls,
        )
        self.assertFalse((n.state / "wt" / "4").exists())  # the worktree may go
        saved = json.loads((n.state / "results.json").read_text())["4"]
        self.assertEqual(
            saved["kept"], {"branch": "t/4", "pr": "https://pr/9", "ci": "no CI", "base": None}
        )
        self.assertTrue(saved["cleaned"])

    def test_a_kept_pr_records_its_ci_state(self):
        for checks, ci in ((GREEN, "green"), (RED, "red"), (PENDING, "CI running"), ([], "no CI")):
            with self.subTest(ci):
                pr = {**PR, "statusCheckRollup": checks}
                n = self.night({"4": dict(DOWN)}, pr=pr, pushed=True)
                n.cleanup.clean_stopped()
                self.assertEqual(n.tickets.get(4)["kept"]["ci"], ci)

    def test_a_pushed_branch_with_no_pr_stays_on_github(self):
        n = self.night({"4": dict(DOWN)}, pr=None, pushed=True)
        n.cleanup.clean_stopped()
        self.assertNotIn(
            mock.call("git", "push", "--no-verify", "origin", "--delete", "t/4"),
            self.git.mock_calls,
        )
        self.assertEqual(
            n.tickets.get(4)["kept"], {"branch": "t/4", "pr": None, "ci": None, "base": None}
        )

    def test_nothing_usable_left_is_undone_as_any_stop(self):
        n = self.night({"4": dict(DOWN)}, pr=None, pushed=False)
        n.cleanup.clean_stopped()
        self.assertIn(
            mock.call("git", "push", "--no-verify", "origin", "--delete", "t/4"),
            self.git.mock_calls,
        )
        self.assertNotIn("kept", n.tickets.get(4))

    def test_a_ticket_stopped_for_its_own_reason_is_undone(self):
        own = {**DOWN, "kind": "review", "pr": "https://pr/9"}
        n = self.night({"4": own}, pr=PR, pushed=True)
        n.cleanup.clean_stopped()
        calls = [c.args for c in n.github.try_gh.call_args_list]
        self.assertIn(("pr", "close", "https://pr/9"), calls)
        self.assertNotIn("kept", n.tickets.get(4))


class KeptInTheReport(unittest.TestCase):
    def test_the_report_and_the_night_pr_say_it_is_kept_for_the_next_night(self):
        kept = {"branch": "t/4", "pr": "https://github.com/o/r/pull/9", "ci": "green"}
        kept = {"title": "a", **DOWN, "cleaned": True, "kept": kept}
        state = night_state({"4": kept, "5": {**DOWN, "title": "b", "cleaned": True}})
        nf.NightFolder(state).log.write_text("")
        report = nf.render_report(state)
        self.assertIn("network error; kept for the next night: PR #9, green", report)
        body = nf.night_pr_body(state)
        self.assertIn("kept for the next night: PR #9, green", body)
        self.assertEqual(
            nf.next_step({**DOWN, "kept": {"branch": "t/4", "pr": None}}),
            "; kept for the next night: branch t/4",
        )


def kept_work(n):
    """The repo's kept work beside night parts `n`'s folder, as the next night reads it."""
    return nf.KeptWork(n.folder.kept_work, n.tickets.lock)


class KeptAcrossNights(unittest.TestCase):
    """#482: kept work lives beside the nights, so cleaning a night's folder never loses it."""

    def test_it_survives_cleaning_the_night_that_kept_it(self):
        root = Path(tempfile.mkdtemp())
        n = fix_night(state=root / "2026-12-06", results={"4": dict(DOWN)})
        n.ticket_branch.open_pr_of = lambda branch: PR
        n.ticket_branch.pushed = lambda branch: True
        with mock.patch.object(nf.process, "try_run", mock.Mock()):
            n.cleanup.clean_stopped()
        n.folder.results.unlink()  # `night-flow clean`
        tonight = fix_night(state=root / "2026-12-07")
        tonight.opener.snap = {"tickets": [4, 5]}
        found = tonight.opener.kept_work()
        self.assertEqual(sorted(found), ["4"])
        self.assertEqual(found["4"]["kept"]["pr"], "https://pr/9")

    def test_only_tickets_in_tonights_queue_are_picked_up(self):
        n = fix_night()
        kept = {**DOWN, "kept": {"branch": "t/4", "pr": None}}
        kept_work(n).keep(4, kept)
        kept_work(n).keep(7, kept)
        n.opener.snap = {"tickets": [4, 5]}
        self.assertEqual(n.opener.kept_work(), {"4": kept})

    def test_a_pick_up_stopped_for_its_own_reason_is_undone_and_no_longer_kept(self):
        own = {**DOWN, "kind": "review", "pr": "https://pr/9"}
        github = FakeGitHub({"pr view": {"state": "OPEN"}})
        n = fix_night(
            state=Path(tempfile.mkdtemp()) / "2026-12-06", results={"4": own}, github=github
        )
        kept_work(n).keep(4, {**DOWN, "kept": {"branch": "t/4", "pr": "https://pr/9"}})
        with mock.patch.object(nf.process, "try_run", mock.Mock()):
            n.cleanup.clean_stopped()
        self.assertEqual(github.sent("pr close"), [("pr", "close", "https://pr/9")])
        self.assertEqual(kept_work(n).all(), {})

    def test_kept_work_of_a_closed_issue_is_undone_as_the_night_opens(self):
        github = FakeGitHub(
            {
                "issue view 4": {"state": "CLOSED"},
                "issue view 5": {"state": "OPEN"},
                "pr view": {"state": "OPEN"},
            }
        )
        n = fix_night(state=Path(tempfile.mkdtemp()) / "2026-12-06", github=github)
        kept_work(n).keep(4, {**DOWN, "kept": {"branch": "t/4", "pr": "https://pr/9"}})
        kept_work(n).keep(5, {**DOWN, "kept": {"branch": "t/5", "pr": None}})
        git = mock.Mock()
        with mock.patch.object(nf.process, "try_run", git):
            n.cleanup.clear_kept()
        self.assertEqual(github.sent("pr close"), [("pr", "close", "https://pr/9")])
        self.assertIn(
            mock.call("git", "push", "--no-verify", "origin", "--delete", "t/4"), git.mock_calls
        )
        self.assertEqual(sorted(kept_work(n).all()), ["5"])

    def test_kept_work_of_an_issue_that_cant_be_read_is_dropped_not_the_night(self):
        github = FakeGitHub(
            {
                "issue view 4": {"code": 1, "stderr": "Could not resolve to an issue"},
                "pr view": {"state": "OPEN"},
            }
        )
        n = fix_night(state=Path(tempfile.mkdtemp()) / "2026-12-06", github=github)
        kept_work(n).keep(4, {**DOWN, "kept": {"branch": "t/4", "pr": "https://pr/9"}})
        with mock.patch.object(nf.process, "try_run", mock.Mock()):
            n.cleanup.clear_kept()
        self.assertEqual(github.sent("pr close"), [("pr", "close", "https://pr/9")])
        self.assertEqual(kept_work(n).all(), {})

    def test_a_cut_off_pick_up_keeps_its_work_for_the_resumed_night(self):
        running = {"status": "running", "branch": "t/4", "pr": "https://pr/9"}
        github = FakeGitHub({"pr view": {"state": "OPEN"}})
        n = fix_night(
            state=Path(tempfile.mkdtemp()) / "2026-12-06", results={"4": running}, github=github
        )
        kept_work(n).keep(4, {**DOWN, "kept": {"branch": "t/4", "pr": "https://pr/9"}})
        git = mock.Mock()
        with mock.patch.object(nf.process, "try_run", git):
            n.cleanup.retry_cut_off()
        self.assertEqual(github.sent("pr close"), [])
        self.assertNotIn(
            mock.call("git", "push", "--no-verify", "origin", "--delete", "t/4"), git.mock_calls
        )
        self.assertNotIn("4", n.tickets.data)  # the resumed night picks it up again
        self.assertIn("4", kept_work(n).all())


class TheNextNight(unittest.TestCase):
    def test_a_kept_branch_on_github_doesnt_keep_its_ticket_from_starting(self):
        n = fix_night(
            github=FakeGitHub(
                {"issue view": lambda a: dict(ISSUE, number=int(a[2])), "api user": "me"}
            )
        )
        n.tickets.note_night(keptWork={"4": {**DOWN, "kept": {"branch": "ticket/4-a", "pr": None}}})
        heads = "abc\trefs/heads/ticket/4-a\nabc\trefs/heads/ticket/5-b\n"
        with mock.patch.object(nf.process, "run", lambda *a, **k: heads):
            found = {c.number: c.has_branch for c in n.queue.candidates([4, 5])}
        self.assertEqual(found, {4: False, 5: True})

    def pick_up(self, pr, pushed=True):
        record = {**DOWN, "title": "Sum", "summary": "adds sum", "protected": {"t.js": [["x"]]}}
        record["pushed"] = ["p1"]  # #479: the heads night-flow pushed on its first try
        record["kept"] = {"branch": "t/4", "pr": pr and pr["url"], "base": "b0"}
        n = fix_night(github=FakeGitHub())
        kept_work(n).keep(4, record)
        n.ticket_branch.open_pr_of = lambda branch: pr
        n.ticket_branch.pushed = lambda branch: pushed
        n.flow.merging.run = mock.Mock(return_value="https://pr/9")
        n.flow.ticket_flow.close = mock.Mock()
        self.git = []
        with (
            mock.patch.object(nf.process, "run", lambda *a, **k: self.git.append(a) or "abc"),
            mock.patch.object(
                nf.process, "try_run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
            ),
        ):
            done = n.flow.ticket_flow.pick_up(issue(4), record)
        return n, done

    def test_an_open_pr_is_retargeted_to_tonight_and_taken_to_merged(self):
        n, done = self.pick_up(PR)
        self.assertTrue(done)
        self.assertIn(("pr", "edit", "https://pr/9", "--base", "night/2026-12-06"), n.github.calls)
        ticket, _, tests, _ = n.flow.merging.run.call_args.args
        self.assertEqual((ticket.branch, ticket.pr), ("t/4", "https://pr/9"))
        self.assertEqual(ticket.kept_base, "b0")  # its rebase replays only its own commits
        self.assertEqual(tests, {"t.js": [["x"]]})
        self.assertEqual(n.flow.merging.run.call_args.kwargs["own"], ["p1", "abc"])
        self.assertEqual(n.tickets.get(4)["status"], "running")
        n.flow.ticket_flow.close.assert_called_once_with(4, "https://pr/9", "")
        self.assertIn(("git", "fetch", "origin", "t/4"), self.git)  # its worktree on the branch
        self.assertEqual(kept_work(n).all(), {})  # merged: nothing kept any more

    def test_a_kept_branch_with_no_pr_opens_one(self):
        n, done = self.pick_up(None)
        self.assertTrue(done)
        self.assertIsNone(n.flow.merging.run.call_args.args[0].pr)
        self.assertEqual(n.github.sent("pr edit"), [])

    def test_nothing_usable_left_runs_the_ticket_from_the_start(self):
        n, done = self.pick_up(None, pushed=False)
        self.assertFalse(done)
        n.flow.merging.run.assert_not_called()
        self.assertEqual(kept_work(n).all(), {})


class KeptBase(unittest.TestCase):
    """The next night rebases a kept branch onto its night branch with only the ticket's own
    commits: never the earlier night's other tickets, whose night PR may not be merged yet."""

    def setUp(self):
        # night 12-06: another ticket merged, then #4's branch from there, kept at its end
        _, _, self.top = cloned(self, {"a.txt": "base\n"}, push=("main", "night/2026-12-06"))
        commit(self.top, {"other.txt": "x\n"}, "other ticket")
        git("push", "-q", "origin", "HEAD:night/2026-12-06", cwd=self.top)
        self.old_base = git("rev-parse", "HEAD", cwd=self.top)
        git("switch", "-qc", "t/4", cwd=self.top)
        commit(self.top, {"four.txt": "4\n"}, "ticket 4")
        git("push", "-q", "origin", "t/4", cwd=self.top)
        git("switch", "-q", "main", cwd=self.top)

    def test_the_night_end_records_the_commit_a_kept_branch_sits_on(self):
        n = fix_night(state=Path(tempfile.mkdtemp()) / "2026-12-06", results={"4": dict(DOWN)})
        n.ticket_branch.open_pr_of = lambda branch: PR
        n.ticket_branch.pushed = lambda branch: True
        n.cleanup.clean_stopped()
        self.assertEqual(n.tickets.get(4)["kept"]["base"], self.old_base)

    def test_its_rebase_onto_tonight_replays_only_the_tickets_own_commits(self):
        # night 12-07 starts from main: the night PR of 12-06 isn't merged
        git("push", "-q", "origin", "main:night/2026-12-07", cwd=self.top)
        wt = self.top.parent / "wt4"
        git("worktree", "add", "-q", str(wt), "t/4", cwd=self.top)
        n = fix_night(date="2026-12-07")
        ticket = nf.Ticket(4, wt, "t/4", None, kept_base=self.old_base)
        self.assertIsNone(n.ticket_branch.rebase_onto_night(ticket))
        mine = git("log", "--format=%s", "origin/night/2026-12-07..HEAD", cwd=wt).split("\n")
        self.assertEqual(mine, ["ticket 4"])
        # once it sits on tonight's branch, a later rebase is a plain one
        self.assertIsNone(n.ticket_branch.rebase_onto_night(ticket))
        mine = git("log", "--format=%s", "origin/night/2026-12-07..HEAD", cwd=wt).split("\n")
        self.assertEqual(mine, ["ticket 4"])


ISSUE = {
    "number": 4,
    "title": "a",
    "state": "OPEN",
    "labels": [{"name": "night-flow:tonight"}],
    "assignees": [],
    "blockedBy": {"nodes": []},
    "subIssuesSummary": {"total": 0},
}


if __name__ == "__main__":
    unittest.main()


class KeptAtOpen(unittest.TestCase):
    """The next night's open looks at each kept ticket's issue on the FakeWorld: only one
    closed or gone undoes its kept work; one GitHub can't read now keeps it (#482)."""

    def setUp(self):
        _, top, self.world = world_of(self, [1, 2, 3])
        behind_gh(self, self.world)
        clock = FakeClock()
        patched(self, nf.process, "clock", clock.now)
        patched(self, nf.process, "pause", clock.sleep)
        self.git = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        try_run = nf.process.try_run

        def no_git(*cmd, **kw):  # undo's git commands touch no real repo
            return self.git(*cmd) if cmd[0] == "git" else try_run(*cmd, **kw)

        patched(self, nf.process, "try_run", no_git)
        self.lines = []
        github = nf.GitHub(log=self.lines.append)
        self.night = fix_night(state=Path(tempfile.mkdtemp()) / "2026-12-07", github=github)
        self.night.say.log = lambda msg, *a, **k: self.lines.append(msg)
        self.prs = {}
        for n in (1, 2, 3):
            git("push", "-q", "origin", f"main:t/{n}", cwd=top)
            args = ("pr", "create", "--base", "main", "--head", f"t/{n}", "--title", "t")
            self.prs[n] = self.world.run(args).stdout.strip()
            kept = {"branch": f"t/{n}", "pr": self.prs[n], "ci": "green", "base": None}
            kept_work(self.night).keep(n, {**DOWN, "kept": kept})

    def states(self):
        return [self.world.pr_state(p) for p in self.world.prs.values()]

    def test_github_down_at_the_open_keeps_every_kept_pr(self):
        self.world.fail("issue view", ff.SOMETHING_WENT_WRONG, times=None)
        self.night.cleanup.clear_kept()
        self.assertEqual(self.states(), ["OPEN"] * 3)
        self.assertEqual(sorted(kept_work(self.night).all()), ["1", "2", "3"])
        self.assertFalse(self.world.sent("pr close"))

    def test_a_closed_or_gone_issue_undoes_its_kept_work_alone(self):
        self.world.issues[1]["state"] = "CLOSED"
        self.world.delete(2)
        self.night.cleanup.clear_kept()
        self.assertEqual(self.states(), ["CLOSED", "CLOSED", "OPEN"])
        self.assertEqual(sorted(kept_work(self.night).all()), ["3"])
