"""The second try (#447): once the queue ends, a ticket that stopped for an outside reason
(GitHub down) runs once more, from where it stopped; a ticket's own reasons never."""

import contextlib
import io
import threading
import unittest
from unittest import mock

from fake_github import FakeGitHub
from fakes import fix_night, issue, issue_json, nf, queue_night

CHECK = {
    "__typename": "CheckRun",
    "name": "test",
    "status": "COMPLETED",
    "detailsUrl": "https://github.com/o/app/actions/runs/1/job/2",
}
GREEN = [{**CHECK, "conclusion": "SUCCESS"}]
RED = [{**CHECK, "conclusion": "FAILURE"}]
PENDING = [{**CHECK, "status": "IN_PROGRESS"}]
OPEN = {"url": "https://pr/3", "statusCheckRollup": GREEN}

DOWN = {"status": "stopped", "kind": "github-down", "reason": "network error", "branch": "b/3"}


class SecondStep(unittest.TestCase):
    def test_an_open_pr_that_isnt_red_only_merges(self):
        for checks in (GREEN, PENDING):
            pr = {"url": "u", "statusCheckRollup": checks}
            self.assertEqual(nf.second_step(pr, pushed=True), nf.MERGE)

    def test_an_open_red_pr_runs_again_from_the_start(self):
        self.assertEqual(nf.second_step({"url": "u", "statusCheckRollup": RED}, True), nf.REDO)

    def test_a_pushed_branch_with_no_pr_goes_on_from_opening_it(self):
        self.assertEqual(nf.second_step(None, pushed=True), nf.OPEN_PR)

    def test_nothing_pushed_runs_again_from_the_start(self):
        self.assertEqual(nf.second_step(None, pushed=False), nf.REDO)


class SecondTryRun(unittest.TestCase):
    def night(self, results, pr=None, pushed=False):
        n = fix_night(results=results, github=FakeGitHub())
        n.ticket_branch.open_pr_of = lambda branch: pr
        n.ticket_branch.pushed = lambda branch: pushed
        n.cleanup.undo = mock.Mock(return_value=False)
        n.flow.ticket_flow.finish = mock.Mock()
        n.queue.add = mock.Mock()  # the queue starts each one: SecondPassInTheNight
        return n

    def started(self, n, num):
        """Run the job the second try gave the queue for ticket `num`, as its thread does."""
        (got, job), _ = n.queue.add.call_args
        self.assertEqual(got, num)
        n.queue.work(issue(num, lane="api"), job)

    def test_only_a_ticket_stopped_for_an_outside_reason_gets_it_once(self):
        own = {"status": "stopped", "kind": "review", "reason": "findings", "branch": "b/4"}
        n = self.night({"3": dict(DOWN), "4": own}, pr=OPEN)
        self.assertTrue(n.flow.second_try.run())  # the queue goes on from its PR
        self.started(n, 3)
        finish = n.flow.ticket_flow.finish
        (num, _, pr, labels), _ = finish.call_args
        self.assertEqual((num, pr, labels), (3, "https://pr/3", ("night-flow:tonight", "lane:api")))
        self.assertIn(
            ("issue", "edit", "3", "--remove-label", nf.STOP_LABEL), n.github.sent("issue edit")
        )
        self.assertFalse(n.flow.second_try.run())  # once a night
        n.queue.add.assert_called_once()

    def test_a_second_try_keeps_its_stop_label_until_the_queue_starts_it(self):
        # #463 review: one the queue never starts (the night stops first) stays labelled
        n = self.night({"3": dict(DOWN)}, pr=OPEN)
        n.flow.second_try.run()
        unlabel = ("issue", "edit", "3", "--remove-label", nf.STOP_LABEL)
        self.assertNotIn(unlabel, n.github.sent("issue edit"))
        self.started(n, 3)
        self.assertIn(unlabel, n.github.sent("issue edit"))

    def test_a_pushed_branch_with_no_pr_goes_on_from_opening_it(self):
        n = self.night({"3": dict(DOWN)}, pr=None, pushed=True)
        self.assertTrue(n.flow.second_try.run())
        self.started(n, 3)
        self.assertIsNone(n.flow.ticket_flow.finish.call_args.args[2])

    def test_else_it_is_undone_and_the_queue_runs_it_again(self):
        n = self.night({"3": dict(DOWN)}, pr=None, pushed=False)
        self.assertTrue(n.flow.second_try.run())
        n.cleanup.undo.assert_called_once()
        self.assertNotIn("3", n.tickets.data)
        n.queue.add.assert_not_called()

    def test_a_second_try_that_fails_stops_the_ticket_again(self):
        n = self.night({"3": dict(DOWN)}, pr=OPEN)

        def finish(num, record, pr, labels):
            n.tickets.again(num)
            raise nf.NetworkError("GitHub didn't answer for 1 h: HTTP 502")

        n.flow.ticket_flow.finish = finish
        n.flow.second_try.run()
        self.started(n, 3)
        self.assertEqual(n.tickets.get(3)["status"], "stopped")
        self.assertEqual(n.stops.reasons, [])  # never the night


