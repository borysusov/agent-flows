"""Any ending a ticket, the night's review or its fix meets becomes one stop: a Reason."""

import contextlib
import io
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fakes import fix_night, gaps_of, issue, nf, night_state, night_stops, queue_night


class StopOf(unittest.TestCase):
    """stop_of turns any exception into the Reason the night records, or None after Ctrl+C."""

    def test_a_ticket_stop_keeps_its_reason_and_kind(self):
        reason = nf.stop_of(
            nf.TicketStop(nf.Reason(nf.StopKind.BUDGET, "build agent run hit maxBudgetUsd"))
        )
        self.assertEqual((reason, reason.kind), ("build agent run hit maxBudgetUsd", "budget"))

    def test_a_night_stop_keeps_its_reason_and_kind(self):
        reason = nf.stop_of(
            nf.NightStop(nf.Reason(nf.StopKind.USAGE, "usage limit, resets at 05:00"))
        )
        self.assertEqual((reason, reason.kind), ("usage limit, resets at 05:00", "usage"))

    def test_a_plain_text_stop_files_under_stop(self):
        # #200: a stop from before kinds (0.4.18)
        self.assertEqual(nf.stop_of(nf.TicketStop("boom")).kind, "stop")

    def test_a_network_error_is_github_down(self):
        # #447: an outside reason, which the second try runs again
        reason = nf.stop_of(nf.NetworkError("gh pr view 9 failed: connection reset"))
        self.assertEqual(reason, "network error: gh pr view 9 failed: connection reset")
        self.assertEqual(reason.kind, "github-down")

    def test_a_gh_command_github_refused_is_a_github_error(self):
        e = nf.process.failed(("gh", "pr", "create"), "GraphQL: Head sha can't be blank")
        self.assertIsInstance(e, nf.GitHubError)
        self.assertEqual(nf.stop_of(e).kind, "github")

    def test_an_issue_github_cant_find_is_no_github_error_in_the_report(self):
        # #507: GitHub's answer about a deleted or moved issue, not its rate limit or errors
        e = nf.process.failed(
            ("gh", "issue", "view", "9"),
            "GraphQL: Could not resolve to an issue or pull request with the number of 9. "
            "(repository.issue)",
        )
        self.assertIsInstance(e, nf.GitHubError)  # it still stops only its ticket
        self.assertEqual(nf.stop_of(e).kind, "stop")

    def test_a_gh_that_is_no_longer_signed_in_stops_the_night(self):
        # every later gh call would fail the same way: one ticket after another would stop
        for err in (
            "HTTP 401: Bad credentials (https://api.github.com/graphql)",
            "To get started with GitHub CLI, please run:  gh auth login",
        ):
            with self.subTest(err):
                e = nf.process.failed(("gh", "pr", "view", "7"), err)
                self.assertIsInstance(e, nf.NightStop)
                reason = nf.stop_of(e)
                self.assertEqual(reason.kind, "github")
                self.assertIn("gh auth login", reason)

    def test_any_other_error_is_a_crash(self):
        reason = nf.stop_of(KeyError("boom"))
        self.assertEqual((reason, reason.kind), ("error: 'boom'", "crash"))

    def test_an_error_with_github_s_rate_limit_in_its_words_is_github(self):
        reason = nf.stop_of(RuntimeError("gh pr view 9 failed: API rate limit exceeded for user"))
        self.assertEqual(reason.kind, "github")

    def test_after_ctrl_c_no_ending_is_a_stop(self):
        for e in (nf.TicketStop("x"), nf.NightStop("x"), nf.NetworkError("x"), KeyError("x")):
            self.assertIsNone(nf.stop_of(e, stopping=True), e)