class SecondTryAfterResume(unittest.TestCase):
    def test_work_ctrl_c_already_kept_is_left_for_the_next_night(self):
        # #480: Ctrl+C kept it and removed its worktree; a resumed night doesn't touch it
        kept = {**DOWN, "cleaned": True, "kept": {"branch": "b/3", "pr": "https://pr/3"}}
        n = fix_night(results={"3": kept}, github=FakeGitHub())
        n.cleanup.undo = mock.Mock(return_value=False)
        n.flow.ticket_flow.finish = mock.Mock()
        self.assertFalse(n.flow.second_try.run())
        n.flow.ticket_flow.finish.assert_not_called()
        n.cleanup.undo.assert_not_called()


class SecondTryWhileGitHubIsStillDown(unittest.TestCase):
    def test_a_ticket_github_still_doesnt_answer_for_keeps_its_work_and_the_night_goes_on(self):
        for broken in ("open_pr_of", "pushed"):
            with self.subTest(broken):
                n = fix_night(results={"3": dict(DOWN)}, github=FakeGitHub())
                n.ticket_branch.open_pr_of = lambda branch: None
                n.ticket_branch.pushed = lambda branch: True
                setattr(n.ticket_branch, broken, mock.Mock(side_effect=nf.NetworkError("x")))
                n.cleanup.undo = mock.Mock(return_value=False)
                n.flow.ticket_flow.finish = mock.Mock()
                self.assertFalse(n.flow.second_try.run())
                n.cleanup.undo.assert_not_called()  # its work stays, for the next night
                n.flow.ticket_flow.finish.assert_not_called()
                r = n.tickets.get(3)
                self.assertEqual((r["status"], r["kind"]), ("stopped", "github-down"))
                self.assertEqual(n.stops.reasons, [])


class Finish(unittest.TestCase):
    def test_it_takes_the_ticket_from_its_open_pr_to_merged(self):
        record = {**DOWN, "title": "Sum", "summary": "adds sum", "protected": {"t.js": [["x"]]}}
        record["pushed"] = ["p1"]  # #479: the heads night-flow pushed on its first try
        n = fix_night(results={"3": record}, github=FakeGitHub())
        n.flow.merging.run = mock.Mock(return_value="https://pr/3")
        n.flow.ticket_flow.close = mock.Mock()
        with mock.patch.object(nf.ticket_flow, "head", lambda wt: "abc"):
            n.flow.ticket_flow.finish(3, record, "https://pr/3", [])
        ticket, draft, tests, _ = n.flow.merging.run.call_args.args
        self.assertEqual((ticket.number, ticket.branch, ticket.pr), (3, "b/3", "https://pr/3"))
        self.assertEqual(tests, {"t.js": [["x"]]})
        self.assertEqual(n.flow.merging.run.call_args.kwargs["own"], ["p1", "abc"])
        self.assertIn("adds sum", draft.body)
        self.assertEqual(n.tickets.get(3)["status"], "running")
        n.flow.ticket_flow.close.assert_called_once_with(3, "https://pr/3", "")


class SecondPassInTheNight(unittest.TestCase):
    def test_the_queue_runs_again_for_a_ticket_redone(self):
        n = queue_night([1, 2])
        n.cleanup.undo = mock.Mock(return_value=False)
        n.ticket_branch.open_pr_of = lambda branch: None
        n.ticket_branch.pushed = lambda branch: False
        runs = []
        build = n.flow.ticket

        def ticket(i):
            runs.append(i.number)
            if runs.count(2) == 1 and i.number == 2:
                raise nf.NetworkError("gh pr create failed: GitHub didn't answer for 1 h")
            build(i)

        n.flow.ticket = ticket
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            n.flow.run()
        self.assertEqual(runs, [1, 2, 2])
        self.assertEqual(n.tickets.get(2)["status"], "merged")
        self.assertEqual(n.stops.reasons, [])

    def test_second_tries_run_side_by_side_on_the_queue_beside_a_ticket_redone(self):
        # #463: each second try is queue work under the cap and lanes, not one after another
        # on the main thread; a ticket redone runs beside them
        down = {k: {**DOWN, "branch": f"b/{k}"} for k in ("3", "4", "5")}
        n = queue_night([], results=down)
        n.queue.cap = 3
        n.github.answers.update({f"issue view {k}": issue_json(int(k)) for k in down})
        n.ticket_branch.open_pr_of = lambda branch: None if branch == "b/5" else OPEN
        n.ticket_branch.pushed = lambda branch: False
        n.cleanup.undo = mock.Mock(return_value=False)
        n.opener.open = lambda: {"started": "x", "tickets": [5]}  # #5 is redone from its issue
        together, threads = threading.Barrier(3, timeout=5), set()

        def meet(num):
            threads.add(threading.current_thread())
            together.wait()  # all three at once, or the barrier breaks
            n.tickets.merged(num)

        def finish(num, record, pr, labels):
            n.tickets.again(num)
            meet(num)

        n.flow.ticket_flow.finish = finish
        n.flow.ticket = lambda i: (n.tickets.start(i.number), meet(i.number))
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            n.flow.run()
        self.assertEqual(
            {k: n.tickets.get(k)["status"] for k in (3, 4, 5)}, dict.fromkeys((3, 4, 5), "merged")
        )
        self.assertNotIn(threading.main_thread(), threads)


if __name__ == "__main__":
    unittest.main()