class TicketEnds(unittest.TestCase):
    """The queue records a ticket's ending once, by stop_of: the ticket or the whole night."""

    def end(self, e, stopping=False):
        """The queue's stop of ticket 7 for `e`: return the night's stops it told (a mock)."""
        stops = mock.Mock()
        stops.stopping.return_value = stopping
        queue = nf.Queue(None, None, None, None, stops, nf.QueueOf(None, 1, threading.Lock()))
        queue.stop(7, e)
        return stops

    def test_a_ticket_stop_stops_the_ticket_only(self):
        n = self.end(
            nf.TicketStop(nf.Reason(nf.StopKind.BUDGET, "build agent run hit maxBudgetUsd ($5)"))
        )
        n.stop_ticket.assert_called_once_with(7, "build agent run hit maxBudgetUsd ($5)")
        self.assertEqual(n.stop_ticket.call_args.args[1].kind, "budget")
        n.stop_night.assert_not_called()

    def test_a_network_error_stops_the_ticket_only(self):
        # #237: it outlasted its tries
        n = self.end(nf.NetworkError("gh pr view 9 failed: connection reset"))
        n.stop_ticket.assert_called_once_with(
            7, "network error: gh pr view 9 failed: connection reset"
        )
        n.stop_night.assert_not_called()

    def test_a_gh_command_github_refused_stops_the_ticket_only(self):
        # #447: no GitHub error stops the night
        n = self.end(nf.GitHubError("gh pr create failed: GraphQL: Head sha can't be blank"))
        n.stop_ticket.assert_called_once()
        n.stop_night.assert_not_called()

    def test_a_night_stop_stops_the_night_on_this_ticket(self):
        n = self.end(nf.NightStop(nf.Reason(nf.StopKind.SETUP, "#7 setup failed: npm ERR!")))
        n.stop_night.assert_called_once_with("#7 setup failed: npm ERR!", 7)
        self.assertEqual(n.stop_night.call_args.args[0].kind, "setup")
        n.stop_ticket.assert_not_called()

    def test_a_surprise_stops_the_night_and_names_its_ticket(self):
        n = self.end(KeyError("boom"))
        n.stop_night.assert_called_once_with("#7 error: 'boom'", 7)
        self.assertEqual(n.stop_night.call_args.args[0].kind, "crash")

    def test_after_ctrl_c_an_ending_is_its_echo_not_a_stop(self):
        for e in (nf.TicketStop("x"), nf.NightStop("x"), KeyError("boom")):
            n = self.end(e, stopping=True)
            n.stop_ticket.assert_not_called()
            n.stop_night.assert_not_called()

    def test_a_ticket_stop_after_ctrl_c_leaves_the_ticket_stopped_by_you(self):
        # a flow stop (a review's findings) that ends after Ctrl+C: halt() set `stopping`
        # first, then stopped_by_you() marks the tickets in flight. The ticket's own reason is
        # neither recorded nor commented on its issue.
        n = queue_night([])
        n.tickets.start(7)
        n.stops.ctrl_c = True
        n.queue.stop(
            7, nf.TicketStop(nf.Reason(nf.StopKind.REVIEW, "the ticket review's findings"))
        )
        n.tickets.stopped_by_you(7)
        saved = n.tickets.get(7)
        self.assertEqual((saved["status"], saved["reason"]), ("stopped", nf.BY_YOU))
        self.assertEqual(n.github.sent("issue comment"), [])
        self.assertEqual(n.github.sent("issue edit"), [])

    def test_a_flow_stop_reaches_the_queue_as_a_ticket_stop(self):
        # flow's own stops (a review's findings, a PR not merged) travel as TicketStop
        n = queue_night([])
        n.flow.ticket = mock.Mock(
            side_effect=nf.TicketStop(nf.Reason(nf.StopKind.REVIEW, "findings"))
        )
        n.stops.stop_ticket, n.stops.stop_night = mock.Mock(), mock.Mock()
        n.queue.work(issue(7), n.flow.ticket)
        n.stops.stop_ticket.assert_called_once_with(7, "findings")


class Recorded(unittest.TestCase):
    """#141: a stop's Reason carries its kind into results.json and its night.log line."""

    def test_a_stop_and_its_log_line_carry_the_kind(self):
        state = night_state({"1": {"title": "a", "status": "running"}})
        reason = nf.Reason(nf.StopKind.SLOW_CI, "timed out after 60 min waiting for CI on x")
        night_stops(state).stop_ticket(1, reason)
        saved = json.loads((state / "results.json").read_text())["1"]
        self.assertEqual((saved["status"], saved["kind"]), ("stopped", "slow-ci"))
        line = (state / "night.log").read_text()
        self.assertRegex(line, r"^\d\d:\d\d:\d\d \[slow-ci\] TICKET STOPPED: #1 timed out")
        self.assertEqual(nf.read_log(nf.NightFolder(state).log)[0].kind, "slow-ci")
        self.assertTrue(
            nf.read_log(nf.NightFolder(state).log)[0].msg.startswith("TICKET STOPPED: #1 timed out")
        )

    def test_a_night_stop_keeps_its_text_and_gains_a_kind(self):
        state = night_state({})
        night_stops(state).stop_night(
            nf.Reason(nf.StopKind.NEW_ISSUES, "new issue(s) created during the night: #9")
        )
        night = json.loads((state / "results.json").read_text())["_night"]
        text = "new issue(s) created during the night: #9"
        self.assertEqual(night["stops"], [{"text": text, "kind": "new-issues"}])
        self.assertNotIn("kinds", night)  # #449: no map keyed by the stop's text

    def test_a_plain_text_stop_files_under_stop_instead_of_raising(self):
        state = night_state({"1": {"title": "a", "status": "running"}})
        night_stops(state).stop_ticket(1, "no PR")
        night_stops(state).stop_night("claude -p is gone")
        saved = json.loads((state / "results.json").read_text())
        self.assertEqual((saved["1"]["reason"], saved["1"]["kind"]), ("no PR", "stop"))
        self.assertEqual(saved["_night"]["stops"], [{"text": "claude -p is gone", "kind": "stop"}])


class NeverDieSilently(unittest.TestCase):
    def test_an_error_in_the_queue_loop_leaves_a_log_a_report_and_stop_labels(self):
        n = queue_night([1, 2])
        del n.say.log  # the real one: night.log and the terminal
        n.queue.cap = 2  # both in the default lane: #1 runs, the next queue read fails
        reads = []

        def candidates(ts):
            reads.append(ts)
            if len(reads) > 1:
                raise KeyError("boom")
            return [issue(1)]

        n.queue.candidates = candidates
        n.flow.ticket = lambda i: threading.Event().wait(2)
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(nf.night_queue, "ISSUE_POLL", 0),
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(nf.Night(n).run(), 1)
        log = (n.folder.path / "night.log").read_text()
        self.assertIn("Traceback", log)
        self.assertIn("KeyError: 'boom'", log)
        self.assertNotIn("Traceback", out.getvalue() + err.getvalue())
        self.assertIn(
            "NIGHT STOPPED: unexpected error: 'boom' (traceback in night.log)",
            out.getvalue(),
        )
        self.assertIn(
            "Night stopped: unexpected error: 'boom'", (n.folder.path / "report.md").read_text()
        )
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertIn(("issue", "edit", "1", "--add-label", nf.STOP_LABEL), n.github.calls)

    def run_crashing(self, n):
        """Run night `n`, quiet; return its exit code."""
        with (
            mock.patch.object(nf.night_queue, "ISSUE_POLL", 0),
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            return nf.Night(n).run()

    def test_a_ticket_merging_as_the_night_crashes_is_recorded_merged_before_the_end(self):
        # #484 L11: the end chores wait for the ticket threads, so a merge in flight counts
        n = queue_night([1, 2])
        n.queue.cap = 2
        reads = []

        def candidates(ts):
            reads.append(ts)
            if len(reads) > 1:
                raise KeyError("boom")
            return [issue(1)]

        def merging(i):  # inside `gh pr merge` as the night crashes
            threading.Event().wait(0.5)
            n.tickets.merged(i.number)

        n.queue.candidates, n.flow.ticket = candidates, merging
        self.assertEqual(self.run_crashing(n), 1)
        self.assertEqual(n.tickets.data["1"]["status"], "merged")
        self.assertNotIn(("issue", "edit", "1", "--add-label", nf.STOP_LABEL), n.github.calls)

    def test_a_crash_inside_the_end_runs_no_end_chore_twice(self):
        # #467: crashed() never runs the end again
        n = queue_night([])
        labels = []
        n.cleanup.clear_labels = labels.append
        n.end_report.write = mock.Mock(side_effect=KeyError("boom"))
        self.assertEqual(self.run_crashing(n), 1)
        self.assertEqual(len(labels), 1)


class CleanStopped(unittest.TestCase):
    """#113: at the night's end every stopped ticket is undone, so the next night redoes it."""

    def night(self, results):
        github = mock.Mock()
        github.json = lambda *a, **k: {"state": "OPEN"}
        n = fix_night(state=Path(tempfile.mkdtemp()), results=results, github=github)
        n.say.warn = lambda *a, **k: None
        n.state = n.folder.path
        return n

    def git(self, try_run):
        """`try_run` for the cleanup's git commands and its worktrees'."""
        p = mock.patch.object(nf.process, "try_run", try_run)
        p.start()
        self.addCleanup(p.stop)
        return try_run

    def test_a_ticket_with_a_pr_and_one_with_only_a_worktree_are_both_undone(self):
        n = self.night(
            {
                "4": {
                    "status": "stopped",
                    "reason": "CI still red",
                    "pr": "https://pr/9",
                    "branch": "ticket/4-a",
                },
                "5": {"status": "stopped", "reason": "tests failed", "branch": "ticket/5-b"},
                "6": {"status": "merged", "branch": "ticket/6-c"},
            }
        )
        for k in ("4", "5"):
            (n.state / "wt" / k).mkdir(parents=True)
        git = self.git(mock.Mock())
        n.cleanup.clean_stopped()
        calls = [c.args for c in n.github.try_gh.call_args_list]
        self.assertIn(("pr", "close", "https://pr/9"), calls)
        for k in ("4", "5"):
            self.assertIn(("issue", "edit", k, "--remove-assignee", "@me"), calls)
            self.assertFalse((n.state / "wt" / k).exists())
        self.assertIn(
            mock.call("git", "push", "--no-verify", "origin", "--delete", "ticket/5-b"),
            git.call_args_list,
        )
        self.assertIn(mock.call("git", "branch", "-D", "ticket/4-a"), git.call_args_list)
        self.assertNotIn(("issue", "edit", "6", "--remove-assignee", "@me"), calls)
        saved = json.loads((n.state / "results.json").read_text())
        self.assertEqual((saved["4"]["status"], saved["4"]["cleaned"]), ("stopped", True))
        self.assertTrue(saved["5"]["cleaned"])
        # the next night's candidate check finds no branch and no assignee: the ticket is ready
        c = nf.Candidate(5, "e", labels=("night",))
        self.assertIsNone(nf.not_ready(c, {}, "night"))

    def test_a_stop_closes_its_worktree_before_its_branch_is_deleted(self):
        # #179: gh's --delete-branch failed on the branch the worktree still had checked out
        n = self.night(
            {"4": {"status": "stopped", "reason": "x", "pr": "https://pr/9", "branch": "t/4"}}
        )
        order = []
        n.github.try_gh = lambda *a, **k: order.append(("gh", *a[:3]))
        self.git(lambda *a, **k: (order.append(a), subprocess.CompletedProcess(a, 0, "", ""))[1])
        with mock.patch.object(
            nf.worktrees, "close_worktree", lambda *a: order.append(("close_worktree",))
        ):
            n.cleanup.clean_stopped()
        self.assertEqual(
            order[:4],
            [
                ("gh", "pr", "close", "https://pr/9"),
                ("git", "push", "--no-verify", "origin", "--delete", "t/4"),
                ("close_worktree",),
                ("git", "branch", "-D", "t/4"),
            ],
        )
        self.assertFalse(any("--delete-branch" in c for c in order))

    def test_a_stopped_ticket_whose_pr_merged_loses_its_worktree_and_branches(self):
        n = self.night(
            {"4": {"status": "stopped", "reason": "x", "pr": "https://pr/9", "branch": "t/4"}}
        )
        n.github.json = lambda *a, **k: {"state": "MERGED"}
        (n.state / "wt" / "4").mkdir(parents=True)
        git = self.git(mock.Mock())
        n.cleanup.clean_stopped()
        self.assertFalse((n.state / "wt" / "4").exists())
        self.assertIn(
            mock.call("git", "push", "--no-verify", "origin", "--delete", "t/4"), git.call_args_list
        )
        self.assertIn(mock.call("git", "branch", "-D", "t/4"), git.call_args_list)
        calls = [c.args for c in n.github.try_gh.call_args_list]
        self.assertNotIn(("pr", "close", "https://pr/9"), calls)

    def test_a_ticket_stopped_by_you_is_kept_for_resume(self):
        n = self.night({"4": {"status": "stopped", "reason": nf.BY_YOU, "branch": "ticket/4-a"}})
        (n.state / "wt" / "4").mkdir(parents=True)
        git = self.git(mock.Mock())
        n.cleanup.clean_stopped()
        n.github.try_gh.assert_not_called()
        git.assert_not_called()
        self.assertTrue((n.state / "wt" / "4").exists())

    def test_a_cleaned_ticket_is_not_undone_twice(self):
        n = self.night({"4": {"status": "stopped", "reason": "x", "cleaned": True, "branch": "b"}})
        git = self.git(mock.Mock())
        n.cleanup.clean_stopped()
        n.github.try_gh.assert_not_called()
        git.assert_not_called()

    def test_ctrl_c_cleans_the_stopped_tickets_but_not_the_ones_in_flight(self):
        n = self.night(
            {
                "4": {"status": "stopped", "reason": "CI still red", "branch": "ticket/4-a"},
                "5": {"status": "running", "branch": "ticket/5-b"},
            }
        )
        whole = nf.Night(n)
        whole.halt = lambda: ([], [5])
        self.git(mock.Mock())
        with contextlib.redirect_stdout(io.StringIO()):
            whole.stopped_by_you()
        saved = json.loads((n.state / "results.json").read_text())
        self.assertTrue(saved["4"]["cleaned"])
        self.assertEqual((saved["5"]["reason"], saved["5"].get("cleaned")), (nf.BY_YOU, None))

    def test_the_report_says_the_next_night_redoes_it(self):
        state = night_state(
            {
                "4": {"title": "a", "status": "stopped", "reason": "CI still red", "cleaned": True},
                "5": {"title": "b", "status": "stopped", "reason": nf.BY_YOU},
            }
        )
        report = nf.render_report(state)
        self.assertIn("CI still red; the next night redoes it", report)
        self.assertIn(f"{nf.BY_YOU}; `night-flow start --v1 --resume` runs it again", report)


OLD_FIX = {  # a stopped fix.json from before #330: no "kind"
    "findings": ["api.js:3 mutates before validating"],
    "status": "stopped",
    "left": {},
    "reason": "fix agent run hit maxBudgetUsd ($5)",
}


class OldFixJson(unittest.TestCase):
    """fix.json keeps a stop's kind (#330); an old night's has none and still reads as before."""

    def read(self, fix):
        state = night_state({}, fix=fix)
        page = nf.write_html(state)
        return nf.render_report(state), page.read_text() if page else None

    def test_an_old_fix_json_without_a_kind_reads_as_one_with_it(self):
        old = self.read(dict(OLD_FIX))
        new = self.read({**OLD_FIX, "kind": "budget"})
        self.assertEqual(old, new)
        report, _ = old
        self.assertIn("Review fix stopped: fix agent run hit maxBudgetUsd ($5)", report)
        # the report files a stopped fix under the review-run gap, kind or not
        self.assertIn(
            "night: review fix stopped: fix agent run hit maxBudgetUsd ($5) (fix.json)",
            gaps_of(report)[nf.GAPS["review-run"].what],
        )


if __name__ == "__main__":
    unittest.main()
